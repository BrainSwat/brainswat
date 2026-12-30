"""b5.4: the model and the effort of an agent, set for each project.

An agent is on the canvas of every project that uses it, and is set up there on its own: `agent_project_settings` holds
one row for an agent in a project. Without a row the agent's own setting counts, as its computer reports it: that is what
a worker set up in its own file has. '' is the tool's own default.

The Broker resolves the row when a Worker claims a task or a planner's turn starts, and sends the two beside it: one
adapter runs tasks of several projects at once.
"""

from __future__ import annotations

import re
from sqlite3 import Connection
from typing import Any

from ma_core.config import utc_now_iso
from ma_core.messages import tr

# The Worker runs a task or a turn with the model it is sent. Older ones use the agent's own.
PROJECT_MODEL_CAPABILITY = "task.project_model"

_EFFORTS = ("low", "medium", "high", "xhigh", "max", "ultra")


def own_settings(executor: dict[str, Any]) -> dict[str, str]:
    """What the agent itself is set to, from its Worker's registration or its stored configuration."""
    return {"model": str(executor.get("model_hint") or ""), "effort": str(executor.get("reasoning_effort") or "")}


def with_settings(executor: dict[str, Any], settings: dict[str, str] | None) -> dict[str, Any]:
    """The executor as it is in a project: the names the page and the planner know the two by."""
    if settings is None:
        return executor
    levels = (executor.get("efforts_by_model") or {}).get(settings["model"])
    if levels is None and settings["model"] == own_settings(executor)["model"]:
        levels = executor.get("effort_levels")
    shown = {key: value for key, value in executor.items() if key != "effort_levels"}
    if levels is None and executor.get("executor_type") == "dsh":  # the same for every model it has
        levels = executor.get("effort_levels")
    return {
        **shown, "model_hint": settings["model"], "reasoning_effort": settings["effort"],
        **({"effort_levels": levels} if levels is not None else {}),
    }


def run_choice(settings: dict[str, str] | None, lowered: dict[str, Any] | None, *, supported: bool) -> dict[str, Any] | None:
    """What an attempt runs with, as stored on it and sent to the Worker: the project's model and effort, and a lower
    effort the task asked for (`lowered`, from `choose_effort`)."""
    if settings is None:
        return lowered
    if not supported:
        return {**(lowered or {}), "settings_not_applied": "worker_outdated"} if any(settings.values()) else lowered
    return {"model": settings["model"], "reasoning_effort": settings["effort"], **(lowered or {})}


class AgentSettingsMixin:
    def agent_settings(self, agent_id: str, project_id: str | None, conn: Connection | None = None) -> dict[str, str] | None:
        """The agent's model and effort in a project; None when nothing is set there."""
        sql = "SELECT model, effort FROM agent_project_settings WHERE agent_id = ? AND project_id = ?"
        args = (agent_id, project_id)
        row = conn.execute(sql, args).fetchone() if conn is not None else self.storage.query_one(sql, args)
        return {"model": row["model"], "effort": row["effort"]} if row else None

    def models_in_use(self, agent_id: str, conn: Connection | None = None) -> list[str]:
        """The models an agent is set to somewhere: its Worker reads which efforts each of them has."""
        sql = "SELECT DISTINCT model FROM agent_project_settings WHERE agent_id = ? AND model != '' ORDER BY model LIMIT 20"
        rows = conn.execute(sql, (agent_id,)) if conn is not None else self.storage.query_all(sql, (agent_id,))
        return [row["model"] for row in rows]

    def set_agent_settings(
        self, agent_id: str, project_id: str, *, model: str | None = None, effort: str | None = None,
    ) -> dict[str, str]:
        """Change one or both in this project. What is not named stays as it is now."""
        if model is None and effort is None:
            raise ValueError("Pass model or effort")
        with self.storage.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if not conn.execute("SELECT 1 FROM projects WHERE project_id = ?", (project_id,)).fetchone():
                raise LookupError(tr("permission.unknown_project", project_id=project_id))
            nodes = [
                (row["node_id"], executor)
                for row in conn.execute("SELECT node_id, registration_json FROM worker_nodes ORDER BY node_id")
                for executor in (self.storage.loads(row["registration_json"], {}) or {}).get("executors") or []
                if executor.get("agent_id") == agent_id
            ]
            if not nodes:
                raise LookupError(tr("agent.not_there", agent=agent_id))
            node_id, executor = nodes[0]
            before = self.agent_settings(agent_id, project_id, conn) or own_settings(executor)
            wanted = {
                "model": before["model"] if model is None else " ".join(model.split())[:200],
                "effort": before["effort"] if effort is None else effort.strip().lower(),
            }
            if wanted["model"] != before["model"]:
                offered = executor.get("available_models") or []
                if wanted["model"] and offered and executor.get("models_exhaustive", True) and wanted["model"] not in offered:
                    raise ValueError(tr("agent.no_such_model", agent=agent_id, model=wanted["model"][:80]))
            if effort is not None and wanted["effort"]:
                kind = executor.get("executor_type")
                known = _EFFORTS if kind != "dsh" else (*_EFFORTS, "off")
                if not (re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,31}", wanted["effort"]) if kind == "acp" else wanted["effort"] in known):
                    raise ValueError(tr("agent.no_such_effort", effort=wanted["effort"][:40]))
            models = self.models_in_use(agent_id, conn)
            conn.execute(
                "INSERT INTO agent_project_settings (agent_id, project_id, model, effort, updated_at) VALUES (?, ?, ?, ?, ?)"
                " ON CONFLICT(agent_id, project_id) DO UPDATE SET model = excluded.model, effort = excluded.effort,"
                " updated_at = excluded.updated_at",
                (agent_id, project_id, wanted["model"], wanted["effort"], utc_now_iso()),
            )
            if wanted["model"] != before["model"]:
                self._retry_stopped_brains_in_tx(conn, node_id, agent_id)
            read_again = models != self.models_in_use(agent_id, conn)
        if read_again:
            self._push_worker_signal(node_id, {"type": "config.sync", "node_id": node_id})
        return wanted

    def _copy_agent_settings_in_tx(self, conn: Connection, from_project_id: str, project_id: str) -> None:
        conn.execute(
            "INSERT OR REPLACE INTO agent_project_settings (agent_id, project_id, model, effort, updated_at)"
            " SELECT agent_id, ?, model, effort, ? FROM agent_project_settings WHERE project_id = ?",
            (project_id, utc_now_iso(), from_project_id),
        )
