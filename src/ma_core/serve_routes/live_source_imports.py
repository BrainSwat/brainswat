"""Opening a project: from one place, or from several that lie side by side in it.

- `POST /api/live/source-imports/check` `{places: [{place, branch?, find?, recorded?}], project_id?}`: what is at each place,
  in the same order: what `inspect_place` tells, with `place`, `folder` (a proposed name), `open_in` (the projects that have
  it already, `projects_with_place`, without `project_id`) and `error`. `find` searches its branches. Creates nothing.
- `POST /api/live/source-imports` `{name, idempotency_key, open_again?, sources: [{place, folder, branch?, uncommitted?}]}` ->
  `{job}`. `uncommitted`: take what no commit holds yet along, as a commit of its own (`ma_git/uncommitted.py`). The same
  key gives the same job; for other sources it is refused. A place that a project has already is refused with 409
  `{code: "open_already", projects, message}` unless `open_again` says that this is meant. A single place needs no
  `folder`: its files lie at the top of the project.
- `GET /api/live/source-imports/{job_id}` -> `{job}`: `{job_id, status (RUNNING, DONE, FAILED), project_id (when DONE),
  message, sources: [{folder, state (WAITING, FETCHING, READY, FAILED), message}]}`.
- `DELETE /api/live/source-imports/{job_id}`: takes one that failed or was stopped off the list of activities.

All or nothing. A job fetches every source into a repository of its own under `<data-dir>/source_imports/`, on a thread,
and puts several together there (`ma_git.compose`). Only then, in one call on the server's loop, that repository becomes
the project's and the project gets its code and its sources. Until that call there is no project, and a failure in it
takes back what it made. A job is a `broker_meta` row, so it outlives the server: at the next start one that was
running either has its project already or is ended with nothing left of it (`recover_source_imports`). While it runs it
is an activity (`scheduling/activities.py`), and a failed one can be started again from there.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import sqlite3
import threading
import time
import unicodedata
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Response

from ma_broker.scheduler import BrokerScheduler
from ma_broker.scheduling.activities import Handle, Source, activity
from ma_broker.scheduling.project_deletion import _remove_tree
from ma_broker.scheduling.projects import NAME_LIMIT
from ma_broker.scheduling.source_items import SYNC_REF, again, check_folder_name, made_by, propose_folder_name, tip_ref
from ma_broker.scheduling.source_places import (
    PlaceError, compose_refusal, fetch_commits, git_in, inspect_place, left_inside, parse_place, shown_place, take_folder,
    take_uncommitted, tree_warnings,
)
from ma_core.config import BrokerConfig, utc_now_iso
from ma_core.messages import msg, text, tr
from ma_core.serve_routes._support import new_project_manifest
from ma_git import compose
from ma_git.git_http_gateway import init_bare_repo
from ma_git.uncommitted import lay_into


logger = logging.getLogger(__name__)
JOB_KEY = "source_import:"  # broker_meta
TEAM_WAITS_KEY = "team_waits:"  # broker_meta: the team chosen for what a job opens (`live_team.py`)
MAX_SOURCES = 20
CHECK_TIMEOUT_SEC = 60
SILENCE_SEC = 2 * 3600  # without a sign of life for this long, a job is given up when it is read
KEEP_JOBS_SEC = 7 * 86400
IMPORT_BRANCH = "main"
_COMMIT = re.compile(r"[0-9a-f]{40}")


class JobEnded(Exception):
    """The job is not running any more: it took too long, or was ended at a start."""


# ------------------------------------------------------------------ the job's record


def _load(sched: BrokerScheduler, job_id: str) -> dict[str, Any] | None:
    row = sched.storage.query_one("SELECT value FROM broker_meta WHERE key = ?", (JOB_KEY + job_id,))
    return json.loads(row["value"]) if row else None


def _change(sched: BrokerScheduler, job_id: str, edit: Callable[[dict[str, Any]], None]) -> dict[str, Any]:
    with sched.storage.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT value FROM broker_meta WHERE key = ?", (JOB_KEY + job_id,)).fetchone()
        job = json.loads(row["value"]) if row else {}
        if job.get("status") != "RUNNING":
            raise JobEnded(job_id)
        edit(job)
        conn.execute("UPDATE broker_meta SET value = ? WHERE key = ?", (json.dumps(job, ensure_ascii=False), JOB_KEY + job_id))
    return job


def _staging(sched: BrokerScheduler, job_id: str) -> Path:
    return sched.config.data_dir / "source_imports" / f"{job_id}.git"


def _discard(path: Path) -> None:
    if path.is_dir() and (error := _remove_tree(path)):
        logger.warning("Could not remove %s: %s", path, error)


def _end_job(sched: BrokerScheduler, job: dict[str, Any], reason: dict[str, Any]) -> None:
    """End a running job: done if its project has its code, otherwise failed, with nothing left of the project. On the
    server's loop, where the project is made."""
    project_id = job["project_id"]
    made = bool(project_id and (sched.get_project(project_id) or {}).get("integration_commit"))
    if project_id and not made:
        with sched.storage.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            sched._delete_project_rows(conn, project_id)
        for left in sched._remove_project_files(project_id):
            logger.warning("Could not remove %s of an import that failed: %s", left["path"], left["error"])

    def end(job: dict[str, Any]) -> None:
        job.update(status="DONE" if made else "FAILED", finished_at=utc_now_iso())
        if not made:
            job["message_i18n"] = msg("places.not_opened", reason=reason)

    _change(sched, job["job_id"], end)


def recover_source_imports(sched: BrokerScheduler) -> None:
    """At a start, before a request is served: end the jobs a stopped server left running, and drop old records."""
    try:
        for row in sched.storage.query_all("SELECT key, value FROM broker_meta WHERE key LIKE ?", (JOB_KEY + "%",)):
            job = json.loads(row["value"])
            if job["status"] == "RUNNING":
                _end_job(sched, job, msg("places.stopped"))
            elif job["created_ts"] < time.time() - KEEP_JOBS_SEC:
                with sched.storage.transaction() as conn:
                    conn.execute("DELETE FROM broker_meta WHERE key = ?", (row["key"],))
        _discard(sched.config.data_dir / "source_imports")
    except Exception:  # keep the server starting; an expired job is ended when it is read
        logger.exception("Could not clean up interrupted source imports")


def _view(job: dict[str, Any]) -> dict[str, Any]:
    return {
        "job_id": job["job_id"], "status": job["status"],
        "project_id": job["project_id"] if job["status"] == "DONE" else None,
        "message": text(job["message_i18n"]),
        "sources": [{"folder": source["folder"], "state": source["state"],
                     "message": " ".join(text(message) for message in source["messages"])} for source in job["sources"]],
    }


def _origin(place: str) -> str:
    """As an activity's `from` names it."""
    return "folder" if "://" not in place else "github" if urlsplit(place).hostname == "github.com" else "git"


def _as_activity(job: dict[str, Any]) -> dict[str, Any]:
    origins = {_origin(source["place"]) for source in job["sources"]}
    return {
        "from": origins.pop() if len(origins) == 1 else None,
        "id": f"sources:{job['job_id']}", "key": f"sources:{job['asked']}", "kind": "import", "subject": job["name"],
        "project_id": job["project_id"], "to": "server", "can_cancel": True, "can_retry": True,
    }


def _end_state(job: dict[str, Any]) -> tuple[str, dict[str, Any] | None]:
    if job["status"] == "DONE":
        return "done", None
    if "transfer.cancelled" in json.dumps(job["message_i18n"]):
        return "cancelled", None
    return "failed", {"code": "failed", "message": job["message_i18n"]}


def _ended_imports(sched: BrokerScheduler) -> list[dict[str, Any]]:
    """Those of before the last start too, which `Activities` does not know."""
    found = []
    for row in sched.storage.query_all("SELECT value FROM broker_meta WHERE key LIKE ?", (JOB_KEY + "%",)):
        job = json.loads(row["value"])
        if job["status"] != "RUNNING":
            state, error = _end_state(job)
            found.append(activity(
                **_as_activity(job), started_at=job.get("started_at") or job["finished_at"], state=state, error=error,
                updated_at=job["finished_at"], ended_at=job["finished_at"],
            ))
    return found


# ------------------------------------------------------------------ the work


def _free_project_id(sched: BrokerScheduler, name: str) -> str:
    """An ID made of the name, as Studio makes one for a one-source project."""
    folded = unicodedata.normalize("NFKD", name.lower())
    base = re.sub(r"[^a-z0-9]+", "-", folded)[:28].strip("-") or "project"
    base = base if len(base) > 1 else f"{base}-1"

    def taken(project_id: str) -> bool:
        return bool(sched.get_project(project_id) or sched.deleted_project(project_id)) or any(
            os.path.lexists(path) for _kind, path in sched._project_files(project_id)
        )

    number, project_id = 1, base
    while taken(project_id):
        number += 1
        project_id = f"{base}-{number}"
    return project_id


def _move(source: Path, target: Path) -> None:
    for tries in range(20):
        try:
            os.replace(source, target)
            return
        except PermissionError:  # Windows: a scanner holds a file that was just written
            if tries == 19:
                raise
            time.sleep(0.1)


def _adopt(
    sched: BrokerScheduler, job_id: str, items: list[dict[str, Any]], commit: str, *, broker_url: str,
) -> None:
    """Make the project, in one call on the server's loop: nobody sees it before it has its code, and nobody else can
    take its ID before a failure here is taken back."""
    job = _load(sched, job_id)
    if not job or job["status"] != "RUNNING":
        raise JobEnded(job_id)
    project_id = _free_project_id(sched, job.get("id_from") or job["name"])
    only = items[0] if len(items) == 1 else None
    branch = (only and only["branch"]) or IMPORT_BRANCH
    # Written first: whatever stops this from here on, it is known what to take back.
    job = _change(sched, job_id, lambda job: job.update(project_id=project_id))
    try:
        sched.config.bare_repos_dir.mkdir(parents=True, exist_ok=True)
        _move(_staging(sched, job_id), sched.config.bare_repos_dir / f"{project_id}.git")
        manifest = new_project_manifest(project_id, name=job["name"], branch=branch, broker_base_url=broker_url)
        if only and only["url"]:
            manifest["upstream"] = {"url": only["url"], "branch": branch}
        sched.register_project(manifest, seed_repo=False)
        if not only:
            sched.import_project_code(project_id, branch=branch, expected_commit=commit, source_items=items)
        elif only["url"]:
            sched.adopt_upstream_import(project_id, branch=branch, commit=commit)
        else:
            sched.import_project_code(project_id, branch=branch, expected_commit=commit, source_path=only["path"], staged={
                "path": only["path"], "is_git": only["kind"] == "git_dir", "commit": commit, "snapshot": None,
            })
    except Exception as exc:  # noqa: BLE001 - ended below: the project is made or taken back
        logger.exception("Import %s could not make project %s", job_id, project_id)
        _end_job(sched, job, msg("places.internal", error=type(exc).__name__))
    else:
        _end_job(sched, job, {})


def _run_job(sched: BrokerScheduler, job_id: str, on_loop: Callable[..., Any], *, broker_url: str, watch: Handle) -> None:
    try:
        try:
            _fetch_and_adopt(sched, job_id, on_loop, broker_url=broker_url, watch=watch)
        finally:
            job = _load(sched, job_id)
            if job and job["status"] != "RUNNING":
                watch.end(*_end_state(job), project_id=job["project_id"] if job["status"] == "DONE" else None)
    except sqlite3.ProgrammingError:  # the server stopped and closed its database; its next start ends the job
        logger.info("Import %s was interrupted: the server stopped", job_id)


def _fetch_and_adopt(
    sched: BrokerScheduler, job_id: str, on_loop: Callable[..., Any], *, broker_url: str, watch: Handle,
) -> None:
    staging = _staging(sched, job_id)
    at: int | None = None  # the source being read, which a failure names

    def set_source(index: int, **values: Any) -> dict[str, Any]:
        return _change(sched, job_id, lambda job: job["sources"][index].update(values))

    try:
        job = _load(sched, job_id)
        sources = job["sources"]
        places = set()
        for at, source in enumerate(sources):  # everything is looked at before anything is fetched
            found = inspect_place(sched, source["place"], source["branch"])
            place = found.get("url") or os.path.normcase(found["path"])
            if place in places:  # a delivery pushes the same branch name everywhere
                raise PlaceError("sources.same_place", place=found.get("url") or found["path"])
            places.add(place)
            source.update(kind=found["kind"], path=found.get("path"), url=found.get("url"), branch=found["branch"],
                          warnings=found["warnings"], repositories=found.get("repositories") or [])
        for source in sources:
            source["warnings"] = [*left_inside(source["kind"], source.pop("repositories"), places), *source["warnings"]]
        at = None
        init_bare_repo(staging.parent, job_id, seed_initial_commit=False)
        git = git_in(staging)
        git("config", "gc.auto", "0")  # no collection in the background while it is moved
        items, heads, uncommitted = [], {}, {}
        import_ref = f"refs/heads/import/{(sources[0]['branch'] if len(sources) == 1 else None) or IMPORT_BRANCH}"
        for at, source in enumerate(sources):
            set_source(at, state="FETCHING")
            watch.report(step="connect")
            alone = len(sources) == 1
            dest = import_ref if alone else tip_ref(source["source_id"])
            if source["kind"] == "folder":
                commit = take_folder(sched, source["path"], staging, dest, watch=watch)
            else:
                commit = fetch_commits(sched, source, staging, dest, watch=watch)
            if source["kind"] == "git_url":
                source["warnings"] = tree_warnings(git, commit)
            if not alone:
                heads[source["folder"]] = compose.lift(staging, compose.Source(source["source_id"], source["folder"]), commit)
            if source.get("uncommitted") and source["kind"] == "git_dir":
                uncommitted[source["folder"]], said = take_uncommitted(source["path"], staging, source["branch"], commit)
                source["warnings"] = [*said, *source["warnings"]]
            items.append({**{key: source[key] for key in ("source_id", "folder", "kind", "path", "url", "branch")},
                          "taken_commit": commit})
            set_source(at, state="READY", messages=source["warnings"])
        at = None
        watch.report(step="finish")
        if heads:
            first = compose.compose(staging, heads, made_by(job["created_ts"]), "Put together " + ", ".join(heads))
            again(compose.move_ref, staging, SYNC_REF, first, None)
        else:
            first = uncommitted.get(sources[0]["folder"]) or items[0]["taken_commit"]
            uncommitted = {}
        for folder, taken in uncommitted.items():
            first = lay_into(staging, first, folder, taken) if taken else first
        git("update-ref", import_ref, first)
        git("config", "--unset", "gc.auto")
        on_loop(_adopt, sched, job_id, items, first, broker_url=broker_url)
        return
    except JobEnded:
        return
    except PlaceError as exc:
        reason = exc.i18n
    except compose.ComposeError as exc:
        logger.warning("Import %s failed: %s", job_id, exc)
        reason = compose_refusal(exc).i18n
    except Exception as exc:  # noqa: BLE001 - the job must end, and says no more than the kind of error
        logger.exception("Import %s failed", job_id)
        reason = msg("places.internal", error=type(exc).__name__)
    finally:
        _discard(staging)
    try:
        if at is not None:
            job = set_source(at, state="FAILED", messages=[reason])
            reason = msg("places.of_folder", folder=job["sources"][at]["folder"], reason=reason)
        on_loop(lambda: _end_job(sched, _load(sched, job_id), reason))
    except JobEnded:
        pass
    except Exception:  # the server is stopping: its next start ends the job
        logger.exception("Could not record how import %s ended", job_id)


# ------------------------------------------------------------------ routes


def register_live_source_import_routes(
    app: FastAPI, *, cfg: BrokerConfig, sched: BrokerScheduler, broker_url: str,
    get_embedded_node_id: Callable[[], str | None],
) -> None:
    threads: dict[str, threading.Thread] = {}
    watches: dict[str, Handle] = {}
    app.state.source_import_threads = threads

    def entries(body: dict[str, Any], key: str) -> list[dict[str, Any]]:
        listed = body.get(key)
        if not isinstance(listed, list) or not listed or not all(isinstance(entry, dict) for entry in listed):
            raise ValueError(tr("places.list_needed"))
        if len(listed) > MAX_SOURCES:
            raise ValueError(tr("places.too_many", max=MAX_SOURCES))
        return listed

    def refuse_other_computer(entry: dict[str, Any]) -> None:
        if entry.get("node_id") and entry["node_id"] != get_embedded_node_id():
            raise PlaceError("places.other_computer")

    @app.post("/api/live/source-imports/check")
    async def live_check_source_places(body: dict[str, Any], response: Response) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        try:
            listed = entries(body, "places")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        async def look(entry: dict[str, Any]) -> dict[str, Any]:
            answer = {"place": shown_place(entry.get("place")), "kind": None, "branch": None, "warnings": [],
                      "open_in": [], "error": None}

            def ask() -> dict[str, Any]:
                recorded = str(entry.get("recorded") or "")
                found = inspect_place(
                    sched, entry.get("place"), str(entry.get("branch") or "").strip(), find=str(entry.get("find") or "").strip()[:200],
                    recorded=recorded if _COMMIT.fullmatch(recorded) else None,
                )
                open_in = sched.projects_with_place(path=found.get("path"), url=found.get("url"))
                return {**found, "open_in": [project for project in open_in if project["project_id"] != body.get("project_id")]}

            try:
                refuse_other_computer(entry)
                found = await asyncio.wait_for(asyncio.to_thread(ask), timeout=CHECK_TIMEOUT_SEC)
                if waiting := found.get("uncommitted"):
                    found["uncommitted"] = {**waiting, "reason": text(waiting["reason"]) or None}
                return {**answer, **found, "warnings": [text(warning) for warning in found["warnings"]]}
            except PlaceError as exc:
                return {**answer, "error": exc.words()}
            except TimeoutError:
                return {**answer, "error": tr("import.folder_slow")}

        answers = await asyncio.gather(*(look(entry) for entry in listed))
        folders: list[str] = []
        places: set[str] = set()
        for answer in answers:
            folders.append(propose_folder_name(answer.get("path") or answer.get("url") or answer["place"], folders))
            answer["folder"] = folders[-1]
            if place := answer.get("url") or os.path.normcase(answer.get("path") or ""):
                if place in places:
                    answer["error"] = tr("sources.same_place", place=answer["place"])
                places.add(place)
        return {"places": answers}

    def new_job(body: dict[str, Any]) -> dict[str, Any]:
        """The job as it is recorded, or ValueError in words. Holds each place in its checked form: an address with a
        credential in it is refused here, and appears nowhere."""
        key = str(body.get("idempotency_key") or "").strip()
        if not key:
            raise ValueError(tr("places.key_needed"))
        name = str(body.get("name") or "").strip()
        if not 0 < len(name) <= NAME_LIMIT:
            raise ValueError(tr("places.name_needed"))
        listed = entries(body, "sources")
        sources: list[dict[str, Any]] = []
        for entry in listed:
            alone = len(listed) == 1 and not entry.get("folder")
            folder = check_folder_name(
                propose_folder_name(shown_place(entry.get("place"))) if alone else entry.get("folder"),
                [source["folder"] for source in sources],
            )
            try:
                refuse_other_computer(entry)
                place = parse_place(entry.get("place"))
            except PlaceError as exc:
                raise ValueError(tr("places.of_folder", folder=folder, reason=exc.words())) from None
            sources.append({"folder": folder, "place": place.get("url") or place["path"],
                            "branch": str(entry.get("branch") or "").strip() or None,
                            "uncommitted": entry.get("uncommitted") is True})
        asked = json.dumps([name, sources], ensure_ascii=False)
        now = time.time()
        return {
            "job_id": "imp-" + hashlib.sha256(key.encode("utf-8", "replace")).hexdigest()[:16],
            "asked": hashlib.sha256(asked.encode("utf-8", "replace")).hexdigest(), "name": name, "status": "RUNNING",
            "project_id": None, "message_i18n": None, "created_ts": now, "started_at": utc_now_iso(),
            "finished_at": None,
            "sources": [{**source, "source_id": f"src-{uuid.uuid4().hex[:10]}", "state": "WAITING", "messages": []}
                        for source in sources],
        }

    @app.post("/api/live/source-imports")
    async def live_start_source_import(body: dict[str, Any]) -> dict[str, Any]:
        try:
            job = new_job(body)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not body.get("open_again") and not _load(sched, job["job_id"]):
            await asyncio.to_thread(refuse_open_already, job)
        return {"job": start(job)}

    def refuse_open_already(job: dict[str, Any]) -> None:
        projects: dict[str, dict[str, Any]] = {}
        for source in job["sources"]:
            place = parse_place(source["place"])
            for project in sched.projects_with_place(path=place.get("path"), url=place.get("url")):
                projects.setdefault(project["project_id"], project)
        if projects:
            raise HTTPException(status_code=409, detail={
                "code": "open_already", "projects": list(projects.values()),
                "message": tr("places.open_already", projects=", ".join(project["name"] for project in projects.values())),
            })

    def start(job: dict[str, Any]) -> dict[str, Any]:
        job_id = job["job_id"]
        with sched.storage.transaction() as conn:
            started = conn.execute(
                "INSERT OR IGNORE INTO broker_meta (key, value) VALUES (?, ?)",
                (JOB_KEY + job_id, json.dumps(job, ensure_ascii=False)),
            ).rowcount
        if not started:
            known = _load(sched, job_id)
            if known["asked"] != job["asked"]:
                raise HTTPException(status_code=409, detail=tr("places.key_used"))
            return _view(known)
        loop = asyncio.get_running_loop()

        def on_loop(call: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
            async def run() -> Any:
                return call(*args, **kwargs)

            return asyncio.run_coroutine_threadsafe(run(), loop).result()

        watch = watches[job_id] = sched.activities.begin(**_as_activity(job), step="connect")
        thread = threading.Thread(
            target=_run_job, args=(sched, job_id, on_loop), kwargs={"broker_url": broker_url, "watch": watch},
            name=f"source-import-{job_id}", daemon=True,
        )
        threads[job_id] = thread
        thread.start()
        return _view(job)

    # The example opens its own folder and names the project's ID (`ma_core/example.py`).
    app.state.open_places = lambda body, id_from: start({**new_job(body), "id_from": id_from})

    def again(id: str) -> str:
        job = _load(sched, id.partition(":")[2])
        new = new_job({
            "idempotency_key": uuid.uuid4().hex, "name": job["name"],
            "sources": [{key: source[key] for key in ("place", "folder", "branch", "uncommitted") if key in source}
                        for source in job["sources"]],
        })
        with sched.storage.transaction() as conn:
            conn.execute(
                "UPDATE broker_meta SET key = ? WHERE key = ?", (TEAM_WAITS_KEY + new["job_id"], TEAM_WAITS_KEY + job["job_id"]),
            )
        return "sources:" + start(new)["job_id"]

    sched.activities.add_source("sources", Source(lambda: _ended_imports(sched), retry=again))

    @app.get("/api/live/source-imports/{job_id}")
    async def live_source_import(job_id: str, response: Response) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        job = _load(sched, job_id)
        if job and job["status"] == "RUNNING" and sched.activities.silent_for(f"sources:{job_id}") > SILENCE_SEC:
            _end_job(sched, job, msg("places.too_slow"))
            job = _load(sched, job_id)
            if job_id in watches:
                watches[job_id].end(*_end_state(job))
        if not job:
            raise HTTPException(status_code=404, detail=tr("places.no_job"))
        return {"job": _view(job)}

    @app.delete("/api/live/source-imports/{job_id}")
    async def live_forget_source_import(job_id: str) -> dict[str, Any]:
        job = _load(sched, job_id)
        if job and job["status"] != "FAILED":
            raise HTTPException(status_code=409, detail=tr("places.not_failed"))
        with sched.storage.transaction() as conn:
            conn.execute("DELETE FROM broker_meta WHERE key = ?", (JOB_KEY + job_id,))
        sched.activities.forget(f"sources:{job_id}")
        return {"job_id": job_id}
