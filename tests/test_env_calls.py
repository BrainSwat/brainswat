"""An Env that another computer connects to: who may use it, that a command runs at most once, and what is kept of it.
The same for an Env of this computer, which the workbench stores without a node. Also: the check of an SSH Env."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from ma_broker.scheduling import env_calls
from ma_broker.scheduling.common import PolicyViolationError
from ma_core.config import BrokerConfig, WorkerConfig, utc_now_iso
from ma_core.security import env_lock_token, resolve_secret_ref
from ma_core.serve import create_unified_app
from ma_worker import brain_turns, env_mcp, env_remote
from ma_worker.adapters.agy_adapter import AgyCliOrSdkAdapter
from ma_worker.daemon import WorkerDaemon
from ma_worker.env_lock import (
    ENV_LOCK_CONTEXT_VAR, ENV_PROJECT_VAR, EnvLockClient, env_lock_client, write_env_lock_context,
)
from ma_worker.env_transfer import ENV_WORKTREE_VAR
from ma_worker.joined_worker import JoinedWorker
from ma_worker.slots import Slots
from tests.helpers import mock_executor, sample_project_cfg, sample_task

ASYNC_CLIENT = httpx.AsyncClient
AGENT, OTHER = "agent-a", "agent-b"
SECRET = "what-the-command-printed"
ENV = {"id": "env-1", "name": "bench", "env_type": "local", "worker_node_id": "", "permission": "exec"}  # as the workbench stores it
FAR = {**ENV, "id": "env-2", "name": "far", "worker_node_id": "elsewhere"}


@pytest.fixture(autouse=True)
def _outside_a_task(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MA_AGENT_ID", raising=False)
    monkeypatch.delenv(ENV_LOCK_CONTEXT_VAR, raising=False)
    monkeypatch.delenv(ENV_PROJECT_VAR, raising=False)


class Side:
    """A server whose own Worker is the node `here`, and the node `desk`, where the tasks run."""

    def __init__(self, tmp_path: Path, mode: str) -> None:
        unset = {} if mode == "local" else {
            name: "env:MA_TEST_DEFINITELY_UNSET_SECRET" for name in ("worker_token_ref", "hmac_secret_ref", "dashboard_token_ref")
        }
        self.app = create_unified_app(
            BrokerConfig(data_dir=tmp_path / "broker", network_mode=mode, **unset), auto_seed_project=False,
        )
        self.app.state.embedded_worker = SimpleNamespace(config=SimpleNamespace(node_id="here"))
        self.root, self.sched = tmp_path, self.app.state.scheduler
        self.secret = resolve_secret_ref(self.app.state.broker_config.hmac_secret_ref, default="dev-hmac-secret")
        self.sched.register_project(sample_project_cfg("demo"))
        self.set_policy()
        self.register("desk", AGENT, OTHER)
        run_id = self.sched.create_or_update_run(project_id="demo", goal="g")["run_id"]
        self.sched.submit_task_dag(project_id="demo", run_id=run_id, tasks=[
            sample_task(project_id="demo", run_id=run_id, task_id=task_id, title=f"Task {task_id}", target_agent=agent)
            for task_id, agent in (("t1", AGENT), ("t2", AGENT), ("t3", OTHER))
        ])
        claims = self.sched.claim_tasks(node_id="desk", executor_ids=[AGENT, OTHER], max_items=3)
        self.leases = {c["task_spec"]["task_id"]: c["lease_id"] for c in claims}
        self.ran: list[dict] = []

    def register(self, node_id: str, *agents: str) -> None:
        self.sched.register_worker({
            "schema_version": "1.0", "node_id": node_id, "host_os": "linux", "reported_at": utc_now_iso(),
            "executors": [mock_executor(agent) for agent in agents],
        })
        for agent in agents:
            self.sched.upsert_node_executor(node_id, {"agent_id": agent, "executor_type": "mock", "max_concurrency": 8})

    def set_policy(self, **change) -> None:
        env = {**ENV, **change}
        self.sched.set_topology_policy(project_id="demo", policy={
            "envs": {"env-1": env, "env-2": FAR}, "agent_envs": {AGENT: [env], OTHER: [FAR]},
        })

    def body(self, task: str = "t1", **change) -> dict:
        lease_id = self.leases[task]
        return {
            "task_id": task, "lease_id": lease_id, "token": env_lock_token(self.secret, task, lease_id),
            "env_id": "env-1", "hold_id": task, "command": "true", **change,
        }

    def lock(self, task_id: str = "t1", env_id: str = "env-1", mode: str = "exclusive", hold: str = "") -> bool:
        return self.sched.acquire_env_lock(
            hold_id=hold or task_id, env_id=env_id, mode=mode, task_id=task_id, lease_id=self.leases[task_id],
        )["granted"]

    def end_lease(self, task_id: str) -> None:
        with self.sched.storage.transaction() as conn:
            conn.execute("UPDATE leases SET status = 'RELEASED' WHERE lease_id = ?", (self.leases[task_id],))

    def handed_out(self, node_id: str = "here") -> list[dict]:
        return self.sched.get_worker_runtime_config(node_id)["pending_diagnostics"]

    def finish(self, diag: dict, **result) -> None:
        done = {"ok": True, "exit_code": 0, "stdout": SECRET, "stderr": SECRET, **result}
        self.sched.record_diagnostic_result(diag_id=diag["diag_id"], reporting_node_id="here", result={
            "status": "PASSED" if done["ok"] else "FAILED", "checks": [{"name": "worker_env_exec", "exec_result": done}],
            "logs": [SECRET], "stdout": SECRET,
        })

    @asynccontextmanager
    async def worker(self, node_id: str = "here"):
        """Takes what is handed to the node and answers at once."""
        async def work() -> None:
            while True:
                for diag in self.handed_out(node_id):
                    self.ran.append(diag)
                    if diag["kind"] == "exec_env":
                        self.finish(diag)
                    else:
                        self.sched.record_diagnostic_result(diag_id=diag["diag_id"], result={
                            "status": "PASSED", "checks": [{"probe": {"ok": True, "detail": "fine", "detail_i18n": {"key": "x"}}}]})
                await asyncio.sleep(0.01)

        task = asyncio.create_task(work())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    async def post(self, path: str, body: dict, **more) -> httpx.Response:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app), base_url="http://broker", timeout=30, **more,
        ) as client:
            return await client.post(path, json=body)

    def ask(self, body: dict, operation: str = "exec") -> tuple[int, dict]:
        async def go():
            async with self.worker():
                return await self.post(f"/api/v1/worker/envs/{operation}", body)

        answer = asyncio.run(go())
        return answer.status_code, answer.json()

    def client(self, task_id: str = "t1") -> EnvLockClient:
        path = write_env_lock_context(
            self.root / "ctx", task_id=task_id, project_id="demo", lease_id=self.leases[task_id], hmac_secret=self.secret,
        )
        client = env_lock_client(path, "http://broker")
        client.transport = httpx.ASGITransport(app=self.app)
        return client


@pytest.fixture(params=["local"])
def side(request, tmp_path: Path):
    side = Side(tmp_path, request.param)
    yield side
    side.sched.storage.close()


both_modes = pytest.mark.parametrize("side", ["local", "lan"], indirect=True)


# --- where an Env is ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("stored", ["", "broker-local", None, "here"])
def test_every_worker_is_told_which_node_this_computer_is(side, stored) -> None:
    side.set_policy(worker_node_id=stored)
    kept = side.sched.get_topology_policy("demo")

    def told(node_id: str) -> tuple[str, list[str]]:
        policy = side.sched.get_worker_runtime_config(node_id)["env_policy"]
        return "".join(e["worker_node_id"] for e in policy["agent_envs"].get(AGENT, [])), sorted(policy["envs"])

    assert told("desk")[0] == "here"
    assert told("here")[1] == ["env-1"], "the node of this server hosts it, under whatever name it is stored"
    assert told("elsewhere")[1] == ["env-2"]
    side.app.state.embedded_worker = None  # it comes a moment after the server, or never
    assert told("desk")[0] == (stored or "")
    assert side.sched.get_topology_policy("demo") == kept, "what the card stores stays"


def test_a_task_on_this_computer_uses_an_env_stored_without_a_node_directly(side, tmp_path: Path, monkeypatch) -> None:
    async def relayed(*_args, **_kwargs):
        pytest.fail("relayed, though the Env is on this very computer")

    monkeypatch.setattr(env_mcp, "_relay_env_request", relayed)
    worktree, work_dir = tmp_path / "worktree", tmp_path / "work"
    for folder in (worktree, work_dir):
        folder.mkdir()
    (worktree / "a.txt").write_text("a", encoding="utf-8")
    side.set_policy(work_dir=str(work_dir))
    side.register("here", AGENT)
    policy = tmp_path / "env_policy.json"
    told = side.sched.get_worker_runtime_config("here")["env_policy"]
    policy.write_text(json.dumps({**told, "broker_url": "http://broker"}), encoding="utf-8")
    server = env_mcp.create_env_mcp_server(policy, default_agent_id=AGENT, worktree=worktree)

    def call(tool: str, **args) -> dict:
        return asyncio.run(server.call_tool(tool, args)).structured_content

    (listed,) = call("list_authorized_envs")["authorized_envs"]
    assert (listed["worker_node_id"], listed["relayed"]) == ("here", False)
    assert "hi" in call("exec_on_env", env_id="env-1", command="echo hi")["stdout"]
    assert call("probe_env", env_id="env-1")["ok"]
    sent = call("upload_to_env", env_id="env-1", local_path="a.txt", remote_path="up")
    assert sent["ok"], sent
    assert (work_dir / "up").read_text(encoding="utf-8") == "a"


# --- who may use it -----------------------------------------------------------------------------------------------


@both_modes
def test_a_task_uses_an_env_by_the_token_of_its_lease(side) -> None:
    assert side.lock()
    # Another agent, or more rights, named in the body count for nothing.
    status, answer = side.ask(side.body(agent_id=OTHER, permission="exec", timeout_sec=5000))
    assert (status, answer["stdout"], answer["executed_via"]) == (200, SECRET, "here")
    (diag,) = side.ran
    assert (diag["payload"]["command"], diag["payload"]["timeout_sec"], diag["payload"]["env"]["id"]) == ("true", 180, "env-1")
    status, answer = side.ask(side.body(), "probe")
    assert (status, answer) == (200, {"ok": True, "detail": "fine", "executed_via": "here"})


@both_modes
def test_nobody_else_does(side) -> None:
    side.lock()
    foreign = side.body("t2")
    other_secret = "dev-hmac-secret" if side.secret != "dev-hmac-secret" else "guessed"
    refused = [
        (401, {"token": "0" * 64}), (401, {"token": ""}), (401, {"token": None}), (401, {"token": foreign["token"]}),
        (401, {"token": env_lock_token(other_secret, "t1", side.leases["t1"])}),
        (409, {"lease_id": foreign["lease_id"], "token": foreign["token"]}), (409, {"lease_id": ""}), (409, {"task_id": "t9"}),
        (403, {"env_id": "env-2"}), (403, {"env_id": "env-2", "agent_id": OTHER}), (403, {"env_id": ""}),
    ]
    for operation in ("probe", "exec"):
        assert [(side.ask(side.body(**change), operation)[0], change) for _, change in refused] == refused
    side.end_lease("t1")
    assert [side.ask(side.body(), operation)[0] for operation in ("probe", "exec")] == [409, 409]
    assert side.ran == []


@both_modes
def test_a_command_needs_the_lock_of_that_env_and_uses_it_up(side) -> None:
    assert side.ask(side.body())[0] == 409, "no lock"
    assert side.lock("t1", mode="shared") and side.lock("t2", mode="shared")
    assert side.ask(side.body(hold_id="t2"))[0] == 409, "the lock of another task"
    assert side.ran == []
    assert side.ask(side.body())[0] == 200
    assert side.ask(side.body())[0] == 409, "one hold, one command: a request that is sent again runs nothing"
    side.lock("t1", mode="exclusive", hold="waits")
    assert side.ask(side.body(hold_id="waits"))[0] == 409, "waiting is not holding"
    assert len(side.ran) == 1


def test_the_projects_current_policy_decides(side) -> None:
    side.lock()
    side.set_policy(permission="inspect-only")
    side.ask(side.body(permission="exec"))
    assert side.ran[0]["payload"]["permission"] == "inspect-only"
    side.sched.set_topology_policy(project_id="demo", policy={"envs": {}, "agent_envs": {}})
    assert side.ask(side.body(), "probe")[0] == 403


class TwoProjects:
    """The task's project `demo` and an older one, `old`, whose grant of the same Env comes first where all are put
    together. The Worker `here` holds the policy as the Broker sends it, and the tools are called as in task t1."""

    def __init__(self, side: Side, monkeypatch, *, old: dict, own: dict | None, archived: bool = False) -> None:
        self.side, self.monkeypatch = side, monkeypatch
        self.worktree, self.work_dir = side.root / "worktree", side.root / "work"
        for folder in (self.worktree, self.work_dir):
            folder.mkdir()
        (self.worktree / "a.txt").write_text("a", encoding="utf-8")
        side.register("here", AGENT)
        side.sched.register_project(sample_project_cfg("old"))
        with side.sched.storage.transaction() as conn:
            conn.execute("DELETE FROM topology_policies")
        for project_id, change in (("old", old), ("demo", own)):
            env = {**ENV, "work_dir": str(self.work_dir), **(change or {})}
            side.sched.set_topology_policy(project_id=project_id, policy={
                "envs": {"env-1": env}, "agent_envs": {AGENT: [env]},
            } if change is not None else {"envs": {}, "agent_envs": {}})
        if archived:
            side.sched.set_project_archived(project_id="old", archived=True)
        monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: ASYNC_CLIENT(**{**kw, "transport": httpx.ASGITransport(app=side.app)}))
        self.worker = _worker(side.root, joined=False)
        self.worker._hmac_secret = side.secret
        self.context = self.worker._env_lock_context_for("demo", task_id="t1", lease_id=side.leases["t1"])
        self.told = self.sync()

    def sync(self, *without: str) -> dict:
        told = self.side.sched.get_worker_runtime_config("here")["env_policy"]
        self.worker._sync_env_policy_and_mcp({key: value for key, value in told.items() if key not in without})
        return told

    def call(self, tool: str, **args) -> dict:
        server = env_mcp.create_env_mcp_server(
            self.worker.env_policy_path, default_agent_id=AGENT, worktree=self.worktree, lock_context=self.context,
        )
        return asyncio.run(server.call_tool(tool, args)).structured_content

    def listed(self) -> list[tuple[str, str]]:
        return [(env["env_id"], env["permission"]) for env in self.call("list_authorized_envs")["authorized_envs"]]

    def change_something(self) -> tuple[bool, bool, list[str]]:
        """A command and an upload: whether each says it was done, and the files there are now."""
        done = self.call("exec_on_env", env_id="env-1", command=f'echo hi > "{self.work_dir / "made"}"')
        sent = self.call("upload_to_env", env_id="env-1", local_path="a.txt", remote_path="up")
        return done["ok"], sent["ok"], sorted(path.name for path in self.work_dir.iterdir())


@pytest.mark.parametrize("archived", [False, True])
@pytest.mark.parametrize(("old", "own", "changed"), [
    ("inspect-only", "exec", (True, True, ["made", "up"])), ("exec", "inspect-only", (False, False, [])),
])
def test_a_task_has_the_permission_its_own_project_gives(side, monkeypatch, old, own, changed, archived) -> None:
    two = TwoProjects(side, monkeypatch, old={"permission": old}, own={"permission": own}, archived=archived)
    assert [e["permission"] for e in two.told["agent_envs"][AGENT]] == ([own] if archived else [old, own])
    assert two.listed() == [("env-1", own)]
    assert two.change_something() == changed
    prompt = two.worker._render_prompt_file(
        task_spec=sample_task(project_id="demo", run_id="r", task_id="t1", title="T", target_agent=AGENT), executor_type="agy_cli",
        worktree_path=two.worktree, artifact_dir=side.root, output_summary_path=side.root / "s.json",
    ).read_text(encoding="utf-8")
    assert [other for other in (old, own) if f"permission=`{other}`" in prompt] == [own]


def test_a_task_has_no_env_that_only_another_project_grants(side, monkeypatch) -> None:
    two = TwoProjects(side, monkeypatch, old={}, own=None)
    assert two.listed() == [] and two.change_something() == (False, False, [])
    assert two.worker._env_mcp_for_agent(AGENT, "demo") is None
    assert two.worker._env_mcp_for_agent(AGENT, "old") is not None
    with pytest.raises(PolicyViolationError):
        side.lock()

    # A `ma-env` registered globally finds the context in its environment. One that does not say the project gives nothing.
    path, two.context = two.context, None
    monkeypatch.setenv(ENV_LOCK_CONTEXT_VAR, str(path))
    assert two.listed() == [] and two.change_something() == (False, False, [])
    context = json.loads(path.read_text(encoding="utf-8"))
    for unclear in (json.dumps({**context, "project_id": ""}), "[]", "{"):
        path.write_text(unclear, encoding="utf-8")
        assert two.listed() == []

    two.sync("project_agent_envs")  # an older Broker, which sends only everything together
    assert two.listed() == [("env-1", "exec")]
    two.sync()
    monkeypatch.delenv(ENV_LOCK_CONTEXT_VAR)  # a session outside a task
    assert two.listed() == [("env-1", "exec")]
    side.sched.set_project_archived(project_id="old", archived=True)
    assert two.sync()["envs"] == {} and two.listed() == []


def _in_agys_turn(root: Path, monkeypatch, **payload) -> None:
    """Take over what a planner's turn gives AGY, and so its globally registered `ma-env`. The Worker's own environment
    names another project and a task, as when it was itself started from a turn or a task."""
    given = {}

    async def started(_cmd, *, env, **_kwargs):
        given.update(env)
        raise OSError("only the environment is wanted")

    names = (ENV_PROJECT_VAR, ENV_LOCK_CONTEXT_VAR, ENV_WORKTREE_VAR, "MA_AGENT_ID")
    adapter = AgyCliOrSdkAdapter(AGENT, agy_bin="agy")
    with monkeypatch.context() as patch:
        patch.setattr(brain_turns, "spawn_managed_process", started)
        for name in names:
            patch.setenv(name, "old")
        assert ENV_PROJECT_VAR not in adapter._launch_env(), "a task must not get it"
        asyncio.run(brain_turns.run_brain_turn(
            {"brain_id": "planner", "cli": "agy", "workdir": str(root), "prompt": "go", **payload}, adapter,
            local_root=root / "turns", broker_url="http://broker",
        ))
    assert given["MA_AGENT_ID"] == AGENT
    for name in names:
        monkeypatch.delenv(name, raising=False)
        if name in given:
            monkeypatch.setenv(name, given[name])


@pytest.mark.parametrize(("old", "own", "changed"), [("inspect-only", "exec", True), ("exec", "inspect-only", False)])
def test_a_planners_turn_has_the_permission_its_own_project_gives(side, monkeypatch, old, own, changed) -> None:
    two = TwoProjects(side, monkeypatch, old={"permission": old}, own={"permission": own})
    task, two.context = two.context, None

    def run() -> tuple[bool, bool]:
        done = two.call("exec_on_env", env_id="env-1", command=f'echo hi > "{two.work_dir / "made"}"')
        return done["ok"], (two.work_dir / "made").exists()

    _in_agys_turn(side.root, monkeypatch, turn_project="demo")
    assert two.listed() == [("env-1", own)]
    assert run() == (changed, changed), "without a task there is no lock to take, and no error about it"

    _in_agys_turn(side.root, monkeypatch, turn_project=None)
    assert two.listed() == [] and run()[0] is False
    monkeypatch.setenv(ENV_LOCK_CONTEXT_VAR, str(task))  # in a task its context decides
    assert two.listed() == [("env-1", own)]

    _in_agys_turn(side.root, monkeypatch)  # an older Broker does not say: all grants together, as before
    assert ("env-1", old) in two.listed()


def test_what_a_planners_turn_asks_of_another_computer_goes_by_its_project(side, monkeypatch) -> None:
    two = TwoProjects(side, monkeypatch, old={"permission": "exec"}, own={"permission": "inspect-only"})
    two.context = None
    two.told = side.sched.get_worker_runtime_config("here")["env_policy"]
    two.worker._sync_env_policy_and_mcp({**two.told, "node_id": "desk"})  # the Env is on `here`, the planner is not

    def ask(tool: str, **args) -> dict:
        async def go() -> dict:
            async with side.worker():
                server = env_mcp.create_env_mcp_server(two.worker.env_policy_path)
                return (await server.call_tool(tool, {"env_id": "env-1", **args})).structured_content
        return asyncio.run(go())

    for project_id, permission in (("demo", "inspect-only"), ("old", "exec")):
        _in_agys_turn(side.root, monkeypatch, turn_project=project_id)
        assert ask("probe_env")["ok"] and ask("exec_on_env", command="true")["stdout"] == SECRET
        assert side.ran[-1]["payload"]["permission"] == permission

    # The server decides by what is published now, whatever the planner's computer still has.
    ran = len(side.ran)
    side.sched.set_project_archived(project_id="old", archived=True)
    assert not ask("probe_env")["ok"] and not ask("exec_on_env", command="true")["ok"]
    for unclear in ("", None, "-", "unknown"):
        body = {"agent_id": AGENT, "env_id": "env-1", "command": "true", "project_id": unclear}
        for operation in ("probe", "exec"):
            assert asyncio.run(side.post(f"/api/live/env/{operation}", body)).json()["ok"] is False
    assert len(side.ran) == ran


def _draw_canvases(side: Side, agent: str, envs: dict[str, list[str]]) -> None:
    """A canvas for each name, with an Env of that name the agent may use and the projects given."""
    def set_up(state: dict) -> None:
        def card(entity: str, kind: str) -> dict:
            return {"entity_id": entity, "kind": kind, "x": 0, "y": 0}

        state["inventory"] = {
            # Without any agent, whoever asks may look at what the canvases show.
            "agents": [{"id": AGENT, "kind": "agent", "agent_id": AGENT, "name": "A", "provider": {"type": "agy"},
                        "connector": {"type": "local", "endpoint": f"desk://{AGENT}"}, "base_prompt": ""}] if agent else [],
            "projects": [{"id": f"dir-{name}", "kind": "project", "name": name, "project_id": name, "base_prompt": ""}
                         for name in ("old", "demo")],
            "envs": [{"id": f"env-{name}", "kind": "env", "name": name, "env_type": "local", "base_prompt": ""} for name in envs],
        }
        state["canvases"] = [{
            "id": name, "name": name,
            "cards": [*([card(AGENT, "agent")] if agent else []), card(f"env-{name}", "env"),
                      *(card(f"dir-{project}", "project") for project in projects)],
            "edges": [{"id": f"l-{name}", "source": AGENT, "target": f"env-{name}", "direction": "bidirectional",
                       "permission": "exec"}] if agent else [],
        } for name, projects in envs.items()]

    side.app.state.studio_store.mutate(set_up)


@pytest.mark.parametrize("defect", ["missing_entity_id", "missing_id", "empty_id"])
def test_a_broken_canvas_grants_nothing_and_leaves_the_others(side, defect) -> None:
    side.sched.register_project(sample_project_cfg("old"))
    side.sched.set_project_archived(project_id="old", archived=True)
    _draw_canvases(side, AGENT, {"broken": ["demo"], "good": ["demo"], "archived": ["old"]})

    def break_it(state: dict) -> None:
        state["active_canvas_id"] = "archived"
        broken = state["canvases"][0]
        if defect == "missing_id":
            del broken["id"]
        elif defect == "empty_id":
            broken["id"] = ""
        else:
            del next(card for card in broken["cards"] if card["kind"] == "project")["entity_id"]

    side.app.state.studio_store.mutate(break_it)

    async def go() -> tuple[list[str], list[bool]]:
        async with side.worker(), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=side.app), base_url="http://broker",
        ) as client:
            granted = (await client.get("/api/live/env/authorized", params={"agent_id": AGENT})).json()["authorized_envs"]
            return [env["id"] for env in granted], [(await client.post(
                "/api/live/env/probe", json={"agent_id": AGENT, "env_id": f"env-{name}"})).json()["ok"]
                for name in ("broken", "good", "archived")]

    assert asyncio.run(go()) == (["env-good"], [False, True, False])


@pytest.mark.parametrize("agent", [AGENT, ""])
def test_a_session_that_names_no_project_gets_nothing_from_archived_projects_alone(side, agent) -> None:
    side.sched.register_project(sample_project_cfg("old"))
    _draw_canvases(side, agent, {"none": [], "archived": ["old"], "both": ["old", "demo"]})

    def reached() -> list[str]:
        async def go() -> list[str]:
            async with side.worker():
                return [name for name in ("none", "archived", "both") if (await side.post(
                    "/api/live/env/probe", {"agent_id": agent, "env_id": f"env-{name}"})).json()["ok"]]
        return asyncio.run(go())

    assert reached() == ["none", "archived", "both"]
    side.sched.set_project_archived(project_id="old", archived=True)
    assert reached() == ["none", "both"]
    side.sched.set_project_archived(project_id="old", archived=False)
    assert reached() == ["none", "archived", "both"]


def test_the_lock_and_the_relay_go_by_the_tasks_own_project(side, monkeypatch) -> None:
    TwoProjects(side, monkeypatch, old={"exclusive_only": True}, own={})
    lease = {"task_id": "t1", "lease_id": side.leases["t1"]}
    taken = side.sched.acquire_env_lock(hold_id="h", env_id="env-1", mode="shared", **lease)
    assert taken["mode"] == "shared", "only the other project keeps the Env to one command at a time"
    held = side.sched.env_lock_lease(**lease)
    assert side.sched.env_of_lease(held, "env-1")["permission"] == "exec"
    with side.sched.storage.transaction() as conn:  # a project with an open run cannot be archived by hand
        conn.execute("UPDATE projects SET archived_at = ? WHERE project_id = 'demo'", (utc_now_iso(),))
    with pytest.raises(PolicyViolationError):
        side.sched.env_of_lease(held, "env-1")
    with pytest.raises(PolicyViolationError):
        side.lock(hold="h2")


def test_an_env_nobody_connects_to_and_a_bad_request_are_refused(side) -> None:
    side.lock()
    assert [side.ask(side.body(**bad))[0] for bad in ({"command": " "}, {"timeout_sec": "soon"})] == [400, 400]
    side.app.state.embedded_worker = None
    assert side.ask(side.body())[0] == 409, "never 404, which would mean a Broker without this route"


def test_the_operators_routes_are_not_open_to_a_task_in_lan_mode(tmp_path: Path) -> None:
    side = Side(tmp_path, "lan")
    try:
        assert asyncio.run(side.post("/api/live/env/exec", side.body())).status_code == 401
    finally:
        side.sched.storage.close()


# --- at most once, and the lock -----------------------------------------------------------------------------------


def test_a_command_nobody_took_in_time_never_runs(side, monkeypatch) -> None:
    monkeypatch.setattr(env_calls, "RELAY_PICKUP_SEC", 0.05)
    side.lock()
    answer = asyncio.run(side.post("/api/v1/worker/envs/exec", side.body())).json()
    assert (answer["ok"], answer["ran"]) == (False, "no") and "was not run and will not be" in answer["error"]
    assert side.handed_out() == []
    side.sched.release_env_lock(hold_id="t1", lease_id=side.leases["t1"])
    assert side.lock("t2")


def test_a_command_is_withdrawn_when_who_asked_has_gone(side) -> None:
    side.lock()

    async def go() -> None:
        call = asyncio.create_task(side.post("/api/v1/worker/envs/exec", side.body()))
        await asyncio.sleep(0.1)
        call.cancel()
        with suppress(asyncio.CancelledError):
            await call
        await asyncio.gather(*side.sched._env_followers)

    asyncio.run(go())
    assert side.handed_out() == []


def test_a_command_that_was_taken_is_waited_for_and_keeps_the_lock_to_its_end(side) -> None:
    side.lock()

    async def go() -> dict:
        call = asyncio.create_task(side.post("/api/v1/worker/envs/exec", side.body()))
        while not (taken := side.handed_out()):
            await asyncio.sleep(0.01)
        # The agent is gone, its lease has ended: the command runs on, so nothing else may measure there.
        side.sched.release_env_lock(hold_id="t1", lease_id=side.leases["t1"])
        side.end_lease("t1")
        side.sched.reap_env_locks()
        assert not side.lock("t2")
        assert [h["task_id"] for h in side.sched.env_lock_view()["env-1"]["holders"]] == ["t1"]
        assert side.handed_out() == [], "handed out once"
        side.finish(taken[0])
        assert side.lock("t2")
        return (await call).json()

    assert asyncio.run(go())["stdout"] == SECRET


def test_a_command_without_a_result_ends_as_may_have_run(side, monkeypatch) -> None:
    monkeypatch.setattr(env_calls, "relay_run_sec", lambda _sec: 0.05)
    side.lock()

    async def go() -> tuple[dict, dict]:
        call = asyncio.create_task(side.post("/api/v1/worker/envs/exec", side.body()))
        while not (taken := side.handed_out()):
            await asyncio.sleep(0.01)
        return (await call).json(), taken[0]

    answer, diag = asyncio.run(go())
    assert (answer["ok"], answer["ran"]) == (False, "maybe") and "may have run" in answer["error"]
    side.finish(diag)  # too late: what was said stays
    assert side.sched.get_diagnostic(diag["diag_id"])["status"] == "FAILED"


def test_nothing_of_a_commands_output_is_stored(side) -> None:
    side.lock()
    assert side.ask(side.body())[1]["stdout"] == SECRET
    stored = {
        row["name"]: json.dumps(side.sched.storage.query_all(f"SELECT * FROM {row['name']}"), default=str)
        for row in side.sched.storage.query_all("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")
    }
    assert [name for name, rows in stored.items() if SECRET in rows] == []
    (kept,) = side.sched.get_diagnostic(side.ran[0]["diag_id"])["result"]["checks"]
    assert kept["exec_result"] == {"ok": True, "exit_code": 0}


def test_what_older_versions_stored_is_cleared_at_the_start(side) -> None:
    diag = side.sched.queue_env_call(node_id="here", kind="exec_env", payload={"env": ENV, "command": "true"})
    waiting = side.sched.queue_env_call(node_id="here", kind="exec_env", payload={"env": ENV, "command": "true"})
    old = {"status": "PASSED", "checks": [{"exec_result": {"ok": True, "exit_code": 0, "stdout": SECRET}}], "logs": [SECRET]}
    with side.sched.storage.transaction() as conn:
        conn.execute("UPDATE node_diagnostics SET status = 'PASSED', result_json = ? WHERE diag_id = ?",
                     (json.dumps(old), diag["diag_id"]))
    side.sched._start_env_calls()
    assert SECRET not in json.dumps(side.sched.get_diagnostic(diag["diag_id"]))
    assert side.sched.get_diagnostic(waiting["diag_id"])["status"] == "FAILED", "nobody waits for it any more"
    assert side.handed_out() == []


# --- the Worker ---------------------------------------------------------------------------------------------------


def _worker(tmp_path: Path, joined: bool) -> WorkerDaemon:
    config = WorkerConfig(
        node_id="here", broker_url="http://broker", local_root=tmp_path / "worker",
        worker_token_ref="literal:t", hmac_secret_ref="literal:h",
    )
    if joined:
        return JoinedWorker(config, slots=Slots(), on_link=lambda *_: None)
    return WorkerDaemon(config, adapters={})


@pytest.mark.parametrize("joined", [False, True])
def test_the_worker_goes_on_while_a_relayed_command_runs(tmp_path: Path, monkeypatch, joined: bool) -> None:
    worker, results = _worker(tmp_path, joined), []
    env = {**ENV, "worker_node_id": "here"}
    handed = [[
        {"diag_id": "ping", "kind": "ping"},
        *({"diag_id": f"slow-{n}", "kind": "exec_env", "payload": {
            "env": env, "command": "x", "permission": "exec", "timeout_sec": 30}} for n in range(40)),
    ]]

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/result"):
            results.append((request.url.path.split("/")[-2], json.loads(request.content)))
        if "/worker/config/" in request.url.path:
            return httpx.Response(200, json={"pending_diagnostics": handed.pop() if handed else []})
        return httpx.Response(200, json={})

    worker._broker_client = lambda **_kw: httpx.AsyncClient(transport=httpx.MockTransport(answer), base_url="http://broker")
    go_on = []

    def execute(*_args, **_kwargs):
        while not go_on:
            time.sleep(0.01)
        return {"ok": True, "exit_code": 0, "stdout": "x"}

    monkeypatch.setattr(env_mcp, "execute_on_env_from_worker", execute)

    async def go() -> None:
        try:
            await asyncio.wait_for(worker.sync_remote_config_and_diagnostics(), 20)
            assert "ping" in dict(results), "what came with them was done"
            # More than the loop's own threads: git and the rest still get theirs.
            assert await asyncio.wait_for(asyncio.to_thread(lambda: "free"), 20) == "free"
            await asyncio.wait_for(worker.sync_remote_config_and_diagnostics(), 20)
            assert not [name for name, _ in results if name != "ping"]
        finally:
            go_on.append(True)
        await asyncio.gather(*list(worker._background_tasks))

    asyncio.run(go())
    assert dict(results)["slow-0"]["checks"][0]["exec_result"]["stdout"] == "x"


def test_a_command_that_reaches_the_worker_too_late_is_not_run(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(env_mcp, "execute_on_env_from_worker", lambda *_a, **_k: pytest.fail("ran"))
    from ma_worker.diagnostics import DiagnosticResult

    result = DiagnosticResult()
    late = {"diag_id": "d", "kind": "exec_env", "payload": {"env": ENV, "command": "x"},
            "asked_at": time.monotonic() - env_remote.RELAY_START_SEC - 1}
    assert not asyncio.run(_worker(tmp_path, False)._diag_exec_env(late, result))
    assert result.checks[0]["exec_result"]["ran"] == "no"


# --- `ma-env` -----------------------------------------------------------------------------------------------------


def _relay(answers: dict[str, httpx.Response | Exception], monkeypatch, *, in_task: bool = True, operation: str = "exec"):
    asked: list[tuple[str, dict]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append((request.url.path, json.loads(request.content)))
        found = answers[request.url.path]
        if isinstance(found, Exception):
            raise found
        return found

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: ASYNC_CLIENT(**{**kw, "transport": httpx.MockTransport(answer)}))
    lock = EnvLockClient(broker_url="http://broker", task_id="t1", lease_id="l1", token="tok") if in_task else None
    payload = {"env_id": "env-1", "agent_id": AGENT, "command": "true"}
    return asyncio.run(env_mcp._relay_env_request("http://broker", operation, payload, 5, lock=lock, hold_id="h")), asked


NEW, OLD = "/api/v1/worker/envs/exec", "/api/live/env/exec"


def test_a_task_asks_with_its_lease_and_an_older_broker_the_old_way(monkeypatch) -> None:
    gone = httpx.Response(404, json={"detail": "Not Found"})
    done = httpx.Response(200, json={"ok": True})
    answer, asked = _relay({NEW: done}, monkeypatch)
    assert answer == {"ok": True}
    (path, body), = asked
    assert (path, body["lease_id"], body["token"], body["hold_id"], "agent_id" in body) == (NEW, "l1", "tok", "h", False)

    answer, asked = _relay({NEW: gone, OLD: done}, monkeypatch)
    assert answer["ok"] and [path for path, _ in asked] == [NEW, OLD]
    assert asked[1][1]["agent_id"] == AGENT and "token" not in asked[1][1]

    assert [path for path, _ in _relay({OLD: done}, monkeypatch, in_task=False)[1]] == [OLD]
    answer, _ = _relay({NEW: gone, OLD: gone}, monkeypatch)
    assert answer["ran"] == "no" and "paired computer cannot use it" in answer["error"]


@pytest.mark.parametrize(("found", "ran"), [
    (httpx.Response(401, json={"detail": "Invalid env lock token"}), "no"), (httpx.Response(403, json={"detail": "x"}), "no"),
    (httpx.Response(409), "no"), (httpx.ConnectError("down"), "no"), (httpx.ConnectTimeout("slow"), "no"),
    (httpx.ReadTimeout("slow"), "maybe"), (httpx.RemoteProtocolError("cut"), "maybe"), (httpx.Response(500), "maybe"),
    (httpx.Response(200, text="?"), "maybe"), (httpx.Response(408), "maybe"), (httpx.Response(429), "maybe"),
    (httpx.Response(200, json={"ok": False, "error": "Worker 'x' did not respond within timeout"}), "maybe"),
])
def test_without_a_result_the_agent_is_told_whether_it_may_have_run(monkeypatch, found, ran) -> None:
    answer, asked = _relay({NEW: found}, monkeypatch)
    assert [path for path, _ in asked] == [NEW], "only a 404 means an older Broker"
    assert (answer["ok"], answer["ran"]) == (False, ran)
    assert ("The command was not run" if ran == "no" else "may have run") in answer["error"]


def test_the_whole_way_from_the_tool_to_the_worker_and_back(side, tmp_path: Path, monkeypatch) -> None:
    client = side.client()
    monkeypatch.setattr(env_mcp, "env_lock_client", lambda *_args: client)
    policy = tmp_path / "env_policy.json"
    told = side.sched.get_worker_runtime_config("desk")["env_policy"]
    policy.write_text(json.dumps({**told, "broker_url": "http://broker"}), encoding="utf-8")
    server = env_mcp.create_env_mcp_server(policy, default_agent_id=AGENT)

    async def go() -> list[dict]:
        async with side.worker():
            return [(await server.call_tool(tool, args)).structured_content for tool, args in (
                ("list_authorized_envs", {}), ("probe_env", {"env_id": "env-1"}),
                ("exec_on_env", {"env_id": "env-1", "command": "true"}),
            )]

    listed, probed, done = asyncio.run(go())
    assert listed["authorized_envs"][0]["relayed"] is True
    assert probed["ok"] and done["stdout"] == SECRET and done["env_lock"]["mode"] == "shared"
    assert side.sched.storage.query_all("SELECT * FROM env_locks") == []


def test_on_a_paired_computer_only_its_own_envs_are_offered(tmp_path: Path, monkeypatch) -> None:
    async def relayed(*_args, **_kwargs):
        pytest.fail("asked the other computer, which answers nothing")

    monkeypatch.setattr(env_mcp, "_relay_env_request", relayed)
    worker = _worker(tmp_path, joined=True)
    own, far = {**ENV, "worker_node_id": "here"}, {**FAR, "work_dir": "/srv/work"}
    worker._sync_env_policy_and_mcp({"node_id": "here", "envs": {}, "agent_envs": {AGENT: [own, far], OTHER: [far]}})
    assert (worker._agent_holds_env(AGENT, "demo"), worker._agent_holds_env(OTHER, "demo")) == (True, False)
    server = env_mcp.create_env_mcp_server(worker.env_policy_path, default_agent_id=AGENT)

    def call(tool: str, **args) -> dict:
        return asyncio.run(server.call_tool(tool, args)).structured_content

    listed = call("list_authorized_envs")
    assert ([e["env_id"] for e in listed["authorized_envs"]], listed["out_of_reach"]) == (["env-1"], ["env-2"])
    for answer in (call("exec_on_env", env_id="env-2", command="true"), call("probe_env", env_id="env-2")):
        assert not answer["ok"] and "paired computer cannot use it" in answer["error"]

    spec = sample_task(project_id="p", run_id="r", task_id="t1", title="T", target_agent=OTHER)
    prompt = worker._render_prompt_file(
        task_spec=spec, executor_type="codex_cli", worktree_path=tmp_path, artifact_dir=tmp_path,
        output_summary_path=tmp_path / "s.json",
    ).read_text(encoding="utf-8")
    assert "Environments you cannot use from here" in prompt and "`env-2`" in prompt
    assert "exec_on_env" not in prompt.split("Environments you cannot use from here")[1]


# --- checking an Env ----------------------------------------------------------------------------------------------


def test_a_check_without_an_answer_changes_nothing(side) -> None:
    known = {"state": "IDLE", "detail": "fine", "latency_ms": 3, "ssh_auth_ok": True, "via_worker": "here",
             "last_probed_at": "2026-12-01T00:00:00Z"}

    async def go() -> list[dict]:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=side.app), base_url="http://broker") as client:
            state = (await client.get("/api/state")).json()
            state["inventory"]["envs"] = [
                {**ENV, "kind": "env", "status": known}, {**ENV, "id": "new", "kind": "env"},
            ]
            assert (await client.put("/api/state", json=state)).status_code == 200
            answers = [
                (await client.post(f"/api/envs/{env_id}/probe", json={"timeout_sec": 0.05})).json() for env_id in ("env-1", "new")
            ]
            async with side.worker():
                return [*answers, (await client.post("/api/envs/env-1/probe")).json()]

    def stored(answer: dict, env_id: str) -> dict:
        return next(e.get("status") or {} for e in answer["state"]["inventory"]["envs"] if e["id"] == env_id)

    silent, never, answered = asyncio.run(go())
    assert (silent["probe"]["ok"], silent["probe"]["checked"], silent["probe"]["state"]) == (False, False, "IDLE")
    assert "could not be checked now" in silent["probe"]["detail"]
    assert stored(silent, "env-1") == known
    # The workbench knows by this that nobody answered: the time of this try beside the stored one.
    assert silent["probe"]["last_probed_at"] > known["last_probed_at"]
    assert never["probe"]["last_probed_at"] and stored(never, "new").get("state") != "FAULT"
    assert not stored(never, "new").get("last_probed_at")
    assert (answered["probe"]["ok"], answered["probe"]["checked"]) == (True, True)
    assert stored(answered, "env-1")["last_probed_at"] == answered["probe"]["last_probed_at"]


FAKE_SSH = """#!{python}
import json, pathlib, sys
said = json.loads(pathlib.Path({plan!r}).read_text())
args = sys.argv[1:]
with open({log!r}, "a") as log:
    log.write(json.dumps(args) + "\\n")
if "-G" in args:
    print(said.get("config", "")); sys.exit(said.get("config_exit", 0))
print(said.get("out", "")); print(said.get("err", ""), file=sys.stderr)
sys.exit(said.get("exit", 255))
"""


@pytest.fixture
def ssh(tmp_path: Path, monkeypatch):
    """`ssh(plan, **env)` checks an Env with a stand-in for ssh; its calls are in `ssh.calls`, the TCP tests in `ssh.dialled`."""
    fake, plan, log = tmp_path / "ssh", tmp_path / "plan.json", tmp_path / "log"
    fake.write_text(FAKE_SSH.format(python=sys.executable, plan=str(plan), log=str(log)), encoding="utf-8")
    fake.chmod(0o755)
    monkeypatch.setattr(env_mcp.shutil, "which", lambda name, *_a, **_k: str(fake) if name in ("ssh", "ssh.exe") else None)
    monkeypatch.setattr(env_mcp.Path, "home", classmethod(lambda _cls: tmp_path))
    monkeypatch.setattr(env_mcp.env_finder, "is_wsl", lambda: False)
    dialled = []

    def dial(address, timeout=None):
        dialled.append(address)
        raise OSError("refused")

    def check(said: dict, *, listens: bool = True, **env) -> dict:
        plan.write_text(json.dumps(said), encoding="utf-8")
        if listens:
            monkeypatch.setattr(env_mcp, "_probe_tcp", lambda host, port, _parts, **_k: dialled.append((host, port)) or True)
        else:
            monkeypatch.setattr(env_mcp.socket, "create_connection", dial)
        check.calls = lambda: [json.loads(line) for line in log.read_text().splitlines()]
        check.dialled = dialled
        return env_mcp.probe_env_from_worker({"id": "e", "env_type": "ssh", "host": "lab", **env})

    return check


posix = pytest.mark.skipif(os.name == "nt", reason="the stand-in for ssh is a script with a shebang")
ALIAS = "hostname 10.0.0.9\nport 2222\nuser me\nproxycommand none\n"


@posix
def test_an_ssh_alias_is_checked_at_the_address_ssh_knows(ssh) -> None:
    found = ssh({"config": ALIAS, "out": "MA_SSH_OK", "exit": 0})
    assert (found["ok"], found["ssh_auth_ok"], ssh.dialled) == (True, True, [("10.0.0.9", 2222)])
    asked, login = ssh.calls()
    assert asked == ["-G", "lab"] and login[-2:] == ["lab", "echo MA_SSH_OK"], "the alias, as a command would use it"


@posix
@pytest.mark.parametrize(("said", "ok", "auth", "words"), [
    ({"err": "Warning: x\nme@lab: Permission denied (publickey)."}, True, False, "accepts none of this computer's keys"),
    # A server that takes a password: nobody is asked for one, and what helps is said.
    ({"err": "me@lab: Permission denied (publickey,password)."}, True, False, "ssh-agent"),
    ({"err": "me@lab: Permission denied (password,keyboard-interactive)."}, True, False, "No password is asked for"),
    ({"err": "Received disconnect from 10.0.0.9 port 2222:2: Too many authentication failures\nDisconnected from 10.0.0.9 port 2222"},
     True, False, "after too many keys"),
    ({"err": "@@@\nHost key verification failed."}, True, False, "host key"),
    ({"err": "Permissions 0644 for 'k' are too open.\nWARNING: UNPROTECTED PRIVATE KEY FILE!\nme@lab: Permission denied (publickey)."},
     True, False, "private key file"),
    ({"exit": 1, "err": "This account is not available"}, True, False, "did not run the test command"),
    ({"err": "me@lab: Permission denied (publickey).\nConnection closed"}, True, False, "accepts none of this computer's keys"),
    ({"err": "one\ntwo\nthree"}, True, False, "failed: three"),
])
def test_a_refused_login_is_said_in_one_sentence(ssh, said, ok, auth, words) -> None:
    found = ssh({"config": ALIAS, **said})
    assert (found["ok"], found["ssh_auth_ok"]) == (ok, auth)
    assert words in found["detail"] and "\n" not in found["detail"] and " · " not in found["detail"]


@posix
@pytest.mark.parametrize(("said", "ok"), [
    ({"out": "MA_SSH_OK", "exit": 0}, True),
    ({"err": "ssh: connect to host lab port 22: Connection timed out"}, False),
    ({"err": "me@jump: Permission denied (publickey).\nkex_exchange_identification: Connection closed by remote host"}, False),
])
def test_behind_another_server_only_the_login_decides(ssh, said, ok) -> None:
    found = ssh({"config": "hostname 10.0.0.9\nport 22\nproxyjump jump\n", **said})
    assert (found["ok"], ssh.dialled) == (ok, [])
    assert ("the server in between refuses" in found["detail"]) is ("jump" in said.get("err", ""))


@posix
def test_what_windows_ssh_reaches_is_not_dialled_from_wsl(ssh, tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "ssh").rename(tmp_path / "ssh.exe")
    monkeypatch.setattr(env_mcp, "_resolve_ssh_runner_and_target", lambda _env: (str(tmp_path / "ssh.exe"), "lab", None))
    monkeypatch.setattr(env_mcp.env_finder, "is_wsl", lambda: True)
    assert ssh({"config": ALIAS, "out": "MA_SSH_OK", "exit": 0})["ssh_auth_ok"] and ssh.dialled == []
    refused = ssh({"config": ALIAS, "err": "me@lab: Permission denied (publickey)."})
    assert (refused["ok"], refused["ssh_auth_ok"], ssh.dialled) == (True, False, [])


@posix
def test_a_server_that_does_not_listen_is_not_reached(ssh) -> None:
    found = ssh({"config": ALIAS}, listens=False)
    assert (found["ok"], found["ssh_auth_ok"], len(ssh.calls())) == (False, None, 1)
    assert "10.0.0.9" in found["detail"]
