"""`/api/live/updates`: whether there is a newer BrainSwat and how this installation gets it (`ma_core/updates.py`)."""

from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, Field

from ma_core.config import BrokerConfig
from ma_core.desktop import INSTANCE_ENV
from ma_core.messages import current_lang, tr
from ma_core.serve_routes._support import require_operator
from ma_core.updates import Updates


class Choice(BaseModel):
    on: bool | None = None  # look once a day
    hidden: str | None = Field(default=None, max_length=40)  # say nothing more about this version


def register_live_update_routes(app: FastAPI, *, cfg: BrokerConfig, looks: bool) -> Updates:
    """`looks`: it is an installation that is told of new versions; not a demo, a test or a source checkout."""
    updates = Updates(cfg.data_dir, app=bool(os.environ.get(INSTANCE_ENV)), looks=looks)

    @app.get("/api/live/updates")
    async def live_updates(response: Response) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        return updates.view(current_lang())

    @app.put("/api/live/updates")
    async def live_choose_updates(body: Choice) -> dict[str, Any]:
        updates.set(on=body.on, hidden=body.hidden)
        return updates.view(current_lang())

    @app.post("/api/live/updates/look")
    async def live_look_for_updates() -> dict[str, Any]:
        """Now, also while the daily look is switched off: somebody asked for it."""
        await updates.look()
        return updates.view(current_lang())

    @app.post("/api/live/updates/start")
    async def live_start_update(request: Request) -> dict[str, Any]:
        """A click on "Update and restart". The page cannot reach the window program, but that one asks this server for
        news all the time; it then asks its own question and does the rest."""
        require_operator(app, cfg, request)
        if updates.kind != "windows" or updates.offered() is None:
            raise HTTPException(status_code=409, detail=tr("updates.none"))
        if not await updates.hand_over():
            raise HTTPException(status_code=503, detail=tr("updates.no_program"))
        return {"started": True}

    return updates
