"""What runs on an Env, and what ran there lately, for the operator (F101).

A row belongs to one call of a `ma-env` tool and to the Env lock it is called under (`env_locks.py`): it is written with the
request, runs once the lock is granted, and ends in the transaction that ends the hold. So nothing "runs" for ever: when the
agent's computer is lost, the task's lease ends or this server was away, the hold goes and the row ends as `lost`.

`ma-env` sends a few words of the agent, how it ended and the exit code; never the command or its output, and neither is
stored here. When the operator opens one, the text is read from the log of the computer that ran `ma-env`
(`ma_worker/env_log.py`) and passed on. An older `ma-env` sends nothing of this: its calls are seen while they hold or wait
for the lock and leave no trace, as before.

A failure stands on the Env's card until the same task does something there that works, or the operator dismisses it; when that
fails too, it takes the place of the one before. What only looks (`ma_worker/env_step.py`) does not fail for finding nothing,
and settles only what looked as well or was said to be the same step.
"""

from __future__ import annotations

import time
from sqlite3 import Connection
from typing import Any

from ma_core.env_commands import ENDS, ENV_COMMAND_CAPABILITY, OPS, described, whole
from ma_core.messages import tr
from ma_core.security import hide_secrets

from ma_broker.scheduling.common import StateConflictError

KEPT = 30  # finished ones of each Env, the newest
KEPT_FAILURES = 100  # of each Env, those that still stand
KEPT_SEC = 30 * 86400.0
READ_SEC = 10.0

_NO_HOLD = "NOT EXISTS (SELECT 1 FROM env_locks h WHERE h.hold_id = env_commands.hold_id)"
_STANDS = (
    "(c.state = 'failed' AND c.dismissed_at IS NULL AND NOT EXISTS (SELECT 1 FROM env_commands n WHERE n.env_id = c.env_id"
    " AND n.task_id = c.task_id AND n.state IN ('ok', 'failed') AND (n.ended_at, n.seq) > (c.ended_at, c.seq)"
    " AND (NOT n.only_looks OR c.only_looks OR (c.description != '' AND n.description = c.description))))"
)


class EnvCommandsMixin:
    def _tell_env_use(self, *env_ids: str) -> None:
        for env_id in dict.fromkeys(env_ids):
            self._tell_pages("env_use", None, env_id=env_id)

    # --- written with the lock's calls ---------------------------------------------------------------------------------

    @staticmethod
    def _ask_env_command_in_tx(conn: Connection, hold: Any, about: dict[str, Any], now: float) -> None:
        """A new request for the lock. One that lost its place while this server was away asks again under the same hold."""
        op = about.get("op")
        conn.execute(
            "INSERT INTO env_commands (hold_id, env_id, project_id, task_id, lease_id, agent_id, node_id, op, description, state,"
            " asked_at) SELECT ?, ?, project_id, task_id, ?, ?, ?, ?, ?, 'waiting', ? FROM tasks WHERE task_id = ?"
            " ON CONFLICT (hold_id) DO UPDATE SET state = 'waiting', began_at = NULL, ended_at = NULL"
            " WHERE env_commands.lease_id = excluded.lease_id",
            (hold["hold_id"], hold["env_id"], hold["lease_id"], hold["agent_id"], hold["node_id"],
             op if op in OPS else "exec", described(about.get("description")), now, hold["task_id"]),
        )
        newest = "SELECT seq FROM env_commands WHERE env_id = :env AND ended_at IS NOT NULL ORDER BY ended_at DESC, seq DESC LIMIT "
        conn.execute(
            "DELETE FROM env_commands WHERE seq IN (SELECT c.seq FROM env_commands c WHERE c.env_id = :env"
            f" AND c.ended_at IS NOT NULL AND c.seq NOT IN ({newest} {KEPT})"
            f" AND NOT ({_STANDS} AND c.seq IN ({newest} {KEPT_FAILURES})))",
            {"env": hold["env_id"]},
        )

    @staticmethod
    def _run_env_command_in_tx(conn: Connection, hold_id: str, now: float) -> None:
        conn.execute("UPDATE env_commands SET state = 'running', began_at = ? WHERE hold_id = ? AND state = 'waiting'", (now, hold_id))

    @staticmethod
    def _count_env_files_in_tx(conn: Connection, hold_id: str, files: Any) -> bool:
        return whole(files) is not None and bool(conn.execute(
            "UPDATE env_commands SET files = ? WHERE hold_id = ? AND ended_at IS NULL", (whole(files), hold_id),
        ).rowcount)

    @staticmethod
    def _end_env_command_in_tx(conn: Connection, hold_id: str, lease_id: str, ended: dict[str, Any], now: float) -> bool:
        """How `ma-env` says it ended. It counts also when the hold had been given up for lost before; not while the hold
        stays, because the command still runs on another computer."""
        state = ended.get("state")
        return bool(conn.execute(
            "UPDATE env_commands SET state = ?, exit_code = ?, only_looks = ?, files = COALESCE(?, files), ended_at = ?"
            f" WHERE hold_id = ? AND lease_id = ? AND state IN ('running', 'lost') AND {_NO_HOLD}",
            (state if state in ENDS else "lost", whole(ended.get("exit_code")), int(ended.get("only_looks") is True),
             whole(ended.get("files")), now, hold_id, lease_id),
        ).rowcount)

    @staticmethod
    def _close_env_commands_in_tx(conn: Connection, now: float) -> None:
        """End what has no hold any more."""
        conn.execute(
            "UPDATE env_commands SET state = CASE state WHEN 'waiting' THEN 'not_run' ELSE 'lost' END, ended_at = ?"
            f" WHERE ended_at IS NULL AND {_NO_HOLD}", (now,),
        )

    @staticmethod
    def _forget_env_commands_in_tx(conn: Connection, now: float) -> None:
        """By the watchdog, also where nothing runs any more."""
        conn.execute("DELETE FROM env_commands WHERE ended_at < ?", (now - KEPT_SEC,))

    # --- for the page --------------------------------------------------------------------------------------------------

    def env_commands(self, *, now_ts: float | None = None) -> dict[str, Any]:
        """Of every Env: what runs and waits, and what ended lately, the newest first. `now`: this server's clock."""
        now = time.time() if now_ts is None else now_ts
        holds = {hold["hold_id"]: hold for hold in self._live_env_holds(now)}
        titles = "(SELECT title FROM tasks t WHERE t.task_id = {}.task_id) AS task_title"
        out = []
        for row in self.storage.query_all(
            f"SELECT c.*, {_STANDS} AS stands, {titles.format('c')} FROM env_commands c"
        ):
            hold = holds.pop(row["hold_id"], None)
            state, ended_at = row["state"], row["ended_at"]
            if ended_at is None and hold is None:  # its lease is over; the watchdog writes that down next
                state, ended_at = "not_run" if state == "waiting" else "lost", now
            out.append({
                "id": row["hold_id"], "alone": bool(hold and hold["mode"] == "exclusive"), "state": state,
                "stands": bool(row["stands"]), "ended_at": ended_at,
                **{key: row[key] for key in (
                    "env_id", "project_id", "task_id", "task_title", "agent_id", "op", "description", "files", "exit_code",
                    "asked_at", "began_at",
                )},
            })
        if holds:  # of an older `ma-env`: who, not what
            tasks = {row["task_id"]: row for row in self.storage.query_all(
                f"SELECT task_id, project_id, title FROM tasks WHERE task_id IN ({', '.join('?' for _ in holds)})",
                tuple(hold["task_id"] for hold in holds.values()),
            )}
            for hold in holds.values():
                task = tasks.get(hold["task_id"], {})
                out.append({
                    "id": hold["hold_id"], "alone": hold["mode"] == "exclusive",
                    "state": "running" if hold["state"] == "HELD" else "waiting", "stands": False,
                    "env_id": hold["env_id"], "project_id": task.get("project_id"), "task_id": hold["task_id"],
                    "task_title": task.get("title"), "agent_id": hold["agent_id"], "op": None, "description": "", "files": None,
                    "exit_code": None, "asked_at": hold["requested_at"], "began_at": hold["acquired_at"], "ended_at": None,
                })
        return {"now": now, "commands": sorted(out, key=lambda command: command["asked_at"], reverse=True)}

    def dismiss_env_command(self, command_id: str) -> dict[str, Any]:
        """The operator has seen a failure: it leaves the card and stays in the list."""
        row = self._env_command(command_id)
        with self.storage.transaction() as conn:
            conn.execute("UPDATE env_commands SET dismissed_at = ? WHERE hold_id = ? AND state = 'failed'", (time.time(), command_id))
        self._tell_env_use(row["env_id"])
        return {"dismissed": True}

    async def env_command_text(self, command_id: str) -> dict[str, Any]:
        """The command itself, read now from the computer that has it and not kept here. `why`: what stands in its place."""
        row = self._env_command(command_id)
        node_id = row["node_id"]
        worker = next((w for w in self.list_workers(include_offline=True) if w["node_id"] == node_id), None)
        if worker is None or worker["node_status"] != "ONLINE":
            return {"text": None, "error": "", "why": tr("env_command.offline", node=node_id)}
        if ENV_COMMAND_CAPABILITY not in (worker.get("worker_capabilities") or []):
            return {"text": None, "error": "", "why": tr("env_command.old_worker", node=node_id)}
        answer = await self.ask_env_node(
            node_id=node_id, kind="read_env_command", payload={"call_id": command_id[:12], "task_id": row["task_id"]},
            wait_sec=READ_SEC,
        )
        if answer.ran != "yes":
            return {"text": None, "error": "", "why": tr("env_command.no_answer", node=node_id)}
        found = answer.part("env_command")
        if not isinstance(found.get("text"), str):
            return {"text": None, "error": "", "why": tr("env_command.gone")}
        return {"text": hide_secrets(found["text"][:5000]), "error": hide_secrets(str(found.get("error") or "")[:2000]), "why": ""}

    def _env_command(self, command_id: str) -> dict[str, Any]:
        row = self.storage.query_one("SELECT * FROM env_commands WHERE hold_id = ?", (command_id,))
        if row is None:
            raise StateConflictError(tr("env_command.unknown"))
        return row
