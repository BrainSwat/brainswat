"""`/api/live/example`: the example project (`ma_core/example.py`), made and removed with one click each."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException, Response

from ma_broker.scheduler import BrokerScheduler
from ma_core.example import Example
from ma_core.messages import current_lang, tr
from ma_core.serve_routes.live_source_imports import _load, _view
from ma_studio.models import StudioStore


def register_live_example_routes(app: FastAPI, *, sched: BrokerScheduler, store: StudioStore) -> Example:
    def import_job(job_id: str) -> dict[str, Any] | None:
        job = _load(sched, job_id)
        return _view(job) if job else None

    def delivering(project_id: str) -> bool:
        job = app.state.land_jobs.get(project_id)
        return bool(job and job["status"] == "running") or sched.delivery_in_flight(project_id)

    example = Example(
        sched, store, open_places=app.state.open_places, import_job=import_job, delivering=delivering,
        worker=lambda: getattr(app.state, "embedded_worker", None),
    )

    @app.get("/api/live/example")
    async def live_example(response: Response) -> dict[str, Any]:
        """The example project and its conversation, once they can be opened. `removing`: it is being taken away."""
        response.headers["Cache-Control"] = "no-store"
        return example.view()

    @app.post("/api/live/example")
    async def live_make_example() -> dict[str, Any]:
        """Make the example, or name the one that is there. Answers when it can be opened, after a few seconds."""
        if getattr(app.state, "embedded_worker", None) is None:
            raise HTTPException(status_code=409, detail=tr("team.no_node"))
        try:
            return await example.make(current_lang())
        except (RuntimeError, OSError, ValueError) as exc:
            raise HTTPException(status_code=500, detail=tr("example.failed", reason=str(exc)[:300])) from exc

    @app.post("/api/live/example/remove")
    async def live_remove_example() -> dict[str, Any]:
        return example.remove()

    return example
