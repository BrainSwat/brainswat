"""Changing where an open project's code comes from (F99): a place more or less, another branch, a folder or an address
that moved. The conversations, the memory, the team and the finished work stay.

The slow part (fetching, putting together) runs on a thread and writes nothing but refs under `refs/bswat/`. The change
itself is one transaction on the server's loop, `_switch_places`: nothing of the project may be at work, and everything
must still be as it was when the new code was made. The integration commit from before is always kept under
`refs/bswat/kept/`, and what the change replaced is recorded, so it can be taken back until new work is merged.

A project of several places is put together anew when one leaves or changes its branch, with the undelivered work of the
others on top. Going forward from the old commit instead would keep the work that was given up in the history, and the
next delivery would send it. One place more goes forward: nothing is given up, and earlier tasks can still be undone.
"""

from __future__ import annotations

import asyncio
import copy
import logging
import os
import uuid
from collections.abc import Callable
from typing import Any

from ma_core.config import utc_now_iso
from ma_core.messages import msg, text
from ma_core.schemas import validate_payload
from ma_git import compose
from ma_git.integration_merger import advance_branch, delete_branch
from ma_git.transfer import Watch
from ma_git.uncommitted import lay_into, taken_commits

from ma_broker.scheduling.activities import Handle
from ma_broker.scheduling.common import StateConflictError
from ma_broker.scheduling.project_list import main_branch
from ma_broker.scheduling.source_items import (
    MAIN_SOURCE, again, carried_refs, folder_key, made_by, new_source_id, propose_folder_name, tip_ref,
)
from ma_broker.scheduling.source_places import (
    PlaceError, compose_refusal, fetch_commits, inspect_place, left_inside, parse_place, take_folder, take_uncommitted, tree_warnings,
)

logger = logging.getLogger(__name__)
KEPT_REFS = f"{compose.REF_ROOT}kept/"
CHANGE_KEY = "places_change:"  # broker_meta: the last change of a project, and what it replaced
_BUSY = {
    "unfinished_runs": "places.busy_work", "active_leases": "places.busy_work", "brain_turn_running": "places.busy_planner",
    "delivery_open": "sources.delivery_open",
}
_COMMANDS = ("default_verification_commands", "land_verification_commands", "prepare_commands")
_PATHS = ("protected_paths", "global_forbidden_paths")


class PlacesRefused(StateConflictError):
    """`code` for the page, `reason` a message; `places`: what is not delivered there (`undelivered_by_place`)."""

    def __init__(self, code: str, reason: dict[str, Any], places: list[dict[str, Any]] | None = None) -> None:
        super().__init__(text(reason))
        self.code, self.reason, self.places = code, reason, places or []


# ------------------------------------------------------------------ settings that name paths


def _in_folder(folder: str, path: str) -> str:
    path = path.strip("/")
    return folder if path in ("", ".") else f"{folder}/{path}"


def _command_lists(config: dict[str, Any]) -> list[tuple[dict[str, Any], str]]:
    after_merge = config.get("post_merge_verification") or {}
    return [(config, key) for key in _COMMANDS if config.get(key)] + ([(after_merge, "commands")] if after_merge.get("commands") else [])


def move_paths(config: dict[str, Any], folder: str) -> dict[str, list[str]]:
    """The project's code moved from the top into `folder`: so do the commands and the rules that name paths. Returns the
    names of the commands and the new rules."""
    names: dict[str, None] = {}
    for holder, key in _command_lists(config):
        holder[key] = [{**command, "cwd_relative": _in_folder(folder, command.get("cwd_relative") or ".")} for command in holder[key]]
        names.update(dict.fromkeys(command["name"] for command in holder[key]))
    rules: list[str] = []
    for holder, key in [(config["guardrails"], key) for key in _PATHS] + [(config.get("cross_review") or {}, "paths")]:
        if holder.get(key):
            holder[key] = [_in_folder(folder, path) for path in holder[key]]
            rules += holder[key]
    return {"checks": list(names), "paths": rules}


def drop_commands(config: dict[str, Any], folder: str) -> list[str]:
    """Commands that run in a folder that is gone would only fail."""
    gone: dict[str, None] = {}
    for holder, key in _command_lists(config):
        inside = [one for one in holder[key] if f"{str(one.get('cwd_relative') or '.').strip('/')}/".startswith(f"{folder}/")]
        gone.update(dict.fromkeys(command["name"] for command in inside))
        holder[key] = [command for command in holder[key] if command not in inside]
    return list(gone)


def _flat(config: dict[str, Any]) -> dict[str, Any]:
    return {**{key: value for key, value in config.items() if key != "guardrails"},
            **{f"guardrails.{key}": value for key, value in config["guardrails"].items()}}


def _put(config: dict[str, Any], values: dict[str, Any]) -> dict[str, Any]:
    """`values` as `_flat` names them; None takes one out."""
    config = copy.deepcopy(config)
    for name, value in values.items():
        holder, key = (config["guardrails"], name.partition(".")[2]) if name.startswith("guardrails.") else (config, name)
        if value is None:
            holder.pop(key, None)
        else:
            holder[key] = value
    return config


# ------------------------------------------------------------------ the mixin


class SourceChangesMixin:
    # ---- what stands in the way ------------------------------------------------------------------------------------

    def _places_busy_in_tx(
        self, conn, project: dict[str, Any], also_running: Callable[[], list[dict[str, Any]]] | None, *, holding: bool = False,
    ) -> dict[str, Any] | None:
        """Why the project's places cannot change now: a message. `holding`: this change is what keeps syncs away."""
        project_id = project["project_id"]
        if project["archived_at"]:
            return msg("places.archived")
        blockers = [one["code"] for one in self._project_deletion_blockers(conn, project, also_running) if one["code"] != "not_archived"]
        if blockers:
            return msg(_BUSY.get(blockers[0], "places.busy_other"))
        if ((not holding and project_id in self._syncing()) or project_id in self.__dict__.get("_timer_busy_projects", ())
                or (self.latest_open_sync(project_id) or {}).get("status") == "VERIFYING"):
            return msg("places.busy_other")
        return None

    def _syncing(self) -> set[str]:
        return self.__dict__.setdefault("_syncing_sources", set())

    def places_blocked(self, project_id: str, also_running: Callable[[], list[dict[str, Any]]] | None = None) -> tuple[str, dict[str, Any]] | None:
        """(code, message) when no place of the project can be changed now, whatever the change."""
        project = self.get_project(project_id)
        if not project:
            raise LookupError(f"Project '{project_id}' not found")
        source = self.project_source(project_id)
        if not project["integration_commit"]:
            return "no_code", msg("places.no_code")
        if not source or source["kind"] in ("push", "node_dir"):
            return "not_here", msg("places.not_here")
        with self.storage.transaction() as conn:
            busy = self._places_busy_in_tx(conn, project, also_running)
        return ("busy", busy) if busy else None

    def undelivered_by_place(self, project_id: str) -> list[dict[str, Any]]:
        """`{source_id, folder, files}` of each place that lacks work of the agents; `files` None: it cannot be told."""
        project = self.get_project(project_id)
        counts = self.undelivered_counts(project)
        folders = {item["source_id"]: item["folder"] for item in self.source_items(project_id)} or {MAIN_SOURCE: None}
        return [{"source_id": source_id, "folder": folder, "files": counts.get(source_id) if counts is not None else None}
                for source_id, folder in folders.items() if counts is None or counts.get(source_id)]

    def _refuse_places_change(self, project_id: str, change: dict[str, Any], also_running: Callable[[], list[dict[str, Any]]] | None) -> None:
        if blocked := self.places_blocked(project_id, also_running):
            raise PlacesRefused(*blocked)
        present = [item["source_id"] for item in self.source_items(project_id)] or [MAIN_SOURCE]
        if change["change"] != "add" and change["source_id"] not in present:
            raise LookupError(text(msg("sources.not_found")))
        if change["change"] == "remove" and len(present) == 1:
            raise PlacesRefused("last_one", msg("sources.last_one"))

    # ---- the change ------------------------------------------------------------------------------------------------

    async def change_places(
        self, project_id: str, change: dict[str, Any], *, also_running: Callable[[], list[dict[str, Any]]] | None = None,
    ) -> dict[str, Any]:
        """Do it, all or nothing. `change`: `{change: "add" | "remove" | "branch" | "move", source_id?, place?, branch?,
        folder?, first_folder?, uncommitted?, discard?}`. Raises PlacesRefused, PlaceError or LookupError with words. Returns
        what there is to tell (`_as_told`)."""
        what, source_id = change["change"], change.get("source_id")
        self._refuse_places_change(project_id, change, also_running)
        looked_at = self.get_project(project_id)["integration_commit"]
        if what in ("remove", "branch") and not change.get("discard"):
            waiting = [one for one in await asyncio.to_thread(self.undelivered_by_place, project_id) if one["source_id"] == source_id]
            if waiting:
                raise PlacesRefused("undelivered", msg("places.undelivered", count=waiting[0]["files"]) if waiting[0]["files"]
                                    else msg("places.undelivered_unknown"), waiting)
        if project_id in self._syncing():
            raise PlacesRefused("busy", msg("places.busy_other"))
        self._syncing().add(project_id)
        watches: list[Handle] = []

        def fetching() -> Watch:
            """From here on it can take long: what is refused before is only answered."""
            watches.append(self.activities.begin(
                f"places:{project_id}", f"sync:{project_id}", "sync", project_id=project_id, to="server", step="connect",
                subject=self.get_project(project_id)["name"], can_cancel=True,
            ))
            return watches[-1]

        failed = ""
        try:
            before, after = await asyncio.to_thread(self._prepare_places, project_id, change, looked_at, fetching)
            unused = after["made_ids"]
            try:
                answer = self._switch_places(project_id, before, after, what, also_running)
                unused = [made for made in unused if made not in {item["source_id"] for item in after["items"]}]
                return answer
            finally:
                await asyncio.to_thread(self._forget_sources, project_id, unused)
                await asyncio.to_thread(self._sweep_branches, project_id)
        except BaseException as exc:
            failed = "" if isinstance(exc, PlacesRefused) else str(exc) or type(exc).__name__  # refused after it was all fetched
            raise
        finally:
            self._syncing().discard(project_id)
            for watch in watches:
                state = "done" if not failed else "cancelled" if watch.cancelled.is_set() else "failed"
                watch.end(state, {"code": "failed", "message": failed} if state == "failed" else None)

    def _prepare_places(
        self, project_id: str, change: dict[str, Any], looked_at: str, fetching: Callable[[], Watch],
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        before = self._places_now(project_id)
        if before["integration"] != looked_at:  # what is not delivered was asked about that commit
            raise PlacesRefused("moved", msg("places.moved_meanwhile"))
        made_ids: list[str] = []
        try:
            return before, self._make_places(project_id, before, change, made_ids, fetching)
        except compose.ComposeError as exc:
            logger.warning("The places of %s stay as they are: %s", project_id, exc)
            self._forget_sources(project_id, made_ids)
            raise (PlaceError("places.folder_gone") if exc.reason == "folder_missing" else compose_refusal(exc)) from None
        except BaseException:
            self._forget_sources(project_id, made_ids)
            raise

    def _places_now(self, project_id: str) -> dict[str, Any]:
        project = self.get_project(project_id)
        if not project:
            raise LookupError(f"Project '{project_id}' not found")
        return {
            "integration": project["integration_commit"], "config": project["config"],
            "source": self.storage.query_one("SELECT * FROM project_sources WHERE project_id = ?", (project_id,)),
            "items": self.storage.query_all(
                "SELECT * FROM project_source_items WHERE project_id = ? AND removed_at IS NULL ORDER BY position, source_id", (project_id,)),
        }

    def _make_places(
        self, project_id: str, before: dict[str, Any], change: dict[str, Any], made_ids: list[str], fetching: Callable[[], Watch],
    ) -> dict[str, Any]:
        """What the project becomes: `before` with other values, `mirror` (the Broker's copy of an upstream branch) and
        what to tell (`said`, `moved`)."""
        after = {**before, "config": copy.deepcopy(before["config"]), "mirror": None, "said": [], "moved": {}, "made_ids": made_ids}
        what, items = change["change"], before["items"]
        old = next((item for item in items if item["source_id"] == change.get("source_id")), None)
        if what == "move":
            self._move_place(project_id, before, after, old, change, fetching)
            return after
        if what == "remove":
            after["moved"]["checks_gone"] = drop_commands(after["config"], old["folder"])
            self._say_yours_left(after, self._yours(project_id, before, old), None)
            self._put_together(project_id, before, after, [(item, None) for item in items if item is not old])
            return after
        source_id = new_source_id()
        made_ids.append(source_id)
        place = change["place"] if what == "add" else self._place_of(project_id, old)
        found, own = self._fetch_place(project_id, source_id, place, change, after["said"], fetching)
        if what == "branch" and not old:
            self._other_branch(project_id, before, after, found, own)
            return after
        if what == "branch":
            row = self._new_row(project_id, {**found, "folder": old["folder"], "target": old["target"]}, old["position"],
                                [item for item in items if item is not old])
            row["github_pr_json"] = old["github_pr_json"]
            self._say_yours_left(after, self._yours(project_id, before, old), own)
            self._put_together(project_id, before, after, [(row, own or found["taken_commit"]) if item is old else (item, None) for item in items])
            return after
        if items:
            row = self._new_row(project_id, {**found, "folder": change["folder"]}, max(item["position"] for item in items) + 1, items)
            self._one_more(project_id, before, after, row, own)
            return after
        source = self.project_source(project_id)
        first, held, work = self._first_place(
            project_id, before, change.get("first_folder") or propose_folder_name(source.get("path") or source.get("url"), [change["folder"]]), made_ids)
        after["moved"] = {"folder": first["folder"], **move_paths(after["config"], first["folder"])}
        for key in ("upstream", "github_pr"):
            after["config"].pop(key, None)
        after["config"]["git"]["protected_branches"] = ["main"]
        row = self._new_row(project_id, {**found, "folder": change["folder"]}, 1, [first])
        self._put_together(project_id, before, after, [({**first, "taken_commit": held}, work), (row, own or found["taken_commit"])])
        return after

    @staticmethod
    def _place_of(project_id: str, item: dict[str, Any] | None) -> str | None:
        return (item["url"] or item["path"]) if item else None

    def _fetch_place(
        self, project_id: str, source_id: str, place: str | None, change: dict[str, Any], said: list[dict[str, Any]],
        fetching: Callable[[], Watch],
    ) -> tuple[dict[str, Any], str | None]:
        """(the place as an item, its uncommitted changes as a commit)."""
        bare = self.config.bare_repos_dir / f"{project_id}.git"
        source = self.project_source(project_id)
        place = place or source.get("url") or source.get("path")
        found = inspect_place(self, place, change.get("branch"))
        opened = {os.path.normcase(one["path"]) for one in (source.get("sources") or [source]) if one.get("path")}
        said += [*left_inside(found["kind"], found.get("repositories") or [], opened), *found["warnings"]]
        item = {"source_id": source_id, "kind": found["kind"], "path": found.get("path"), "url": found.get("url"), "branch": found["branch"]}
        if found["kind"] == "folder":
            commit = take_folder(self, found["path"], bare, tip_ref(source_id), watch=fetching())
        else:
            commit = fetch_commits(self, item, bare, tip_ref(source_id), watch=fetching())
        if found["kind"] == "git_url":
            said += tree_warnings(lambda *args: self._bare_git(project_id, *args), commit)
        own = None
        if change.get("uncommitted") and found["kind"] == "git_dir":
            own, told = take_uncommitted(found["path"], bare, found["branch"], commit)
            said += told
        return {**item, "taken_commit": commit}, own

    def _new_row(self, project_id: str, item: dict[str, Any], position: int, present: list[dict[str, Any]]) -> dict[str, Any]:
        try:
            (checked,) = self.check_source_items([item], present)
        except ValueError as exc:
            raise PlacesRefused("place", msg("places.refused", reason=str(exc))) from None
        return {**checked, "project_id": project_id, "folder_key": folder_key(checked["folder"]), "position": position,
                "delivered_commit": None, "github_pr_json": None, "recorded_at": utc_now_iso(), "removed_at": None}

    def _tree(self, project_id: str, commit: str) -> str:
        return self._bare_git(project_id, "rev-parse", f"{commit}^{{tree}}").stdout.strip()

    def _first_place(
        self, project_id: str, before: dict[str, Any], folder: str | None, made_ids: list[str],
    ) -> tuple[dict[str, Any], str, str]:
        """The only place of the project as one of several: (its row, the commit that is the place's own, the commit with
        the project's work on it)."""
        source, config, work = self.project_source(project_id), before["config"], before["integration"]
        kind = "git_url" if source["kind"] == "upstream" else "git_dir" if source["is_git"] else "folder"
        if kind == "git_url":
            held = self.upstream_local_commit(project_id, self.project_upstream(project_id)["local_branch"])
        elif kind == "git_dir":
            held = self.integration_lag(project_id, branch=main_branch(self.get_project(project_id)), source_path=source["path"])["branch_commit"]
        else:
            held = source["commit"]
        if held and self._tree(project_id, held) == self._tree(project_id, work):
            work = held
        elif held:  # what the place has beyond it comes with the next sync
            held = self._bare_git(project_id, "merge-base", held, work).stdout.strip()
        if not held:
            raise PlacesRefused("not_here", msg("places.not_here"))
        source_id = new_source_id()
        made_ids.append(source_id)
        row = self._new_row(project_id, {
            "source_id": source_id, "folder": folder, "kind": kind, "path": source.get("path"), "url": source.get("url"),
            "branch": None if kind == "folder" else source.get("branch") or main_branch({"config": config}), "taken_commit": held,
        }, 0, [])
        if config.get("github_pr") and kind != "folder":
            row["github_pr_json"] = self.storage.dumps(config["github_pr"])
        if work != held and kind != "folder":  # what waits there in a pull request or on a branch is delivered
            sent = [commit for commit in self._held_by_places(self.get_project(project_id), source)[1:]
                    if commit and self._is_ancestor(project_id, commit, work) and not self._is_ancestor(project_id, commit, held)]
            row["delivered_commit"] = max(sent, key=lambda commit: self._count_commits(project_id, f"{held}..{commit}") or 0, default=None)
        return row, held, work

    def _put_together(
        self, project_id: str, before: dict[str, Any], after: dict[str, Any], places: list[tuple[dict[str, Any], str | None]],
    ) -> None:
        """All of the places anew: a sync commit of what each one has, and on it the work that is not delivered. `places`:
        each row with the commit that holds its work; None: what the project has now."""
        bare = self.config.bare_repos_dir / f"{project_id}.git"
        own, works, contained = {}, {}, []
        for item, work in places:
            source, taken = compose.Source(item["source_id"], item["folder"]), item["taken_commit"]
            if work is None:
                work = again(compose.project, bare, before["integration"], source)
                if not item["delivered_commit"] and self._tree(project_id, work) == self._tree(project_id, taken):
                    work = taken
            own[item["folder"]] = again(compose.lift, bare, source, taken)
            works[item["folder"]] = again(compose.lift, bare, source, work)
            if work != taken:
                self._keep(project_id, f"{carried_refs(item['source_id'])}/{work}", work)
            delivered = item["delivered_commit"]
            if delivered and not self._is_ancestor(project_id, delivered, taken) and self._was_taken_in(project_id, item, delivered):
                contained.append(again(compose.lift, bare, source, delivered))  # as a sync found out: squashed there
        times = self._bare_git(project_id, "show", "-s", "--format=%ct", *own.values(), *works.values()).stdout.split()
        stamp, names = made_by(max((int(time) for time in times), default=0)), ", ".join(own)
        sync = compose.compose(bare, own, stamp, f"Put together {names}", contained=contained)
        after["integration"] = compose.compose(bare, works, stamp, f"Put together {names}, with the work not delivered yet", previous=sync)
        self._record_several(project_id, after, sync, [item for item, _ in places])

    def _one_more(self, project_id: str, before: dict[str, Any], after: dict[str, Any], row: dict[str, Any], own: str | None) -> None:
        bare = self.config.bare_repos_dir / f"{project_id}.git"
        sync = self.last_source_sync(project_id)
        lifted = again(compose.lift, bare, compose.Source(row["source_id"], row["folder"]), row["taken_commit"])
        times = self._bare_git(project_id, "show", "-s", "--format=%ct", before["integration"], sync, lifted).stdout.split()
        changed = compose.add_source(bare, before["integration"], sync, row["folder"], lifted, made_by(max(map(int, times))), f"Add {row['folder']}")
        after["integration"] = lay_into(bare, changed.integration, row["folder"], own) if own else changed.integration
        self._record_several(project_id, after, changed.sync, [*before["items"], row])

    @staticmethod
    def _record_several(project_id: str, after: dict[str, Any], sync: str, items: list[dict[str, Any]]) -> None:
        after["items"] = items
        after["source"] = {"project_id": project_id, "kind": "push", "path": None, "is_git": None, "commit": sync, "recorded_at": utc_now_iso()}

    def _yours(self, project_id: str, before: dict[str, Any], item: dict[str, Any]) -> list[str]:
        """The user's own changes that came along when this place was opened."""
        bare = self.config.bare_repos_dir / f"{project_id}.git"
        try:
            alone = again(compose.project, bare, before["integration"], compose.Source(item["source_id"], item["folder"]))
        except compose.ComposeError:  # the agents removed its last file
            return []
        return taken_commits(bare, item["delivered_commit"] or item["taken_commit"], alone)

    @staticmethod
    def _say_yours_left(after: dict[str, Any], had: list[str], own: str | None) -> None:
        if had and not own:
            after["said"].append(msg("places.yours_left"))

    def _other_branch(self, project_id: str, before: dict[str, Any], after: dict[str, Any], found: dict[str, Any], own: str | None) -> None:
        """Of a project with one place: its code is that of the other branch now."""
        branch, config = found["branch"], after["config"]
        integration = str(config["git"].get("integration_branch") or "agent/integration").removeprefix("refs/heads/")
        if branch is None or branch.casefold() == integration.casefold():
            raise PlacesRefused("place", msg("sources.bad_branch", branch=branch or ""))
        after["integration"] = own or found["taken_commit"]
        self._say_yours_left(after, taken_commits(self.config.bare_repos_dir / f"{project_id}.git", found["taken_commit"], before["integration"]), own)
        config["git"]["protected_branches"] = [branch, *(name for name in config["git"]["protected_branches"] if name != branch)]
        after["source"] = {**after["source"], "commit": after["integration"] if found["path"] else None, "recorded_at": utc_now_iso()}
        if found["url"]:
            config["upstream"] = {**config["upstream"], "branch": branch}
            after["mirror"] = [branch, found["taken_commit"]]

    def _move_place(
        self, project_id: str, before: dict[str, Any], after: dict[str, Any], old: dict[str, Any] | None, change: dict[str, Any],
        fetching: Callable[[], Watch],
    ) -> None:
        """The same code at another path or address: nothing of the project's code changes."""
        source = self.project_source(project_id)
        kind = old["kind"] if old else "git_url" if source["kind"] == "upstream" else "git_dir" if source["is_git"] else "folder"
        branch = old["branch"] if old else None if kind == "folder" else source.get("branch") or main_branch({"config": before["config"]})
        found = {} if ("url" in parse_place(change["place"])) != (kind == "git_url") else inspect_place(self, change["place"], branch)
        if found.get("kind") != kind:
            raise PlacesRefused("other_kind", msg("places.other_kind"))
        bare, look = self.config.bare_repos_dir / f"{project_id}.git", f"{compose.REF_ROOT}look/{uuid.uuid4().hex}"
        if kind == "git_url" and not old:
            taken = self.upstream_local_commit(project_id, self.project_upstream(project_id)["local_branch"])
        else:
            taken = old["taken_commit"] if old else source["commit"]
            while taken and taken_commits(bare, f"{taken}^", taken):  # the user's own changes are in no repository of theirs
                taken = self._bare_git(project_id, "rev-parse", f"{taken}^").stdout.strip()
        try:
            if kind == "folder":
                same = take_folder(self, found["path"], bare, None, parent=taken, parent_ref=self._ref_with(project_id, taken))
                if not same:
                    raise PlacesRefused("other_files", msg("places.other_files"))
            else:
                tip = fetch_commits(self, found, bare, look, watch=fetching())
                if not taken or not self._is_ancestor(project_id, taken, tip):
                    raise PlacesRefused("other_code", msg("places.other_code", branch=branch, commit=(taken or "")[:8]))
        finally:
            self._bare_git(project_id, "update-ref", "--no-deref", "-d", look)
        if old:
            row = self._new_row(project_id, {**old, "path": found.get("path"), "url": found.get("url")}, old["position"],
                                [item for item in before["items"] if item is not old])
            row.update({key: old[key] for key in ("delivered_commit", "github_pr_json", "recorded_at")})
            after["items"] = [row if item is old else item for item in before["items"]]
        elif kind == "git_url":
            after["config"]["upstream"] = {**before["config"]["upstream"], "url": found["url"]}
        else:
            after["source"] = {**before["source"], "path": found["path"]}

    # ---- refs of ours ----------------------------------------------------------------------------------------------

    def _ref_with(self, project_id: str, commit: str) -> str:
        """`_ref_holding`, also for a project with one place."""
        listed = self._bare_git(project_id, "for-each-ref", f"--contains={commit}", "--count=1", "--format=%(refname)", "refs/heads", compose.REF_ROOT.rstrip("/"))
        return listed.stdout.strip()

    def in_given_up_code(self, project_id: str, commit: str | None, *, but_for: str | None = None) -> bool:
        """Whether the commit stands on code that a change of the places took out of the project: to send it, or to merge
        it, would bring that back. The one check for whatever still names a commit from before. `but_for`: a branch of a
        source that was fetched on purpose (F100), whose own history does not count."""
        integration = (self.get_project(project_id) or {}).get("integration_commit")
        if not commit or not integration:
            return False
        given_up = self._bare_git(project_id, "for-each-ref", f"--no-merged={integration}", "--format=%(objectname)", KEPT_REFS.rstrip("/"))
        return any(
            not self._is_ancestor(project_id, shared, integration)
            and not (but_for and self._is_ancestor(project_id, shared, but_for))
            for tip in given_up.stdout.split() for shared in self._bare_git(project_id, "merge-base", "--all", commit, tip).stdout.split()
        )

    def _keep(self, project_id: str, ref: str, commit: str) -> None:
        held = self._bare_git(project_id, "rev-parse", "--verify", "--quiet", ref).stdout.strip() or None
        compose.move_ref(self.config.bare_repos_dir / f"{project_id}.git", ref, commit, held)

    def _forget_sources(self, project_id: str, source_ids: list[str]) -> None:
        """What was fetched for a change that did not happen."""
        for source_id in source_ids:
            for root in ("sources", "compose"):
                listed = self._bare_git(project_id, "for-each-ref", "--format=%(refname)", f"{compose.REF_ROOT}{root}/{source_id}")
                for ref in listed.stdout.split():
                    self._bare_git(project_id, "update-ref", "--no-deref", "-d", ref)

    # ---- the switch, and back --------------------------------------------------------------------------------------

    def _switch_places(
        self, project_id: str, before: dict[str, Any], after: dict[str, Any], what: str,
        also_running: Callable[[], list[dict[str, Any]]] | None,
    ) -> dict[str, Any]:
        """Everything at once, on the server's loop. `what` "undo": `after` is what a recorded change replaced."""
        bare, now = self.config.bare_repos_dir / f"{project_id}.git", utc_now_iso()
        branch = str(before["config"]["git"].get("integration_branch") or "agent/integration").removeprefix("refs/heads/")
        old, new = before["integration"], after["integration"]
        kept = f"{KEPT_REFS}{now.replace(':', '').replace('-', '')}-{old[:8]}"
        validate_payload("project.schema.json", after["config"])
        moved = mirrored = False
        mirror = after.get("mirror")
        # A project that never synced has this only as a ref, which moves with the change: taking it back needs the commit.
        sync = self.last_source_sync(project_id) if before["items"] else None
        with self.storage.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            project = self.get_project(project_id)
            if not project or self._places_now(project_id) != before:
                raise PlacesRefused("moved", msg("places.moved_meanwhile"))
            if busy := self._places_busy_in_tx(conn, project, also_running, holding=what != "undo"):
                raise PlacesRefused("busy", busy)
            self._keep(project_id, kept, old)
            mirror_old = mirror and self.upstream_local_commit(project_id, mirror[0])
            try:
                if new != old:
                    moved = advance_branch(bare, branch, new, old)
                    if not moved:
                        raise PlacesRefused("moved", msg("places.moved_meanwhile"))
                if mirror and mirror[1]:
                    self._bare_git(project_id, "update-ref", "--no-deref", f"refs/heads/{mirror[0]}", mirror[1])
                    mirrored = True
                conn.execute("UPDATE projects SET integration_commit = ?, config_json = ?, updated_at = ? WHERE project_id = ?",
                             (new, self.storage.dumps(after["config"]), now, project_id))
                self._write_places_in_tx(conn, project_id, before, after, now)
                pins = [row["pin_branch"] for row in conn.execute(
                    "SELECT pin_branch FROM baseline_syncs WHERE project_id = ? AND status = 'CONFLICT'", (project_id,))] if new != old else []
                if pins:
                    conn.execute("UPDATE baseline_syncs SET status = 'SUPERSEDED', finished_at = ? WHERE project_id = ?"
                                 " AND status = 'CONFLICT'", (now, project_id))
                if what == "undo":
                    record = None
                    conn.execute("DELETE FROM broker_meta WHERE key = ?", (CHANGE_KEY + project_id,))
                else:
                    record = self._change_record({**before, "source": {**before["source"], "commit": sync}} if sync else before,
                                                 after, what, kept, now, [mirror[0], mirror_old] if mirror else None)
                    conn.execute("INSERT OR REPLACE INTO broker_meta (key, value) VALUES (?, ?)", (CHANGE_KEY + project_id, self.storage.dumps(record)))
                event = self._emit_event(
                    conn=conn, event_type="project.changed", severity="INFO", project_id=project_id, actor_kind="human",
                    actor_id="operator", summary=f"The places of project '{project_id}' changed ({what})",
                    payload={"changed": "places", "change": what, "old_commit": old, "new_commit": new, "kept_ref": kept},
                )
                conn.commit()
            except BaseException:
                if moved:
                    advance_branch(bare, branch, old, new)
                if mirrored and mirror_old:
                    self._bare_git(project_id, "update-ref", "--no-deref", f"refs/heads/{mirror[0]}", mirror_old)
                raise
        for pin in pins:
            delete_branch(bare, pin)
        if after["items"]:
            self.last_source_sync(project_id)
        self._broadcast_events([event], project_id)
        if new != old:
            self._code_came_in(project_id)
        return self._as_told(record) if record else {"change": "undo", "at": now, "kept_ref": kept, "said": "", "moved": {}}

    def _write_places_in_tx(self, conn, project_id: str, before: dict[str, Any], after: dict[str, Any], now: str) -> None:
        for table, rows in (("project_sources", [after["source"]]), ("project_source_items", after["items"])):
            key = "project_id" if table == "project_sources" else "source_id"
            if key == "source_id":  # first those that leave: their folder names are free then
                for item in before["items"]:
                    if item["source_id"] not in {one["source_id"] for one in rows}:
                        conn.execute("UPDATE project_source_items SET removed_at = ? WHERE source_id = ?", (now, item["source_id"]))
            for row in rows:
                quoted = [f'"{column}"' for column in row]
                conn.execute(
                    f"INSERT INTO {table} ({', '.join(quoted)}) VALUES ({', '.join('?' for _ in row)}) ON CONFLICT ({key}) DO UPDATE SET "
                    + ", ".join(f"{column} = excluded.{column}" for column in quoted), tuple(row.values()),
                )

    def _change_record(self, before: dict[str, Any], after: dict[str, Any], what: str, kept: str, now: str, mirror: list[Any] | None) -> dict[str, Any]:
        was, is_now = _flat(before["config"]), _flat(after["config"])
        changed = [key for key in {**was, **is_now} if was.get(key) != is_now.get(key)]
        return {
            "change": what, "at": now, "kept_ref": kept, "said": after["said"], "moved": after["moved"],
            "before": {"integration": before["integration"], "config": {key: was.get(key) for key in changed}, "source": before["source"],
                       "items": before["items"], "mirror": mirror},
            "after": {"integration": after["integration"], "config": {key: is_now.get(key) for key in changed}, "source": after["source"],
                      "items": after["items"]},
        }

    def last_places_change(self, project_id: str) -> dict[str, Any] | None:
        row = self.storage.query_one("SELECT value FROM broker_meta WHERE key = ?", (CHANGE_KEY + project_id,))
        return {**self._as_told(record), "can_undo": self._change_stands(project_id, record)} if (
            record := row and self.storage.loads(row["value"], None)) else None

    @staticmethod
    def _as_told(record: dict[str, Any]) -> dict[str, Any]:
        return {**{key: record[key] for key in ("change", "at", "kept_ref", "moved")}, "said": " ".join(text(one) for one in record["said"])}

    def _change_stands(self, project_id: str, record: dict[str, Any]) -> bool:
        """Nothing was merged, taken, delivered or set since that taking the change back would lose."""
        now, after = self._places_now(project_id), record["after"]
        flat = _flat(now["config"])
        return (now["integration"], now["source"], now["items"]) == (after["integration"], after["source"], after["items"]) and all(
            flat.get(key) == value for key, value in after["config"].items())

    def undo_places_change(self, project_id: str, also_running: Callable[[], list[dict[str, Any]]] | None = None) -> dict[str, Any]:
        """Back to what the last change replaced. On the server's loop."""
        row = self.storage.query_one("SELECT value FROM broker_meta WHERE key = ?", (CHANGE_KEY + project_id,))
        if not row:
            raise PlacesRefused("nothing", msg("places.nothing_to_undo"))
        record = self.storage.loads(row["value"], {})
        if not self._change_stands(project_id, record):
            raise PlacesRefused("moved_on", msg("places.moved_on", ref=record["kept_ref"]))
        now, was = self._places_now(project_id), record["before"]
        return self._switch_places(project_id, now, {**was, "config": _put(now["config"], was["config"])}, "undo", also_running)
