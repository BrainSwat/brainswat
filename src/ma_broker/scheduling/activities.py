"""What takes a while and can be watched: downloads, transfers and installations (F98, B209).

This is a view and no store. What happened is recorded where it always was: `node_diagnostics` for what a Worker does,
an upstream job, a `source_import:` row, the Office download. `view` reads those, each through its `Source`, and adds the
newest numbers, which are held here in memory only. What the server does itself reports through a `Handle` (`begin`).

`Activity` is the shape the page knows (`app/src/activity.ts`). A number nobody knows is None, never a guess.
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from ma_broker.scheduling.common import StateConflictError
from ma_broker.scheduling.dispatch import _utc_timestamp
from ma_core.config import utc_now_iso
from ma_core.messages import MESSAGES, msg, text, tr

DONE_SHOWN_SEC = 60
FAILED_SHOWN_SEC = 24 * 3600
SIGNAL_INTERVAL_SEC = 1.0
NUMBERS = ("percent", "bytes", "total", "rate")
DIAGNOSTICS = {"install_cli": "install", "update_cli": "update", "import_push": "import", "sync_from_node": "sync"}


def activity(id: str, key: str, kind: str, *, subject: str, started_at: str, **more: Any) -> dict[str, Any]:
    """`error` is `{code, message}`, where `message` may be a `msg()`. `can_cancel` and `can_retry` say whether that can
    be done to this kind of thing at all; the page gets them for the state it is in."""
    return {
        "id": id, "key": key, "kind": kind, "project_id": None, "node_id": None, "agent_id": None, "subject": subject,
        "from": None, "to": None, "state": "running", "step": None, "percent": None, "bytes": None, "total": None,
        "rate": None, "started_at": started_at, "updated_at": started_at, "ended_at": None, "error": None,
        "can_cancel": False, "can_retry": False, **more,
    }


@dataclass(frozen=True)
class Source:
    """Where the activities whose ID begins with `<name>:` are recorded, and what can be done to one of them."""

    records: Callable[[], Iterable[dict[str, Any]]]
    cancel: Callable[[str], Any] | None = None
    retry: Callable[[str], str] | None = None  # starts it again; the ID of the new one


class Handle:
    """What the server does itself; `report` and `end` may be called from any thread. `cancelled` is set when the user
    stops it: whoever does the work looks at it."""

    def __init__(self, owner: Activities, record: dict[str, Any]) -> None:
        self._owner, self.record = owner, record
        self.cancelled = threading.Event()

    def report(self, *, step: str | None = None, **numbers: float | None) -> None:
        """How far it is: `percent`, `bytes`, `total`, `rate`. A step begins without the numbers of the one before."""
        self._owner.report(self, step, numbers)

    def end(self, state: str = "done", error: dict[str, Any] | None = None, **more: Any) -> None:
        """`error`: `{code, message}` as in `activity`. `more`: what is known only now, such as the project it made."""
        self._owner.end(self, state, error, **more)


class Activities:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sources: dict[str, Source] = {}
        self._running: dict[str, Handle] = {}  # and what ended lately
        self._numbers: dict[str, dict[str, Any]] = {}  # of what a Worker does, by activity
        self._told: dict[str, tuple[Any, float]] = {}
        self._listen: tuple[asyncio.AbstractEventLoop, Callable[[dict[str, Any]], None]] | None = None

    def tell(self, loop: asyncio.AbstractEventLoop, listener: Callable[[dict[str, Any]], None]) -> None:
        """Hand every change to `listener`, on `loop`."""
        self._listen = (loop, listener)

    def add_source(self, name: str, source: Source) -> None:
        self._sources[name] = source

    # ------------------------------------------------------------------ what happens

    def begin(self, id: str, key: str, kind: str, *, subject: str, **more: Any) -> Handle:
        handle = Handle(self, activity(id, key, kind, subject=subject, started_at=utc_now_iso(), **more))
        with self._lock:
            now = time.time()
            for old in [i for i, h in self._running.items() if _is_over(h.record, now)]:
                del self._running[old]
            self._running[id] = handle
        self._signal(handle.record)
        return handle

    def report(self, handle: Handle, step: str | None, numbers: dict[str, float | None]) -> None:
        with self._lock:
            if handle.record["state"] != "running":
                return
            _update(handle.record, step, numbers)
            record = dict(handle.record)
        self._signal(record)

    def end(self, handle: Handle, state: str, error: dict[str, Any] | None, **more: Any) -> None:
        with self._lock:
            if handle.record["state"] != "running":
                return
            now = utc_now_iso()
            handle.record.update(state=state, error=error, updated_at=now, ended_at=now, rate=None, **more)
            record = dict(handle.record)
        self._signal(record)

    def worker_report(self, id: str, *, step: str | None = None, **numbers: float | None) -> bool:
        """New numbers of something a Worker does. Its own record says what it is and whether it runs. Returns whether it
        got any further since the last report."""
        with self._lock:
            now = self._numbers.setdefault(id, {"step": None})
            before = [now.get(name) for name in ("step", "percent", "bytes")]
            _update(now, step, numbers)
            return [now.get(name) for name in ("step", "percent", "bytes")] != before

    def worker_ended(self, id: str) -> None:
        with self._lock:
            self._numbers.pop(id, None)

    def with_numbers(self, record: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            return {**record, **self._numbers.get(record["id"], {})} if record["state"] == "running" else record

    def changed(self, record: dict[str, Any]) -> None:
        """Tell the pages how something a Worker does stands."""
        if record["state"] != "running":
            self.worker_ended(record["id"])
        self._signal(self.with_numbers(record))

    def _signal(self, record: dict[str, Any]) -> None:
        now, said = time.monotonic(), (record["state"], record["step"], record["started_at"])
        with self._lock:
            before = self._told.get(record["id"])
            if before and before[0] == said and now - before[1] < SIGNAL_INTERVAL_SEC:
                return
            if record["state"] == "running":
                self._told[record["id"]] = (said, now)
            else:
                self._told.pop(record["id"], None)
        if self._listen is None:
            return
        loop, listener = self._listen
        try:
            loop.call_soon_threadsafe(listener, dict(record))
        except RuntimeError:  # the server is stopping
            pass

    def runs(self, key: str) -> bool:
        """Whether the server itself is at work on this now."""
        with self._lock:
            return any(handle.record["key"] == key and handle.record["state"] == "running" for handle in self._running.values())

    def forget(self, id: str) -> None:
        """What ended is not listed any more. A `Source` that keeps a record of it has to forget it too."""
        with self._lock:
            if id in self._running and self._running[id].record["state"] != "running":
                del self._running[id]

    def silent_for(self, id: str) -> float:
        """Seconds since something last said how far it is; endless when nothing is known of it."""
        handle = self._running.get(id)
        heard = _utc_timestamp((handle.record if handle else self._numbers.get(id, {})).get("updated_at"))
        return time.time() - heard if heard else float("inf")

    # ------------------------------------------------------------------ the list

    def view(self) -> list[dict[str, Any]]:
        """One of each key: what runs, else what ended last, which is listed for a day when it failed or was stopped, and
        for a minute when it was done."""
        with self._lock:
            found = {id: dict(handle.record) for id, handle in self._running.items()}
        for source in self._sources.values():
            for record in source.records():
                found.setdefault(record["id"], self.with_numbers(record))
        newest: dict[str, dict[str, Any]] = {}
        for record in sorted(
            found.values(), key=lambda one: (one["state"] == "running", one["ended_at"] or one["started_at"]),
        ):
            newest[record["key"]] = record
        now = time.time()
        return [record for record in newest.values() if not _is_over(record, now)]

    def get(self, id: str) -> dict[str, Any]:
        found = next((record for record in self.view() if record["id"] == id), None)
        if found is None:
            raise LookupError(tr("activity.gone"))
        return found

    def cancel(self, id: str) -> dict[str, Any]:
        record = shown(self.get(id))
        if not record["can_cancel"]:
            raise StateConflictError(tr("activity.cannot_stop" if record["state"] == "running" else "activity.over"))
        handle = self._running.get(id)
        if handle is not None:
            handle.cancelled.set()
        source = self._sources.get(id.partition(":")[0])
        if source is not None and source.cancel is not None:
            source.cancel(id)
        return self.get(id)

    def retry(self, id: str) -> dict[str, Any]:
        source = self._sources.get(id.partition(":")[0])
        if not shown(self.get(id))["can_retry"] or source is None or source.retry is None:
            raise StateConflictError(tr("activity.cannot_retry"))
        return self.get(source.retry(id))


def transfer_error(code: str, message: str) -> dict[str, Any]:
    """Why a transfer failed: our own words for the codes we know (`UpstreamError.code`), else what was said."""
    return {"code": code, "message": msg(f"transfer.{code}") if f"transfer.{code}" in MESSAGES else message}


def _update(record: dict[str, Any], step: str | None, numbers: dict[str, float | None]) -> None:
    if step is not None and step != record["step"]:
        record.update(step=step, **dict.fromkeys(NUMBERS))
    record.update({name: value for name, value in numbers.items() if name in NUMBERS}, updated_at=utc_now_iso())


def _is_over(record: dict[str, Any], now: float) -> bool:
    if record["state"] == "running":
        return False
    ended = _utc_timestamp(record["ended_at"])
    return ended is None or now - ended >= (DONE_SHOWN_SEC if record["state"] == "done" else FAILED_SHOWN_SEC)


def shown(record: dict[str, Any], lang: str | None = None) -> dict[str, Any]:
    """As the page gets it: the reason in the reader's language, and only what can be done now."""
    error = record["error"]
    return {
        **record, "error": error and {"code": error["code"], "message": text(error["message"], lang)},
        "can_cancel": record["can_cancel"] and record["state"] == "running",
        "can_retry": record["can_retry"] and record["state"] in ("failed", "cancelled"),
    }


class ActivitiesMixin:
    """The activities a Worker carries out: each is a row of `node_diagnostics`."""

    def tell_activities(self) -> None:
        """Called on the server's loop when it starts: from then on the open pages hear every change."""
        self.activities.tell(asyncio.get_running_loop(), lambda now: self._tell_pages("activity", None, activity=now))

    def _start_activities(self) -> None:
        self.activities = Activities()
        self.activities.add_source("diag", Source(
            self._diagnostic_activities, cancel=self._stop_code_fetch, retry=self._retry_diagnostic,
        ))
        self.activities.add_source("task", Source(self._task_transfers))
        self._start_planner_code()

    def _diagnostic_activities(self, diag_id: str | None = None) -> list[dict[str, Any]]:
        since = datetime.fromtimestamp(time.time() - FAILED_SHOWN_SEC, timezone.utc).isoformat()
        rows = self.storage.query_all(
            "SELECT diag_id, node_id, kind, status, payload_json, result_json, created_at, finished_at FROM node_diagnostics"
            f" WHERE kind IN ({', '.join('?' * len(DIAGNOSTICS))}) AND (finished_at IS NULL OR finished_at >= ?)"
            + (" AND diag_id = ?" if diag_id else "") + " ORDER BY created_at, rowid",
            (*DIAGNOSTICS, since, *([diag_id] if diag_id else [])),
        )
        return [*(self._diagnostic_activity(row) for row in rows),
                *(record for record in self._transfer_records(diag_id) if record["id"].startswith("diag:"))]

    def _diagnostic_activity(self, row: dict[str, Any]) -> dict[str, Any]:
        payload = self.storage.loads(row["payload_json"], {}) or {}
        result = self.storage.loads(row["result_json"], {}) or {}
        kind = DIAGNOSTICS[row["kind"]]
        state = {"PASSED": "done", "FAILED": "failed"}.get(row["status"], "running")
        if state == "failed" and payload.get("stop_requested_at"):
            state = "cancelled"
        more: dict[str, Any] = {"node_id": row["node_id"], "state": state, "can_retry": True}
        if row["kind"] in ("install_cli", "update_cli"):
            subject, key = payload["cli"], f"install:{row['node_id']}:{payload['cli']}"
            if state == "running":  # what it says it is doing is kept in the row until its result
                more.update(step=result.get("step"), percent=result.get("percent"),
                            total=result["mb"] * 1_000_000 if result.get("mb") else None)
        else:
            project_id = payload["project_id"]
            key = f"{kind}:{project_id}"
            subject = (self.get_project(project_id) or {}).get("name") or project_id
            more.update({
                "project_id": project_id, "from": row["node_id"], "to": "server",
                "can_cancel": not payload.get("stop_requested_at") and (
                    row["status"] == "PENDING" or self._node_transfers_code(row["node_id"])),
            })
        if state != "running":
            more.update(updated_at=row["finished_at"], ended_at=row["finished_at"])
        if state == "failed":
            refusal = result.get("refusal") if isinstance(result.get("refusal"), dict) else {}
            more["error"] = transfer_error(
                str(refusal.get("code") or "failed"), str(refusal.get("reason") or result.get("summary") or "")[:500],
            )
        return activity(f"diag:{row['diag_id']}", key, kind, subject=subject, started_at=row["created_at"], **more)

    def _task_transfers(self, task_id: str | None = None) -> list[dict[str, Any]]:
        """The code that tasks wait for, by the heartbeats of their leases. What became of a task says the task."""
        records = []
        for row in self.storage.query_all(
            "SELECT l.lease_id, l.node_id, l.agent_id, l.progress_json, l.last_heartbeat_at, a.started_at, p.project_id, p.name"
            " FROM leases l JOIN attempts a ON a.task_id = l.task_id AND a.attempt_no = l.attempt_no"
            " JOIN projects p ON p.project_id = a.project_id"
            " WHERE l.status = 'ACTIVE' AND l.stage = 'PREPARING_WORKTREE'"
            " AND json_extract(l.progress_json, '$.transfer') IS NOT NULL" + (" AND l.task_id = ?" if task_id else ""),
            (task_id,) if task_id else (),
        ):
            now = self.storage.loads(row["progress_json"])["transfer"]
            told = datetime.fromtimestamp(row["last_heartbeat_at"], timezone.utc).isoformat()
            records.append(activity(
                f"task:{row['lease_id']}", f"task_code:{row['node_id']}:{row['project_id']}", "task_code",
                subject=row["name"], started_at=row["started_at"], project_id=row["project_id"], node_id=row["node_id"],
                agent_id=row["agent_id"], updated_at=told, ended_at=told if now.get("state") else None,
                **{"from": "server", "to": row["node_id"], **now},
            ))
        return records

    def _tell_diagnostic(self, diag_id: str, kind: str | None) -> None:
        """Called wherever a diagnostic is queued, reports how far it is, or ends."""
        if kind in DIAGNOSTICS or kind == "fetch_code":
            for record in self._diagnostic_activities(diag_id):
                self.activities.changed(record)
        elif kind == "brain_turn":  # one that was stopped ends its transfers without a word from the Worker
            for record in self._transfer_records(diag_id):
                if not _is_over(record, time.time()):
                    self.activities.changed(record)

    def _retry_diagnostic(self, id: str) -> str:
        row = self.storage.query_one("SELECT * FROM node_diagnostics WHERE diag_id = ?", (id.partition(":")[2],))
        payload = self.storage.loads(row["payload_json"], {})
        if row["kind"] == "fetch_code":
            return self.fetch_planner_code(payload["brain_id"], payload["code"][0]["project_id"])
        if row["kind"] == "import_push":
            made = self.request_import_push(
                payload["project_id"], node_id=row["node_id"], path=payload["path"], commit=payload["commit"],
                branch=payload["branch"], embedded_node_id=self.embedded_node_id(),
            )
        elif row["kind"] == "sync_from_node":
            made = self.request_node_sync(payload["project_id"], embedded_node_id=self.embedded_node_id())
        else:
            made = self.enqueue_node_diagnostic(
                node_id=row["node_id"], kind=row["kind"], payload={"cli": payload["cli"]}, operator_cli_request=True,
            )
        return f"diag:{made['diag_id']}"
