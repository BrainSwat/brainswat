"""The example project (B201 ①): real work of prepared agents, and nothing left of it afterwards."""

from __future__ import annotations

import shlex
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn

import ma_worker.daemon as worker_daemon
from ma_core.config import BrokerConfig
from ma_core.example import Example
from ma_core.example_story import CHECK, PARTS, START, STORY
from ma_core.serve import create_unified_app
from ma_worker.adapters.base import ExecutionInvocation
from ma_worker.adapters.example_adapter import ExampleAdapter


def write(folder: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        (folder / name).write_text(text, encoding="utf-8")


def check(folder: Path) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-B", *shlex.split(CHECK["cmd"])[1:]]
    return subprocess.run(command, cwd=folder, capture_output=True, text=True, check=False)


def test_the_prepared_files_fail_and_pass_where_the_story_says_so(tmp_path):
    write(tmp_path, START)
    assert check(tmp_path).returncode == 0
    split, tip, both = PARTS
    write(tmp_path, split.first_try)
    failed = check(tmp_path)
    assert failed.returncode != 0 and "9999 != 10000" in failed.stderr
    for part in (split, tip, both):
        write(tmp_path, part.files)
        done = check(tmp_path)
        assert done.returncode == 0, done.stderr
    printed = subprocess.run([sys.executable, "-B", "main.py", "100", "3", "10"], cwd=tmp_path, capture_output=True, text=True, check=True)
    assert printed.stdout.split() == ["1:", "36.67", "2:", "36.67", "3:", "36.66"]
    for story in STORY.values():
        assert set(story["tasks"]) == {part.key for part in PARTS} and len(story["project"]) <= 60
        assert {*story["tasks"], "split_first"} == set(story["said"])


@pytest.mark.anyio
@pytest.mark.parametrize("lang", ["zh", "en"])
async def test_the_executor_is_wrong_once_and_knows_only_its_own_tasks(tmp_path, monkeypatch, lang):
    monkeypatch.setattr(ExampleAdapter, "PAUSE_SEC", 0)
    write(tmp_path, START)
    adapter, story = ExampleAdapter("example"), STORY[lang]

    async def round_of(handle):
        assert [event.kind async for event in adapter.stream_events(handle)][-1] == "finished"
        return await adapter.collect_summary(handle)

    def run(title: str) -> ExecutionInvocation:
        return ExecutionInvocation("t", 1, "l", tmp_path, tmp_path / "p", tmp_path / "s", tmp_path, title=title)

    handle = await adapter.start(run(story["tasks"]["split"][0]))
    assert (await round_of(handle)).summary == story["said"]["split_first"]
    assert "round(" in (tmp_path / "bill.py").read_text()
    assert (await round_of(await adapter.send_followup(handle, "it failed"))).summary == story["said"]["split"]
    assert (tmp_path / "bill.py").read_text() == PARTS[0].files["bill.py"]

    other = await round_of(await adapter.start(run("做点别的" if lang == "zh" else "Something else")))
    assert other.executor_status == "BLOCKED_NEEDS_DECISION" and other.summary == story["unknown"]
    assert adapter.current_load == 0


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.setattr(worker_daemon, "discover_host_tools", lambda **_: [])
    monkeypatch.setattr(ExampleAdapter, "PAUSE_SEC", 0.05)
    monkeypatch.setattr(Example, "PAUSE_SEC", 0.02)
    monkeypatch.setattr(Example, "IDLE_SEC", 0.2)
    monkeypatch.setenv("MA_DISABLE_MOCK", "1")  # as the application starts it
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    app = create_unified_app(BrokerConfig(data_dir=tmp_path / "data", port=port), auto_seed_project=False, start_local_worker=True)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error", timeout_graceful_shutdown=1))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=30, headers={"X-BSwat-Lang": "zh"}) as client:
        try:
            wait_for(lambda: server.started and client.get("/api/live/nodes").json()["nodes"])
            yield app, client
        finally:
            server.should_exit = True
            thread.join(timeout=20)
            app.state.storage.close()


def wait_for(done, seconds: float = 60):
    deadline = time.monotonic() + seconds
    while not (found := done()):
        assert time.monotonic() < deadline
        time.sleep(0.05)
    return found


def only_the_event_log_names(app, mark: str) -> None:
    """The log is never rewritten. The Worker's registration names its executors until it reports them again."""
    deadline = time.monotonic() + 20
    while (left := left_of(app, mark)) != {"events"}:
        assert time.monotonic() < deadline, left
        time.sleep(0.1)


def left_of(app, mark: str) -> set[str]:
    """Where the example is still named: tables of the database, the Studio state, paths."""
    storage, data = app.state.storage, app.state.scheduler.config.data_dir
    tables = [row["name"] for row in storage.query_all("SELECT name FROM sqlite_master WHERE type = 'table'")]
    found = {table for table in tables for row in storage.query_all(f"SELECT * FROM {table}") if mark in str(row)}
    if mark in (data / "studio_state.json").read_text(encoding="utf-8"):
        found.add("studio_state.json")
    return found | {str(path.relative_to(data)) for path in data.rglob("*") if mark in path.name}


@pytest.mark.slow
def test_a_batch_from_the_first_word_to_the_delivery_and_no_trace_of_it(server):
    app, client = server
    sched = app.state.scheduler

    def surroundings():
        state = client.get("/api/state").json()
        (node,) = client.get("/api/live/nodes").json()["nodes"]
        return {key: state[key] for key in ("inventory", "canvases", "project_canvas", "active_canvas_id")}, node["configured_executors"]

    before = surroundings()
    made = client.post("/api/live/example").json()
    project_id, mark = made["project_id"], made["project_id"].removeprefix("example-")
    assert client.post("/api/live/example").json() == made  # a second click goes to the same one

    def talk():
        return [m["text"] for m in sched.storage.query_all("SELECT text FROM brain_messages ORDER BY created_at, rowid")]

    story = STORY["zh"]
    wait_for(lambda: story["done"] in talk())
    assert talk() == [story["asked"], story["answer"], story["done"]]
    tasks = {row["task_id"].rpartition("-")[2]: row for row in sched.storage.query_all("SELECT * FROM tasks")}
    assert {key: row["status"] for key, row in tasks.items()} == dict.fromkeys(("split", "tip", "both"), "ACCEPTED")
    rounds = {key: sched.get_task_report(project_id=project_id, task_id=row["task_id"])["local_fix_rounds_used"] for key, row in tasks.items()}
    assert rounds == {"split": 1, "tip": 0, "both": 0}  # its check really failed once
    planner = f"example-planner-{mark}"
    assert sched.planner_away(planner, time.time() + 3600) is None

    client.post(f"/api/live/conversations/{made['conversation_id']}/messages", json={"text": "再加一个功能"}).raise_for_status()
    wait_for(lambda: talk()[-1] == story["canned"])
    assert sched.storage.query_one("SELECT COUNT(*) AS n FROM runs")["n"] == 1

    folder = Path(client.get(f"/api/live/projects/{project_id}/delivery").json()["details"]["path"])
    assert not (folder / "main.py").exists()
    client.post(f"/api/live/projects/{project_id}/integration/land-main", json={}).raise_for_status()
    wait_for((folder / "main.py").exists)

    client.post("/api/live/example/remove").raise_for_status()
    wait_for(lambda: client.get("/api/live/example").json() == {"project_id": None, "conversation_id": None, "removing": False})
    assert surroundings() == before
    only_the_event_log_names(app, mark)
    assert not sched.brain_awaiting


@pytest.mark.slow
def test_it_can_be_removed_in_the_middle_and_a_failed_one_leaves_nothing(server, monkeypatch):
    app, client = server
    mark = client.post("/api/live/example").json()["project_id"].removeprefix("example-")
    wait_for(lambda: app.state.storage.query_one("SELECT 1 FROM tasks WHERE status = 'RUNNING'"))
    client.post("/api/live/example/remove").raise_for_status()
    again = client.post("/api/live/example").json()["project_id"]  # waits until the first is gone
    assert again.removeprefix("example-") != mark
    only_the_event_log_names(app, mark)
    client.post("/api/live/example/remove").raise_for_status()
    wait_for(lambda: not client.get("/api/live/example").json()["removing"])

    monkeypatch.setattr(app.state.scheduler, "create_conversation", lambda **_: (_ for _ in ()).throw(ValueError("no")))
    failed = client.post("/api/live/example")
    assert failed.status_code == 500 and "no" in failed.json()["detail"]
    wait_for(lambda: app.state.storage.query_one("SELECT 1 FROM broker_meta WHERE key = 'example'") is None)
    assert client.get("/api/live/snapshot").json()["projects"] == []
    only_the_event_log_names(app, "example-")


def test_a_start_goes_on_with_it_and_takes_a_half_made_one_back(tmp_path, monkeypatch):
    app = create_unified_app(BrokerConfig(data_dir=tmp_path / "data"), auto_seed_project=False)
    example = Example(app.state.scheduler, app.state.studio_store, open_places=lambda *_: {}, import_job=lambda _: None,
                      delivering=lambda _: False, worker=lambda: None)
    ran: list[bool] = []
    monkeypatch.setattr(Example, "_run", lambda self: ran.append(self.record()["removing"]))
    example.start()
    assert not ran
    for made in (True, False):
        example._save({"made": made, "removing": False, "project_id": None})
        example.start()
    assert ran == [False, True]
    app.state.storage.close()
