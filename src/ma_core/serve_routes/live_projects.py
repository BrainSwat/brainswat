"""The page "Projects".

- `GET /api/live/projects`: every project, `BrokerScheduler.projects_overview` with its `team`: `[{agent_id, name, type, planner}]`,
  from the canvas that governs it, the planner first.

Archiving, putting back and deleting several at once stand beside the routes for one project (`live_runs.py`).
"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import FastAPI, Request, Response

from ma_broker.scheduler import BrokerScheduler
from ma_core.serve_routes._support import for_phone
from ma_studio.auto_team import governing_team
from ma_studio.models import StudioStore
from ma_studio.sync_engine import is_brain_agent


def _team(state: dict[str, Any], agents: dict[str, dict[str, Any]], project_id: str) -> list[dict[str, Any]]:
    canvas = governing_team(state, project_id)
    on_it = [agents[card["entity_id"]] for card in canvas["cards"] if card.get("entity_id") in agents] if canvas else []
    ids = {agent["id"] for agent in on_it}
    team = [{"agent_id": agent.get("agent_id") or agent["id"], "name": agent.get("name") or agent["id"],
             "type": (agent.get("provider") or {}).get("type"), "planner": is_brain_agent(agent, canvas, ids)} for agent in on_it]
    return sorted(team, key=lambda member: not member["planner"])


def register_live_project_routes(app: FastAPI, *, store: StudioStore, sched: BrokerScheduler) -> None:
    @app.get("/api/live/projects")
    async def live_projects(request: Request, response: Response) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        listed = await asyncio.to_thread(sched.projects_overview)
        state = store.get_state()
        agents = {agent["id"]: agent for agent in state["inventory"]["agents"]}
        return for_phone(request, "projects", {
            "projects": [{**project, "team": _team(state, agents, project["project_id"])} for project in listed]})
