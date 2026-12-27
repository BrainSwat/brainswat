"""F100: a planner sees and uses the other branches of a project's source; B216: a run never works on another branch than
the integration branch. Real repositories throughout; the "remote" is a local bare one."""

from __future__ import annotations

import asyncio
import subprocess

import pytest

from helpers import make_report, mock_executor, sample_task
from ma_brain.mcp_server import BrokerBrainClient, create_mcp_server
from ma_broker.scheduler import BrokerScheduler, PolicyViolationError, StateConflictError
from ma_broker.scheduling import source_branches
from ma_broker.scheduling.common import BRANCH_CAPABILITY, pin_branch
from ma_broker.scheduling.source_places import PlaceError
from ma_broker.storage import BrokerStorage
from ma_core.config import utc_now_iso
from ma_core.messages import text
from ma_git import compose
from ma_git.worktree_manager import WorktreeManager
from test_open_places import commit, fingerprint, repository, write
from test_project_import import git
from test_source_sync import (  # noqa: F401  (fixtures)
    PID, anyio_backend, bare, bgit, broker, integration, items, open_project, opened, places, task,
)
from test_task_undo import WHO

pytestmark = pytest.mark.anyio


@pytest.fixture
def repo(tmp_path):
    """`main`, `feature/x` (two commits on from the first, one behind main) and `old`, checked out on `main`."""
    repo = repository(tmp_path / "shop", {"a.txt": "one\ntwo\nthree\n", "b.txt": "b\n"})
    git(repo, "branch", "old")
    git(repo, "checkout", "-q", "-b", "feature/x")
    write(repo, {"new.txt": "new\n"})
    commit(repo, "feature one")
    write(repo, {"a.txt": "one\nTWO\nthree\n"})
    commit(repo, "feature two")
    git(repo, "checkout", "-q", "main")
    write(repo, {"later.txt": "later\n"})
    commit(repo, "main goes on")
    return repo


async def opened_from(client, folder):
    job = await open_project(client, [{"place": str(folder)}])
    assert job["status"] == "DONE", job


def pins(sched) -> list[str]:
    return bgit(sched, "for-each-ref", "--format=%(objectname)", f"refs/heads/agent/{PID}/_branch/").split()


async def test_a_run_refuses_a_branch_that_it_would_not_work_on(broker, repo):  # noqa: F811
    app, client, sched = broker
    await opened_from(client, repo)
    with pytest.raises(PolicyViolationError) as refused:
        sched.create_or_update_run(project_id=PID, goal="g", base_branch="feature/x")
    assert all(word in str(refused.value) for word in ("feature/x", "agent/integration", "list_branches", "from_branch"))
    assert sched.storage.query_all("SELECT * FROM runs") == []
    for own in (None, "agent/integration", "refs/heads/agent/integration"):
        run = sched.create_or_update_run(project_id=PID, goal="g", base_branch=own)
        assert sched.get_run(run["run_id"])["base_branch"] == "agent/integration"
        with pytest.raises(PolicyViolationError):
            sched.create_or_update_run(project_id=PID, goal="g", run_id=run["run_id"], base_branch="main")


# ------------------------------------------------------------------ the list, and fetching one


async def test_the_other_branches_of_a_folder_are_listed_and_only_the_one_asked_for_is_fetched(broker, repo):  # noqa: F811
    app, client, sched = broker
    tip = git(repo, "rev-parse", "feature/x")
    git(repo, "update-ref", "refs/remotes/origin/theirs", "old")  # what this clone knows of its own remote
    git(repo, "update-ref", "refs/remotes/origin/main", "main")
    await opened_from(client, repo)
    before = fingerprint(repo)

    listed = await asyncio.to_thread(sched.list_source_branches, PID)
    assert listed["works_on"] == ["main"] and "notes" not in listed
    found = {one["name"]: one for one in listed["branches"]}
    assert set(found) == {"feature/x", "old", "origin/theirs"}
    assert (found["feature/x"]["ahead"], found["feature/x"]["behind"], found["feature/x"]["commit"]) == (2, 1, tip[:12])
    assert (found["old"]["ahead"], found["old"]["behind"]) == (0, 1) and found["old"]["date"]
    assert [one["name"] for one in (await asyncio.to_thread(sched.list_source_branches, PID, "FEAT"))["branches"]] == ["feature/x"]
    assert not bgit(sched, "for-each-ref", "refs/heads/agent/shop/_branch/") and "brought" not in found["feature/x"]

    here = await sched.bring_source_branch(PID, "feature/x")
    assert (here["state"], here["commit"], here["commits"], here["files"], here["behind"]) == ("here", tip, 2, 2, 1)
    assert sorted(here["some_files"]) == ["a.txt", "new.txt"] and pins(sched) == [tip]
    assert pin_branch(PID, tip) in here["read"] and f"git show {tip[:12]}:<path>" in here["read"]
    assert {one["name"]: one.get("brought") for one in (await asyncio.to_thread(sched.list_source_branches, PID))["branches"]}["feature/x"] == "yes"
    assert (await sched.bring_source_branch(PID, "origin/theirs"))["commit"] == git(repo, "rev-parse", "old")
    assert fingerprint(repo) == before  # nothing of the user's repository has changed

    git(repo, "checkout", "-q", "feature/x")
    write(repo, {"more.txt": "more\n"})
    newer = commit(repo, "feature three")
    assert (await asyncio.to_thread(sched.list_source_branches, PID, "feature"))["branches"][0]["brought"] == "an older state"
    assert (await sched.bring_source_branch(PID, "feature/x"))["commit"] == newer
    assert set(pins(sched)) == {newer, git(repo, "rev-parse", "old")}  # what nothing needs any more is gone


async def test_what_cannot_be_fetched_is_said(broker, repo, tmp_path):  # noqa: F811
    app, client, sched = broker
    await opened_from(client, repo)
    for name, word in (("main", "works on already"), ("no such name", "not a branch name")):
        with pytest.raises(PolicyViolationError, match=word):
            await sched.bring_source_branch(PID, name)
    with pytest.raises(StateConflictError, match="no branch called gone"):
        await sched.bring_source_branch(PID, "gone")
    (failed,) = [one for one in sched.activities.view() if one["kind"] == "branch"]
    assert (failed["state"], failed["subject"], failed["project_id"], failed["from"]) == ("failed", "gone", PID, "folder")

    git(repo, "branch", "gone")
    again = sched.activities.retry(failed["id"])
    await asyncio.wait(set(sched._branch_fetches.values()))
    assert sched.activities.get(again["id"])["state"] == "done" and again["key"] == failed["key"]


async def test_a_plain_folder_says_that_it_has_no_branches(broker, tmp_path):  # noqa: F811
    app, client, sched = broker
    folder = tmp_path / "plain"
    write(folder, {"a.txt": "a\n"})
    await opened_from(client, folder)
    assert (await asyncio.to_thread(sched.list_source_branches, PID)) == {"works_on": [], "branches": [], "notes": ["a plain folder has no branches"]}
    with pytest.raises(PolicyViolationError, match="a plain folder has no branches"):
        await sched.bring_source_branch(PID, "main")


async def test_a_fetch_is_stopped_and_one_that_outlives_the_call_wakes_the_planner(broker, repo, monkeypatch):  # noqa: F811
    app, client, sched = broker
    await opened_from(client, repo)
    going = asyncio.Event()
    loop = asyncio.get_running_loop()

    def slow(*_, watch, **__):
        loop.call_soon_threadsafe(going.set)
        assert watch.cancelled.wait(10)
        raise PlaceError("transfer.cancelled")

    monkeypatch.setattr(source_branches, "fetch_commits", slow)
    asked = asyncio.create_task(sched.bring_source_branch(PID, "feature/x", brain_id="planner"))
    await going.wait()
    (now,) = [one for one in sched.activities.view() if one["kind"] == "branch"]
    assert now["state"] == "running" and sched.fetch_source_branch(PID, "feature/x") == now["id"]  # joined, not begun twice
    sched.activities.cancel(now["id"])
    assert (await asked)["state"] == "cancelled"

    def told():
        return [event for event in sched.list_events_since(project_id=PID) if event["event_type"] == "branch.fetched"]

    assert told() == []  # the call heard it itself
    monkeypatch.setattr(source_branches, "BRING_WAIT_SEC", 0.05)
    assert (await sched.bring_source_branch(PID, "feature/x", brain_id="planner"))["state"] == "running"
    work = set(sched._branch_fetches.values())
    sched.activities.cancel(sched.storage.query_one("SELECT fetch_id FROM source_branches")["fetch_id"])
    await asyncio.wait(work)
    (event,) = told()
    assert event["payload"]["target_brain_id"] == "planner" and "the operator stopped it" in event["summary"]


async def test_an_older_database_opens_and_a_fetch_cut_off_by_a_restart_says_so(broker, repo, tmp_path):  # noqa: F811
    app, client, sched = broker
    await opened_from(client, repo)
    await sched.bring_source_branch(PID, "feature/x")
    with sched.storage.transaction() as conn:
        conn.execute("UPDATE source_branches SET state = 'running', brain_id = 'planner', ended_at = NULL")
    again = BrokerScheduler(sched.storage, sched.config)
    (cut,) = [one for one in again.activities.view() if one["kind"] == "branch"]
    assert (cut["state"], cut["can_retry"]) == ("failed", True) and "stopped" in text(cut["error"]["message"])
    assert any(one["event_type"] == "branch.fetched" for one in again.list_events_since(project_id=PID))

    with sched.storage.transaction() as conn:
        conn.execute("DROP TABLE source_branches")
        conn.execute("ALTER TABLE tasks DROP COLUMN branch_json")
    older = BrokerStorage(sched.config.db_path)
    try:
        assert older.query_all("SELECT * FROM source_branches") == [] and older.query_all("SELECT branch_json FROM tasks") == []
    finally:
        older.close()


async def test_the_planners_tool_asks_the_server(broker, repo):  # noqa: F811
    app, client, sched = broker
    await opened_from(client, repo)
    url = f"/api/v1/brain/projects/{PID}/branches"
    of = {name: {"Authorization": f"Bearer {sched.create_brain(name, name, ids)}"} for name, ids in (("planner", [PID]), ("other", ["elsewhere"]))}
    listed = (await client.get(url, params={"find": "feat"}, headers=of["planner"])).json()
    assert [one["name"] for one in listed["branches"]] == ["feature/x"]
    here = await client.post(url, json={"name": "feature/x"}, headers=of["planner"])
    assert here.status_code == 200 and here.json()["state"] == "here", here.text
    refused = await client.post(url, json={"name": "main"}, headers=of["planner"])
    assert refused.status_code == 409 and "works on already" in refused.json()["detail"]
    assert (await client.get(url, headers=of["other"])).status_code == (await client.post(url, json={"name": "old"}, headers=of["other"])).status_code == 403
    tools = create_mcp_server(BrokerBrainClient(scheduler=sched))
    result = await tools.call_tool("list_branches", {"project_id": PID})
    assert "feature/x" in str(result)


async def test_after_the_operator_changed_the_branch_nothing_older_is_offered(broker, repo):  # noqa: F811
    app, client, sched = broker
    await opened_from(client, repo)
    await sched.bring_source_branch(PID, "feature/x")
    await sched.bring_source_branch(PID, "old")
    answer = await client.put(f"/api/live/projects/{PID}/places/main", json={"branch": "feature/x"})
    assert answer.status_code == 200, answer.text
    assert pins(sched) == []
    listed = await asyncio.to_thread(sched.list_source_branches, PID)
    assert listed["works_on"] == ["feature/x"] and {one["name"] for one in listed["branches"]} == {"main", "old"}
    assert not any("brought" in one for one in listed["branches"])
    here = await sched.bring_source_branch(PID, "main")
    assert here["commits"] == 1 and pins(sched) == [git(repo, "rev-parse", "main")]


async def test_an_address_and_several_places(broker, places):  # noqa: F811
    app, client, sched = broker
    api, tools = places.api.work, places.tools
    git(api, "checkout", "-q", "-b", "next")
    write(api, {"next.txt": "next\n"})
    ahead = commit(api, "next one")
    git(api, "push", "-q", str(places.api.bare), "next")
    git(tools, "checkout", "-q", "-b", "speed")
    write(tools, {"fast.txt": "fast\n"})
    commit(tools, "speed one")
    git(tools, "checkout", "-q", "main")
    await opened(client, places)
    task(sched, {"api/agents.txt": "agents\n", "tools/agents.txt": "agents\n"})

    listed = await asyncio.to_thread(sched.list_source_branches, PID)
    assert listed["works_on"] == ["api:trunk", "tools:main"] and listed["notes"] == ["docs:a plain folder has no branches"]
    assert [one["name"] for one in listed["branches"]] == ["api:next", "tools:speed"]
    assert "date" not in listed["branches"][0] and listed["branches"][1]["ahead"] == 1
    with pytest.raises(PolicyViolationError, match="The folders are: api, tools, docs"):
        await sched.bring_source_branch(PID, "next")

    here = await sched.bring_source_branch(PID, "api:next")
    assert (here["commits"], here["some_files"]) == (1, ["api/next.txt"])
    assert bgit(sched, "log", "-1", "--format=%s", here["commit"]) == "next one"
    (start,) = pins(sched)  # what a task starts from has the other places too, and nothing of the agents
    assert bgit(sched, "ls-tree", "-r", "--name-only", start).split() == ["api/a.txt", "api/app.py", "api/next.txt", "docs/d.txt", "tools/t.txt"]
    row = sched.storage.query_one("SELECT * FROM source_branches")
    assert (row["source_commit"], row["place"]) == (ahead, items(sched)["api"]["source_id"])


# ------------------------------------------------------------------ what a Worker counts in a merge


def test_only_what_the_executor_wrote_in_a_merge_is_limited(tmp_path):
    repo = repository(tmp_path / "work", {"both.txt": "".join(f"{n}\n" for n in range(9)), "ours.txt": "old\n", "ci.yml": "v1\n"})
    git(repo, "checkout", "-q", "-b", "theirs")
    write(repo, {"both.txt": "0, theirs\n" + "".join(f"{n}\n" for n in range(1, 9)), "big/ü file.txt": "x\n" * 50, "ci.yml": "v2\n"})
    merged = commit(repo, "theirs")
    git(repo, "checkout", "-q", "main")
    write(repo, {"both.txt": "0, ours\n" + "".join(f"{n}\n" for n in range(1, 9)), "ours.txt": "new\n"})
    base = commit(repo, "ours")
    subprocess.run(["git", "-C", str(repo), "merge", "-q", "--no-ff", "--no-commit", merged], capture_output=True)  # conflicts
    write(repo, {"both.txt": "0, ours and theirs\n" + "".join(f"{n}\n" for n in range(1, 9))})
    git(repo, "add", "both.txt")
    manager = WorktreeManager(tmp_path / "repos", tmp_path / "trees")

    def check(**limits):
        return manager.run_hygiene_checks(wt_path=repo, base_commit=base, merged_commit=merged, forbidden_paths=["*.yml", "ours.txt"], **limits)

    clean = check(max_diff_lines=5, scope_paths=["both.txt"])
    assert clean.all_passed and [(one.path, one.additions, one.deletions) for one in clean.changed_files] == [("both.txt", 1, 1)]
    assert not manager.run_hygiene_checks(wt_path=repo, base_commit=base, forbidden_paths=["*.yml"], max_diff_lines=5).all_passed

    write(repo, {"ci.yml": "v3\n", "big/ü file.txt": "x\n" * 50 + "password = 'hunter2hunter2'\nAKIAABCDEFGHIJKLMNOP\n"})
    changed = check()
    assert changed.path_violations == ["Forbidden path modified: ci.yml"] and changed.secret_findings_count >= 1
    assert all(finding.get("line", 51) > 50 for finding in changed.findings)

    write(repo, {"ci.yml": "v2\n", "big/ü file.txt": "x\n" * 50, "ours.txt": "old\n"})  # as on their side, but they never touched it
    assert check().path_violations == ["Forbidden path modified: ours.txt"]


# ------------------------------------------------------------------ tasks


AGENT = "coder"


class Desk:
    """A planner that gives out tasks and a computer that does them with git as the Worker does."""

    def __init__(self, sched, root, *, capabilities=(BRANCH_CAPABILITY,), autonomy="semi", **run) -> None:
        self.sched, self.copy, self.reports = sched, root / "copy", 0
        self.brain = "planner"
        sched.create_brain(self.brain, "Planner", [PID])
        self.link()
        git(root, "clone", "-q", str(bare(sched)), str(self.copy))
        self.online(capabilities)
        self.run_id = sched.create_or_update_run(project_id=PID, goal="g", brain_id=self.brain, autonomy=autonomy, **run)["run_id"]

    def link(self) -> None:
        self.sched.set_topology_policy(PID, {"brain_dispatch": {self.brain: [AGENT]}})

    def online(self, capabilities) -> None:
        self.sched.register_worker({
            "schema_version": "1.0", "node_id": "node-1", "host_os": "linux", "reported_at": utc_now_iso(),
            "worker_capabilities": ["task.model_choice", *capabilities], "executors": [mock_executor(AGENT)],
        })

    def spec(self, task_id: str, **fields) -> dict:
        made = sample_task(project_id=PID, run_id=self.run_id, task_id=task_id, title=f"Do {task_id}", target_agent=AGENT, scope_paths=["src/**"])
        return {**made, "execution_limits": {"max_retries": 5}, **fields}

    def give(self, task_id: str, **fields) -> None:
        self.sched.submit_task_dag(project_id=PID, run_id=self.run_id, tasks=[self.spec(task_id, **fields)], brain_id=self.brain)

    def claim(self):
        claims = self.sched.claim_tasks(node_id="node-1", executor_ids=[AGENT])
        return claims[0] if claims else None

    def work(self, claim, edits: dict[str, str]) -> str:
        """Start where the claim says, change files, commit, push, report the agent's own changes. Returns the commit."""
        spec, copy = claim["task_spec"], self.copy
        git(copy, "fetch", "-q", "--prune", "origin")
        again = (spec.get("context_pack") or {}).get("resume_from_branch")
        git(copy, "checkout", "-q", "--force", "-B", "task", f"origin/{again}" if again else spec["base_commit"])
        if merge := (claim.get("task_context") or {}).get("merge_base_update"):
            git(copy, "merge-base", "--is-ancestor", merge["from_commit"], f"origin/{merge['from_branch']}")
            subprocess.run(["git", "-C", str(copy), *WHO, "merge", "-q", "--no-ff", "--no-commit", merge["from_commit"]], capture_output=True)
        write(copy, edits)
        git(copy, "add", "-A")
        manager = WorktreeManager(copy.parent / "repos", copy.parent / "trees")
        own = manager.run_hygiene_checks(
            wt_path=copy, base_commit=spec["base_commit"], merged_commit=(claim.get("other_branch") or {}).get("commit"))
        assert own.all_passed, own
        git(copy, *WHO, "commit", "-q", "--allow-empty", "-m", spec["title"])
        git(copy, "push", "-q", "--force", "origin", f"HEAD:refs/heads/{claim['branch']}")
        self.reports += 1
        report = make_report(claim, idempotency_key=str(self.reports))
        report["git"].update(
            head_commit=git(copy, "rev-parse", "HEAD"), base_commit=spec["base_commit"],
            changed_files=[{"path": one.path, "change_type": one.change_type, "additions": one.additions, "deletions": one.deletions} for one in own.changed_files],
            diff_stats={"files_changed": len(own.changed_files), "total_additions": own.total_additions, "total_deletions": own.total_deletions},
        )
        self.sched.submit_report(report)
        return report["git"]["head_commit"]

    def task(self, task_id: str) -> dict:
        return self.sched.storage.query_one("SELECT * FROM tasks WHERE task_id = ?", (task_id,))

    def accept(self, task_id: str, *, operator: bool = False, **fields) -> dict:
        return self.sched.accept_and_merge_task(
            project_id=PID, task_id=task_id, **({} if operator else {"brain_id": self.brain}), **fields)

    def report(self, task_id: str) -> dict:
        return self.sched.get_task_report(project_id=PID, task_id=task_id)


async def test_a_task_starts_from_another_branch_and_what_comes_along_waits_for_the_operator(broker, repo, tmp_path):  # noqa: F811
    app, client, sched = broker
    tip = git(repo, "rev-parse", "feature/x")
    await opened_from(client, repo)
    desk = Desk(sched, tmp_path, auto_merge_low_risk=True)
    with pytest.raises(PolicyViolationError, match="was not fetched yet"):
        desk.give("t1", from_branch="feature/x")
    await sched.bring_source_branch(PID, "feature/x")
    for wrong in ({"merge_branch": "feature/x"}, {"base_commit": tip}, {"base_from_task": "none"}):
        with pytest.raises(PolicyViolationError):
            desk.give("t1", from_branch="feature/x", **wrong)
    desk.give("t1", from_branch="feature/x")
    git(repo, "branch", "-D", "feature/x")  # sent again, it is the same task, whatever became of the branch
    with sched.storage.transaction() as conn:
        conn.execute("DELETE FROM source_branches")
    desk.give("t1", from_branch="feature/x")
    assert sched.storage.loads(desk.task("t1")["spec_json"]).get("base_commit") is None

    claim = desk.claim()
    assert claim["task_spec"]["base_commit"] == tip and not {"from_branch", "merge_branch"} & set(claim["task_spec"])
    assert "merge_base_update" not in (claim.get("task_context") or {})
    desk.work(claim, {"src/own.txt": "own\n"})  # a tiny change, but it does not come alone
    assert desk.task("t1")["status"] == "IN_REVIEW"
    brings = desk.report("t1")["brings"]
    assert (brings["branch"], brings["commits"], brings["files"], sorted(brings["some_files"])) == ("feature/x", 2, 2, ["a.txt", "new.txt"])
    (submitted,) = [event for event in sched.list_events_since(project_id=PID) if event["event_type"] == "task.submitted"]
    assert submitted["payload"]["digest"]["brings"] == brings

    refused = desk.accept("t1")
    assert refused["status"] == "NEEDS_OPERATOR" and refused["reasons"] == ["Brings branch 'feature/x' along: 2 commit(s), 2 file(s), 3 changed lines"]
    before = integration(sched)
    assert desk.accept("t1", operator=True, merge_strategy="squash")["merged"]
    head = integration(sched)
    assert bgit(sched, "merge-base", "--is-ancestor", tip, head) == ""  # never squashed: the next merge knows its commits
    assert set(bgit(sched, "diff", "--name-only", before, head).split()) == {"a.txt", "new.txt", "src/own.txt"}
    assert desk.report("t1")["brings"]["commits"] == 2  # and it can be read afterwards


async def test_a_task_merges_another_branch_in_and_its_conflict_is_the_agents(broker, repo, tmp_path):  # noqa: F811
    app, client, sched = broker
    tip = git(repo, "rev-parse", "feature/x")
    write(repo, {"a.txt": "one\nzwei\nthree\n"})
    commit(repo, "main changes the same line")
    await opened_from(client, repo)
    await sched.bring_source_branch(PID, "feature/x")
    desk = Desk(sched, tmp_path, capabilities=(), autonomy="full")
    with pytest.raises(PolicyViolationError, match="must be able to change code"):
        desk.give("look", merge_branch="feature/x", sandbox_mode="read-only", task_type="RESEARCH")
    desk.give("t1", merge_branch="feature/x")
    assert desk.claim() is None  # a Worker from before would count the whole branch as the agent's work
    assert sched.get_task_waiting_reason("t1") == {
        "reason": "worker_upgrade_required", "agent_id": AGENT, "required_capability": BRANCH_CAPABILITY}
    desk.online((BRANCH_CAPABILITY,))

    claim = desk.claim()
    merge = {"from_branch": pin_branch(PID, tip), "from_commit": tip}
    assert claim["task_spec"]["base_commit"] == integration(sched) and claim["task_context"]["merge_base_update"] == merge
    assert claim["other_branch"] == {"name": "feature/x", "commit": tip} and "merge_branch" not in claim["task_spec"]
    first = desk.work(claim, {"a.txt": "one\nZWEI\nthree\n"})
    report = desk.report("t1")
    assert [(one["path"], one["additions"]) for one in report["git"]["changed_files"]] == [("a.txt", 1)]
    assert (report["brings"]["commits"], report["brings"]["files"]) == (2, 2)

    sched.reject_and_requeue_task(project_id=PID, task_id="t1", review_feedback="again", brain_id=desk.brain)
    claim = desk.claim()  # goes on from its own branch, which has the merge
    assert claim["task_spec"]["context_pack"]["resume_from_branch"] and "merge_base_update" not in (claim.get("task_context") or {})
    assert claim["other_branch"]["commit"] == tip
    desk.work(claim, {"src/more.txt": "more\n"})
    sched.reject_and_requeue_task(project_id=PID, task_id="t1", review_feedback="from scratch", fresh=True, brain_id=desk.brain)
    claim = desk.claim()  # and one from scratch merges it again
    assert claim["task_context"]["merge_base_update"] == merge
    head = desk.work(claim, {"a.txt": "one\nzwei and two\nthree\n"})
    assert head != first and desk.accept("t1")["merged"]  # at this level nothing of it needs the operator
    assert bgit(sched, "show", f"{integration(sched)}:a.txt") == "one\nzwei and two\nthree"
    assert bgit(sched, "show", f"{integration(sched)}:later.txt") == "later"

    assert sched.undo_task(PID, "t1")["status"] == "DONE"
    with pytest.raises(StateConflictError, match="undone since"):  # git would bring nothing, without a word
        desk.give("t2", merge_branch="feature/x")
    with pytest.raises(StateConflictError, match="undone since"):
        sched.retry_failed_task(project_id=PID, task_id="t1")


async def test_a_protected_file_of_the_branch_needs_the_operator_at_every_level(broker, repo, tmp_path):  # noqa: F811
    app, client, sched = broker
    git(repo, "checkout", "-q", "feature/x")
    write(repo, {"deploy/prod.yml": "x\n"})
    commit(repo, "deploys")
    git(repo, "checkout", "-q", "main")
    await opened_from(client, repo)
    config = sched.get_project(PID)["config"]
    config["guardrails"]["protected_paths"] = ["deploy/**"]
    config["cross_review"] = {"paths": ["new.txt"]}
    sched.register_project(config)
    await sched.bring_source_branch(PID, "feature/x")
    desk = Desk(sched, tmp_path, autonomy="full")
    desk.give("t1", from_branch="feature/x")
    desk.work(desk.claim(), {"src/own.txt": "own\n"})
    refused = desk.accept("t1")
    assert refused["status"] == "NEEDS_CROSS_REVIEW" and "new.txt" in refused["reasons"][0]
    del config["cross_review"]
    sched.register_project(config)
    refused = desk.accept("t1")
    assert refused["status"] == "NEEDS_OPERATOR" and refused["reasons"][1] == "That branch changes protected files: deploy/prod.yml"


async def test_an_exploration_from_a_branch_merges_nothing_and_one_that_goes_on_from_it_shows_the_branch(broker, repo, tmp_path):  # noqa: F811
    app, client, sched = broker
    await opened_from(client, repo)
    await sched.bring_source_branch(PID, "feature/x")
    desk = Desk(sched, tmp_path)
    desk.give("e1", from_branch="feature/x", explore=True)
    desk.work(desk.claim(), {"src/idea.txt": "idea\n"})
    assert "brings" not in desk.report("e1")
    before = integration(sched)
    assert desk.accept("e1")["exploration"] and integration(sched) == before
    desk.give("t2", base_from_task="e1")
    desk.work(desk.claim(), {"src/more.txt": "more\n"})
    assert desk.report("t2")["brings"]["branch"] == "feature/x"
    assert desk.accept("t2")["status"] == "NEEDS_OPERATOR"


@pytest.mark.parametrize("fresh", [False, True])
async def test_a_conflict_later_is_solved_on_the_present_code_with_the_branch_still_in_it(broker, repo, tmp_path, fresh):  # noqa: F811
    app, client, sched = broker
    tip = git(repo, "rev-parse", "feature/x")
    await opened_from(client, repo)
    await sched.bring_source_branch(PID, "feature/x")
    desk = Desk(sched, tmp_path)
    desk.give("t1", from_branch="feature/x")
    head = desk.work(desk.claim(), {"src/own.txt": "own\n"})
    task(sched, {"a.txt": "one\nour two\nthree\n"})
    assert not desk.accept("t1", operator=True)["merged"] and desk.task("t1")["status"] == "MERGE_CONFLICT"
    sched.reject_and_requeue_task(project_id=PID, task_id="t1", review_feedback="resolve", fresh=fresh, brain_id=desk.brain)
    claim = desk.claim()
    assert claim["task_spec"]["base_commit"] == integration(sched)
    # What the agent made has the branch in it; when that is given up, the branch itself is merged.
    assert claim["task_context"]["merge_base_update"]["from_commit"] == (tip if fresh else head) and claim["other_branch"]["commit"] == tip
    desk.work(claim, {"a.txt": "one\nour TWO\nthree\n", "src/own.txt": "own\n"})
    assert {one["path"] for one in desk.report("t1")["git"]["changed_files"]} == {"a.txt", "src/own.txt"}
    assert desk.accept("t1", operator=True)["merged"]


async def test_after_a_changed_place_its_old_branch_cannot_come_back_with_a_retry(broker, repo, tmp_path):  # noqa: F811
    app, client, sched = broker
    await opened_from(client, repo)
    await sched.bring_source_branch(PID, "feature/x")
    desk = Desk(sched, tmp_path)
    desk.give("t1", from_branch="feature/x")
    sched.cancel_task(project_id=PID, task_id="t1", reason="not now")
    sched.retry_failed_task(project_id=PID, task_id="t1")
    assert desk.claim()["task_spec"]["base_commit"] == git(repo, "rev-parse", "feature/x")
    sched.cancel_task(project_id=PID, task_id="t1", reason="not now")
    answer = await client.put(f"/api/live/projects/{PID}/places/main", json={"branch": "old"})
    assert answer.status_code == 200, answer.text
    with pytest.raises(StateConflictError, match="used branch feature/x"):
        sched.retry_failed_task(project_id=PID, task_id="t1")
    desk.link()  # the change published the canvas again, which does not know this planner
    with pytest.raises(PolicyViolationError, match="was not fetched yet"):
        desk.give("t2", from_branch="feature/x")


async def test_in_a_project_of_several_places_a_branch_of_one_is_merged_into_its_folder(broker, places, tmp_path):  # noqa: F811
    app, client, sched = broker
    git(places.tools, "checkout", "-q", "-b", "speed")
    write(places.tools, {"fast.txt": "fast\n"})
    speed = commit(places.tools, "speed one")
    git(places.tools, "checkout", "-q", "main")
    before = fingerprint(places.tools)
    await opened(client, places)
    task(sched, {"api/agents.txt": "agents\n", "tools/t.txt": "agents\n"})
    await sched.bring_source_branch(PID, "tools:speed")
    desk = Desk(sched, tmp_path)
    for task_id, field in (("t1", "from_branch"), ("t2", "merge_branch")):
        desk.give(task_id, **{field: "tools:speed"}, scope={"paths": ["tools/src/**"]})
        desk.work(desk.claim(), {f"tools/src/{task_id}.txt": "x\n"})
        if task_id == "t1":
            brings = desk.report("t1")["brings"]
            assert (brings["commits"], brings["some_files"]) == (1, ["tools/fast.txt"])
        else:
            assert "brings" not in desk.report("t2")  # the first one brought it
        assert desk.accept(task_id, operator=True)["merged"]
    assert bgit(sched, "show", f"{integration(sched)}:api/agents.txt") == "agents"
    alone = compose.project(bare(sched), integration(sched), compose.Source(items(sched)["tools"]["source_id"], "tools"))
    assert bgit(sched, "merge-base", "--is-ancestor", speed, alone) == ""  # a delivery to that place has its own commit
    assert fingerprint(places.tools) == before
