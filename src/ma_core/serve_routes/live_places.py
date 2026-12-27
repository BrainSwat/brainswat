"""Changing an open project (F99): its name, and the places its code comes from.

- `PATCH /api/live/projects/{id}` `{name}`: another name; the project's ID stays.
- `GET /api/live/projects/{id}/places`: the places, what is not delivered at each, whether they can be changed now, and
  the last change.
- `POST /api/live/projects/{id}/places` `{place, branch?, folder?, first_folder?, uncommitted?, open_again?}`: one more. The
  answer has `suggested_check`, what its files name as their check, to be offered.
- `PUT /api/live/projects/{id}/places/{source_id}` `{branch, uncommitted?, discard?}` or `{place}`: another branch, or the
  same code at another folder or address.
- `DELETE /api/live/projects/{id}/places/{source_id}?discard=true`: one less.
- `POST /api/live/projects/{id}/places/undo`: takes the last change back.

A change is done when the answer comes; while it fetches, it is an activity (`places:<project>`). A refusal is 409 with
`detail` `{code, message, places}`; nothing was changed then. The work itself is in `scheduling/source_changes.py`.
"""

from __future__ import annotations

import asyncio
import subprocess
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import FastAPI, HTTPException, Response

from ma_broker.scheduler import BrokerScheduler, StateConflictError
from ma_broker.scheduling.source_changes import PlacesRefused
from ma_broker.scheduling.source_items import propose_folder_name
from ma_broker.scheduling.source_places import PlaceError, parse_place
from ma_core.messages import text, tr
from ma_core.serve_routes._support import _publish_canvas_policies, project_jobs_running
from ma_core.serve_routes.live_team import suggest_source_checks
from ma_git.upstream import UpstreamError
from ma_studio.models import StudioStore


def register_live_place_routes(app: FastAPI, *, store: StudioStore, sched: BrokerScheduler) -> None:
    def on_the_canvas(project_id: str, change: Callable[[dict[str, Any]], None]) -> int:
        """What a card shows of its project, and with it what the project's agents are told about it."""
        def all_of_it(state: dict[str, Any]) -> None:
            for entity in state["inventory"]["projects"]:
                if entity.get("project_id") == project_id:
                    change(entity)

        store.mutate(all_of_it)
        _publish_canvas_policies(store.get_state(), sched)
        return store.get_revision()

    @app.patch("/api/live/projects/{project_id}")
    async def live_rename_project(project_id: str, body: dict[str, Any]) -> dict[str, Any]:
        try:
            renamed = sched.rename_project(project_id, body.get("name"))
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {**renamed, "canvas_revision": on_the_canvas(project_id, lambda entity: entity.update(name=renamed["name"]))}

    def read_places(project_id: str) -> dict[str, Any]:
        def jobs() -> list[dict[str, Any]]:
            return project_jobs_running(app, sched, project_id)

        blocked = sched.places_blocked(project_id, jobs)
        project = sched.get_project(project_id)
        lacking = {one["source_id"]: one["files"] for one in sched.undelivered_by_place(project_id)}
        return {
            "project_id": project_id,
            "places": [{**place, "undelivered": lacking.get(place["source_id"], 0)} for place in sched.places_of(project)],
            "blocked": {"code": blocked[0], "message": text(blocked[1])} if blocked else None,
            "last_change": sched.last_places_change(project_id),
        }

    @app.get("/api/live/projects/{project_id}/places")
    async def live_project_places(project_id: str, response: Response) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        try:
            return await asyncio.to_thread(read_places, project_id)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    async def answered(project_id: str, work: Callable[[], Awaitable[dict[str, Any]]]) -> dict[str, Any]:
        path = (sched.project_source(project_id) or {}).get("path")
        try:
            change = await work()
        except PlacesRefused as exc:
            raise HTTPException(status_code=409, detail={"code": exc.code, "message": text(exc.reason), "places": exc.places}) from exc
        except PlaceError as exc:
            raise HTTPException(status_code=409, detail={"code": "place", "message": exc.words(), "places": []}) from exc
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except (StateConflictError, UpstreamError, ValueError, OSError, subprocess.TimeoutExpired) as exc:  # reading the present place
            raise HTTPException(status_code=409, detail={"code": "failed", "message": str(exc)[-500:], "places": []}) from exc
        now, project = (sched.project_source(project_id) or {}).get("path"), sched.get_project(project_id)

        def place_changed(entity: dict[str, Any]) -> None:
            if path != now and (entity.get("path") or None) == path:
                entity["path"] = now or ""
            if "protected_branches" in entity:
                entity["protected_branches"] = project["config"]["git"]["protected_branches"]

        revision = on_the_canvas(project_id, place_changed)
        return {**await asyncio.to_thread(read_places, project_id), "change": change, "canvas_revision": revision}

    async def changed(project_id: str, change: dict[str, Any]) -> dict[str, Any]:
        return await answered(project_id, lambda: sched.change_places(
            project_id, change, also_running=lambda: project_jobs_running(app, sched, project_id),
        ))

    def wanted_place(body: dict[str, Any]) -> dict[str, Any]:
        try:
            return parse_place(body.get("place"))
        except PlaceError as exc:
            raise HTTPException(status_code=400, detail=exc.words()) from None

    @app.post("/api/live/projects/{project_id}/places")
    async def live_add_place(project_id: str, body: dict[str, Any]) -> dict[str, Any]:
        place = wanted_place(body)
        if not body.get("open_again"):
            others = [one for one in sched.projects_with_place(path=place.get("path"), url=place.get("url")) if one["project_id"] != project_id]
            if others:
                raise HTTPException(status_code=409, detail={
                    "code": "open_already", "projects": others, "places": [],
                    "message": tr("places.open_already", projects=", ".join(one["name"] for one in others)),
                })
        where = place.get("url") or place["path"]
        folder = str(body.get("folder") or "").strip() or propose_folder_name(where, [item["folder"] for item in sched.source_items(project_id)])
        answer = await changed(project_id, {
            "change": "add", "place": where, "branch": str(body.get("branch") or "").strip() or None, "folder": folder,
            "first_folder": str(body.get("first_folder") or "").strip() or None, "uncommitted": body.get("uncommitted") is True,
        })
        # The page offers the check that the new files name; the project's own ones are the operator's.
        checks = await asyncio.to_thread(
            suggest_source_checks, sched.config.bare_repos_dir / f"{project_id}.git", sched.get_project(project_id)["integration_commit"], [folder])
        return {**answer, "suggested_check": checks[0] if checks else None}

    @app.put("/api/live/projects/{project_id}/places/{source_id}")
    async def live_change_place(project_id: str, source_id: str, body: dict[str, Any]) -> dict[str, Any]:
        branch = str(body.get("branch") or "").strip()
        if bool(branch) == bool(body.get("place")):
            raise HTTPException(status_code=400, detail=tr("places.one_thing"))
        if branch:
            return await changed(project_id, {"change": "branch", "source_id": source_id, "branch": branch,
                                              "uncommitted": body.get("uncommitted") is True, "discard": body.get("discard") is True})
        place = wanted_place(body)
        return await changed(project_id, {"change": "move", "source_id": source_id, "place": place.get("url") or place["path"]})

    @app.delete("/api/live/projects/{project_id}/places/{source_id}")
    async def live_remove_place(project_id: str, source_id: str, discard: bool = False) -> dict[str, Any]:
        return await changed(project_id, {"change": "remove", "source_id": source_id, "discard": discard})

    @app.post("/api/live/projects/{project_id}/places/undo")
    async def live_undo_places(project_id: str) -> dict[str, Any]:
        async def undo() -> dict[str, Any]:
            return sched.undo_places_change(project_id, lambda: project_jobs_running(app, sched, project_id))

        return await answered(project_id, undo)
