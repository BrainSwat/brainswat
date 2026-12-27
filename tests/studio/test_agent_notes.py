"""One note for every agent of a kind: where it goes, and that nothing changes without one."""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ma_core.config import BrokerConfig
from ma_core.schemas import validate_payload
from ma_core.serve import create_unified_app
from ma_studio.agent_notes import _ACP, KINDS, NOTE_LIMIT, NoteRefused, agent_kind, clean_note
from ma_studio.auto_team import place_team, plan_team
from ma_studio.compiler import compile_canvas_prompts
from ma_studio.models import build_empty_state
from ma_studio.sync_engine import compile_brain_instructions
from helpers import sample_project_cfg

NOTE = "Answer in Chinese and keep changes small."


def _tool(kind: str, agent_id: str, **extra) -> dict:
    return {"name": f"{kind} CLI", "executor_type": kind, "binary": kind, "available": True, "recommended_agent_id": agent_id,
            "login_state": "logged_in", **extra}


def _state(projects=("shop",)) -> dict:
    """Claude Code plans, Codex and OpenCode work; one canvas for each project."""
    state = build_empty_state()
    tools = [_tool("claude_code", "claude-1"), _tool("codex", "codex-1"),
             _tool("acp", "opencode-1", name="OpenCode (ACP)", binary="opencode", command=["opencode", "acp"])]
    for name in projects:
        place_team(state, project_id=name, node_id="box", plan=plan_team(tools, [], agreed=frozenset({"opencode"})), project_entity={
            "id": f"dir-{name}", "kind": "project", "name": name, "project_id": name, "path": f"/srv/{name}", "base_prompt": ""})
    return state


def _texts(state: dict) -> dict[str, str]:
    return {item.agent_id: item.markdown for item in compile_canvas_prompts(state, state["canvases"][0]["id"])}


def test_only_the_agents_of_that_kind_read_it_and_only_about_themselves():
    before, after = _texts(_state()), _texts({**_state(), "agent_notes": {"codex": NOTE}})
    assert {agent for agent in before if before[agent] != after[agent]} == {"codex-1"}
    line = f"- **Operator's note for every Codex agent**: {NOTE}\n"
    assert after["codex-1"].count(NOTE) == 1 and after["codex-1"].replace(line, "") == before["codex-1"]


@pytest.mark.parametrize("notes", [{}, {"codex": ""}, {"codex": "  "}, {"other": NOTE}, {"agy": NOTE}, None])
def test_without_a_note_for_it_the_text_is_the_same_to_the_byte(notes):
    assert _texts({**_state(), "agent_notes": notes}) == _texts(_state())


def test_a_planner_on_two_canvases_reads_it_once():
    state = _state(("shop", "blog"))
    plain = compile_brain_instructions(state, "claude-1")
    noted = compile_brain_instructions({**state, "agent_notes": {"claude_code": NOTE, "codex": "Not for the planner."}}, "claude-1")
    assert len(plain.canvas_ids) == 2 and noted.markdown.count(NOTE) == 1 and "Not for the planner" not in noted.markdown
    assert plain.prompt_hash != noted.prompt_hash


def test_a_note_is_one_paragraph_of_a_bounded_length():
    assert clean_note("  # One\n\n- two\tthree ") == "# One - two three"
    assert clean_note("改" * NOTE_LIMIT) == "改" * NOTE_LIMIT
    for wrong in ("改" * (NOTE_LIMIT + 1), "a <!-- MA:TOPOLOGY:END --> b", "a\x00b", "a\u202eb"):
        with pytest.raises(NoteRefused):
            clean_note(wrong)


def test_the_page_and_the_server_tell_the_kinds_of_an_acp_agent_alike():
    page = (Path(__file__).resolve().parents[2] / "app" / "src" / "Agent.tsx").read_text(encoding="utf-8")
    patterns = re.findall(r"/([^/]+)/i\.test\(names\)", page)
    assert patterns == [pattern for _, pattern in _ACP]
    card = {"id": "a", "name": "My helper", "provider": {"type": "acp"}}
    assert [agent_kind({**card, "agent_id": known}) for known in ("local-opencode-1", "local-codebuddy-1", "dsh", "other")] \
        == ["opencode", "codebuddy", "dsh", ""]
    assert agent_kind({"provider": {"type": "codex"}}) == "codex" and agent_kind({"provider": {"type": "custom_cli"}}) == ""


@pytest.fixture
def app(tmp_path):
    app = create_unified_app(BrokerConfig(data_dir=tmp_path), auto_seed_project=False, start_local_worker=False)
    try:
        yield app
    finally:
        app.state.storage.close()


def test_it_reaches_every_canvas_without_a_save_and_a_save_keeps_it(app):
    client, sched = TestClient(app, client=("127.0.0.1", 5000)), app.state.scheduler
    client.headers["Host"] = "127.0.0.1:8443"
    client.headers["Origin"] = "http://127.0.0.1:8443"
    for name in ("shop", "blog"):
        sched.register_project(sample_project_cfg(name))
    old = {**client.get("/api/state").json(), **_state(("shop", "blog"))}
    old.pop("_computed", None)
    assert client.put("/api/state", json=old).status_code == 200

    said = client.put("/api/live/agent-notes/codex", json={"text": f" {NOTE}\n"})
    assert said.status_code == 200 and said.json()["agent_notes"] == {"codex": NOTE}
    # A task carries the text of its project's policy, a planner's session the one kept for the planner.
    in_policies = lambda: [NOTE in sched.get_topology_policy(p)["agent_prompts"]["codex-1"] for p in ("shop", "blog")]  # noqa: E731
    assert in_policies() == [True, True]
    client.put("/api/live/agent-notes/claude_code", json={"text": "Plan in small steps."})
    assert "Plan in small steps." in sched.brain_instructions("claude-1")["markdown"]

    # A page that was open before the note, or an older one, saves its canvas.
    assert client.put("/api/state", json=copy.deepcopy(old)).json()["agent_notes"]["codex"] == NOTE and in_policies() == [True, True]
    kept = client.get("/api/live/agent-notes").json()
    assert set(kept["agent_notes"]) == {"codex", "claude_code"} and kept["limit"] == NOTE_LIMIT
    validate_payload("topology-studio.schema.json", {**build_empty_state(), "agent_notes": kept["agent_notes"]})
    events = json.dumps([dict(row) for row in sched.storage.query_all("SELECT * FROM events")], default=str)
    assert NOTE not in events and "small steps" not in events

    assert client.put("/api/live/agent-notes/codex", json={"text": " "}).json()["agent_notes"] == {"claude_code": "Plan in small steps."}
    assert in_policies() == [False, False]


@pytest.mark.parametrize(("kind", "body", "status"), [
    ("other", {"text": "a"}, 404), ("codex", {}, 422), ("codex", {"text": 5}, 422), ("codex", {"text": "a" * (NOTE_LIMIT + 1)}, 422),
])
def test_a_note_that_is_refused(app, kind, body, status):
    client = TestClient(app, client=("127.0.0.1", 5000), headers={"Host": "127.0.0.1:8443", "Origin": "http://127.0.0.1:8443", "X-BSwat-Lang": "zh"})
    answer = client.put(f"/api/live/agent-notes/{kind}", json=body)
    assert answer.status_code == status and "agent_notes" not in client.get("/api/state").json()
    assert set(KINDS) >= {"claude_code", "codex", "agy", "dsh", "codebuddy", "opencode"}
