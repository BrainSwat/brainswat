"""`/api/live/envs/*`: the operator's one list of environments (F96, F97): what is found on this computer, and removing one for good.

The list itself is the inventory of the Studio state. Adding, changing and placing on a canvas are edits of that state
(`PUT /api/state`); a card taken off its last canvas leaves the environment in the list."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import FastAPI, HTTPException

from ma_broker.scheduler import BrokerScheduler
from ma_core.messages import tr
from ma_core.serve_routes._support import _publish_canvas_policies

from ma_studio.models import StudioStore
from ma_worker.env_finder import find_envs


def register_live_env_list_routes(app: FastAPI, *, store: StudioStore, sched: BrokerScheduler) -> None:
    @app.get("/api/live/envs/found")
    async def live_found_envs() -> dict[str, Any]:
        """Looked up each time and kept nowhere: names from the operator's own settings are not for a log or a record."""
        return await asyncio.to_thread(find_envs)

    @app.delete("/api/live/envs/{env_id}")
    async def live_remove_env(env_id: str) -> dict[str, Any]:
        """Off every canvas and out of the list. Nothing on the other side changes."""
        tasks = sched.tasks_on_env(env_id)  # read before the store's lock is taken, as `canvas_removal_blockers`
        if tasks:
            raise HTTPException(status_code=409, detail={
                "code": "env_in_use", "tasks": [task["task_id"] for task in tasks],
                "message": tr("env.in_use", task=tasks[0]["title"], count=len(tasks)),
            })

        def remove(state: dict[str, Any]) -> bool:
            envs = state["inventory"]["envs"]
            state["inventory"]["envs"] = [env for env in envs if env["id"] != env_id]
            for canvas in state["canvases"]:
                canvas["cards"] = [card for card in canvas["cards"] if card["entity_id"] != env_id]
                canvas["edges"] = [edge for edge in canvas["edges"] if env_id not in (edge["source"], edge["target"])]
            return len(envs) != len(state["inventory"]["envs"])

        if not any(env["id"] == env_id for env in store.get_state()["inventory"]["envs"]) or not store.mutate(remove):
            raise HTTPException(status_code=404, detail=tr("env.gone"))
        _publish_canvas_policies(store.get_state(), sched)
        return {"removed": True}
