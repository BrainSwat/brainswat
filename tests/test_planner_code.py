"""B212: a planner's model starts only with the code there; what it was asked waits for the code, not the other way round."""

import asyncio
import threading
import time

import httpx
import pytest

from helpers import sample_project_cfg
from ma_broker.scheduling import planner_code, source_branches
from ma_broker.scheduling.brain_turns import BRAIN_TURN_LEASE_GRACE_SEC, BRAIN_TURN_TIMEOUT_SEC
from ma_broker.scheduling.common import StateConflictError
from ma_git.transfer import TransferError
from ma_worker import daemon, diagnostics
from ma_worker.code_transfers import CodeTransfers, CodeWait
from ma_worker.diagnostics import DiagnosticResult
from ma_worker.discovery import WORKER_CAPABILITIES
from test_brain_code_copy import Rig as Copies
from test_brain_code_copy import git
from test_b103_brain_review import scheduler  # noqa: F401

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


class Rig(Copies):
    """With a line that the test opens, breaks and watches."""

    def __init__(self, sched, tmp_path, monkeypatch):
        super().__init__(sched, tmp_path, monkeypatch)
        self.line, self.broken, self.begun = threading.Event(), None, []
        fetch = self.worker.workspace.manager.ensure_base_repo

        def bring(project_id, *args, watch, **kwargs):
            self.begun.append((project_id, watch))
            watch.report(step="receive", percent=1, bytes=1000, rate=100)
            while not self.line.wait(0.01):
                if watch.cancelled.is_set():
                    raise TransferError("cancelled", "It was stopped")
            if self.broken:
                raise self.broken
            return fetch(project_id, *args, watch=watch, **kwargs)

        monkeypatch.setattr(self.worker.workspace.manager, "ensure_base_repo", bring)
        monkeypatch.setattr(diagnostics, "CODE_PROGRESS_INTERVAL_SEC", 0.01)

    def ask(self, text="hello", conversation=None, project_id="demo"):
        conversation = conversation or self.sched.create_conversation(project_id=project_id, brain_id="planner")["conversation_id"]
        self.sched.post_conversation_message(conversation, text)
        return conversation

    def next(self):
        return next(iter(self.sched.schedule_brain_turns()), {}).get("diag_id")

    def work(self, diag_id):
        """The Worker's side of a diagnostic, its result sent to the Broker at the end."""
        async def run():
            diag = self.sched.get_diagnostic(diag_id)
            for item in diag["payload"].get("code") or []:
                item["git_remote_path"] = f"/{item['project_id']}.git"
            result = DiagnosticResult()
            handler = self.worker._diag_brain_turn if diag["kind"] == "brain_turn" else self.worker._diag_fetch_code
            passed = await handler(
                {"diag_id": diag_id, "agent_id": "planner", "kind": diag["kind"], "payload": diag["payload"]}, result,
            )
            self.sched.record_diagnostic_result(
                diag_id=diag_id, result={"status": "PASSED" if passed else "FAILED", "checks": result.checks, **result.extra},
            )
        return asyncio.create_task(run())

    async def until(self, condition):
        async with asyncio.timeout(10):
            while not (found := condition()):
                await asyncio.sleep(0.005)
        return found

    def listed(self):
        return [one for one in self.sched.activities.view() if one["kind"] == "planner_code"]

    def brain(self):
        return self.sched.storage.query_one("SELECT * FROM brains WHERE brain_id = 'planner'")

    def seqs(self, diag_id):
        return self.payload(diag_id)["event_seqs"]


@pytest.fixture
def rig(scheduler, tmp_path, monkeypatch):  # noqa: F811
    scheduler.register_project(sample_project_cfg("other"))
    scheduler.set_topology_policy("demo", {"brain_dispatch": {"planner": ["local-mock-1"]}})
    rig = Rig(scheduler, tmp_path, monkeypatch)
    rig.finish(rig.start())  # it looked around when it was switched on
    with scheduler.storage.transaction() as conn:  # and has both projects, whose code nobody fetched ahead
        conn.execute("""UPDATE brains SET project_ids_json = '["demo", "other"]' WHERE brain_id = 'planner'""")
        conn.execute("DELETE FROM node_diagnostics WHERE kind = 'fetch_code'")
    for one in ("demo", "other"):
        rig.advance({"app.py": f"{one}\n"}, one)
    return rig


async def test_the_model_starts_when_the_code_is_there_and_has_its_whole_time(rig):
    rig.ask()
    diag_id = rig.next()
    with rig.sched.storage.transaction() as conn:
        conn.execute("UPDATE brains SET lease_expires_at = ? WHERE brain_id = 'planner'", (time.time() + 5,))
    turn = rig.work(diag_id)
    (now,) = await rig.until(lambda: [one for one in rig.listed() if one["percent"] == 1])
    assert now["id"] == f"turn:{diag_id}:demo" and now["key"] == "planner_code:planner:demo" and now["state"] == "running"
    assert (now["from"], now["to"], now["agent_id"], now["bytes"], now["rate"]) == ("server", "brain-node", "planner", 1000, 100)
    assert rig.brain()["lease_expires_at"] > time.time() + BRAIN_TURN_TIMEOUT_SEC + BRAIN_TURN_LEASE_GRACE_SEC - 5
    assert not rig.ran
    rig.line.set()
    await turn
    (ran,) = rig.ran
    assert rig.copy().as_posix() in ran.prompt and ran.payload["timeout_sec"] >= BRAIN_TURN_TIMEOUT_SEC - 5
    assert [one["state"] for one in rig.listed()] == ["done"] and rig.brain()["driver_state"] == "IDLE"


async def test_code_that_is_there_is_no_transfer(rig):
    rig.line.set()
    conversation = rig.ask()
    await rig.work(rig.next())
    rig.ask(conversation=conversation)
    diag_id = rig.next()
    await rig.work(diag_id)
    assert len(rig.begun) == 1 and "transfers" not in rig.payload(diag_id) and len(rig.ran) == 2


async def test_a_stop_while_it_waits_ends_the_download_and_starts_nothing(rig):
    conversation = rig.ask()
    diag_id = rig.next()
    with rig.sched.storage.transaction() as conn:
        conn.execute("UPDATE node_diagnostics SET status = 'RUNNING' WHERE diag_id = ?", (diag_id,))
    turn = rig.work(diag_id)
    (now,) = await rig.until(rig.listed)
    rig.sched.activities.cancel(now["id"])
    assert rig.sched.stopped_turns("brain-node") == [diag_id]
    rig.worker._turn_stops[diag_id].set()  # what its next poll does
    await turn
    await rig.until(lambda: rig.begun[0][1].cancelled.is_set())
    assert not rig.ran and not rig.copy().exists() and rig.next() is None
    assert [one["state"] for one in rig.listed()] == ["cancelled"]
    rig.line.set()
    rig.ask("again", conversation)
    await rig.work(rig.next())
    assert len(rig.ran) == 1 and rig.copy().is_dir()


async def test_the_page_is_told_that_a_stopped_answer_ended_its_download(rig):
    told = []
    rig.sched.activities.tell(asyncio.get_running_loop(), told.append)
    conversation = rig.ask()
    diag_id = rig.next()
    with rig.sched.storage.transaction() as conn:
        conn.execute("UPDATE node_diagnostics SET status = 'RUNNING' WHERE diag_id = ?", (diag_id,))
    turn = rig.work(diag_id)
    await rig.until(rig.listed)
    rig.sched.stop_conversation_turn(conversation)
    rig.worker._turn_stops[diag_id].set()
    await turn
    await asyncio.sleep(0)
    assert (told[-1]["id"], told[-1]["state"]) == (f"turn:{diag_id}:demo", "cancelled")


async def test_a_stop_of_the_answer_ends_the_fetch_ahead_too(rig):
    rig.sched._code_came_in("demo")
    ahead = rig.sched.storage.query_one("SELECT diag_id FROM node_diagnostics WHERE kind = 'fetch_code'")["diag_id"]
    conversation = rig.ask()
    diag_id = rig.next()
    with rig.sched.storage.transaction() as conn:
        conn.execute("UPDATE node_diagnostics SET status = 'RUNNING' WHERE diag_id IN (?, ?)", (ahead, diag_id))
    work = [rig.work(ahead), rig.work(diag_id)]
    await rig.until(lambda: "transfers" in rig.payload(diag_id))
    assert rig.sched.stop_conversation_turn(conversation)["state"] == "stopping"
    assert set(rig.sched.stopped_turns("brain-node")) == {ahead, diag_id}
    for one in (ahead, diag_id):
        rig.worker._turn_stops[one].set()
    await asyncio.gather(*work)
    await rig.until(lambda: rig.begun[0][1].cancelled.is_set())
    assert len(rig.begun) == 1 and [one["state"] for one in rig.listed()] == ["cancelled"] and rig.next() is None


async def test_a_download_that_failed_is_no_failure_of_the_planner_and_loses_no_message(rig):
    rig.broken = TransferError("stalled", "No new data came")
    rig.line.set()
    first = rig.ask("about demo")
    diag_id = rig.next()
    asked = rig.seqs(diag_id)
    await rig.work(diag_id)
    brain = rig.brain()
    assert not rig.ran and (brain["driver_state"], brain["turn_failures"]) == ("IDLE", 0)
    assert "message is kept" in brain["driver_detail"] and "no new data" in brain["driver_detail"]
    view = rig.sched.code_wait_view("planner", first)
    assert view["state"] == "failed" and view["error"]["code"] == "stalled"
    (failed,) = rig.listed()
    assert failed["id"] == view["activity"] and failed["state"] == "failed" and failed["can_retry"]
    assert rig.next() is None  # nothing is tried again by itself

    # The planner's other project is answered meanwhile.
    rig.broken = None
    rig.ask("about other", project_id="other")
    other = rig.next()
    assert not set(rig.seqs(other)) & set(asked)
    await rig.work(other)
    assert len(rig.ran) == 1 and "about demo" not in rig.ran[0].prompt and rig.next() is None

    again = rig.sched.activities.retry(failed["id"])
    assert again["state"] == "running" and rig.sched.code_wait_view("planner", first)["state"] == "coming"
    await rig.work(again["id"].removeprefix("diag:"))
    diag_id = rig.next()
    assert rig.seqs(diag_id) == asked and rig.sched.code_wait_view("planner", first) is None
    await rig.work(diag_id)
    assert "about demo" in rig.ran[1].prompt and rig.next() is None
    assert rig.brain()["code_holds_json"] is None


async def test_nothing_waits_for_the_code_of_a_deleted_project(rig):
    rig.broken = TransferError("stalled", "No new data came")
    rig.line.set()
    rig.ask("about demo")
    await rig.work(rig.next())
    again = rig.sched.activities.retry(rig.listed()[0]["id"])
    await rig.work(again["id"].removeprefix("diag:"))
    with rig.sched.storage.transaction() as conn:
        rig.sched._delete_project_rows(conn, "demo")
    assert rig.brain()["code_holds_json"] is None and not [one for one in rig.listed() if one["id"] == again["id"]]


async def test_the_next_message_of_the_conversation_takes_the_waiting_one_along(rig):
    rig.broken = TransferError("lost", "Connection reset")
    rig.line.set()
    conversation = rig.ask("first")
    diag_id = rig.next()
    asked = rig.seqs(diag_id)
    await rig.work(diag_id)
    rig.broken = None
    rig.ask("second", conversation)
    diag_id = rig.next()
    assert rig.seqs(diag_id)[: len(asked)] == asked and len(rig.seqs(diag_id)) == len(asked) + 1
    # The model fails now: that is a failure like any other, and both messages are tried again.
    rig.sched.record_diagnostic_result(diag_id=diag_id, result={"status": "FAILED", "turn_state": "FAILED", "turn_detail": "x"})
    assert rig.brain()["turn_failures"] == 1 and rig.next() is None
    (turn,) = rig.sched.schedule_brain_turns(now_ts=time.time() + 100)
    assert rig.seqs(turn["diag_id"])[: len(asked)] == asked and len(rig.seqs(turn["diag_id"])) == len(asked) + 1


async def test_what_is_asked_while_the_first_code_is_imported_waits_for_it(rig):
    with rig.sched.storage.transaction() as conn:
        conn.execute("UPDATE projects SET integration_commit = NULL WHERE project_id = 'demo'")
    handle = rig.sched.activities.begin("import:demo", "import:demo", "import", subject="demo")
    conversation = rig.ask()
    assert rig.next() is None
    view = rig.sched.code_wait_view("planner", conversation)
    assert (view["state"], view["activity"]) == ("importing", "import:demo")
    rig.sched.activities.end(handle, "failed", {"code": "lost", "message": "x"})
    view = rig.sched.conversation_feed(conversation)["state"]["brain"]["code"]
    assert (view["state"], view["error"]) == ("failed", {"code": "lost", "message": "x"})
    rig.ask("other", project_id="other")
    assert (other := rig.next()) and rig.payload(other)["code"][0]["project_id"] == "other"
    rig.finish(other)
    rig.advance({"app.py": "one\n"})
    rig.sched._broadcast_events([{"event_type": "project.imported", "project_id": "demo"}])
    diag_id = rig.next()
    assert rig.payload(diag_id)["code"][0]["project_id"] == "demo" and rig.brain()["turn_failures"] == 0


async def test_another_planner_gets_what_waited(rig):
    rig.broken = TransferError("lost", "Connection reset")
    rig.line.set()
    conversation = rig.ask("about demo")
    await rig.work(rig.next())
    rig.sched.create_brain("second", "Second", ["demo"])
    rig.sched.update_conversation(conversation, brain_id="second")
    assert rig.brain()["code_holds_json"] is None and rig.sched.code_wait_view("planner", conversation) is None
    (message,) = [one for one in rig.sched.list_events_since(project_id="demo") if one["event_type"] == "brain.message"
                  and one["payload"]["target_brain_id"] == "second"]
    assert rig.sched.storage.query_one(
        "SELECT text, brain_id FROM brain_messages WHERE message_id = ?", (message["payload"]["message_id"],),
    ) == {"text": "about demo", "brain_id": "second"}


async def test_how_a_turn_ended_is_told_once_the_line_is_back(rig, monkeypatch):
    waited, sent = [], []

    async def sleep(seconds):
        waited.append(seconds)

    async def post(client, path, body, **kwargs):
        if len(waited) < 20:
            raise httpx.ConnectError("the line is down")
        sent.append(path)
        return httpx.Response(200, request=httpx.Request("POST", "http://broker"))

    monkeypatch.setattr(daemon, "sleep", sleep)
    monkeypatch.setattr(rig.worker, "_post_signed", post)
    assert await rig.worker._upload_diagnostic_result("d1", {}) is False and waited == [1, 2]  # somebody waits for it
    waited.clear()
    assert await rig.worker._upload_diagnostic_result("d1", {}, patient=True) and sent == ["/api/v1/worker/diagnostics/d1/result"]
    assert 240 < sum(waited) < 300


async def test_an_older_worker_is_asked_as_before(rig):
    old = [name for name in WORKER_CAPABILITIES if name != planner_code.CODE_TRANSFER_CAPABILITY]
    diag_id = rig.start(capabilities=old)
    assert "code_wait" not in rig.payload(diag_id)
    rig.sched._code_came_in("demo")
    assert not rig.sched.storage.query_all("SELECT 1 FROM node_diagnostics WHERE kind = 'fetch_code'")
    lease = rig.brain()["lease_expires_at"]
    rig.sched.record_diagnostic_progress(diag_id=diag_id, progress={"code_ready": {}})
    assert rig.brain()["lease_expires_at"] == lease


async def test_code_is_fetched_ahead_and_only_real_work_is_listed(rig):
    def ahead():
        return rig.sched.storage.query_all("SELECT diag_id, status FROM node_diagnostics WHERE kind = 'fetch_code'")

    rig.sched._code_came_in("demo")
    rig.sched._code_came_in("demo")  # one is enough
    ((diag),) = ahead()
    assert rig.listed() == []
    work = rig.work(diag["diag_id"])
    (now,) = await rig.until(rig.listed)
    assert now["id"] == f"diag:{diag['diag_id']}" and now["key"] == "planner_code:planner:demo"
    # A turn that comes meanwhile waits for the same git.
    rig.ask()
    turn = rig.work(rig.next())
    await rig.until(lambda: rig.listed()[0]["id"].startswith("turn:"))
    rig.line.set()
    await work
    await turn
    assert len(rig.begun) == 1 and len(rig.ran) == 1
    assert [one["state"] for one in rig.listed()] == ["done"]

    rig.sched.sync_brain_projects({"planner": ["demo"]})
    rig.sched.sync_brain_projects({"planner": ["demo", "other"]})
    assert len(ahead()) == 2


async def test_another_branch_is_fetched_ahead_too(rig, tmp_path):
    mine, was = tmp_path / "mine", rig.sched.get_project("demo")["integration_commit"]
    git(tmp_path, "clone", "-q", "-b", "agent/integration", str(rig.sched.config.bare_repos_dir / "demo.git"), str(mine))
    git(mine, "checkout", "-q", "-b", "main")
    git(mine, "checkout", "-q", "-b", "release")
    git(mine, "commit", "-q", "--allow-empty", "-m", "release")
    with rig.sched.storage.transaction() as conn:
        conn.execute("INSERT OR REPLACE INTO project_sources (project_id, kind, path, is_git, \"commit\", recorded_at)"
                     " VALUES ('demo', 'local_dir', ?, 1, ?, '2026')", (str(mine), was))
    await rig.sched.change_places("demo", {"change": "branch", "source_id": "main", "branch": "release"})
    row = rig.sched.storage.query_one("SELECT payload_json FROM node_diagnostics WHERE kind = 'fetch_code'")
    now = rig.sched.get_project("demo")["integration_commit"]
    assert now != was and rig.sched.storage.loads(row["payload_json"])["code"][0]["integration_commit"] == now


async def test_a_branch_that_is_asked_for_in_a_turn_comes_to_the_planners_own_computer(rig, tmp_path):
    mine = tmp_path / "mine"
    git(tmp_path, "clone", "-q", "-b", "agent/integration", str(rig.sched.config.bare_repos_dir / "demo.git"), str(mine))
    git(mine, "checkout", "-q", "-b", "main")
    git(mine, "checkout", "-q", "-b", "feature/x")
    git(mine, "commit", "-q", "--allow-empty", "-m", "theirs")
    tip = git(mine, "rev-parse", "HEAD").strip()
    with rig.sched.storage.transaction() as conn:
        conn.execute("INSERT OR REPLACE INTO project_sources (project_id, kind, path, is_git, \"commit\", recorded_at)"
                     " VALUES ('demo', 'local_dir', ?, 1, NULL, '2026')", (str(mine),))
    rig.ask()
    turn = rig.next()
    rig.line.set()

    # Until the Worker says that the turn has the project's code, its prompt names no repository to read in.
    assert "is not on this machine" in (await rig.sched.bring_source_branch("demo", "feature/x", brain_id="planner"))["read"]
    with rig.sched.storage.transaction() as conn:
        conn.execute("UPDATE node_diagnostics SET payload_json = json_set(payload_json, '$.code_ready.demo', 'x') WHERE diag_id = ?", (turn,))

    def fetch():
        return rig.sched.storage.query_one("SELECT diag_id FROM node_diagnostics WHERE kind = 'fetch_code' AND finished_at IS NULL")

    bringing = asyncio.create_task(rig.sched.bring_source_branch("demo", "feature/x", brain_id="planner"))
    await rig.work((await rig.until(fetch))["diag_id"])
    here = await bringing
    assert here["commit"] == tip and f"`show {tip[:12]}:<path>`" in here["read"] and "on your computer" in here["read"]
    git(rig.worker.workspace.manager.repos_dir / "demo", "cat-file", "-e", tip)
    with rig.sched.storage.transaction() as conn:
        conn.execute("UPDATE brains SET turn_executor = 'agy' WHERE brain_id = 'planner'")
    assert "no terminal" in (await rig.sched.bring_source_branch("demo", "feature/x", brain_id="planner"))["read"]


async def test_a_branch_that_took_longer_than_the_call_starts_the_planner_when_it_is_there(rig, tmp_path, monkeypatch):
    mine = tmp_path / "mine"
    git(tmp_path, "clone", "-q", "-b", "agent/integration", str(rig.sched.config.bare_repos_dir / "demo.git"), str(mine))
    git(mine, "branch", "feature/x")
    with rig.sched.storage.transaction() as conn:
        conn.execute("INSERT OR REPLACE INTO project_sources (project_id, kind, path, is_git, \"commit\", recorded_at)"
                     " VALUES ('demo', 'local_dir', ?, 1, NULL, '2026')", (str(mine),))
    monkeypatch.setattr(source_branches, "BRING_WAIT_SEC", 0)
    assert rig.next() is None
    assert (await rig.sched.bring_source_branch("demo", "feature/x", brain_id="planner"))["state"] == "running"
    turn = await rig.until(rig.next)
    assert "Branch 'feature/x' is here" in rig.payload(turn)["prompt"]


async def test_a_fetch_ahead_that_nobody_reports_ends_and_can_be_done_again(rig):
    rig.sched._code_came_in("demo")  # it had begun already, unseen
    id = rig.sched.fetch_planner_code("planner", "demo")
    assert len(rig.sched.storage.query_all("SELECT 1 FROM node_diagnostics WHERE kind = 'fetch_code'")) == 1
    rig.sched.reap_code_fetches()
    assert rig.listed()[0]["state"] == "running"
    rig.sched.reap_code_fetches(now_ts=time.time() + planner_code.FETCH_SILENCE_SEC + 10)
    (ended,) = rig.listed()
    assert ended["id"] == id and ended["state"] == "failed" and ended["error"]["code"] == "interrupted"
    again = rig.sched.activities.retry(id)
    assert rig.sched.activities.cancel(again["id"])["state"] == "cancelled"
    with pytest.raises(StateConflictError):
        rig.sched.activities.cancel(again["id"])


async def test_a_worker_cannot_report_what_the_turn_is_not_about(rig):
    rig.ask()
    diag_id = rig.next()
    for said in ({"other": {"step": "receive"}}, {"demo": {"step": "dance"}}, {"demo": "x"}, []):
        with pytest.raises(ValueError):
            rig.sched.record_diagnostic_progress(diag_id=diag_id, progress={"transfer": said})
    with pytest.raises(PermissionError):
        rig.sched.record_diagnostic_progress(
            diag_id=diag_id, progress={"transfer": {"demo": {"step": "connect"}}}, reporting_node_id="somebody")
    rig.finish(diag_id)
    with pytest.raises(StateConflictError):
        rig.sched.record_diagnostic_progress(diag_id=diag_id, progress={"transfer": {"demo": {"step": "connect"}}})


async def test_one_git_for_all_who_wait_and_none_for_nobody():
    begun, go_on, here = [], threading.Event(), threading.Event()

    def fetch(project_id, remote_path, watch):
        begun.append(watch)
        watch.report(step="receive", percent=len(begun))
        while not go_on.wait(0.005):
            if watch.cancelled.is_set():
                raise TransferError("cancelled", "It was stopped")
        here.set()

    transfers = CodeTransfers(fetch)
    waits = [CodeWait() for _ in range(3)]

    def bring(wait, **more):
        return asyncio.create_task(transfers.bring("demo", "/x", there=here.is_set, wait=wait, **more))

    first, second = bring(waits[0]), bring(waits[1])
    async with asyncio.timeout(10):
        while not all(wait.projects.get("demo", {}).get("percent") for wait in waits[:2]):
            await asyncio.sleep(0.005)
        assert len(begun) == 1
        first.cancel()
        await asyncio.wait({first})
        assert not begun[0].cancelled.is_set()
        second.cancel()
        await asyncio.wait({second})
        assert begun[0].cancelled.is_set()
        third = bring(waits[2])  # it does not join the one that is ending
        while len(begun) < 2:
            await asyncio.sleep(0.005)
        go_on.set()
        await third
    assert waits[2].projects["demo"]["percent"] == 2
