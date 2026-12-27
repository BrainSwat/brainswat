"""F101: what the operator sees of a command on an environment, and what is never sent or stored for it."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

from ma_broker.scheduling import env_commands
from ma_core.env_commands import MAX_DESCRIPTION_CHARS, described
from ma_core.security import HIDDEN, hide_secrets
from ma_studio.compiler import compile_agent_prompt
from ma_worker import env_mcp, env_transfer
from ma_worker.env_lock import ENV_LOCK_CONTEXT_VAR, EnvLockClient
from ma_worker.env_step import EnvStep, read_command
from tests.helpers import sample_studio_state
from tests.test_env_calls import AGENT, ENV, Side, _worker

NODE = "desk"  # where the tasks run, and with them `ma-env` and its log
QUIET = f'"{sys.executable}" -c "import sys; sys.exit({{}})"'  # a command that ends with this code on every system


@pytest.fixture(autouse=True)
def _outside_a_task(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MA_AGENT_ID", raising=False)
    monkeypatch.delenv(ENV_LOCK_CONTEXT_VAR, raising=False)


class Desk(Side):
    """The server, and the `ma-env` of the tasks on the node that connects to the Env itself."""

    def __init__(self, tmp_path: Path) -> None:
        super().__init__(tmp_path, "local")
        self.set_policy(worker_node_id=NODE, work_dir=str(tmp_path / "work"))
        self.worktree = tmp_path / "tree"
        for folder in (self.worktree, tmp_path / "work"):
            folder.mkdir()
        self.worker_there = _worker(tmp_path / "worker", False)
        self.policy = self.worker_there.env_policy_path
        self.policy.parent.mkdir(parents=True, exist_ok=True)
        told = self.sched.get_worker_runtime_config(NODE)["env_policy"]
        self.policy.write_text(json.dumps({**told, "broker_url": "http://broker"}), encoding="utf-8")
        self.told: list[str] = []
        tell = self.sched._tell_pages
        self.sched._tell_pages = lambda signal, project_id, **more: (
            self.told.append(more["env_id"]) if signal == "env_use" else None, tell(signal, project_id, **more))

    async def tool(self, task: str, name: str = "exec_on_env", **args) -> dict:
        path = self.root / "ctx"
        self.client(task)  # writes the context file
        context = path / "env_locks" / f"{self.leases[task]}.json"
        server = env_mcp.create_env_mcp_server(self.policy, default_agent_id=AGENT, worktree=self.worktree, lock_context=context)
        return (await server.call_tool(name, {"env_id": "env-1", **args})).structured_content

    def run(self, task: str, code: int = 0, **args) -> dict:
        return asyncio.run(self.tool(task, **{"command": QUIET.format(code), **args}))

    def list(self) -> list[dict]:
        return self.sched.env_commands()["commands"]

    def stored(self) -> str:
        names = self.sched.storage.query_all("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")
        return json.dumps([self.sched.storage.query_all(f"SELECT * FROM {row['name']}") for row in names], default=str)


@pytest.fixture
def desk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    desk = Desk(tmp_path)
    make = EnvLockClient.__post_init__

    def in_process(client: EnvLockClient) -> None:
        import httpx

        make(client)
        client.transport = httpx.ASGITransport(app=desk.app)

    monkeypatch.setattr(EnvLockClient, "__post_init__", in_process)
    yield desk
    desk.sched.storage.close()


# --- what is said of a command, found where it runs ------------------------------------------------------------------


@pytest.mark.parametrize("command, only_looks, answers", [
    ("grep -rn 'a\\|b' src", True, True),
    ("cd /srv/app && /usr/bin/grep foo log.txt", True, True),
    ("tail -50 build.log 2>/dev/null", True, False),
    ("LC_ALL=C diff a b; git diff --quiet", True, True),
    ("test -f x && cat x", True, True),
    ("make 2>&1 | grep -i error", False, True),   # the code is that of grep
    ("grep foo a > found.txt", False, True),
    ("pytest -q && grep foo log", False, False),  # the code may be that of pytest
    ("set -o pipefail; make | grep foo", False, False),
    ("set -e\nmake\necho done", False, False),
    ("grep foo a; make", False, False),
    ("make", False, False),
    ("cat > run.sh <<EOF\ngrep x\nEOF", False, False),
    ("grep $(make) a", False, False),
    ("(grep foo a)", False, False),
    ("grep 'open", False, False),
    ("", False, False),
])
def test_only_what_is_plain_to_see_is_taken_for_a_search(command: str, only_looks: bool, answers: bool) -> None:
    assert read_command(command) == (only_looks, answers)


@pytest.mark.parametrize("command, result, state", [
    ("grep x f", {"ok": True, "exit_code": 0}, "ok"),
    ("grep x f", {"ok": False, "exit_code": 1}, "nothing"),
    ("grep x f", {"ok": False, "exit_code": 2}, "failed"),
    ("pytest", {"ok": False, "exit_code": 1}, "failed"),
    ("grep x f", {"ok": False, "error": "Command timed out after 30s"}, "failed"),
    ("make", {"ok": False, "ran": "no", "error": "x"}, "not_run"),
    ("make", {"ok": False, "ran": "maybe", "error": "x"}, "lost"),
])
def test_how_a_call_ended(command: str, result: dict, state: str) -> None:
    assert EnvStep("exec", "", command).ended(result)["state"] == state


@pytest.mark.parametrize("command", [
    "TOKEN={} python bench.py", "PGPASSWORD='{}' psql -h db", "tool --password {} --verbose", "mysql -uroot -p{} -e 'select 1'",
    "curl -u me:{} https://host/x", "git clone https://me:{}@host/x.git", "curl -H 'Authorization: Basic {}' https://host",
    "sshpass -p {} ssh host", 'echo \'{{"api_key": "{}"}}\'', "docker login -u me -p {} registry",
])
def test_a_password_is_hidden_by_its_place(command: str) -> None:
    shown = hide_secrets(command.format("hunter2"))
    assert "hunter2" not in shown and HIDDEN in shown


def test_what_is_no_password_stays() -> None:
    for command in ("ssh -p 22 host", "train --max-tokens 4096 --tokenizer path", "python -m pytest tests/api -q", "ls -la",
                    "mkdir -p build/out", "cp -p a b", "docker run -p 8080:80 web", "psql -p 5432 -U me"):
        assert hide_secrets(command) == command


def test_a_description_is_one_short_plain_line() -> None:
    assert described("  run\nthe \u202etests\x1b[31m  ") == "run the tests [31m"
    assert described("deploy with token=abc") == f"deploy with token={HIDDEN}"
    assert len(described("x" * 500)) == MAX_DESCRIPTION_CHARS
    assert described(None) == described({"a": 1}) == ""


# --- the way of a command ---------------------------------------------------------------------------------------------


def test_a_command_is_seen_from_its_begin_to_its_end(desk, monkeypatch) -> None:
    seen = []
    real = env_mcp.execute_on_env_from_worker

    def execute(*args, **kwargs):
        seen.extend(desk.list())
        return real(*args, **kwargs)

    monkeypatch.setattr(env_mcp, "execute_on_env_from_worker", execute)
    command = QUIET.format(3) + " --password hunter2"
    assert desk.run("t1", command=command, description="run the tests")["exit_code"] == 3
    (while_it_runs,), (after,) = seen, desk.list()
    assert (while_it_runs["state"], while_it_runs["description"], while_it_runs["ended_at"]) == ("running", "run the tests", None)
    assert {key: after[key] for key in ("env_id", "project_id", "task_id", "task_title", "agent_id", "op", "state", "exit_code")} == {
        "env_id": "env-1", "project_id": "demo", "task_id": "t1", "task_title": "Task t1", "agent_id": AGENT, "op": "exec",
        "state": "failed", "exit_code": 3,
    }
    assert after["asked_at"] <= after["began_at"] <= after["ended_at"] and after["stands"]
    assert desk.told == ["env-1", "env-1"], "the pages are told of the begin and the end, and of nothing between"
    assert "hunter2" not in desk.stored() and "sys.exit" not in desk.stored()


def test_who_waits_is_seen_and_leaves_without_a_failure(desk) -> None:
    assert desk.lock("t2", hold="others")
    assert desk.run("t1", wait_sec=0, description="build")["busy"]
    (waited, other) = desk.list()
    assert (waited["state"], waited["began_at"], waited["stands"]) == ("not_run", None, False)
    assert (other["op"], other["state"], other["alone"]) == (None, "running", True), "an older `ma-env` says who, not what"
    desk.sched.release_env_lock(hold_id="others", lease_id=desk.leases["t2"])
    assert [command["id"] for command in desk.list()] == [waited["id"]], "and leaves no trace"


def test_a_failure_stands_until_the_task_does_something_that_works(desk) -> None:
    def standing() -> list[str]:
        return [command["description"] for command in desk.list() if command["stands"]]

    desk.run("t1", 1, description="tests")
    desk.run("t1", command="echo hello", description="look")
    desk.run("t2", 0, description="another task")
    assert standing() == ["tests"], "looking at something makes nothing good, and neither does another task"
    desk.run("t1", 2, description="tests again")
    assert standing() == ["tests again"], "the last word of a task counts"
    desk.run("t1", 0, description="tests at last")
    assert standing() == []

    desk.run("t1", 1, description="build")
    desk.run("t1", command="cat no-such-file", description="read the log")
    assert standing() == ["read the log", "build"], "a file that is not there does not take the place of a build that failed"
    desk.run("t1", command="echo found", description="look elsewhere")
    assert standing() == ["build"]
    desk.run("t1", command="echo built", description="build")
    assert standing() == [], "the agent says that it is the same step"

    desk.run("t2", 1, description="broken")
    (command,) = [command for command in desk.list() if command["stands"]]
    before = len(desk.told)
    desk.sched.dismiss_env_command(command["id"])
    assert standing() == [] and len(desk.told) == before + 1
    assert command["id"] in [kept["id"] for kept in desk.list()], "it stays in the list"


def test_only_the_newest_are_kept_but_a_failure_that_stands_is(desk, monkeypatch) -> None:
    monkeypatch.setattr(env_commands, "KEPT", 3)
    sched, now = desk.sched, 1000.0

    def one(name: str, task: str, state: str) -> None:
        nonlocal now
        now += 1
        about = {"op": "exec", "description": name}
        with sched.storage.transaction() as conn:
            hold = {"hold_id": name, "env_id": "env-1", "task_id": task, "lease_id": "l", "agent_id": AGENT, "node_id": NODE}
            sched._ask_env_command_in_tx(conn, hold, about, now)
            sched._run_env_command_in_tx(conn, name, now)
            sched._end_env_command_in_tx(conn, name, "l", {"state": state, "exit_code": 0}, now)

    one("broken", "t2", "failed")
    for n in range(8):
        one(f"n{n}", "t1", "ok")
    kept = [row["hold_id"] for row in sched.storage.query_all("SELECT hold_id FROM env_commands ORDER BY seq")]
    assert kept[0] == "broken" and len(kept) <= 5 and kept[-1] == "n7"
    sched.reap_env_locks(now_ts=now + env_commands.KEPT_SEC + 1)
    assert not sched.storage.query_all("SELECT hold_id FROM env_commands"), "nothing for ever, also where nothing runs any more"


def test_nothing_runs_for_ever(desk) -> None:
    async def go() -> None:
        client = desk.client("t1")
        assert (await client.acquire("h1", "env-1", "shared", {"op": "exec", "description": "x"}))["granted"]
        desk.end_lease("t1")
        (command,) = desk.list()
        assert command["state"] == "lost" and command["ended_at"], "the lease is over, whether the watchdog came by or not"
        before = len(desk.told)
        assert desk.sched.reap_env_locks() == 1
        assert len(desk.told) == before + 1

    asyncio.run(go())
    (row,) = desk.sched.storage.query_all("SELECT state, ended_at FROM env_commands")
    assert row["state"] == "lost" and row["ended_at"]


def test_a_hold_given_up_too_early_still_learns_how_it_ended(desk) -> None:
    """The server was away for longer than a hold lasts, and the command went on meanwhile."""
    async def go() -> None:
        client = desk.client("t1")
        await client.acquire("h1", "env-1", "shared", {"op": "exec", "description": "x"})
        with desk.sched.storage.transaction() as conn:
            conn.execute("UPDATE env_locks SET expires_at = 0")
        desk.sched.reap_env_locks()
        assert desk.list()[0]["state"] == "lost"
        await client.release("h1", {"state": "ok", "exit_code": 0})

    asyncio.run(go())
    assert desk.list()[0]["state"] == "ok"


def test_another_tasks_command_cannot_be_ended_and_nonsense_is_not_believed(desk) -> None:
    async def go() -> None:
        mine, other = desk.client("t1"), desk.client("t2")
        await mine.acquire("h1", "env-1", "shared", {"op": "rm -rf", "description": ["x"]})
        await other.release("h1", {"state": "ok"})
        assert desk.list()[0]["state"] == "running"
        await mine.release("h1", {"state": "great", "exit_code": "0; drop", "files": True})

    asyncio.run(go())
    (command,) = desk.list()
    assert (command["op"], command["description"], command["state"], command["exit_code"], command["files"]) == (
        "exec", "", "lost", None, None)


def test_a_transfer_says_how_many_files_it_carries(desk, monkeypatch) -> None:
    for name in ("a", "b", "c"):
        (desk.worktree / "src").mkdir(exist_ok=True)
        (desk.worktree / "src" / name).write_text(name, encoding="utf-8")
    seen: list = []
    write = env_transfer.write_entries

    def slowly(*args, **kwargs):
        for _ in range(1000):
            if desk.list()[0]["files"] is not None:
                break
            env_transfer.time.sleep(0.01)
        seen.append((desk.list()[0]["op"], desk.list()[0]["state"], desk.list()[0]["files"]))
        return write(*args, **kwargs)

    monkeypatch.setattr(env_transfer, "write_entries", slowly)
    assert asyncio.run(desk.tool("t1", "sync_dir_to_env", local_dir="src", remote_dir="dst"))["ok"]
    assert seen == [("sync", "running", 3)]
    monkeypatch.setattr(env_transfer, "write_entries", write)
    assert asyncio.run(desk.tool("t1", "download_from_env", remote_path="dst", local_dir="back"))["ok"]
    assert [(c["op"], c["state"], c["files"]) for c in desk.list()] == [("download", "ok", 3), ("sync", "ok", 3)]
    assert not asyncio.run(desk.tool("t1", "download_from_env", remote_path="no such", local_dir="back"))["ok"]
    assert desk.list()[0]["state"] == "failed"


# --- its text, when the operator opens it ----------------------------------------------------------------------------


def _open(desk, command_id: str) -> dict:
    """Over the operator's route, with the real handler of the Worker on the node that ran it."""
    import httpx

    async def go() -> dict:
        async def work() -> None:
            while True:
                for diag in desk.handed_out(NODE):
                    if diag["kind"] == "read_env_command":
                        from ma_worker.diagnostics import DiagnosticResult

                        result = DiagnosticResult()
                        passed = await desk.worker_there._diag_read_env_command(diag, result)
                        desk.sched.record_diagnostic_result(diag_id=diag["diag_id"], reporting_node_id=NODE, result={
                            "status": "PASSED" if passed else "FAILED", "checks": result.checks})
                await asyncio.sleep(0.01)

        worker = asyncio.create_task(work())
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=desk.app, client=("127.0.0.1", 1)),
                                         base_url="http://127.0.0.1") as page:
                answer = await page.get(f"/api/live/env-commands/{command_id}/text")
            assert answer.headers["cache-control"] == "no-store"
            return answer.json()
        finally:
            worker.cancel()

    return asyncio.run(go())


def _able(desk, *capabilities: str) -> None:
    with desk.sched.storage.transaction() as conn:
        conn.execute("UPDATE worker_nodes SET registration_json = json_set(registration_json, '$.worker_capabilities', json(?))"
                     " WHERE node_id = ?", (json.dumps(capabilities), NODE))


def test_the_text_comes_from_the_computer_that_ran_it_and_is_not_kept(desk) -> None:
    command = QUIET.format(1) + " --password hunter2"
    desk.run("t1", command=command)
    (row,) = desk.list()
    assert "Update BrainSwat" in _open(desk, row["id"])["why"], "an older Worker does not know the question"
    _able(desk, "env.command_text")
    shown = _open(desk, row["id"])
    assert "sys.exit(1)" in shown["text"] and "hunter2" not in shown["text"] and shown["why"] == ""
    assert "sys.exit" not in desk.stored(), "it went through the server and was not kept"

    for log in (desk.policy.parent / "logs" / "env-commands").glob("*.jsonl"):
        log.unlink()
    assert "does not have it" in _open(desk, row["id"])["why"]
    with desk.sched.storage.transaction() as conn:
        conn.execute("UPDATE worker_nodes SET last_seen_at = 0 WHERE node_id = ?", (NODE,))
    assert "not connected" in _open(desk, row["id"])["why"]


def test_a_relayed_command_leaves_no_text_behind_once_it_is_over(desk) -> None:
    diag = desk.sched.queue_env_call(node_id="here", kind="exec_env", payload={"env": ENV, "command": "make secret-target"})
    (handed,) = desk.handed_out()
    desk.sched.end_lost_env_commands()
    assert "secret-target" in desk.stored(), "it is still on its way"
    desk.finish(handed)
    desk.sched.end_lost_env_commands()
    assert "secret-target" not in desk.stored()
    assert desk.sched.get_diagnostic(diag["diag_id"])["status"] == "PASSED"


def test_the_executor_is_asked_for_a_few_words() -> None:
    state = sample_studio_state()
    here = [card["entity_id"] for card in state["canvases"][0]["cards"] if card["kind"] == "agent"]
    texts = [str(compile_agent_prompt(state, agent_id)) for agent_id in here]
    asked = ["Give each `exec_on_env` a `description`" in text for text in texts]
    assert asked == ["Execution Environments" in text for text in texts] and any(asked)
