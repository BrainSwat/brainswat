"""`/api/live/takeover`: offers the Windows application the data of a BrainSwat used from the command line on the same
computer, and takes it over on a click (`ma_core/takeover.py`)."""

from __future__ import annotations

import asyncio
import os
import sqlite3
import subprocess
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel

from ma_broker.scheduler import BrokerScheduler
from ma_core import takeover
from ma_core.config import BrokerConfig
from ma_core.desktop import INSTANCE_ENV
from ma_core.messages import msg, text, tr
from ma_core.serve_routes._support import require_operator
from ma_core.tailnet_settings import saved_hosts


RESTART_AFTER_SEC = 1.5  # so that the page hears of it


class TakeOver(BaseModel):
    folder: str
    stop: bool = False  # its background service, first


def register_live_takeover_routes(app: FastAPI, *, cfg: BrokerConfig, sched: BrokerScheduler) -> None:
    own = cfg.data_dir
    job: dict[str, Any] = {"state": "idle", "bytes": 0, "total": 0, "error": None}
    running: set[asyncio.Task[None]] = set()

    def empty() -> bool:
        return not sched.list_projects(include_archived=True) and len(sched.list_workers(include_offline=True)) <= 1 and not saved_hosts(cfg)

    @app.get("/api/live/takeover")
    async def live_takeover(response: Response) -> dict[str, Any]:
        """What there is to take over, and how it goes. `taken` tells what was. A server without the application around it
        offers nothing: whoever starts it from the command line gives it the folder."""
        response.headers["Cache-Control"] = "no-store"
        known = takeover.remembered(own)
        offers = bool(os.environ.get(INSTANCE_ENV)) and not known.get("from")
        return {
            "found": await asyncio.to_thread(takeover.look, own) if offers and job["state"] == "idle" else [],
            "empty": empty(), "declined": bool(known.get("declined")),
            "taken": {key: known[key] for key in ("from", "at")} if known.get("from") else None,
            **job, "error": text(job["error"] or known.get("error")) or None,
        }

    @app.post("/api/live/takeover/decline")
    async def live_decline_takeover() -> dict[str, Any]:
        """Not offered at the start any more; the settings go on showing it."""
        await asyncio.to_thread(takeover.remember, own, declined=True, error=None)
        return {"declined": True}

    @app.post("/api/live/takeover")
    async def live_start_takeover(body: TakeOver, request: Request) -> dict[str, Any]:
        require_operator(app, cfg, request)
        found = await asyncio.to_thread(takeover.places, own)
        old = Path(body.folder)
        if not os.environ.get(INSTANCE_ENV) or old not in found:
            raise HTTPException(status_code=404, detail=tr("takeover.not_found"))
        if not empty():
            raise HTTPException(status_code=409, detail=tr("takeover.not_empty"))
        if job["state"] != "idle":
            return {"state": job["state"]}
        job.update(state="copying", bytes=0, total=0, error=None)
        running.add(task := asyncio.create_task(work(old, found[old] if body.stop else None)))
        task.add_done_callback(running.discard)
        return {"state": job["state"]}

    async def work(old: Path, service: str | None) -> None:
        def report(done: int, total: int) -> None:
            job.update(bytes=done, total=total)

        try:
            if service and not await asyncio.to_thread(takeover.stop_service, service):
                raise takeover.TakeoverError("not_stopped")
            await asyncio.to_thread(takeover.prepare, old, own, report)
            if not empty():
                raise takeover.TakeoverError("not_empty")
            takeover.confirm(old, own)
        except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError, takeover.TakeoverError) as exc:
            words = exc.words if isinstance(exc, takeover.TakeoverError) else msg("takeover.failed", reason=str(exc)[:300])
            await asyncio.to_thread(takeover.remove, own / "takeover")
            job.update(state="idle", error=words)
            return
        job.update(state="restarting")
        await asyncio.sleep(RESTART_AFTER_SEC)
        app.state.restart()
