"""B212: the code a planner's turn is about is on its computer before its model starts.

- A turn waits on its Worker for that, as long as data keeps coming. Every report that says something new (`transfer`)
  gives the turn's lease its whole time again, so a Worker that is gone, or a line that brings nothing, still ends the
  turn (invariant 7); the time for the model begins after the waiting.
- When the download fails for good, the turn ends without having been one: no failure is counted, and nothing is tried
  again by itself. What it was started for is set aside in `brains.code_holds_json` with its event numbers, while the
  Brain's cursor (`turn_seq`) goes on, so that its other conversations are answered. It is given back when the code
  arrives (`_give_back_in_tx`), and with the next event of the same conversation. The same is done with what is asked
  of a project whose first code is still being imported.
- `fetch_code` brings the code ahead: when a Brain gets a project, when code comes in, and when the operator has a failed
  download done again.

How far a transfer is, is held in memory only (`activities.py`); that there was one, and how it ended, is in the payload
of its diagnostic (`transfers`).
"""

from __future__ import annotations

import time
from sqlite3 import Connection
from typing import Any

from ma_broker.scheduling.activities import Source, activity, transfer_error
from ma_broker.scheduling.common import StateConflictError
from ma_broker.scheduling.dispatch import _WORKER_STALE_AFTER_SEC
from ma_broker.scheduling.progress import sanitize_transfer
from ma_core.config import utc_now_iso
from ma_core.messages import english, msg, text, tr

# The Worker reports how a transfer of code goes, can end one when asked, and waits for a turn's code.
CODE_TRANSFER_CAPABILITY = "code.transfers"
STOPPABLE_SQL = "('fetch_code', 'import_push', 'sync_from_node')"  # transfers of code that are a diagnostic of their own
# No sign of a fetch ahead for this long: its Worker is gone. The Worker itself gives a silent line up much earlier.
FETCH_SILENCE_SEC = 1200
_DAY = 24 * 3600


class PlannerCodeMixin:
    def _start_planner_code(self) -> None:
        self.activities.add_source("turn", Source(
            self._turn_transfers, cancel=self._stop_turn_transfer, retry=self._fetch_turn_code_again,
        ))

    # ------------------------------------------------------------------ a transfer as its Worker reports it

    def _record_transfer(self, diag_id: str, row: dict[str, Any], said: Any) -> dict[str, Any]:
        """`said`: by project, `{step, percent, bytes, rate}` or how it ended, `{state, error}`."""
        payload = self.storage.loads(row["payload_json"], {})
        about = {item["project_id"] for name in ("code", "review") for item in payload.get(name) or []}
        said = {project_id: sanitize_transfer(now) for project_id, now in said.items()} if isinstance(said, dict) else {None: None}
        if not said.keys() <= about or None in said.values():
            raise ValueError("transfer must say how far the code of this turn's projects is")
        known = payload.get("transfers") or {}
        moved = False
        for project_id, now in said.items():
            id = _activity_id(row["kind"], diag_id, project_id)
            record = known.get(project_id)
            if record and record["state"] != "running":
                continue
            if record is None:
                record = known[project_id] = {"state": "running", "started_at": utc_now_iso()}
                moved = True
            if now.get("state"):
                record.update(now, ended_at=utc_now_iso())
                self.activities.worker_ended(id)
                moved = True
            elif self.activities.worker_report(id, **now):
                moved = True
        if not moved:
            return {"diag_id": diag_id}
        now_ts = time.time()
        with self.storage.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            updated = conn.execute(
                "UPDATE node_diagnostics SET payload_json = json_set(payload_json, '$.transfers', json(?))"
                " WHERE diag_id = ? AND finished_at IS NULL", (self.storage.dumps(known), diag_id),
            ).rowcount
            if row["kind"] == "brain_turn":
                updated = updated and self._renew_turn_in_tx(conn, diag_id, now_ts)
            else:
                conn.execute("UPDATE node_diagnostics SET dispatched_at = ? WHERE diag_id = ?", (now_ts, diag_id))
        if not updated:
            raise StateConflictError(f"Diagnostic '{diag_id}' is over")
        for record in self._transfer_records(diag_id):
            if record["project_id"] in said:
                self.activities.changed(record)
        return {"diag_id": diag_id}

    def _record_code_sent(self, diag_id: str, row: dict[str, Any], said: Any) -> dict[str, Any]:
        """A project's code on its way here from another computer: only the numbers. How it stands says the diagnostic."""
        project_id = self.storage.loads(row["payload_json"], {})["project_id"]
        now = sanitize_transfer(said.get(project_id)) if isinstance(said, dict) else None
        if now is None:
            raise ValueError("transfer must say how far the code of this project is")
        if row["status"] != "RUNNING":
            raise StateConflictError(f"Diagnostic '{diag_id}' is over")
        if "step" in now:
            self.activities.worker_report(f"diag:{diag_id}", **now)
            self._tell_diagnostic(diag_id, row["kind"])
        return {"diag_id": diag_id}

    def _node_transfers_code(self, node_id: str) -> bool:
        row = self.storage.query_one("SELECT registration_json FROM worker_nodes WHERE node_id = ?", (node_id,)) or {}
        return CODE_TRANSFER_CAPABILITY in (self.storage.loads(row.get("registration_json"), {}).get("worker_capabilities") or [])

    def _transfer_records(self, diag_id: str | None = None) -> list[dict[str, Any]]:
        """The transfers of code for planners, as activities: of turns, and those ahead of one."""
        records: list[dict[str, Any]] = []
        for row in self.storage.query_all(
            "SELECT diag_id, node_id, agent_id, kind, status, payload_json, result_json, created_at, finished_at"
            " FROM node_diagnostics WHERE kind IN ('brain_turn', 'fetch_code')"
            " AND json_extract(payload_json, '$.transfers') IS NOT NULL"
            + (" AND diag_id = ?" if diag_id else " AND (finished_at IS NULL OR created_at > ?)"),
            (diag_id or _iso(time.time() - _DAY),),
        ):
            payload = self.storage.loads(row["payload_json"], {})
            for project_id, kept in payload["transfers"].items():
                state, ended, error = kept["state"], kept.get("ended_at"), kept.get("error")
                if row["finished_at"] and state == "running":  # its own end was not heard: as the whole ended
                    ended = row["finished_at"]
                    state = "cancelled" if payload.get("stop_requested_at") else "done" if row["status"] == "PASSED" else "failed"
                    why = (self.storage.loads(row["result_json"], {}) or {}).get("code_failed") or {}
                    error = why.get(project_id) or {"code": "interrupted", "message": ""} if state == "failed" else None
                records.append(activity(
                    _activity_id(row["kind"], row["diag_id"], project_id),
                    f"planner_code:{payload['brain_id']}:{project_id}", "planner_code",
                    subject=(self.get_project(project_id) or {}).get("name") or project_id,
                    started_at=kept["started_at"], project_id=project_id, node_id=row["node_id"], agent_id=row["agent_id"],
                    **{"from": "server", "to": row["node_id"]}, state=state, updated_at=ended or kept["started_at"],
                    ended_at=ended, error=error and transfer_error(error["code"], error["message"]),
                    can_cancel=True, can_retry=True,
                ))
        return records

    def _turn_transfers(self) -> list[dict[str, Any]]:
        return [record for record in self._transfer_records() if record["id"].startswith("turn:")]

    def _stop_turn_transfer(self, id: str) -> None:
        """Nobody can answer without the code, so this ends the planner's answer too."""
        self.stop_turn(id.split(":")[1])

    def _fetch_turn_code_again(self, id: str) -> str:
        _, diag_id, project_id = id.split(":")
        row = self.storage.query_one("SELECT payload_json FROM node_diagnostics WHERE diag_id = ?", (diag_id,))
        return self.fetch_planner_code(self.storage.loads(row["payload_json"])["brain_id"], project_id)

    # ------------------------------------------------------------------ what waits for code

    def _keep_for_code_in_tx(
        self, conn: Connection, brain: dict[str, Any], *, event_seqs: list[int], conversation_id: str | None,
        project_ids: list[str], error: dict[str, Any] | None,
    ) -> None:
        """Set aside what a turn was, or would have been, started for. `error` None: the project's first code is on
        its way."""
        holds = [
            {**hold, "event_seqs": [seq for seq in hold["event_seqs"] if seq not in event_seqs]}
            for hold in self._code_holds_in_tx(conn, brain["brain_id"])
        ]
        holds.append({
            "project_ids": project_ids, "conversation_id": conversation_id, "event_seqs": event_seqs,
            "wake": bool(brain["turn_wake"]) and not event_seqs, "given_back": False, "error": error, "at": utc_now_iso(),
        })
        self._store_code_holds_in_tx(conn, brain["brain_id"], holds)

    def _settle_code_holds_in_tx(self, conn: Connection, brain_id: str, event_seqs: list[int], *, done: bool) -> None:
        """A turn ended that was started for these events: they are done with, or it is tried again with them."""
        holds = self._code_holds_in_tx(conn, brain_id)
        for hold in holds:
            left = [seq for seq in hold["event_seqs"] if seq not in event_seqs]
            if len(left) < len(hold["event_seqs"]):
                hold.update({"event_seqs": left} if done else {"given_back": True})
        if holds:
            self._store_code_holds_in_tx(conn, brain_id, holds)

    def _give_back_in_tx(
        self, conn: Connection, *, project_id: str | None = None, node_id: str | None = None, brain_id: str | None = None,
    ) -> list[str]:
        """What waited for the project's code (None: for any), on that computer, by that Brain. Returns the Brains."""
        found: list[str] = []
        for row in conn.execute(
            "SELECT brain_id, managed_node_id FROM brains WHERE code_holds_json IS NOT NULL AND revoked_at IS NULL",
        ).fetchall():
            if node_id not in (None, row["managed_node_id"]) or brain_id not in (None, row["brain_id"]):
                continue
            holds = self._code_holds_in_tx(conn, row["brain_id"])
            now = [hold for hold in holds if not hold["given_back"] and (project_id is None or project_id in hold["project_ids"])]
            if not now:
                continue
            for hold in now:
                hold["given_back"] = True
            if any(hold["wake"] for hold in now):
                conn.execute("UPDATE brains SET turn_wake = 1 WHERE brain_id = ?", (row["brain_id"],))
            self._store_code_holds_in_tx(conn, row["brain_id"], holds)
            found.append(row["brain_id"])
        return found

    def _code_holds_in_tx(self, conn: Connection, brain_id: str) -> list[dict[str, Any]]:
        row = conn.execute("SELECT code_holds_json FROM brains WHERE brain_id = ?", (brain_id,)).fetchone()
        return self.storage.loads(row["code_holds_json"], []) if row else []

    def _store_code_holds_in_tx(self, conn: Connection, brain_id: str, holds: list[dict[str, Any]]) -> None:
        kept = [hold for hold in holds if hold["event_seqs"] or (hold["wake"] and not hold["given_back"])]
        conn.execute(
            "UPDATE brains SET code_holds_json = ? WHERE brain_id = ?",
            (self.storage.dumps(kept) if kept else None, brain_id),
        )

    def _drop_code_holds_in_tx(self, conn: Connection, project_id: str) -> None:
        """The project is deleted: nothing waits for its code any more."""
        for row in conn.execute("SELECT brain_id FROM brains WHERE code_holds_json IS NOT NULL").fetchall():
            holds = self._code_holds_in_tx(conn, row["brain_id"])
            for hold in holds:
                hold["project_ids"] = [one for one in hold["project_ids"] if one != project_id]
            self._store_code_holds_in_tx(conn, row["brain_id"], [hold for hold in holds if hold["project_ids"]])

    def _without_held(self, conn: Connection, backlog: list[dict[str, Any]], holds: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The backlog without what waits for code, except where something new happened in the same conversation: then the
        whole of it is tried again."""
        held = {seq for hold in holds if not hold["given_back"] for seq in hold["event_seqs"]}
        if not held:
            return backlog
        runs: dict[str, str | None] = {}
        lively = {self._event_conversation(conn, evt, runs) for evt in backlog if evt["seq"] not in held}
        return [evt for evt in backlog if evt["seq"] not in held or self._event_conversation(conn, evt, runs) in lively]

    def _first_code_coming_in_tx(self, conn: Connection, project_ids: set[str]) -> bool:
        """None of these projects has code yet, and at least one is getting it now."""
        coming = False
        for project_id in project_ids:
            row = conn.execute("SELECT integration_commit FROM projects WHERE project_id = ?", (project_id,)).fetchone()
            if row is None or row["integration_commit"]:
                return False
            coming = coming or self.activities.runs(f"import:{project_id}") or conn.execute(
                "SELECT 1 FROM node_diagnostics WHERE kind = 'import_push' AND status IN ('PENDING', 'RUNNING')"
                " AND json_extract(payload_json, '$.project_id') = ?", (project_id,),
            ).fetchone() is not None
        return coming

    def _take_held_in_tx(self, conn: Connection, brain_id: str, conversation_id: str) -> list[int]:
        """The conversation goes to another planner: the events that waited for it here, which wait no longer."""
        holds = self._code_holds_in_tx(conn, brain_id)
        self._store_code_holds_in_tx(conn, brain_id, [hold for hold in holds if hold["conversation_id"] != conversation_id])
        return [seq for hold in holds if hold["conversation_id"] == conversation_id for seq in hold["event_seqs"]]

    def code_wait_view(self, brain_id: str, conversation_id: str) -> dict[str, Any] | None:
        """For the page: what this conversation's messages wait for. `coming`: its code is on the way to the planner's
        computer; `importing`: the project's first code is on its way to the server; `failed`: it did not come, and `error`
        says why. `activity`: what to show the progress of, to stop, or to do again."""
        brain = self.storage.query_one(
            "SELECT lease_holder, turn_conversation_id, code_holds_json FROM brains WHERE brain_id = ?", (brain_id,),
        )
        if brain is None:
            return None
        if brain["lease_holder"] and brain["turn_conversation_id"] == conversation_id:
            now = next((one for one in self._transfer_records(brain["lease_holder"]) if one["state"] == "running"), None)
            return {"state": "coming", "activity": now["id"], "error": None} if now else None
        hold = next((
            one for one in reversed(self.storage.loads(brain["code_holds_json"], []))
            if one["conversation_id"] == conversation_id and not one["given_back"]
        ), None)
        if hold is None:
            return None
        project_id, error = hold["project_ids"][0], hold["error"]
        key = f"planner_code:{brain_id}:{project_id}" if error else f"import:{project_id}"
        found = next((one for one in self.activities.view() if one["key"] == key), None)
        if found and found["state"] == "running":
            return {"state": "coming" if error else "importing", "activity": found["id"], "error": None}
        error = found and found["error"] or error and transfer_error(error["code"], error["message"])
        return {
            "state": "failed", "activity": found and found["id"],
            "error": error and {"code": error["code"], "message": text(error["message"], None)},
        }

    # ------------------------------------------------------------------ ahead of a turn

    def fetch_planner_code(self, brain_id: str, project_id: str) -> str:
        """Have the planner's computer fetch the project's code now. Returns the activity's ID."""
        with self.storage.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            diag = self._fetch_code_in_tx(conn, brain_id, project_id, asked=True)
        if diag is None:
            raise StateConflictError(tr("activity.cannot_retry"))
        self._push_worker_signal(diag["node_id"], {"type": "diagnostic.run", "diag_id": diag["diag_id"], "kind": "fetch_code"})
        return _activity_id("fetch_code", diag["diag_id"], project_id)

    def _fetch_code_in_tx(
        self, conn: Connection, brain_id: str, project_id: str, *, asked: bool, commit: str | None = None, branch: str | None = None,
    ) -> dict[str, Any] | None:
        """None when it cannot be done: no managed planner, a computer that is away or too old, no code yet. `asked` by
        the operator: it is listed from the start, not only when something really has to be fetched. `commit` on `branch`:
        another one than the integration commit (`source_branches.py`)."""
        row = conn.execute(
            "SELECT b.managed_node_id, b.project_ids_json, p.config_json, p.integration_commit, w.registration_json"
            " FROM brains b JOIN projects p ON p.project_id = ? JOIN worker_nodes w ON w.node_id = b.managed_node_id"
            " WHERE b.brain_id = ? AND b.managed = 1 AND b.revoked_at IS NULL AND b.turn_executor IS NOT NULL"
            " AND w.status != 'OFFLINE' AND w.last_seen_at > ?", (project_id, brain_id, time.time() - _WORKER_STALE_AFTER_SEC),
        ).fetchone()
        if row is None or not row["integration_commit"] or project_id not in self.storage.loads(row["project_ids_json"], []) \
                or CODE_TRANSFER_CAPABILITY not in (self.storage.loads(row["registration_json"], {}).get("worker_capabilities") or []):
            return None
        running = conn.execute(
            "SELECT diag_id, node_id, payload_json FROM node_diagnostics WHERE kind = 'fetch_code' AND node_id = ?"
            " AND status IN ('PENDING', 'RUNNING') AND json_extract(payload_json, '$.code[0].project_id') = ?"
            + (" AND json_extract(payload_json, '$.code[0].integration_commit') = ?" if commit else ""),
            (row["managed_node_id"], project_id, *([commit] if commit else [])),
        ).fetchone()
        now = utc_now_iso()
        listed = {"transfers": {project_id: {"state": "running", "started_at": now}}} if asked else {}
        if running is not None:
            if listed and "transfers" not in self.storage.loads(running["payload_json"], {}):
                conn.execute(
                    "UPDATE node_diagnostics SET payload_json = json_set(payload_json, '$.transfers', json(?)) WHERE diag_id = ?",
                    (self.storage.dumps(listed["transfers"]), running["diag_id"]),
                )
            return dict(running)
        branch = branch or (self.storage.loads(row["config_json"], {}).get("git") or {}).get("integration_branch", "agent/integration")
        return self._insert_node_diagnostic(conn, row["managed_node_id"], "fetch_code", self._brain_agent_id(brain_id), {
            "brain_id": brain_id, "code": [{
                "project_id": project_id, "integration_branch": branch.removeprefix("refs/heads/"),
                "integration_commit": commit or row["integration_commit"], "git_remote_path": f"/git/{project_id}.git",
            }], **listed,
        }, now)

    def _stop_code_fetch(self, id: str) -> None:
        """The operator stops a fetch ahead, or a project's code on its way from another computer. One that no Worker has
        begun ends at once."""
        diag_id = id.partition(":")[2]
        with self.storage.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            nodes = self._stop_fetches_in_tx(conn, "diag_id = ?", diag_id)
        for node_id in nodes:
            self._push_worker_signal(node_id, {"type": "brain.turn_stop"})
        row = self.storage.query_one("SELECT kind FROM node_diagnostics WHERE diag_id = ?", (diag_id,))
        self._tell_diagnostic(diag_id, row["kind"])

    def _stop_fetches_in_tx(self, conn: Connection, which: str, *params: Any) -> list[str]:
        now, reason = utc_now_iso(), "It was stopped"
        ended = {"status": "FAILED", "summary": reason, "checks": [], "refusal": {"code": "cancelled", "reason": reason}}
        return [row["node_id"] for row in conn.execute(
            "UPDATE node_diagnostics SET payload_json = json_set(payload_json, '$.stop_requested_at', ?),"
            " status = CASE status WHEN 'PENDING' THEN 'FAILED' ELSE status END,"
            " result_json = CASE status WHEN 'PENDING' THEN ? ELSE result_json END,"
            " finished_at = CASE status WHEN 'PENDING' THEN ? END"
            f" WHERE kind IN {STOPPABLE_SQL} AND status IN ('PENDING', 'RUNNING') AND {which} RETURNING node_id",
            (now, self.storage.dumps(ended), now, *params),
        ).fetchall()]

    def _stop_code_of_turn_in_tx(self, conn: Connection, node_id: str, payload: dict[str, Any]) -> None:
        """The operator stops a turn that waits for its code: a fetch ahead of the same code goes on no longer either."""
        for project_id, one in (payload.get("transfers") or {}).items():
            if one["state"] == "running":
                self._stop_fetches_in_tx(
                    conn, "kind = 'fetch_code' AND node_id = ? AND json_extract(payload_json, '$.code[0].project_id') = ?",
                    node_id, project_id,
                )

    def _code_came_in(self, project_id: str) -> None:
        """The project's first code, or new commits from outside. Its planners' computers fetch it now, before anybody
        asks something; one that has it already says so at once."""
        with self.storage.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            self._give_back_in_tx(conn, project_id=project_id)
            nodes = {diag["node_id"] for brain in conn.execute(
                "SELECT brain_id FROM brains WHERE managed = 1 AND revoked_at IS NULL",
            ).fetchall() if (diag := self._fetch_code_in_tx(conn, brain["brain_id"], project_id, asked=False))}
        for node_id in nodes:
            self._push_worker_signal(node_id, {"type": "brain.wake"})
        for listener in self.code_listeners:
            listener(project_id)

    def _code_fetched_in_tx(self, conn: Connection, row: dict[str, Any], passed: bool) -> None:
        if passed:
            for item in self.storage.loads(row["payload_json"], {}).get("code") or []:
                self._give_back_in_tx(conn, project_id=item["project_id"], node_id=row["node_id"])

    def _fetches_of_restarted_worker_in_tx(self, conn: Connection, node_id: str) -> None:
        """The Worker's previous process was at work on these; the new one begins again."""
        conn.execute(
            "UPDATE node_diagnostics SET status = 'PENDING' WHERE node_id = ? AND kind = 'fetch_code' AND status = 'RUNNING'",
            (node_id,),
        )

    def reap_code_fetches(self, *, now_ts: float | None = None) -> None:
        """End a fetch ahead that nothing was heard of for too long."""
        since = (time.time() if now_ts is None else now_ts) - FETCH_SILENCE_SEC
        summary = msg("transfer.interrupted")
        for row in self.storage.query_all(
            "SELECT diag_id FROM node_diagnostics WHERE kind = 'fetch_code' AND status IN ('PENDING', 'RUNNING')"
            " AND COALESCE(dispatched_at, 0) < ? AND created_at < ?", (since, _iso(since)),
        ):
            self.record_diagnostic_result(
                diag_id=row["diag_id"], result={"status": "FAILED", "summary": english(summary), "checks": []},
            )


def _activity_id(kind: str, diag_id: str, project_id: str) -> str:
    return f"diag:{diag_id}" if kind == "fetch_code" else f"turn:{diag_id}:{project_id}"


def _iso(ts: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))
