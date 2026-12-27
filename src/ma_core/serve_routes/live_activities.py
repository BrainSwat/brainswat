"""`/api/live/activities` (F98): the downloads, transfers and installations that run, failed or were just done. Each change
also goes to the open pages as the signal `activity` (`scheduling/activities.py`)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from fastapi import FastAPI, HTTPException, Request, Response

from ma_broker.scheduler import BrokerScheduler, StateConflictError
from ma_broker.scheduling.activities import shown
from ma_core.config import BrokerConfig
from ma_core.serve_routes._support import require_operator


def register_live_activity_routes(app: FastAPI, *, cfg: BrokerConfig, sched: BrokerScheduler) -> None:
    def do(act: Callable[[str], dict[str, Any]], activity_id: str) -> dict[str, Any]:
        try:
            return {"activity": shown(act(activity_id))}
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except (StateConflictError, ValueError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.get("/api/live/activities")
    async def live_activities(response: Response) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        return {"activities": [shown(record) for record in await asyncio.to_thread(sched.activities.view)]}

    @app.post("/api/live/activities/{activity_id}/cancel")
    async def live_cancel_activity(activity_id: str) -> dict[str, Any]:
        return do(sched.activities.cancel, activity_id)

    @app.post("/api/live/activities/{activity_id}/retry")
    async def live_retry_activity(activity_id: str, request: Request) -> dict[str, Any]:
        """Start it again from the beginning. The answer is the new one, which may have another ID."""
        require_operator(app, cfg, request)  # one of them is the installation of a CLI, whose own route asks for the same
        return do(sched.activities.retry, activity_id)
