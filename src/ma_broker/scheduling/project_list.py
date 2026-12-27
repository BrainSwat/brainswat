"""Every project in one answer, for the page "Projects", which reads it often: SQLite, and one look at the branch of each
repository on this computer. What a project has not delivered is counted again only when its code or its place moved.
Nothing here asks a Git host or another computer.
"""

from __future__ import annotations

import logging
import os
import subprocess
from typing import Any

from ma_git.compose import ComposeError
from ma_git.integration_export import EXPORT_REF
from ma_git.uncommitted import git_at, undelivered_files
from ma_git.upstream import UpstreamError

from ma_broker.scheduling.common import StateConflictError
from ma_broker.scheduling.source_items import MAIN_SOURCE

logger = logging.getLogger(__name__)
LOOK_TIMEOUT_SEC = 10


def main_branch(project: dict[str, Any]) -> str:
    return str((project["config"]["git"].get("protected_branches") or ["main"])[0]).removeprefix("refs/heads/")


class ProjectListMixin:
    def undelivered_counts(self, project: dict[str, Any]) -> dict[str, int] | None:
        """How many files of the project's code each of its places (by `source_id`) does not have yet, as far as this
        computer can tell; what waits there on a branch of its own or in a pull request has arrived. The user's own changes
        that came along when the project was opened do not count. None: not known. Runs git: call it off the event loop."""
        project_id, integration = project["project_id"], project["integration_commit"]
        source = self.project_source(project_id)
        if not integration or not source or source["kind"] == "push":
            return None
        try:
            held = self._held_by_places(project, source)
            kept = self._undelivered.get(project_id)
            if not kept or kept[0] != (integration, held):
                kept = self._undelivered[project_id] = ((integration, held), self._count_undelivered(project, source, held))
            return kept[1]
        except (OSError, subprocess.TimeoutExpired, LookupError, ValueError, StateConflictError, UpstreamError, ComposeError) as exc:
            logger.info("What %s has not delivered cannot be told: %s", project_id, type(exc).__name__)
            return None

    def _held_by_places(self, project: dict[str, Any], source: dict[str, Any]) -> tuple[Any, ...]:
        """The commits that say what the project's places have; they move whenever something arrives there."""
        project_id, kind = project["project_id"], source["kind"]
        if kind == "several":
            return tuple((item["source_id"], item["taken_commit"], item["delivered_commit"]) for item in self.source_items(project_id))
        if kind == "local_dir" and source["is_git"]:
            refs = f"refs/heads/{main_branch(project)}", EXPORT_REF
            listed = git_at(source["path"], "for-each-ref", "--format=%(refname) %(objectname)", *refs, timeout=LOOK_TIMEOUT_SEC)
            found = dict(line.split(" ") for line in listed.stdout.decode().splitlines())
            if refs[0] not in found:
                raise LookupError(refs[0])
            return tuple(found.get(ref) for ref in refs)
        if kind == "upstream":
            upstream = self.project_upstream(project_id)
            pushed = self.last_upstream_push(project_id, upstream["push_branch"])
            opened = self.storage.query_one(
                'SELECT "commit" FROM run_pull_requests WHERE project_id = ? AND status = \'OPENED\''
                " ORDER BY updated_at DESC, rowid DESC LIMIT 1", (project_id,),
            )
            return (self.upstream_local_commit(project_id, upstream["local_branch"]), pushed and pushed["commit"], opened and opened["commit"])
        written = self.storage.query_one(
            "SELECT json_extract(event_json, '$.payload.new_commit') AS new_commit FROM events WHERE project_id = ?"
            " AND event_type = 'integration.synced' AND json_extract(event_json, '$.payload.direction') = 'write_back'"
            " ORDER BY seq DESC LIMIT 1", (project_id,),
        )
        return source["commit"], written and written["new_commit"]

    def _count_undelivered(self, project: dict[str, Any], source: dict[str, Any], held: tuple[Any, ...]) -> dict[str, int] | None:
        project_id, integration = project["project_id"], project["integration_commit"]
        repo = self.config.bare_repos_dir / f"{project_id}.git"
        if source["kind"] == "several":
            return {item["source_id"]: self._source_work(project, item)["agents"] for item in self.source_items(project_id)}
        if source["kind"] == "local_dir" and source["is_git"]:
            # The branch may hold commits that this computer's copy of the project never got.
            head = self.integration_lag(project_id, branch=main_branch(project), source_path=source["path"])["branch_commit"]
            held = (head, *held[1:])
        counts = [len(files) for commit in held if commit and (files := undelivered_files(repo, commit, integration)) is not None]
        return {MAIN_SOURCE: min(counts)} if counts else None

    def projects_overview(self) -> list[dict[str, Any]]:
        """All projects, archived ones too, the one with the newest activity first. Runs git: call it off the event loop.

        - `places`: `{source_id, folder, kind, path, url, node_id, branch, missing}` as in `.../sources`; `missing`: its
          folder on this computer is not there now.
        - `running`: tasks an agent works on now; `open_runs`: batches that are not finished, which keep a project from
          being archived; `planning`: its planner is at it; `waiting`: what waits for the operator.
        - `undelivered`: how many files its places lack, all together (`undelivered_counts`); None: not known."""
        def by_project(sql: str, *params: Any) -> dict[str, Any]:
            return {row["project_id"]: row["n"] for row in self.storage.query_all(sql, params)}

        working = by_project(
            "SELECT t.project_id, COUNT(DISTINCT t.task_id) AS n FROM leases l JOIN tasks t ON t.task_id = l.task_id"
            " WHERE l.status = 'ACTIVE' GROUP BY t.project_id",
        )
        talked = by_project("SELECT project_id, MAX(updated_at) AS n FROM conversations GROUP BY project_id")
        worked = by_project("SELECT project_id, MAX(updated_at) AS n FROM tasks GROUP BY project_id")
        open_runs, planning, waiting = self.open_runs_by_project(), self.running_brain_turns_by_project(), self.operator_inbox_totals()
        overview = []
        for row in self.storage.query_all("SELECT project_id, name, created_at, archived_at FROM projects"):
            project_id = row["project_id"]
            project = self.get_project(project_id)
            if not project:  # deleted meanwhile
                continue
            undelivered = self.undelivered_counts(project)
            overview.append({
                **row, "archived": bool(row["archived_at"]), "has_code": bool(project["integration_commit"]),
                "last_activity": max(filter(None, (row["created_at"], talked.get(project_id), worked.get(project_id)))),
                "places": self.places_of(project), "running": working.get(project_id, 0),
                "open_runs": len(open_runs.get(project_id, [])), "planning": project_id in planning,
                "waiting": waiting.get(project_id, 0), "undelivered": None if undelivered is None else sum(undelivered.values()),
            })
        return sorted(overview, key=lambda row: (row["last_activity"], row["project_id"]), reverse=True)

    def places_of(self, project: dict[str, Any]) -> list[dict[str, Any]]:
        source = self.project_source(project["project_id"]) or {}
        if source.get("kind") == "several":
            listed = [{**item, "node_id": None} for item in source["sources"]]
        else:
            kind = source.get("kind")
            if kind in ("local_dir", "node_dir"):
                kind = "git_dir" if source["is_git"] else "folder"
            branch = source.get("branch") or (main_branch(project) if kind == "git_dir" else None)
            listed = [{"source_id": MAIN_SOURCE, "folder": None, "kind": "git_url" if kind == "upstream" else kind,
                       "path": source.get("path"), "url": source.get("url"), "branch": branch, "node_id": source.get("node_id")}]
        return [{**place, "missing": bool(place["path"]) and not place["node_id"] and not os.path.isdir(place["path"])} for place in listed]
