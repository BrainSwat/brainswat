"""The team BrainSwat sets up by itself for a project (0.6.0)."""

from __future__ import annotations

import copy
import os
import socket
import subprocess
import threading
import time

import httpx
import pytest
import uvicorn

from ma_core.config import BrokerConfig, utc_now_iso
from ma_core.schemas import validate_payload
from ma_core.serve import create_unified_app
from ma_core.serve_routes._support import _publish_canvas_policies, planner_refusal, queue_brain_activation
from ma_studio.auto_team import (
    add_members, let_plan, offers, place_team, plan_team, stop_planning, suggest_verification,
)
from ma_studio.models import build_empty_state
from ma_studio.policy_compiler import compile_project_policies
from ma_worker import daemon as worker_daemon


def tool(kind: str, agent_id: str, **extra) -> dict:
    return {
        "name": f"{kind} CLI", "executor_type": kind, "adapter_mode": "cli_exec", "binary": kind, "available": True,
        "recommended_agent_id": agent_id, **extra,
    }


CLAUDE = tool("claude_code", "local-claude-1", binary="claude", login_state="logged_in")
CODEX = tool("codex", "local-codex-1", login_state="logged_in")
OPENCODE = tool("acp", "local-opencode-1", binary="opencode", command=["opencode", "acp"])
MOCK = tool("mock", "local-mock-1", adapter_mode="mock", binary="builtin")
PROJECT = {
    "id": "dir-shop", "kind": "project", "name": "Shop", "project_id": "shop", "path": "/srv/shop", "base_prompt": "",
}


def test_one_card_per_agent_and_the_planner_works_on_the_project_too():
    plan = plan_team([CODEX, CLAUDE], [])
    assert plan.planner_id == "local-claude-1"
    assert sorted(member["agent_id"] for member in plan.members) == ["local-claude-1", "local-codex-1"]
    state = build_empty_state()
    canvas_id = place_team(state, project_id="shop", project_entity=PROJECT, plan=plan, node_id="box")
    canvas = next(item for item in state["canvases"] if item["id"] == canvas_id)
    assert len(canvas["cards"]) == 3
    policy = compile_project_policies(state, canvas_id)["shop"]
    assert policy["brain_dispatch"] == {"local-claude-1": ["local-codex-1"]}
    assert {agent: rule["directory_permission"] for agent, rule in policy["agent_access"].items()} == {
        "local-claude-1": "worktree-rw", "local-codex-1": "worktree-rw",
    }


def test_who_joins():
    signed_out = {**CODEX, "login_state": "logged_out"}
    plan = plan_team([signed_out, CLAUDE, OPENCODE], [])
    assert [member["agent_id"] for member in plan.members] == ["local-claude-1"]
    assert {(o["binary"], o["need"]) for o in offers([signed_out, CLAUDE, OPENCODE])} == {
        ("codex", "login"), ("opencode", "consent"),
    }
    agreed = frozenset({"opencode"})
    joined = plan_team([CLAUDE, OPENCODE], [], agreed=agreed).members[1]
    assert joined["command"] == ["opencode", "acp"]
    # An executor already on the node is used under its own name, and one made a plain executor never plans.
    held = plan_team(
        [CODEX, CLAUDE], [{"agent_id": "my-claude", "executor_type": "claude_code"}],
        executor_only=frozenset({"my-claude"}),
    )
    assert "my-claude" in [member["agent_id"] for member in held.members] and held.planner_id == "local-codex-1"


def test_workbuddy_is_offered_and_joins_when_the_operator_agrees():
    buddy = tool("acp", "local-codebuddy-1", name="WorkBuddy", binary="codebuddy", command=["codebuddy", "--acp"], login_state="logged_in")
    needs = [offers([t])[0]["need"] for t in (buddy, {**buddy, "login_state": "logged_out"}, {**buddy, "available": False})]
    assert needs == ["consent", "login", "install"]
    assert len(plan_team([CLAUDE, buddy], []).members) == 1
    plan = plan_team([CLAUDE, buddy], [], agreed=frozenset({"codebuddy"}))
    assert [m["name"] for m in plan.members][1] == "WorkBuddy" and plan.planner_id == "local-claude-1"


def test_deepseek_harness_joins_like_the_others_and_plans_only_when_no_other_can():
    dsh = tool("dsh", "local-deepseek-1", name="DeepSeek Harness", login_state="logged_in")
    agy = tool("agy", "local-agy-1", login_state="logged_in")
    assert plan_team([dsh, agy], []).planner_id == "local-agy-1"  # each use of it is paid for
    alone = plan_team([dsh], [])
    assert (alone.planner_id, alone.members[0]["name"]) == ("local-deepseek-1", "DeepSeek Harness")
    state = build_empty_state()
    place_team(state, project_id="shop", project_entity=PROJECT, plan=alone, node_id="box")
    assert [agent["provider"]["type"] for agent in state["inventory"]["agents"]] == ["dsh"]
    assert offers([{**dsh, "login_state": "logged_out"}])[0]["need"] == "login"


def test_a_canvas_the_operator_arranged_is_left_alone():
    state = build_empty_state()
    card = {"entity_id": "dir-other", "kind": "project", "x": 1, "y": 2}
    state["canvases"][0]["cards"].append(card)
    canvas_id = place_team(
        state, project_id="shop", project_entity=PROJECT, plan=plan_team([CLAUDE], []), node_id="box",
    )
    assert canvas_id != "canvas-default" and state["canvases"][0]["cards"] == [card]
    assert state["active_canvas_id"] == canvas_id


def test_an_agent_agreed_to_later_joins_without_moving_the_others():
    state = build_empty_state()
    canvas_id = place_team(state, project_id="shop", project_entity=dict(PROJECT), plan=plan_team([CLAUDE, CODEX], []), node_id="n")
    canvas = next(item for item in state["canvases"] if item["id"] == canvas_id)
    before = [dict(card) for card in canvas["cards"]]
    plan = plan_team([CLAUDE, CODEX, OPENCODE], [], agreed=frozenset({"opencode"}))
    for _ in range(2):  # a repeated click adds it once
        add_members(state, canvas_id, "shop", [m for m in plan.members if m["binary"] == "opencode"], node_id="n")
    assert canvas["cards"][:-1] == before and canvas["cards"][-1]["entity_id"] == "local-opencode-1"
    assert len({(card["x"], card["y"]) for card in canvas["cards"]}) == len(canvas["cards"])
    assert {(e["source"], e["target"]) for e in canvas["edges"] if "local-opencode-1" in (e["source"], e["target"])} == {
        ("local-claude-1", "local-opencode-1"), ("local-opencode-1", "dir-shop"),
    }
    compile_project_policies(state)


@pytest.mark.parametrize(("files", "cmd"), [
    ({"package.json": '{"scripts": {"test": "vitest run"}}'}, "npm test"),
    ({"package.json": '{"scripts": {"test": "echo \\"Error: no test specified\\" && exit 1"}}'}, None),
    ({"pyproject.toml": "[tool.pytest.ini_options]\n"}, "python -m pytest -q"),
    ({"pyproject.toml": "[project]\nname = 'x'\n"}, None),
    ({"package.json": "[]", "go.mod": "module x"}, "go test ./..."),
    ({"Makefile": "test := 1\n"}, None),
    ({"Makefile": "test: build\n\tprove\n"}, "make test"),
    ({"setup.cfg": "[metadata]\nname = x\n[tool:pytest]\n"}, "python -m pytest -q"),
    ({"tox.ini": "[tox]\nenvlist = py312\n"}, None),
])
def test_verification_comes_only_from_what_the_project_says(files, cmd):
    found = suggest_verification(files.get, set(files))
    assert (found and found["command"]["cmd"]) == cmd
    if found:
        assert found["command"]["name"] and found["source"] in files


TEST = "def test_a():\n    assert True\n"


@pytest.mark.parametrize(("files", "cmd", "source"), [
    ({"tests/unit/test_a.py": TEST}, "python -m pytest -q tests", "tests/unit/test_a.py"),
    ({"a_test.py": "import pytest\n", "tests/test_a.py": TEST}, "python -m pytest -q", "a_test.py"),
    ({"tests/test_a.py": "import unittest\nclass TestA(unittest.TestCase):\n    def test_a(self): pass\n"}, None, None),
    ({"tests/helpers.py": TEST, "examples/test_a.py": TEST}, None, None),  # pytest looks into neither, or it is not ours
])
def test_pytest_tests_without_settings_of_pytest_are_seen(tmp_path, files, cmd, source):
    from ma_core.serve_routes.live_team import read_project_files

    for folder in ("", "a b"):
        for name, text in files.items():
            path = tmp_path / folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
    git = ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    for args in (["init", "-q"], ["add", "."], ["commit", "-qm", "x"]):
        subprocess.run([*git, *args], check=True, capture_output=True)
    commit = subprocess.run([*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
    for folder in ("", "a b"):
        found = read_project_files(tmp_path / ".git", commit, folder)
        assert (found and (found["command"]["cmd"], found["source"])) == (cmd and (cmd, source))


def test_only_a_check_that_can_run_here_is_suggested(tmp_path, monkeypatch):
    """`python` in a check is BrainSwat's own, which has no pytest in an installed copy: the user's `pytest` runs then."""
    from ma_worker import harness

    def program(name: str) -> None:
        path = tmp_path / (f"{name}.cmd" if os.name == "nt" else name)
        path.write_text("@exit /b 0\n" if os.name == "nt" else "#!/bin/sh\n", encoding="utf-8")
        path.chmod(0o755)

    monkeypatch.setattr(harness, "verification_env", lambda **_: {"PATH": str(tmp_path), "PATHEXT": ".EXE;.CMD"})
    monkeypatch.setattr(harness.importlib.util, "find_spec", lambda name: None)
    check = {"name": "pytest", "cmd": "python -m pytest -q tests", "required": True}
    assert harness.fits_this_computer(check) is None
    assert harness.fits_this_computer({"name": "npm test", "cmd": "npm test"}) is None
    program("pytest"), program("npm")
    batch = {"shell": True} if os.name == "nt" else {}
    assert harness.fits_this_computer(check) == {**check, "cmd": "pytest -q tests", **batch}
    assert harness.fits_this_computer(check, configured=False)["cmd"] == "pytest -o pythonpath=. -q tests"
    assert harness.fits_this_computer({"name": "npm test", "cmd": "npm test"}) == {"name": "npm test", "cmd": "npm test", **batch}
    monkeypatch.setattr(harness.importlib.util, "find_spec", lambda name: object())
    assert harness.fits_this_computer(check) == check


def team_state() -> dict:
    state = build_empty_state()
    place_team(state, project_id="shop", project_entity=dict(PROJECT), plan=plan_team([CLAUDE, CODEX], []), node_id="pc")
    return state


def test_a_second_agent_plans_beside_the_first_and_steps_back():
    state = team_state()
    before = [dict(card) for card in state["canvases"][0]["cards"]]
    let_plan(state, state["canvases"][0]["id"], "local-codex-1")
    let_plan(state, state["canvases"][0]["id"], "local-codex-1")  # asking twice adds nothing
    policy = compile_project_policies(state)["shop"]
    delegates = [(e["source"], e["target"]) for e in state["canvases"][0]["edges"] if e["permission"] == "delegate"]
    assert delegates == [("local-claude-1", "local-codex-1"), ("local-codex-1", "local-claude-1")]
    places = [{key: value for key, value in card.items() if key != "role"} for card in state["canvases"][0]["cards"]]
    assert policy and places == [{key: value for key, value in card.items() if key != "role"} for card in before]
    stop_planning(state, state["canvases"][0]["id"], "local-claude-1")
    roles = {card["entity_id"]: card["role"] for card in state["canvases"][0]["cards"] if card["kind"] == "agent"}
    assert roles == {"local-claude-1": "worker", "local-codex-1": "brain"}
    delegates = [e["source"] for e in state["canvases"][0]["edges"] if e["permission"] == "delegate"]
    assert delegates == ["local-codex-1"]


def test_an_agent_plans_on_one_canvas_and_only_works_on_another(tmp_path, monkeypatch):
    """B236: the switch changes the canvas of its project. The other canvas, its rights and its runs stay as they are."""
    from fastapi.testclient import TestClient

    from helpers import mock_executor, sample_project_cfg
    from ma_core.serve_routes import live_team

    app = create_unified_app(BrokerConfig(data_dir=tmp_path / "data", port=8634, network_mode="local"), auto_seed_project=False)
    sched, store = app.state.scheduler, app.state.studio_store
    client = TestClient(app, client=("127.0.0.1", 50000))
    for project_id in ("shop", "blog"):
        sched.register_project(sample_project_cfg(project_id), seed_repo=True)
    tokens = {name: sched.create_brain(name, name, ["shop", "blog"]) for name in ("local-claude-1", "local-codex-1")}
    # As on a computer that joined this one: there a planner that plans nowhere any more loses its token.
    sched.register_worker({
        "schema_version": "1.0", "node_id": "pc", "host_os": "linux", "reported_at": utc_now_iso(),
        "worker_capabilities": ["brain.own_folder"],
        "executors": [{**mock_executor("local-codex-1"), "executor_type": "codex", "adapter_mode": "cli_exec"}],
    })

    def fill(state):
        """As an older version saved it: both plan on both canvases, and no card has a role."""
        for project_id in ("shop", "blog"):
            entity = {**PROJECT, "id": f"dir-{project_id}", "project_id": project_id}
            canvas_id = place_team(state, project_id=project_id, project_entity=entity, plan=plan_team([CLAUDE, CODEX], []), node_id="pc")
            state["project_canvas"][project_id] = canvas_id
            let_plan(state, canvas_id, "local-codex-1")
        for canvas in state["canvases"]:
            for card in canvas["cards"]:
                card.pop("role", None)
        for agent in state["inventory"]["agents"]:
            agent.update(role="brain", brain_id=agent["id"], brain_ready=True)

    store.mutate(fill)
    _publish_canvas_policies(store.get_state(), sched)
    with sched.storage.transaction() as conn:
        conn.execute("UPDATE brains SET managed = 1, managed_node_id = 'pc'")

    class Embedded:
        config = type("C", (), {"node_id": "pc", "local_root": tmp_path / "w"})

    app.state.embedded_worker = Embedded
    monkeypatch.setattr(sched, "list_nodes_overview", lambda: [{
        "node_id": "pc", "node_status": "ONLINE", "configured_executors": [{"agent_id": "local-codex-1", "executor_type": "codex"}],
    }])

    def canvas(project_id: str) -> dict:
        state = store.get_state()
        return next(item for item in state["canvases"] if item["id"] == state["project_canvas"][project_id])

    def projects() -> list[str]:
        return sorted(next(brain["project_ids"] for brain in sched.list_brains() if brain["brain_id"] == "local-codex-1"))

    def put(project_id: str, plans: bool) -> int:
        return client.put(f"/api/live/projects/{project_id}/planner", json={"agent_id": "local-codex-1", "plans": plans}).status_code

    dispatch = lambda project_id: sched.get_topology_policy(project_id)["brain_dispatch"]  # noqa: E731
    both = {"local-claude-1": ["local-codex-1"], "local-codex-1": ["local-claude-1"]}
    blog, policy = canvas("blog"), sched.get_topology_policy("blog")
    assert dispatch("shop") == both and projects() == ["blog", "shop"]
    run_id = client.post("/api/v1/brain/runs", headers={"Authorization": f"Bearer {tokens['local-codex-1']}"},
                         json={"project_id": "blog", "goal": "g", "autonomy": "full"}).json()["run_id"]
    assert put("blog", False) == 409  # its run is here

    assert put("shop", False) == 200
    assert dispatch("shop") == {"local-claude-1": ["local-codex-1"]} and projects() == ["blog"]
    assert canvas("blog") == blog and sched.get_topology_policy("blog") == policy and policy["brain_dispatch"] == both
    assert sched.open_runs_of_brain("local-codex-1") == [run_id] and sched.resolve_brain_token(tokens["local-codex-1"])

    # Planning here again, it is one of its own (F111): the one in the other project goes on undisturbed.
    diag = {"diag_id": "d1", "status": "PASSED"}
    monkeypatch.setattr(live_team, "queue_brain_activation", lambda *a, **k: (
        sched.issue_brain_token(k["brain_id"], k["name"], k["project_ids"])
        and (sched.bind_planner(k["brain_id"], k["agent_id"], k["canvas_id"]) or diag)))
    monkeypatch.setattr(sched, "get_diagnostic", lambda diag_id: diag)
    assert put("shop", True) == 200
    (own,) = [brain for brain in sched.list_brains() if brain["canvas_id"]]
    assert (own["agent_id"], own["canvas_id"], own["project_ids"]) == ("local-codex-1", canvas("shop")["id"], ["shop"])
    assert dispatch("shop") == {"local-claude-1": ["local-codex-1"], own["brain_id"]: ["local-claude-1"]}
    assert projects() == ["blog"] and canvas("blog") == blog and sched.open_runs_of_brain("local-codex-1") == [run_id]


def test_beginning_to_plan_changes_no_other_canvas_and_can_be_taken_back():
    """B236: also for a Claude Code without a role, which would plan wherever it stands once it has an identity."""
    state = team_state()
    state["canvases"][0]["cards"][1].pop("role")
    state["inventory"]["agents"][0].pop("role")
    assert state["canvases"][0]["cards"][1]["entity_id"] == state["inventory"]["agents"][0]["id"] == "local-claude-1"
    state["canvases"][0]["edges"] = [edge for edge in state["canvases"][0]["edges"] if edge["permission"] != "delegate"]
    state["project_canvas"]["shop"] = state["canvases"][0]["id"]
    blog = {**PROJECT, "id": "dir-blog", "project_id": "blog"}
    canvas_id = place_team(state, project_id="blog", project_entity=blog, plan=plan_team([CODEX, CLAUDE], []), node_id="pc")
    roles = lambda: [  # noqa: E731
        {card["entity_id"]: card.get("role") for card in canvas["cards"] if card["kind"] == "agent"} for canvas in state["canvases"]]
    assert roles() == [{"local-claude-1": "worker", "local-codex-1": "worker"}, {"local-claude-1": "brain", "local-codex-1": "worker"}]
    before = copy.deepcopy(state)
    undo = let_plan(state, canvas_id, "local-codex-1")
    assert roles()[0]["local-codex-1"] == "worker" and roles()[1]["local-codex-1"] == "brain"
    undo(state)
    assert state == before


def test_changing_the_planner(tmp_path, monkeypatch):
    """A failed activation leaves the canvas as it was; the last planner and one with open work cannot step back."""
    from fastapi.testclient import TestClient

    from helpers import sample_project_cfg
    from ma_core.serve_routes import live_team

    app = create_unified_app(BrokerConfig(data_dir=tmp_path / "data", port=8634, network_mode="local"), auto_seed_project=False)
    sched = app.state.scheduler
    client = TestClient(app, client=("127.0.0.1", 50000))
    sched.register_project(sample_project_cfg("shop"), seed_repo=True)
    sched.create_brain("local-claude-1", "Claude", ["shop"])

    def fill(state):
        place_team(state, project_id="shop", project_entity=dict(PROJECT), plan=plan_team([CLAUDE, CODEX], []), node_id="pc")
        next(a for a in state["inventory"]["agents"] if a["id"] == "local-claude-1").update(
            brain_id="local-claude-1", brain_ready=True)

    app.state.studio_store.mutate(fill)
    put = lambda agent, plans: client.put("/api/live/projects/shop/planner", json={"agent_id": agent, "plans": plans})  # noqa: E731
    assert put("nobody", True).status_code == 404
    assert "only orchestrator" in put("local-claude-1", False).json()["detail"]
    assert "not connected" in put("local-codex-1", True).json()["detail"]

    class Embedded:
        config = type("C", (), {"node_id": "pc", "local_root": tmp_path / "w"})

    app.state.embedded_worker = Embedded
    monkeypatch.setattr(sched, "list_nodes_overview", lambda: [{
        "node_id": "pc", "node_status": "ONLINE", "configured_executors": [{"agent_id": "local-codex-1", "executor_type": "codex"}],
    }])
    diag = {"diag_id": "d1", "status": "FAILED", "result": {"summary": "no codex"}}
    monkeypatch.setattr(live_team, "queue_brain_activation", lambda *a, **k: (
        sched.issue_brain_token(k["brain_id"], k["name"], k["project_ids"])
        and (sched.bind_planner(k["brain_id"], k["agent_id"], k["canvas_id"]) or diag)))
    monkeypatch.setattr(sched, "get_diagnostic", lambda diag_id: diag)
    before = client.get("/api/state").json()["canvases"]
    assert "no codex" in put("local-codex-1", True).json()["detail"]
    after = client.get("/api/state").json()
    assert after["canvases"] == before
    assert {a["id"]: a["role"] for a in after["inventory"]["agents"]}["local-codex-1"] == "worker"
    assert "local-codex-1" not in sched.get_topology_policy("shop")["brain_dispatch"]

    diag["status"] = "PASSED"
    monkeypatch.setattr(sched, "update_brain_config", lambda *a, **k: None)
    monkeypatch.setattr(sched, "set_brain_managed", lambda *a, **k: None)
    assert put("local-codex-1", True).json() == {"agent_id": "local-codex-1", "plans": True}
    # B230: one that had stopped tries again when it is switched off and on.
    with sched.storage.transaction() as conn:
        conn.execute("UPDATE brains SET managed = 1, turn_executor = 'codex', driver_state = 'CIRCUIT_OPEN' WHERE brain_id = 'local-codex-1'")
    state = lambda: next(b["driver_state"] for b in sched.list_brains() if b["brain_id"] == "local-codex-1")  # noqa: E731
    stalled = lambda: [i["kind"] for i in sched.get_operator_inbox("shop")["items"]]  # noqa: E731
    assert (stalled(), put("local-codex-1", False).status_code, stalled(), state()) == (["brain_stalled"], 200, [], "CIRCUIT_OPEN")
    assert (put("local-codex-1", True).status_code, state(), stalled()) == (200, "IDLE", [])
    monkeypatch.setattr(sched, "open_runs_of_brain", lambda brain_id, project_ids=None: ["run-1"])
    assert "unfinished" in put("local-claude-1", False).json()["detail"]
    monkeypatch.setattr(sched, "open_runs_of_brain", lambda brain_id, project_ids=None: [])
    assert put("local-claude-1", False).status_code == 200


NODE = {"node_id": "far", "node_status": "ONLINE", "worker_capabilities": ["brain.own_folder"], "discovered_tools": [CODEX]}


@pytest.mark.parametrize(("node", "kind", "here", "code"), [
    (NODE, "codex", False, None),
    (NODE, "agy", False, "cannot_plan_elsewhere"),
    ({**NODE, "worker_capabilities": []}, "agy", True, None),
    (NODE, "cursor", False, "cannot_plan"),
    ({**NODE, "node_status": "OFFLINE"}, "codex", False, "planner_offline"),
    (None, "codex", False, "planner_offline"),
    ({**NODE, "worker_capabilities": ["brain.code_copy"]}, "codex", False, "planner_elsewhere"),
    ({**NODE, "discovered_tools": [{**CODEX, "login_state": "logged_out"}]}, "codex", False, "planner_signed_out"),
])
def test_who_can_be_made_a_planner(node, kind, here, code):
    refusal = planner_refusal(node, kind, here=here)
    assert (refusal and refusal["code"]) == code


def test_an_agent_of_a_computer_that_joined_plans_until_it_steps_back(tmp_path, monkeypatch):
    """Its token goes to that computer only and is worthless when it steps back, its card goes, or its computer does."""
    from fastapi.testclient import TestClient

    from helpers import mock_executor, sample_project_cfg
    from ma_core.serve_routes import live_team

    app = create_unified_app(BrokerConfig(data_dir=tmp_path / "data", port=8634, network_mode="local"), auto_seed_project=False)
    sched, store = app.state.scheduler, app.state.studio_store
    client = TestClient(app, client=("127.0.0.1", 50000))
    sched.register_project(sample_project_cfg("shop"), seed_repo=True)
    sched.create_brain("local-claude-1", "Claude", ["shop"])
    sched.upsert_node_executor("far", {"agent_id": "far-codex", "executor_type": "codex"})
    sched.register_worker({
        "schema_version": "1.0", "node_id": "far", "host_os": "linux", "reported_at": utc_now_iso(),
        "worker_capabilities": ["brain.own_folder"],
        "executors": [{**mock_executor("far-codex"), "executor_type": "codex", "adapter_mode": "cli_exec"}],
    })

    def fill(state):
        far = tool("codex", "far-codex")
        place_team(state, project_id="shop", project_entity=dict(PROJECT), plan=plan_team([CLAUDE, far], []), node_id="pc")
        next(a for a in state["inventory"]["agents"] if a["id"] == "local-claude-1").update(
            brain_id="local-claude-1", brain_ready=True)

    store.mutate(fill)
    tokens, passes = [], True

    def activate(*args, **given):
        diag = queue_brain_activation(*args, **given)
        payload = sched.get_diagnostic(diag["diag_id"])["payload"]
        assert diag["node_id"] == "far" and not payload["project_dir"].startswith("/")
        tokens.append(sched.storage.query_one(
            "SELECT json_extract(payload_json, '$.brain_token') AS token FROM node_diagnostics WHERE diag_id = ?", (diag["diag_id"],),
        )["token"])
        sched.record_diagnostic_result(diag_id=diag["diag_id"], result={"status": "PASSED" if passes else "FAILED"})
        return diag

    monkeypatch.setattr(live_team, "queue_brain_activation", activate)
    monkeypatch.setattr(sched, "_queue_brain_quota_refreshes", lambda *args, **given: ([], []))

    def put(plans: bool, agent: str = "far-codex") -> int:
        return client.put("/api/live/projects/shop/planner", json={"agent_id": agent, "plans": plans}).status_code

    def brain() -> dict:
        return next(b for b in client.get("/api/live/brains").json()["brains"] if b["brain_id"] == "far-codex")

    (worker,) = client.get("/api/live/snapshot?project_id=shop").json()["workers"]
    assert worker["no_planner"] is None
    passes = False
    assert put(True) == 409 and sched.resolve_brain_token(tokens[-1]) is None  # it may have arrived there all the same
    passes = True
    assert put(True) == 200
    assert (brain()["managed"], brain()["managed_node_id"], brain()["away"]) == (True, "far", None)
    assert sched.resolve_brain_token(tokens[-1])["brain_id"] == "far-codex"
    sched.post_operator_message("far-codex", "shop", "hello")
    (turn,) = sched.schedule_brain_turns()

    assert put(False) == 200
    assert sched.resolve_brain_token(tokens[-1]) is None and brain()["away"] == "stopped"
    # On loopback a token that is not known would make its caller the operator.
    assert client.get("/api/v1/brain/projects", headers={"Authorization": f"Bearer {tokens[-1]}"}).status_code == 401
    assert sched.get_diagnostic(turn["diag_id"])["status"] == "FAILED"  # it had not been fetched
    assert sched.list_node_diagnostics("far")[0]["kind"] == "unprovision_brain"
    assert sched.schedule_brain_turns() == []

    assert brain()["stood_down"]
    # Its background work alone cannot be switched on: the computer has no token for it any more.
    assert client.put("/api/live/brains/far-codex/managed", json={"enabled": True, "workdir": "x"}).status_code == 409
    assert put(True) == 200 and brain()["managed"] and not brain()["stood_down"]  # the same name, with a new token

    def remove_card(state):
        for canvas in state["canvases"]:
            canvas["cards"] = [card for card in canvas["cards"] if card["entity_id"] != "far-codex"]
            canvas["edges"] = [edge for edge in canvas["edges"] if "far-codex" not in (edge["source"], edge["target"])]
        state["inventory"]["agents"] = [agent for agent in state["inventory"]["agents"] if agent["id"] != "far-codex"]

    before = store.get_state()
    store.mutate(remove_card)
    _publish_canvas_policies(store.get_state(), sched)
    assert sched.resolve_brain_token(tokens[-1]) is None

    store.mutate(lambda state: state.update({key: before[key] for key in ("canvases", "inventory")}))
    assert put(True) == 200 and sched.resolve_brain_token(tokens[-1])
    # Its computer has begun a turn when it is removed: the turn ends at once, as no failure of the planner.
    client.post("/api/live/brains/far-codex/messages", json={"project_id": "shop", "text": "and this?"})
    (turn,) = sched.schedule_brain_turns()
    with sched.storage.transaction() as conn:
        conn.execute("UPDATE node_diagnostics SET status = 'RUNNING' WHERE diag_id = ?", (turn["diag_id"],))
    assert brain()["turn"]
    sched.retire_worker_node("far")
    assert sched.resolve_brain_token(tokens[-1]) is None and brain()["away"] == "stopped" and brain()["stood_down"]
    assert not brain()["turn"] and brain()["driver_state"] == "STOPPED"
    assert sched.get_diagnostic(turn["diag_id"])["status"] == "FAILED"
    message = client.post("/api/live/brains/far-codex/messages", json={"project_id": "shop", "text": "hello?"})
    assert message.status_code in (400, 409) and "no longer orchestrates" in message.json()["detail"]
    assert sched._rule_brain("shop") == "local-claude-1"
    assert put(False, "local-claude-1") == 409  # it is the only one left that can plan
    # Its team was set up later than that computer joined: the names used there are not given out a second time.
    assert [t["recommended_agent_id"] for t in sched.with_free_names("pc", [tool("codex", "far-codex"), CLAUDE])] == [
        "far-codex-pc", "local-claude-1"]


@pytest.fixture
def server(tmp_path, monkeypatch):
    """The real server with its built-in Worker, on a port of its own."""
    monkeypatch.setattr(worker_daemon, "discover_host_tools", lambda **_: [MOCK, OPENCODE])
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    app = create_unified_app(
        BrokerConfig(data_dir=tmp_path / "data", port=port, network_mode="local"),
        auto_seed_project=False, start_local_worker=True,
    )
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error", timeout_graceful_shutdown=1))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=30) as client:
        try:
            wait_for(lambda: server.started and client.get("/api/live/nodes").json()["nodes"])
            yield app, client
        finally:
            server.should_exit = True
            thread.join(timeout=20)
            app.state.storage.close()


def wait_for(check, seconds: float = 30):
    deadline = time.monotonic() + seconds
    while not (found := check()):
        assert time.monotonic() < deadline
        time.sleep(0.05)
    return found


@pytest.mark.slow
def test_one_request_sets_a_project_up(server, tmp_path):
    app, client = server
    source = tmp_path / "shop"
    source.mkdir()
    (source / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    created = client.post("/api/live/projects", json={
        "project_id": "shop", "name": "Shop", "source": "path", "path": str(source), "branch": "main",
    }).json()
    assert not created.get("import_error"), created
    refused = client.post("/api/live/projects/shop/team")
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "no_agents"
    assert client.get("/api/live/projects/shop/team").json()["stage"] == "none"

    team = client.post("/api/live/projects/shop/team", json={"include_mock": True}, headers={"X-BSwat-Lang": "zh"}).json()
    (card,) = client.get("/api/state").json()["inventory"]["projects"]
    assert card["task_language"] == "zh-CN"  # agents write their reports in the language the user works in
    assert team["planner_id"] is None and team["offers"][-1]["binary"] == "opencode"
    assert team["verification"]["source"] == "pytest.ini"

    def settled():
        view = client.get("/api/live/projects/shop/team").json()
        return view if view["stage"] in ("ready", "failed") else None

    assert wait_for(settled)["stage"] == "ready"
    assert client.get("/api/state").json()["project_canvas"]["shop"] == team["canvas_id"]
    config = app.state.scheduler.get_project("shop")["config"]
    validate_payload("project.schema.json", config)
    assert config["default_verification_commands"][0]["cmd"] == "python -m pytest -q"
    joined = client.post("/api/live/projects/shop/team", json={"agreed": ["opencode"]}).json()  # agreed to later on
    assert [m["agent_id"] for m in joined["members"]] == ["local-opencode-1"] and not joined["offers"]
    cards = {c["entity_id"] for c in client.get("/api/state").json()["canvases"][0]["cards"]}
    assert cards == {"dir-shop", "local-mock-1", "local-opencode-1"}
    wait_for(settled)
    revision = app.state.studio_store.get_revision()  # asking again changes nothing
    client.post("/api/live/projects/shop/team", json={"include_mock": True})
    assert app.state.studio_store.get_revision() == revision


def test_an_agent_of_another_computer_joins_the_team_by_the_same_way(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from helpers import mock_executor, sample_project_cfg
    from ma_core.serve_routes import live_team

    monkeypatch.setattr(live_team, "AGENTS_ONLINE_TIMEOUT_SEC", 0.0)
    app = create_unified_app(BrokerConfig(data_dir=tmp_path / "data", port=8635, network_mode="local"), auto_seed_project=False)
    sched, store = app.state.scheduler, app.state.studio_store
    client = TestClient(app, client=("127.0.0.1", 50000))
    sched.register_project(sample_project_cfg("shop"), seed_repo=True)
    # One that joined earlier, with a name this server's own Codex would have; the Gemini there is no agent BrainSwat offers.
    gemini = tool("acp", "local-gemini-1", name="Gemini CLI (ACP)", binary="gemini", command=["gemini", "--acp"])
    registration = {
        "schema_version": "1.0", "node_id": "far", "host_os": "linux", "reported_at": utc_now_iso(),
        "discovered_tools": [{**CODEX, "name": "Codex CLI", "detail": ""}, {**gemini, "detail": ""}, {**CLAUDE, "detail": "", "login_state": "logged_out"}],
        "executors": [mock_executor("far-mock")],
    }
    sched.register_worker(registration)
    sched.upsert_node_executor("pc", {"agent_id": "local-codex-1", "executor_type": "codex"})

    def ask(node: str = "far", *programs: str):
        return client.post("/api/live/projects/shop/team", json={"agreed": list(programs), "node_id": node})

    assert ask("far", "codex").status_code == 409  # there is no team to join yet
    store.mutate(lambda state: place_team(
        state, project_id="shop", project_entity=dict(PROJECT), plan=plan_team([CLAUDE], []), node_id="pc"))
    assert client.get("/api/live/projects/shop/team").json()["present"] == ["local-claude-1"]
    assert ask("gone", "codex").status_code == 409
    joined = ask("far", "codex", "gemini", "claude")  # Claude Code is not signed in there
    assert joined.status_code == 200, joined.text
    new = joined.json()["present"][1:]
    assert len(new) == 2 and "local-codex-1" not in new
    state = store.get_state()
    agents = [a for a in state["inventory"]["agents"] if a["id"] in new]
    assert {(a["name"], a["connector"]["type"], a["connector"]["endpoint"]) for a in agents} == {
        (f"{name} (far)", "tailscale_worker", f"far://{a['id']}") for a, name in zip(agents, ("Codex", "Gemini"), strict=True)}
    far = next(n for n in sched.list_nodes_overview() if n["node_id"] == "far")
    assert set(new) <= {x["agent_id"] for x in far["configured_executors"]}


@pytest.mark.slow
def test_a_project_with_several_sources_gets_a_team_and_its_card_names_no_folder(server, tmp_path, monkeypatch):
    app, client = server
    (tmp_path / "code").mkdir()
    (tmp_path / "code" / "a.txt").write_text("a\n", encoding="utf-8")
    client.post("/api/live/projects", json={
        "project_id": "shop", "name": "Shop", "source": "path", "path": str(tmp_path / "code"), "branch": "main",
    })
    several = {"kind": "several", "sources": [{"folder": "api", "path": "/srv/api"}, {"folder": "web", "path": "/srv/web"}]}
    monkeypatch.setattr(app.state.scheduler, "project_source", lambda _id: several)
    assert client.post("/api/live/projects/shop/team", json={"include_mock": True}).status_code == 200
    card = next(p for p in client.get("/api/state").json()["inventory"]["projects"] if p["project_id"] == "shop")
    assert card["path"] == ""


@pytest.mark.slow
def test_the_workbench_is_served_with_its_own_policy(server):
    from ma_core import serve

    _, client = server
    missing = client.get("/app/")
    built = (serve.STATIC_DIR / "app" / "index.html").is_file()
    assert missing.status_code == (200 if built else 404)
    if built:
        assert "default-src 'self'" in missing.headers["Content-Security-Policy"]
    assert client.get("/app/assets/..%2findex.html").status_code == 404
