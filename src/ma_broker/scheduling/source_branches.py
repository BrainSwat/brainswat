"""F100: the other branches of a project's source, which its planner may list, read, start a task from or have merged in.
The project itself goes on working on the branch it was opened with; the operator changes that (`source_changes.py`).

A branch is fetched when it is asked for, never when a project is opened. What was fetched is a row of `source_branches`
and a branch of ours, `agent/<project>/_branch/<commit>`. It is a branch and no ref under `refs/bswat/`, because those are
what every Worker fetches; an executor cannot push to it, as it may push only the branch of its own lease. It goes when
neither the row nor a task that can still run needs it.

In a project of several places a branch is named with its folder (`web:feature/x`), and its history is lifted into that
folder. A task that starts from it needs the other folders too: its start is that commit put together with the other
places as they were last taken. What comes along is always counted from the lifted commit: the commit that was put
together has several merge bases, and against one of them every file of the place would look new.

Nothing here writes to a source.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import subprocess
import time
import uuid
from collections import Counter
from collections.abc import Callable
from sqlite3 import Connection
from typing import Any

from ma_core.config import utc_now_iso
from ma_core.messages import english, msg, tr
from ma_core.task_scope import scope_matches
from ma_git import compose
from ma_git.transfer import Watch
from ma_git.upstream import normalize_upstream_url, valid_branch_name

from ma_broker.scheduling.activities import Source, activity
from ma_broker.scheduling.common import TASK_BRANCH_FIELDS, PolicyViolationError, StateConflictError, pin_branch
from ma_broker.scheduling.project_list import main_branch
from ma_broker.scheduling.source_items import GITHUB_HOST, again, made_by
from ma_broker.scheduling.task_scope import may_write
from ma_broker.scheduling.source_places import (
    EMPTY_TREE, PlaceError, Run, _fetch_local, _probe, compose_refusal, fetch_commits, open_repository,
)

logger = logging.getLogger(__name__)
BRANCHES_LISTED = 20
FILES_NAMED = 10
BRING_WAIT_SEC = 240  # the planner's tool gives up after about 310 s
_READER_WAIT_SEC = 60  # at least this long for the planner's computer, however long the first part took
_POLL_SEC = 0.3
_DAY = 24 * 3600


def brings_reasons(brings: dict[str, Any]) -> list[str]:
    """Why the operator accepts what brings another branch along."""
    named = {"protected": "protected", "high_risk": "high-risk"}
    return [
        f"Brings branch '{brings['branch']}' along: {brings['commits']} commit(s), {brings['files']} file(s), "
        f"{brings['lines']} changed lines",
        *(f"That branch changes {word} files: {', '.join(brings[key])}" for key, word in named.items() if brings.get(key)),
    ]


class SourceBranchesMixin:
    def _start_source_branches(self) -> None:
        self._branch_fetches: dict[str, asyncio.Task[None]] = {}
        self._branch_waits: Counter[str] = Counter()  # by fetch: the planner's calls that wait for its end
        self.activities.add_source("branch", Source(self._branch_activities, retry=self._fetch_branch_again))
        with self.storage.transaction() as conn:  # the server stopped in the middle of these
            for row in conn.execute("SELECT * FROM source_branches WHERE state = 'running'").fetchall():
                self._branch_ended_in_tx(conn, dict(row), "failed", error={"code": "interrupted", "message": msg("transfer.interrupted")})

    # ------------------------------------------------------------------ where branches are

    def _branch_places(self, project_id: str) -> list[dict[str, Any]]:
        """The project's places: `place` (as in `source_branches`), `folder` (None when it is the only one), `kind`,
        `path` or `url`, `branch` (the one the project works on) and `why` there are no others to be had, or None."""
        project = self.get_project(project_id)
        if not project:
            raise LookupError(f"Project '{project_id}' not found")
        source = self.project_source(project_id) or {"kind": "push"}
        if source["kind"] == "several":
            found = [{**item, "place": item["source_id"]} for item in source["sources"]]
        else:
            where, branch = source.get("url") or source.get("path"), source.get("branch") or main_branch(project)
            kind = {"upstream": "git_url", "local_dir": "git_dir" if source.get("is_git") else "folder"}.get(source["kind"], source["kind"])
            found = [{"place": "one-" + hashlib.sha256(f"{where}\n{branch}".encode()).hexdigest()[:10], "folder": None,
                      "kind": kind, "path": source.get("path"), "url": source.get("url"), "branch": branch}]
        why = {"folder": "branches.plain_folder", "node_dir": "branches.other_computer", "push": "branches.pushed"}
        return [{**place, "why": msg(why[place["kind"]]) if place["kind"] in why else None} for place in found]

    def _named_branch(self, project_id: str, name: str) -> tuple[dict[str, Any], str]:
        """The place and the branch that a name of the list means. Refused: what is not there, and the project's own."""
        places = self._branch_places(project_id)
        folder, _, branch = name.partition(":") if places[0]["folder"] else (None, "", name)
        place = next((one for one in places if one["folder"] == folder), None)
        if place is None:
            raise PolicyViolationError(tr("branches.which_place", name=name[:100], folders=", ".join(one["folder"] for one in places)))
        if place["why"]:
            raise PolicyViolationError(tr("branches.none_here", why=place["why"]))
        if not valid_branch_name(branch):
            raise PolicyViolationError(tr("branches.unknown", name=name[:100]))
        if branch == place["branch"]:
            raise PolicyViolationError(tr("branches.own", name=name))
        return place, branch

    # ------------------------------------------------------------------ the list

    def list_source_branches(self, project_id: str, find: str = "") -> dict[str, Any]:
        """For the planner: the other branches there are now, the newest first where the dates are known. Runs git and may
        ask a host: call it off the event loop."""
        places = self._branch_places(project_id)
        prefix = {one["place"]: f"{one['folder']}:" if one["folder"] else "" for one in places}
        fetched = {(row["place"], row["branch"]): row["source_commit"] for row in self.storage.query_all(
            "SELECT * FROM source_branches WHERE project_id = ? AND commit_id IS NOT NULL", (project_id,))}
        with_git = [one for one in places if not one["why"]]
        most = max(5, BRANCHES_LISTED // max(1, len(with_git)))
        shown: list[dict[str, Any]] = []
        notes = [prefix[one["place"]] + english(one["why"]) for one in places if one["why"]]
        more = 0
        for place in with_git:
            try:
                listed, run, own = self._branches_at(project_id, place, search=bool(find))
            except PlaceError as exc:
                notes.append(f"{prefix[place['place']]}{exc}")
                continue
            wanted = [one for one in listed if find.casefold() in one["name"].casefold()]
            more += len(wanted[most:])
            for one in wanted[:most]:
                counts = run("rev-list", "--left-right", "--count", f"{own}...{one['commit']}").stdout.split() if own else []
                have = fetched.get((place["place"], one["name"]))
                shown.append({
                    "name": prefix[place["place"]] + one["name"], "commit": one["commit"][:12],
                    **({"date": one["date"]} if one["date"] else {}),
                    **({"ahead": int(counts[1]), "behind": int(counts[0])} if len(counts) == 2 else {}),
                    **({"brought": "yes" if have == one["commit"] else "an older state"} if have else {}),
                })
        return {
            "works_on": [f"{prefix[one['place']]}{one['branch']}" for one in with_git], "branches": shown,
            **({"not_shown": more} if more else {}), **({"notes": notes} if notes else {}),
        }

    def _branches_at(self, project_id: str, place: dict[str, Any], *, search: bool) -> tuple[list[dict[str, Any]], Run, str | None]:
        """(`name`, `commit` and `date` of every branch but the project's own, git where their commits may be, the commit
        of the project's own)."""
        if place["kind"] == "git_url":
            url, host = normalize_upstream_url(place["url"])
            heads = _probe(self, url, host, None, search=search)["branches"]
            listed = [{"name": name, "commit": heads[name], "date": None} for name in sorted(heads, key=str.casefold)
                      if name != place["branch"] and valid_branch_name(name)]
            return listed, lambda *args: self._bare_git(project_id, *args), heads.get(place["branch"])
        try:
            run = open_repository(place["path"])
            if run is None:
                raise PlaceError("places.not_git", path=place["path"])
            lines = [line.split("\t") for line in run(
                "for-each-ref", "--sort=-committerdate",
                "--format=%(refname)%09%(objectname)%09%(committerdate:short)%09%(symref)", "refs/heads/", "refs/remotes/",
            ).stdout.splitlines()]
        except subprocess.TimeoutExpired:
            raise PlaceError("import.folder_slow") from None
        heads = {ref.removeprefix("refs/heads/"): sha for ref, sha, _, _ in lines if ref.startswith("refs/heads/")}
        listed = []
        for ref, sha, date, alias in lines:
            name = ref.removeprefix("refs/heads/").removeprefix("refs/remotes/")
            # What a clone knows of its own remote counts too (`origin/x`), unless its branch `x` is the same.
            same = ref.startswith("refs/remotes/") and (name in heads or heads.get(name.partition("/")[2]) == sha)
            if name != place["branch"] and not alias and not same and valid_branch_name(name):
                listed.append({"name": name, "commit": sha, "date": date})
        return listed, run, heads.get(place["branch"])

    # ------------------------------------------------------------------ fetching one

    def fetch_source_branch(
        self, project_id: str, name: str, *, brain_id: str | None = None, conversation_id: str | None = None,
    ) -> str:
        """Begin to fetch it, or join the fetch under way. Returns the activity's ID. On the server's loop."""
        place, branch = self._named_branch(project_id, name)
        row = self._branch_row(project_id, place["place"], branch)
        if row and row["state"] == "running":
            return row["fetch_id"]
        fetch_id = f"branch:{uuid.uuid4().hex[:12]}"
        with self.storage.transaction() as conn:
            conn.execute(
                "INSERT INTO source_branches (project_id, place, branch, fetch_id, state, brain_id, conversation_id, started_at)"
                " VALUES (?, ?, ?, ?, 'running', ?, ?, ?) ON CONFLICT (project_id, place, branch) DO UPDATE SET"
                " fetch_id = excluded.fetch_id, state = 'running', error_json = NULL, brain_id = excluded.brain_id,"
                " conversation_id = excluded.conversation_id, started_at = excluded.started_at, ended_at = NULL",
                (project_id, place["place"], branch, fetch_id, brain_id, conversation_id, utc_now_iso()),
            )
        watch = self.activities.begin(**self._branch_as_activity(self._branch_row(project_id, place["place"], branch), place), step="connect")
        work = asyncio.get_running_loop().create_task(self._fetch_branch(project_id, place, branch, fetch_id, watch))
        self._branch_fetches[fetch_id] = work
        work.add_done_callback(lambda _: self._branch_fetches.pop(fetch_id, None))
        return fetch_id

    async def _fetch_branch(self, project_id: str, place: dict[str, Any], branch: str, fetch_id: str, watch: Any) -> None:
        state, error, commits = "failed", None, {}
        try:
            commits = await asyncio.to_thread(self._take_branch, project_id, place, branch, watch)
            state = "done"
        except asyncio.CancelledError:  # the server stops; its next start says that this was interrupted
            watch.cancelled.set()
            raise
        except PlaceError as exc:
            error = {"code": exc.i18n["key"].partition(".")[2], "message": exc.i18n}
        except Exception as exc:  # noqa: BLE001 - whatever it was, the activity must end and the planner must hear of it
            logger.warning("Fetching a branch of %s failed", project_id, exc_info=True)
            error = {"code": "failed", "message": msg("places.git_failed", detail=type(exc).__name__)}
        if state == "failed" and watch.cancelled.is_set():
            state, error = "cancelled", None
        with self.storage.transaction() as conn:
            row = conn.execute("SELECT * FROM source_branches WHERE fetch_id = ?", (fetch_id,)).fetchone()
            events = self._branch_ended_in_tx(conn, dict(row), state, error=error, commits=commits) if row else []
        watch.end(state, error)
        self._broadcast_events(events)
        await asyncio.to_thread(self._sweep_branches, project_id)

    def _take_branch(self, project_id: str, place: dict[str, Any], branch: str, watch: Watch) -> dict[str, str]:
        bare = self.config.bare_repos_dir / f"{project_id}.git"
        look = f"{compose.REF_ROOT}look/{uuid.uuid4().hex}"
        try:
            run = open_repository(place["path"]) if place["kind"] == "git_dir" else None
            if run and run("rev-parse", "--verify", "--quiet", f"refs/heads/{branch}").returncode:
                taken = _fetch_local(bare, place["path"], f"refs/remotes/{branch}", look, None, branch=branch, watch=watch)
            else:
                taken = fetch_commits(self, {**place, "branch": branch}, bare, look, watch=watch)
            watch.report(step="check")
            commit = start = taken
            if place["folder"]:
                heads = {item["folder"]: self._lifted(bare, item, item["taken_commit"]) for item in self.source_items(project_id)}
                commit = heads[place["folder"]] = self._lifted(bare, {**place, "source_id": place["place"]}, taken)
                times = self._bare_git(project_id, "show", "-s", "--format=%ct", *heads.values()).stdout.split()
                start = compose.compose(bare, heads, made_by(max(map(int, times))), f"{place['folder']} at {branch}")
            pinned = self._bare_git(project_id, "update-ref", "--no-deref", f"refs/heads/{pin_branch(project_id, start)}", start)
            if pinned.returncode:
                raise PlaceError("places.git_failed", detail=pinned.stderr.strip()[-300:])
            return {"source_commit": taken, "commit_id": commit, "start_commit": start}
        except compose.ComposeError as exc:
            raise compose_refusal(exc) from None
        except subprocess.TimeoutExpired:
            raise PlaceError("import.folder_slow") from None
        finally:
            self._bare_git(project_id, "update-ref", "--no-deref", "-d", look)

    @staticmethod
    def _lifted(bare: Any, item: dict[str, Any], commit: str) -> str:
        return again(compose.lift, bare, compose.Source(item["source_id"], item["folder"]), commit)

    def _branch_ended_in_tx(
        self, conn: Connection, row: dict[str, Any], state: str, *, error: dict[str, Any] | None = None, commits: dict[str, str] | None = None,
    ) -> list[dict[str, Any]]:
        values = {"state": state, "error_json": self.storage.dumps(error) if error else None, "ended_at": utc_now_iso(), **(commits or {})}
        conn.execute(
            f"UPDATE source_branches SET {', '.join(f'{name} = ?' for name in values)} WHERE fetch_id = ?", (*values.values(), row["fetch_id"]),
        )
        if not row["brain_id"] or self._branch_waits[row["fetch_id"]]:
            return []
        words = {"done": "is here: bring it again to see how to read it", "cancelled": "was not fetched: the operator stopped it"}
        why = f"could not be fetched: {english(error['message'])}" if error else words[state]
        return [self._emit_event(
            conn=conn, event_type="branch.fetched", severity="INFO", project_id=row["project_id"], actor_kind="broker",
            actor_id="source-branches", summary=f"Branch '{row['branch']}' {why}"[:450],
            payload={"branch": row["branch"], "state": state, "target_brain_id": row["brain_id"], "conversation_id": row["conversation_id"]},
        )]

    def _branch_row(self, project_id: str, place: str, branch: str) -> dict[str, Any] | None:
        return self.storage.query_one(
            "SELECT * FROM source_branches WHERE project_id = ? AND place = ? AND branch = ?", (project_id, place, branch))

    def _branch_pins(self, project_id: str) -> dict[str, str]:
        listed = self._bare_git(project_id, "for-each-ref", "--format=%(refname) %(objectname)", f"refs/heads/agent/{project_id}/_branch/")
        return dict(line.split(" ") for line in listed.stdout.splitlines())

    def _sweep_branches(self, project_id: str) -> None:
        """Forget what belongs to a place the project no longer has, and the branches of ours that nothing needs."""
        if not self.get_project(project_id):
            return
        present = [one["place"] for one in self._branch_places(project_id)]
        marks = ", ".join("?" for _ in present)
        pins = self._branch_pins(project_id)  # before what is needed is read: one made meanwhile is not in it
        with self.storage.transaction() as conn:
            conn.execute(f"DELETE FROM source_branches WHERE project_id = ? AND state != 'running' AND place NOT IN ({marks})", (project_id, *present))
            needed = {row["start"] for row in conn.execute(
                "SELECT start_commit AS start FROM source_branches WHERE project_id = ?"
                " UNION SELECT json_extract(branch_json, '$.start') FROM tasks WHERE project_id = ? AND branch_json IS NOT NULL"
                f" AND status NOT IN ('ACCEPTED', 'DROPPED') AND json_extract(branch_json, '$.place') IN ({marks})",
                (project_id, project_id, *present),
            )}
            running = conn.execute("SELECT 1 FROM source_branches WHERE project_id = ? AND state = 'running'", (project_id,)).fetchone()
        for ref, commit in pins.items():
            if commit not in needed and not running:  # its pin may be there already, and its row not yet
                self._bare_git(project_id, "update-ref", "--no-deref", "-d", ref, commit)

    # ------------------------------------------------------------------ as an activity

    def _branch_as_activity(self, row: dict[str, Any], place: dict[str, Any] | None) -> dict[str, Any]:
        kind = (place or {}).get("kind")
        host = normalize_upstream_url(place["url"])[1] if place and kind == "git_url" else None
        return {
            "id": row["fetch_id"], "key": f"branch:{row['project_id']}:{row['place']}:{row['branch']}", "kind": "branch",
            "subject": f"{place['folder']}:{row['branch']}" if place and place["folder"] else row["branch"],
            "project_id": row["project_id"], "from": "folder" if kind == "git_dir" else "github" if host == GITHUB_HOST else "git",
            "to": "server", "can_cancel": True, "can_retry": place is not None,
        }

    def _branch_activities(self) -> list[dict[str, Any]]:
        since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - _DAY))
        found = []
        for row in self.storage.query_all("SELECT * FROM source_branches WHERE ended_at >= ?", (since,)):
            place = next((one for one in self._branch_places(row["project_id"]) if one["place"] == row["place"]), None)
            found.append(activity(
                **self._branch_as_activity(row, place), started_at=row["started_at"], state=row["state"],
                updated_at=row["ended_at"], ended_at=row["ended_at"], error=self.storage.loads(row["error_json"], None),
            ))
        return found

    def _fetch_branch_again(self, fetch_id: str) -> str:
        row = self.storage.query_one("SELECT * FROM source_branches WHERE fetch_id = ?", (fetch_id,))
        place = row and next((one for one in self._branch_places(row["project_id"]) if one["place"] == row["place"]), None)
        if not place:
            raise StateConflictError(tr("activity.cannot_retry"))
        name = f"{place['folder']}:{row['branch']}" if place["folder"] else row["branch"]
        return self.fetch_source_branch(row["project_id"], name, brain_id=row["brain_id"], conversation_id=row["conversation_id"])

    # ------------------------------------------------------------------ for the planner

    async def bring_source_branch(self, project_id: str, name: str, *, brain_id: str | None = None) -> dict[str, Any]:
        """Fetch the branch as it is now, wait for it, and say what it holds and how this planner can read it. One that
        takes longer goes on, and its end wakes the planner."""
        deadline = time.monotonic() + BRING_WAIT_SEC
        brain = self.storage.query_one("SELECT * FROM brains WHERE brain_id = ?", (brain_id,)) or {}
        fetch_id = self.fetch_source_branch(project_id, name, brain_id=brain_id, conversation_id=brain.get("turn_conversation_id"))
        self._branch_waits[fetch_id] += 1
        try:
            if work := self._branch_fetches.get(fetch_id):
                await asyncio.wait({work}, timeout=BRING_WAIT_SEC)
        finally:
            self._branch_waits[fetch_id] -= 1
            if not self._branch_waits[fetch_id]:
                del self._branch_waits[fetch_id]
        row = self.storage.query_one("SELECT * FROM source_branches WHERE fetch_id = ?", (fetch_id,))
        if row is None:
            raise StateConflictError(tr("branches.not_fetched", name=name))
        if row["state"] == "running":
            return {"name": name, "state": "running", "note": (
                "It is still on its way. Call this again to go on waiting, or end the turn: you are woken when it has ended."
            )}
        if row["state"] == "cancelled":
            return {"name": name, "state": "cancelled", "note": "The operator stopped it. Do not fetch it again unless they ask."}
        if row["state"] == "failed":
            raise StateConflictError(english(self.storage.loads(row["error_json"])["message"]))
        integration = self.get_project(project_id)["integration_commit"]
        brings = await asyncio.to_thread(self._branch_brings, project_id, row["commit_id"], integration)
        return {
            "name": name, "state": "here", "commit": row["commit_id"], **brings,
            "behind": await asyncio.to_thread(self._count_commits, project_id, f"{row['commit_id']}..{integration}"),
            "read": await self._how_to_read(brain, project_id, row, integration, max(deadline, time.monotonic() + _READER_WAIT_SEC)),
        }

    async def _how_to_read(
        self, brain: dict[str, Any], project_id: str, row: dict[str, Any], integration: str, deadline: float,
    ) -> str:
        """In a managed turn the code is brought to the planner's computer first, into the repository its prompt names."""
        commit, pin = row["commit_id"], pin_branch(project_id, row["start_commit"])
        by_task = "give out a read-only task with `from_branch` set to it, and read its report"
        old, new = integration[:12], commit[:12]
        reads = (f"log {old}..{new}", f"diff {old}...{new}", f"show {new}:<path>")
        if not brain.get("lease_holder"):
            return (f"Fetch it as you fetch a task's branch: `git fetch <repository or gateway> {pin}`. Then "
                    f"{', '.join(f'`git {read}`' for read in reads)}.")
        if brain["turn_executor"] == "agy":
            return f"You have no terminal, so you cannot read it yourself: {by_task}."
        with self.storage.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                self._require_turn_code_in_tx(conn, brain["brain_id"], project_id)
            except StateConflictError as exc:  # then its prompt names no repository to read in either
                return str(exc)
            diag = self._fetch_code_in_tx(conn, brain["brain_id"], project_id, asked=False, commit=row["start_commit"], branch=pin)
        if diag:
            self._push_worker_signal(diag["node_id"], {"type": "diagnostic.run", "diag_id": diag["diag_id"], "kind": "fetch_code"})
            while time.monotonic() < deadline:
                ended = self.storage.query_one("SELECT status, finished_at FROM node_diagnostics WHERE diag_id = ?", (diag["diag_id"],))
                if ended["finished_at"]:
                    if ended["status"] == "PASSED":
                        return ("It is on your computer. Take the `git --git-dir …` that this turn's prompt gives for the "
                                f"project's history, with {', '.join(f'`{read}`' for read in reads)}.")
                    break
                await asyncio.sleep(_POLL_SEC)
        return f"It did not reach your computer. To read it all the same, {by_task}."

    # ------------------------------------------------------------------ in a task

    def new_task_branch(self, project_id: str, spec: dict[str, Any]) -> dict[str, Any] | None:
        """What `from_branch` or `merge_branch` of a new task means now, as it is kept in `tasks.branch_json`: `name`, `merge`,
        `commit`, `start` and `place`. The stored spec keeps the name only, so that sending it again finds it the same."""
        fields = [field for field in TASK_BRANCH_FIELDS if spec.get(field)]
        if not fields:
            return None
        task_id, field = spec["task_id"], fields[0]
        if other := next((one for one in (*fields[1:], "review_of", "base_commit", "base_from_task") if spec.get(one)), None):
            raise PolicyViolationError(tr("branches.one_start", task_id=task_id, field=field, other=other))
        merge = field == "merge_branch"
        writes = spec["sandbox_mode"] == "workspace-write" and spec["task_type"] not in ("REVIEW", "VERIFY", "RESEARCH")
        if merge and not writes:
            raise PolicyViolationError(tr("branches.merge_writes", task_id=task_id))
        name = spec[field]
        place, branch = self._named_branch(project_id, name)
        row = self._branch_row(project_id, place["place"], branch)
        # Another place may have changed since: what a task starts from has that place in it as it was.
        if not row or not row["commit_id"] or self.in_given_up_code(project_id, row["start_commit"], but_for=row["commit_id"]):
            raise PolicyViolationError(tr("branches.not_fetched", name=name))
        if merge or writes and not spec.get("explore"):
            integration = self.get_project(project_id)["integration_commit"]
            if self._bare_git(project_id, "merge-base", integration, row["commit_id"]).returncode:
                raise PolicyViolationError(tr("branches.unrelated", name=name))
            self._refuse_undone(project_id, name, row["commit_id"])
        return {"name": name, "merge": merge, "commit": row["commit_id"], "start": row["start_commit"], "place": place["place"]}

    def task_branch(self, task: Any) -> dict[str, Any] | None:
        """The other branch in what the task delivers: its own, or that of the exploration its chain of `base_from_task`
        began with (only the first of such a chain can name one)."""
        seen: set[str] = set()
        while task and not task["branch_json"]:
            base = self.storage.loads(task["spec_json"], {}).get("base_from_task")
            if not base or base in seen:
                return None
            seen.add(base)
            task = self.storage.query_one("SELECT branch_json, spec_json FROM tasks WHERE task_id = ?", (base,))
        return self.storage.loads(task["branch_json"]) if task else None

    def require_task_branch(self, project_id: str, branch: dict[str, Any]) -> None:
        """Before a task is tried again: the project's places are still those its branch was fetched for, and the branch was
        not merged and undone. Our branch for it may have been swept since, so it is set again."""
        if branch["place"] not in {one["place"] for one in self._branch_places(project_id)} \
                or self.in_given_up_code(project_id, branch["start"], but_for=branch["commit"]) \
                or self._bare_git(
                    project_id, "update-ref", "--no-deref", f"refs/heads/{pin_branch(project_id, branch['start'])}", branch["start"],
                ).returncode:
            raise StateConflictError(tr("branches.gone", name=branch["name"]))
        self._refuse_undone(project_id, branch["name"], branch["commit"])

    def _refuse_undone(self, project_id: str, name: str, commit: str) -> None:
        try:
            self.require_nothing_undone(project_id, commit)
        except StateConflictError:
            raise StateConflictError(tr("branches.undone", name=name)) from None

    @staticmethod
    def branch_merge_due(branch: dict[str, Any] | None, base_commit: str | None) -> bool:
        """Whether the task's branch comes in by a merge: it was asked for, or the task was sent to another start than its
        branch, to be done again on the integration branch."""
        return branch is not None and (branch["merge"] or base_commit != branch["start"])

    # ------------------------------------------------------------------ what comes along

    def task_brings(self, project_id: str, task_id: str, *, whole: bool = False) -> dict[str, Any] | None:
        """What accepting the task merges, or has merged, of another branch beside the agent's own changes. None when
        nothing comes along: also for an exploration and for a task that only reads."""
        task = self.storage.query_one("SELECT * FROM tasks WHERE task_id = ? AND project_id = ?", (task_id, project_id))
        spec = self.storage.loads(task["spec_json"], {}) if task else {}
        branch = self.task_branch(task) if task else None
        if not branch or spec.get("explore") or not may_write(spec):
            return None
        merged = task["merge_commit"] if task["status"] == "ACCEPTED" else None
        brings = self._branch_brings(
            project_id, branch["commit"], f"{merged}^1" if merged else self.get_project(project_id)["integration_commit"], whole=whole)
        return {"branch": branch["name"], "commit": branch["commit"][:12], **brings} if brings["commits"] else None

    def _branch_brings(self, project_id: str, commit: str, against: str, *, whole: bool = False) -> dict[str, Any]:
        """What merging `commit` adds to `against`, from git and not from a report: `commits`, `files`, `lines`, the first
        names (`whole`: all of them, as `all_files`), and those that are protected in this project or risky anywhere."""
        from ma_brain.handoff_policy import _is_high_risk_path

        shared = self._bare_git(project_id, "merge-base", against, commit).stdout.strip()
        files, lines = self._changed_files(project_id, shared or EMPTY_TREE, commit)
        protected = (self.get_project(project_id)["config"].get("guardrails") or {}).get("protected_paths") or []
        folders = self._source_folders(project_id)

        def some(which: Callable[[str], bool]) -> list[str]:
            return [path for path in files if which(path)]

        named = {"protected": some(lambda path: any(scope_matches(path, one) for one in protected)),
                 "high_risk": some(lambda path: _is_high_risk_path(path, folders))}
        return {
            "commits": self._count_commits(project_id, f"{against}..{commit}") or 0, "files": len(files), "lines": lines,
            "some_files": files[:FILES_NAMED], **{key: found[:FILES_NAMED] for key, found in named.items() if found},
            **({"all_files": files} if whole else {}),
            **({} if shared else {"note": "It shares no history with the project's branch, so it cannot be merged in."}),
        }
