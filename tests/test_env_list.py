"""The operator's one list of environments (F96, F97): what is found is not kept, and removing one takes it off every canvas."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from ma_core.serve_routes import live_env_list, studio
from ma_core.terminal_launch import TerminalUnavailable
from tests.test_env_calls import AGENT, Side

ENV = {"id": "env-1", "kind": "env", "name": "bench", "env_type": "ssh", "host": "me@192.0.2.1", "base_prompt": ""}


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def side(tmp_path: Path):
    """The project `demo` and its agent on a canvas with two environments, and one of them on a second canvas too."""
    made = Side(tmp_path, "local")

    def set_up(state: dict) -> None:
        state["inventory"] = {
            "agents": [{"id": AGENT, "kind": "agent", "agent_id": AGENT, "name": "A", "provider": {"type": "codex"},
                        "connector": {"type": "local", "endpoint": f"desk://{AGENT}"}, "base_prompt": ""}],
            "projects": [{"id": "dir-demo", "kind": "project", "name": "Demo", "project_id": "demo", "base_prompt": ""}],
            "envs": [ENV, {**ENV, "id": "env-2", "name": "other"}],
        }
        lines = [{"id": f"l-{to}", "source": AGENT, "target": to, "direction": "bidirectional", "permission": how}
                 for to, how in (("dir-demo", "worktree-rw"), ("env-1", "exec"), ("env-2", "exec"))]
        cards = [{"entity_id": entity, "kind": kind, "x": 0, "y": 0}
                 for entity, kind in ((AGENT, "agent"), ("dir-demo", "project"), ("env-1", "env"), ("env-2", "env"))]
        state["canvases"] = [
            {"id": "one", "name": "Demo", "cards": cards, "edges": lines},
            {"id": "two", "name": "Bench", "cards": [{"entity_id": "env-1", "kind": "env", "x": 0, "y": 0}], "edges": []},
        ]

    made.store = made.app.state.studio_store
    made.store.mutate(set_up)
    live_env_list._publish_canvas_policies(made.store.get_state(), made.sched)
    yield made
    made.app.state.storage.close()


def _client(side: Side) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=side.app, client=("127.0.0.1", 1)), base_url="http://127.0.0.1:8443")


def _allowed(side: Side) -> list[str]:
    return [env["id"] for env in side.sched.get_topology_policy("demo")["agent_envs"].get(AGENT, [])]


@pytest.mark.anyio
async def test_removing_takes_it_off_every_canvas_and_the_right_to_it_at_once(side: Side) -> None:
    assert _allowed(side) == ["env-1", "env-2"]
    async with _client(side) as client:
        assert (await client.delete("/api/live/envs/env-1")).json() == {"removed": True}
        assert (await client.delete("/api/live/envs/env-1")).status_code == 404
    state = side.store.get_state()
    assert [env["id"] for env in state["inventory"]["envs"]] == ["env-2"]
    assert [[card["entity_id"] for card in canvas["cards"]] for canvas in state["canvases"]] == [[AGENT, "dir-demo", "env-2"], []]
    assert [edge["target"] for edge in state["canvases"][0]["edges"]] == ["dir-demo", "env-2"]
    assert _allowed(side) == ["env-2"]


@pytest.mark.anyio
async def test_it_stays_while_a_task_uses_it_or_waits_for_it(side: Side) -> None:
    ask = {"hold_id": "t1", "env_id": "env-1", "mode": "exclusive", "task_id": "t1", "lease_id": side.leases["t1"]}
    assert side.sched.acquire_env_lock(**ask, about={"op": "exec"})["granted"] and not side.lock("t2")
    async with _client(side) as client:
        refused = await client.delete("/api/live/envs/env-1", headers={"X-BSwat-Lang": "en"})
        assert refused.status_code == 409 and refused.json()["detail"]["tasks"] == ["t1", "t2"]
        assert "“Task t1”" in refused.json()["detail"]["message"]
        assert _allowed(side) == ["env-1", "env-2"]
        side.end_lease("t2")
        side.sched.release_env_lock(hold_id="t1", lease_id=side.leases["t1"])  # its command is over, the task is not
        assert (await client.delete("/api/live/envs/env-1")).json()["detail"]["tasks"] == ["t1"]
        side.end_lease("t1")
        assert (await client.delete("/api/live/envs/env-1")).status_code == 200


@pytest.mark.anyio
async def test_what_is_found_is_told_and_not_kept(side: Side, monkeypatch: pytest.MonkeyPatch) -> None:
    found = {"found": [{"env_type": "ssh", "name": "secret-lab", "credential_ref": "secret-lab", "host": "me@lab.invalid", "port": None}], "docker": "docker_off"}
    monkeypatch.setattr(live_env_list, "find_envs", lambda: found)
    revision = side.store.get_revision()
    async with _client(side) as client:
        assert (await client.get("/api/live/envs/found")).json() == found
    assert side.store.get_revision() == revision
    assert not [path for path in side.root.rglob("*") if path.is_file() and b"secret-lab" in path.read_bytes()]


@pytest.mark.anyio
async def test_a_terminal_uses_the_name_of_a_server_from_an_included_file(side: Side, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ssh = tmp_path / "home" / ".ssh"
    ssh.mkdir(parents=True)
    (ssh / "config").write_text("Include more\n", encoding="utf-8")
    (ssh / "more").write_text("Host lab\n  HostName 192.0.2.1\n  ProxyJump gate\n", encoding="utf-8")
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(tmp_path / "home"))
    side.store.mutate(lambda state: state["inventory"]["envs"][0].update(credential_ref="lab"))
    opened: list[list[str]] = []
    monkeypatch.setattr(studio, "terminal_argv", lambda argv, cwd: argv)
    monkeypatch.setattr(studio, "launch", opened.append)
    async with _client(side) as client:
        assert (await client.post("/api/envs/env-1/open-terminal")).json()["command"] == "ssh lab"
        assert opened == [["ssh", "lab"]]

        def none(*_: object) -> list[str]:
            raise TerminalUnavailable("no screen")

        monkeypatch.setattr(studio, "terminal_argv", none)
        refused = await client.post("/api/envs/env-1/open-terminal")
        assert refused.status_code == 409 and "no screen" in refused.json()["detail"] and "ssh lab" in refused.json()["detail"]
