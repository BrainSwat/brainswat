"""F111: an agent plans in each project as a planner of its own."""

from __future__ import annotations

import asyncio
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from helpers import NO_GAPS, sample_project_cfg
from ma_broker.scheduler import StateConflictError
from ma_core.config import BrokerConfig, utc_now_iso
from ma_core.serve import create_unified_app
from ma_core.serve_routes import live_team
from ma_core.serve_routes._support import _publish_canvas_policies, resolve_planner
from ma_studio.auto_team import let_plan, place_team, plan_team

AGENT, PROJECTS = "local-codex-1", ("shop", "blog", "maps")
TOOL = {"executor_type": "codex", "binary": "codex", "available": True, "recommended_agent_id": AGENT, "recommended_name": "Codex"}


@pytest.fixture
def app(tmp_path, monkeypatch):
    """Three projects, each with its canvas, and one agent that plans on all of them; nobody is activated."""
    monkeypatch.setattr(live_team, "DIVIDE_POLL_SEC", 0.0)
    app = create_unified_app(BrokerConfig(data_dir=tmp_path / "data", network_mode="local"), auto_seed_project=False)
    sched = app.state.scheduler
    sched.register_worker({
        "schema_version": "1.0", "node_id": "pc", "host_os": "linux", "reported_at": utc_now_iso(),
        "executors": [{
            "agent_id": AGENT, "executor_type": "codex", "adapter_mode": "cli_exec", "health": "READY", "health_detail": "",
            "permission_gaps": NO_GAPS, "capabilities": ["static_review"], "current_load": 0, "max_concurrency": 1,
            "available_models": ["small", "large"],
        }],
    })
    monkeypatch.setattr(sched, "_queue_brain_quota_refreshes", lambda *_, **__: ([], []))  # no reading to wait for

    def fill(state):
        for project_id in PROJECTS:
            entity = {"id": f"dir-{project_id}", "kind": "project", "project_id": project_id, "name": project_id, "path": ""}
            state["project_canvas"][project_id] = canvas_id = place_team(
                state, project_id=project_id, project_entity=entity, plan=plan_team([TOOL], []), node_id="pc")
            let_plan(state, canvas_id, AGENT)

    for project_id in PROJECTS:
        sched.register_project({**sample_project_cfg(), "project_id": project_id}, seed_repo=True)
    app.state.studio_store.mutate(fill)
    yield app
    sched.storage.close()


def planner(app, brain_id, *project_ids, canvas=True):
    """As its activation leaves it."""
    sched = app.state.scheduler
    canvas_id = app.state.studio_store.get_state()["project_canvas"][project_ids[0]]
    sched.issue_brain_token(brain_id, "Codex", list(project_ids))
    sched.bind_planner(brain_id, AGENT, canvas_id if canvas else None)
    sched.set_brain_managed(brain_id, enabled=True, workdir=f"/brains/{brain_id}")


def ends(sched, turn, *, session_id=None, quota=None, failed=False):
    failed = failed or quota
    sched.record_diagnostic_result(diag_id=turn["diag_id"], reporting_node_id="pc", result={
        "status": "FAILED" if failed else "PASSED", "turn_state": "FAILED" if failed else "IDLE", "turn_detail": "",
        "session_id": session_id, **({"quota": quota} if quota else {}),
    })


def about(sched, turns):
    return sorted(sched.get_diagnostic(turn["diag_id"])["payload"]["brain_id"] for turn in turns)


def shown(sched, brain_id):
    return next(brain for brain in sched.list_brains() if brain["brain_id"] == brain_id)


def test_each_project_has_a_planner_that_knows_only_that_project(app):
    sched, store = app.state.scheduler, app.state.studio_store
    planner(app, AGENT, "shop")
    planner(app, "second", "blog")
    _publish_canvas_policies(store.get_state(), sched)
    assert (shown(sched, AGENT)["project_ids"], shown(sched, "second")["project_ids"]) == (["shop"], ["blog"])
    texts = [sched.brain_instructions(brain_id)["markdown"] for brain_id in (AGENT, "second")]
    assert ["canvas: shop" in text for text in texts] == [True, False] and ["canvas: blog" in text for text in texts] == [False, True]
    # The agent's own ID means the planner of the project asked about; where there is none, nobody else steps in.
    assert [resolve_planner(store.get_state(), sched, AGENT, project_id) for project_id in PROJECTS] == [AGENT, "second", AGENT]
    with pytest.raises(ValueError):
        sched.create_conversation(project_id="maps", brain_id=AGENT, title="t")
    for brain_id, project_id in ((AGENT, "shop"), ("second", "blog")):
        sched.post_operator_message(brain_id, project_id, "Do it")
    assert about(sched, sched.schedule_brain_turns()) == [AGENT, "second"]  # at the same time


def test_a_used_up_quota_holds_all_planners_of_the_account_that_use_the_model(app):
    sched = app.state.scheduler
    names = dict(zip(PROJECTS, (AGENT, "second", "third"), strict=True))
    for project_id, brain_id in names.items():
        planner(app, brain_id, project_id)
    sched.set_agent_settings(AGENT, "maps", model="small")
    sched.post_operator_message(AGENT, "shop", "Do it")
    (turn,) = sched.schedule_brain_turns()
    ends(sched, turn, quota={"detail": "limit", "resets_at": None})
    for project_id in ("blog", "maps"):
        sched.post_operator_message(names[project_id], project_id, "Do it")
    assert about(sched, sched.schedule_brain_turns()) == ["third"]  # another model may have quota left
    held = shown(sched, "second")
    assert (held["driver_state"], held["away"]) == ("IDLE", "quota") and held["quota_resume_at"] == shown(sched, AGENT)["quota_resume_at"]
    assert held["quota_resume_at"] and not shown(sched, "third")["quota_resume_at"]
    sched.wake_brain("second")  # the operator knows better: the whole account tries again
    assert about(sched, sched.schedule_brain_turns()) == [AGENT, "second"]


def test_an_older_planner_is_divided_with_everything_that_belongs_to_the_project(app):
    sched, store = app.state.scheduler, app.state.studio_store
    planner(app, AGENT, *PROJECTS, canvas=False)
    sched.update_brain_config(AGENT, allow_self_approve=True)
    _publish_canvas_policies(store.get_state(), sched)
    talks = {pid: sched.create_conversation(project_id=pid, brain_id=AGENT, title="t")["conversation_id"] for pid in ("shop", "blog")}
    for conversation_id in talks.values():
        sched.post_conversation_message(conversation_id, "First")
        (turn,) = sched.schedule_brain_turns()
        ends(sched, turn, session_id=f"of-{conversation_id}")
    run_id = sched.create_or_update_run(project_id="blog", goal="g", planning_brain_id=AGENT)["run_id"]
    sched.post_conversation_message(talks["blog"], "Second")

    canvas_id = store.get_state()["project_canvas"]["blog"]
    sched.issue_brain_token("second", "Codex", ["blog"])
    sched.bind_planner("second", AGENT, None)
    sched.set_brain_managed("second", enabled=True, workdir="/brains/second")
    (turn,) = sched.schedule_brain_turns()
    with pytest.raises(StateConflictError):  # an answer is being written
        sched.divide_planner(AGENT, "second", canvas_id=canvas_id, project_ids=["blog"])
    sched.post_conversation_message(talks["blog"], "Third")
    ends(sched, turn, failed=True)
    sched.divide_planner(AGENT, "second", canvas_id=canvas_id, project_ids=["blog"])
    assert shown(sched, AGENT)["driver_state"] == "IDLE"  # what failed is the other one's now
    _publish_canvas_policies(store.get_state(), sched)

    assert (sorted(shown(sched, AGENT)["project_ids"]), shown(sched, "second")["project_ids"]) == (["maps", "shop"], ["blog"])
    assert shown(sched, "second")["allow_self_approve"] and sched.get_run(run_id)["owner_brain_id"] == "second"
    rows = {row["project_id"]: (row["brain_id"], row["session_id"]) for row in sched.storage.query_all("SELECT * FROM conversations")}
    assert rows == {"shop": (AGENT, f"of-{talks['shop']}"), "blog": ("second", None)}  # its folder, and so its session, is another one
    prompts = []
    for _ in range(3):
        for turn in sched.schedule_brain_turns():
            payload = sched.get_diagnostic(turn["diag_id"])["payload"]
            assert payload["brain_id"] == "second"
            prompts.append(payload["prompt"])
            ends(sched, turn)
    assert sum('"Third"' in prompt for prompt in prompts) == 1 and any(run_id in prompt for prompt in prompts)
    assert [m["text"] for m in sched.list_brain_messages("second", "blog") if m["direction"] == "to_brain"] == ["First", "Second", "Third"]


@pytest.mark.parametrize("executor_type", ["codex", "agy"])
def test_after_the_update_an_agent_becomes_a_planner_in_each_project(app, tmp_path, monkeypatch, executor_type):
    sched, store = app.state.scheduler, app.state.studio_store
    planner(app, AGENT, *PROJECTS, canvas=False)
    with sched.storage.transaction() as conn:
        conn.execute("UPDATE brains SET turn_executor = ?", (executor_type,))
    store.mutate(lambda state: state["inventory"]["agents"][0].update(brain_id=AGENT))
    talk = sched.create_conversation(project_id="blog", brain_id=AGENT, title="the last one")
    app.state.embedded_worker = type("E", (), {"config": type("C", (), {"node_id": "pc", "local_root": tmp_path / "w"})})
    monkeypatch.setattr(sched, "list_nodes_overview", lambda: [{
        "node_id": "pc", "node_status": "ONLINE", "configured_executors": [{"agent_id": AGENT, "executor_type": "codex"}],
    }])
    failures = ["no codex"]

    def activation(_store, _sched, **k):
        sched.issue_brain_token(k["brain_id"], k["name"], k["project_ids"])
        sched.bind_planner(k["brain_id"], k["agent_id"], k["canvas_id"])
        return {"diag_id": "d", "status": "FAILED", "result": {"summary": failures.pop()}} if failures else {"diag_id": "d", "status": "PASSED"}

    last, clicks = {}, []
    client = TestClient(app, client=("127.0.0.1", 50000))

    def queue(*a, **k):  # while it gets a planner, the operator's click on the same canvas waits
        (project_id,) = k["project_ids"]
        clicks.append(client.put(f"/api/live/projects/{project_id}/planner", json={"agent_id": AGENT, "plans": False}).status_code)
        last.update(activation(*a, **k))
        return last

    monkeypatch.setattr(live_team, "queue_brain_activation", queue)
    monkeypatch.setattr(sched, "get_diagnostic", lambda _diag_id: last)
    asyncio.run(asyncio.wait_for(app.state.divide_planners(), 20))

    brains = {tuple(sorted(brain["project_ids"])): (brain["brain_id"], bool(brain["canvas_id"])) for brain in sched.list_brains()}
    if executor_type == "agy":  # its CLI keeps one registration for the whole account
        assert brains == {("blog", "maps", "shop"): (AGENT, False)}
        return
    assert clicks == [409, 409, 409] and client.put(
        "/api/live/projects/shop/planner", json={"agent_id": "nobody", "plans": False}).status_code == 404
    # What it worked on last stays with the planner it was; a try that failed leaves nothing behind.
    assert brains[("blog",)] == (AGENT, True) and sched.get_conversation(talk["conversation_id"])["brain_id"] == AGENT
    assert {name for name, _ in brains.values()} == {AGENT, f"{AGENT}-b2", f"{AGENT}-b3"} and all(own for _, own in brains.values())
    started = time.monotonic()
    asyncio.run(app.state.divide_planners())  # the next start finds nothing to do
    assert time.monotonic() - started < 1


@pytest.mark.anyio
async def test_switching_it_on_in_two_projects_at_once_makes_two_planners(app, tmp_path, monkeypatch):
    sched, store = app.state.scheduler, app.state.studio_store
    app.state.embedded_worker = type("E", (), {"config": type("C", (), {"node_id": "pc", "local_root": tmp_path / "w"})})
    monkeypatch.setattr(sched, "list_nodes_overview", lambda: [{
        "node_id": "pc", "node_status": "ONLINE", "configured_executors": [{"agent_id": AGENT, "executor_type": "codex"}],
    }])
    monkeypatch.setattr(live_team, "POLL_SEC", 0.05)
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 50000))
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
        def on(project_id):
            return client.put(f"/api/live/projects/{project_id}/planner", json={"agent_id": AGENT, "plans": True})

        async def worker():
            for _ in range(2):
                while not (row := sched.storage.query_one(
                    "SELECT diag_id FROM node_diagnostics WHERE kind = 'provision_brain' AND status NOT IN ('PASSED', 'FAILED')")):
                    await asyncio.sleep(0.05)
                sched.record_diagnostic_result(diag_id=row["diag_id"], reporting_node_id="pc", result={"status": "PASSED"})

        done, twice, _ = await asyncio.wait_for(asyncio.gather(on("shop"), on("blog"), worker()), 20)
        assert (done.status_code, twice.status_code) == (200, 200), (done.text, twice.text)
        rows = {brain["canvas_id"]: brain["project_ids"] for brain in sched.list_brains()}
        governing = store.get_state()["project_canvas"]
        assert rows == {governing["shop"]: ["shop"], governing["blog"]: ["blog"]}
