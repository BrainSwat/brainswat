"""b5.4: an agent has its own model and effort in each project that uses it."""

from __future__ import annotations

import asyncio
import json

import pytest

from ma_broker.scheduling.agent_settings import PROJECT_MODEL_CAPABILITY
from ma_broker.scheduling.task_effort import TASK_MODEL_CAPABILITY
from ma_broker.server import create_broker_app
from ma_broker.storage import BrokerStorage
from ma_core.config import BrokerConfig, utc_now_iso
from ma_worker.adapters.agy_adapter import AgyCliOrSdkAdapter
from ma_worker.adapters.base import ExecutionInvocation, chosen
from ma_worker.adapters.claude_code_adapter import ClaudeCodeCliAdapter
from ma_worker.adapters.codex_adapter import CodexCliAdapter
from ma_worker.adapters.custom_cli_adapter import CustomCliAdapter
from ma_worker.adapters.dsh_adapter import DshAdapter
from tests.helpers import NO_GAPS, sample_project_cfg, sample_task
from tests.test_acp_adapter import GLM, agent, invocation  # noqa: F401  (fixtures)

AGENT, NEW = "coder", (TASK_MODEL_CAPABILITY, PROJECT_MODEL_CAPABILITY)


def register(sched, *, capabilities=NEW, **executor) -> None:
    sched.register_worker({
        "schema_version": "1.0", "node_id": "node", "host_os": "linux", "reported_at": utc_now_iso(),
        "worker_capabilities": list(capabilities),
        "executors": [{
            "agent_id": AGENT, "executor_type": "codex", "adapter_mode": "cli_exec", "health": "READY", "health_detail": "",
            "permission_gaps": NO_GAPS, "capabilities": ["code_edit"], "current_load": 0, "max_concurrency": 9,
            "available_models": ["small", "large"], **executor,
        }],
    })


@pytest.fixture
def broker(tmp_path):
    sched = create_broker_app(BrokerConfig(data_dir=tmp_path / "broker", allow_loopback_dev=True)).state.scheduler
    for project_id in ("shop", "blog"):
        sched.register_project({**sample_project_cfg(), "project_id": project_id})
    register(sched)
    sched.upsert_node_executor("node", {"agent_id": AGENT, "executor_type": "codex", "max_concurrency": 9})
    yield sched
    sched.storage.close()


def claimed(sched, project_id, task_id, **fields):
    run_id = sched.create_or_update_run(project_id=project_id, goal="a goal")["run_id"]
    sched.submit_task_dag(project_id=project_id, run_id=run_id, tasks=[{
        **sample_task(project_id=project_id, run_id=run_id, task_id=task_id, title="A task", target_agent=AGENT), **fields,
    }])
    (item,) = sched.claim_tasks(node_id="node", executor_ids=[AGENT])
    return item.get("model_choice")


def shown(sched, project_id):
    (worker,) = sched.list_workers(project_id=project_id)
    return worker["executors"][0]["model_hint"], worker["executors"][0]["reasoning_effort"]


def test_each_project_runs_the_agent_with_its_own_model_and_effort(broker):
    broker.set_agent_settings(AGENT, "shop", model="large", effort="high")
    broker.set_agent_settings(AGENT, "blog", model="small")
    assert (shown(broker, "shop"), shown(broker, "blog")) == (("large", "high"), ("small", ""))
    assert claimed(broker, "shop", "one") == {"model": "large", "reasoning_effort": "high"}
    assert claimed(broker, "blog", "two") == {"model": "small", "reasoning_effort": ""}
    # A lower effort for one task counts from the project's; the tool's own is no ceiling anyone knows.
    assert claimed(broker, "shop", "three", reasoning_effort="low") == {
        "model": "large", "reasoning_effort": "low", "requested": "low"}
    assert claimed(broker, "blog", "four", reasoning_effort="low") == {
        "model": "small", "reasoning_effort": "", "requested": "low", "not_applied": "no_card_effort"}
    # Back to the tool's own, in one project.
    broker.set_agent_settings(AGENT, "shop", model="", effort="")
    assert claimed(broker, "shop", "five") == {"model": "", "reasoning_effort": ""}
    assert shown(broker, "blog") == ("small", "")


def test_a_worker_that_is_too_old_is_sent_no_model_and_the_attempt_says_so(broker):
    register(broker, capabilities=(TASK_MODEL_CAPABILITY,))
    broker.set_agent_settings(AGENT, "shop", model="large")
    assert claimed(broker, "shop", "one") is None
    stored = broker.storage.query_one("SELECT model_choice_json FROM attempts")["model_choice_json"]
    assert json.loads(stored) == {"settings_not_applied": "worker_outdated"}


def test_what_cannot_be_set_is_refused_with_a_reason(broker):
    for wrong, says in (({"model": "huge"}, "does not have the model"), ({"effort": "fastest"}, "no effort"), ({}, "model or effort")):
        with pytest.raises(ValueError, match=says):
            broker.set_agent_settings(AGENT, "shop", **wrong)
    with pytest.raises(LookupError):
        broker.set_agent_settings(AGENT, "nowhere", model="large")
    with pytest.raises(LookupError):
        broker.set_agent_settings("nobody", "shop", model="large")


def test_a_copied_team_keeps_its_settings_and_a_removed_agent_leaves_none(broker):
    broker.set_agent_settings(AGENT, "shop", model="large", effort="high")
    broker.copy_working_settings("shop", "blog")
    assert shown(broker, "blog") == ("large", "high")
    broker.delete_node_executor("node", AGENT)
    assert broker.agent_settings(AGENT, "shop") is None


def test_an_upgrade_keeps_every_project_as_it_was_and_a_new_one_starts_afresh(tmp_path):
    config = BrokerConfig(data_dir=tmp_path / "broker", allow_loopback_dev=True)
    sched = create_broker_app(config).state.scheduler
    sched.register_project({**sample_project_cfg(), "project_id": "shop"})
    register(sched)
    sched.upsert_node_executor("node", {
        "agent_id": AGENT, "executor_type": "codex", "max_concurrency": 9, "model_hint": "large", "reasoning_effort": "high"})
    with sched.storage.transaction() as conn:  # as an older version left it
        conn.execute("DELETE FROM broker_meta WHERE key = 'project_settings_backfill'")
    path = sched.storage.db_path
    sched.storage.close()
    for _ in range(2):  # once: what is set afterwards is not overwritten by the next start
        BrokerStorage(path).close()
    sched = create_broker_app(config).state.scheduler
    sched.register_project({**sample_project_cfg(), "project_id": "blog"})
    assert (shown(sched, "shop"), sched.agent_settings(AGENT, "blog")) == (("large", "high"), None)
    (executor,) = sched.list_nodes_overview()[0]["configured_executors"]
    assert (executor["model_hint"], executor["reasoning_effort"], executor["max_concurrency"]) == ("", "", 9)
    sched.storage.close()


@pytest.mark.parametrize("make", [
    lambda **own: CodexCliAdapter("a", **own), lambda **own: ClaudeCodeCliAdapter("a", **own),
    lambda **own: AgyCliOrSdkAdapter("a", **own), lambda **own: DshAdapter("a", **own),
    lambda **own: CustomCliAdapter("a", command_template="claude -p {prompt_file}", **own),
], ids=["codex", "claude", "agy", "dsh", "custom"])
def test_every_agent_runs_the_model_that_came_with_the_task(make, tmp_path):
    """One adapter runs tasks of several projects at once, so neither value may come from the adapter."""
    adapter = make(model_hint="own-model", reasoning_effort="high")

    def command(choice):
        run = ExecutionInvocation(
            task_id="t", attempt_no=1, lease_id="l", worktree_path=tmp_path, prompt_file=tmp_path / "p.md",
            output_summary_path=tmp_path / "s.json", artifact_dir=tmp_path, **chosen(choice),
        )
        (tmp_path / "p.md").write_text("Do it", encoding="utf-8")
        if isinstance(adapter, CustomCliAdapter):
            return adapter.render_command(run)
        command = adapter.build_command(run, "Do it") if isinstance(adapter, AgyCliOrSdkAdapter) else adapter.build_command(run)
        overlay = tmp_path / "dsh-overlay.json"
        return " ".join(map(str, command)) + (overlay.read_text(encoding="utf-8") if overlay.exists() else "")

    own, other, plain = command(None), command({"model": "other-model", "reasoning_effort": "low"}), command(
        {"model": "", "reasoning_effort": ""})
    assert "own-model" in own and "high" in own
    assert "other-model" in other and "low" in other and "own-model" not in other
    assert "own-model" not in plain and "other-model" not in plain and "high" not in plain


def test_an_acp_agent_reads_the_efforts_of_each_model_a_project_set(agent):  # noqa: F811
    make, received = agent
    adapter = make({"efforts": {GLM: ["low", "high"]}})
    asyncio.run(adapter.probe_models())
    assert "efforts_by_model" not in asyncio.run(adapter.probe()).to_registration_dict()
    adapter.use_models([GLM])
    assert adapter.model_probe_due()
    asyncio.run(adapter.probe_models())
    assert asyncio.run(adapter.probe()).to_registration_dict()["efforts_by_model"] == {GLM: ["low", "high"]}
    adapter.use_models([GLM])
    assert not adapter.model_probe_due()  # read already
