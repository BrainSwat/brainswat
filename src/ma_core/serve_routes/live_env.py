"""`/api/live/env/*`: Env nodes an agent may reach, and probe/exec on them through the owning worker.
`/api/live/env-commands`: what runs on them and ran lately (F101)."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException, Request, Response

from ma_broker.scheduler import BrokerScheduler
from ma_broker.scheduling.common import StateConflictError
from ma_core.serve_routes._support import _unhosted_env_error, for_phone

from ma_studio.models import StudioStore
from ma_studio.policy_compiler import canvas_project_cards, compile_topology_policy
from ma_worker.env_remote import ENV_CHECK_SEC


def register_live_env_routes(app: FastAPI, *, store: StudioStore, sched: BrokerScheduler) -> None:
    def _project_envs_for(agent_id: str, project_id: str) -> list[dict[str, Any]]:
        """What the project's published policy grants now; nothing for an archived or unknown project."""
        project = sched.get_project(project_id)
        if project is None or project["archived_at"]:
            return []
        policy = sched.get_topology_policy(project_id) or {}
        return list((policy.get("agent_envs") or {}).get(agent_id.strip()) or [])

    def _broker_authorized_envs_for(agent_id: str) -> list[dict[str, Any]]:
        """For a session that names no project: what the canvases grant, without those of archived projects only."""
        aid = (agent_id or "").strip()
        state = store.get_state()
        archived = {row["project_id"] for row in sched.list_project_index() if row["archived_at"]}
        merged_by_id: dict[str, dict[str, Any]] = {}
        for c in state.get("canvases", []):
            try:
                canvas_id = c.get("id")
                if not isinstance(canvas_id, str) or not canvas_id.strip():
                    continue
                placed = {card.get("project_id") for card in canvas_project_cards(state, c)}
                if placed and placed <= archived:
                    continue
                pol = compile_topology_policy({**state, "canvases": [c]}, canvas_id=canvas_id)
            except Exception:
                continue
            if aid:
                for item in (pol.get("agent_envs") or {}).get(aid, []):
                    eid = str(item.get("id") or "")
                    if eid:
                        merged_by_id[eid] = item
            elif not state.get("inventory", {}).get("agents"):
                for eid, item in (pol.get("envs") or {}).items():
                    merged_by_id[eid] = {**item, "permission": "inspect-only"}
        return list(merged_by_id.values())

    def _target(body: dict[str, Any]) -> tuple[dict[str, Any], str | None, dict[str, Any] | None]:
        """The Env, the node that connects to it, and the refusal if there is one."""
        agent_id = str(body.get("agent_id") or "").strip()
        env_id = str(body.get("env_id") or "").strip()
        # A planner's turn names its project, or says that it has none; other sessions do not send the field.
        envs = _project_envs_for(agent_id, str(body["project_id"] or "")) if "project_id" in body else (
            _broker_authorized_envs_for(agent_id))
        target = next((e for e in envs if (e.get("id") or e.get("env_id")) == env_id or e.get("name") == env_id), None)
        if not target:
            return {}, None, {
                "ok": False,
                "error": f"Topology policy on Broker denies '{agent_id or '<anonymous>'}' access to env '{env_id}'.",
            }
        node_id = sched.env_node_id(target.get("worker_node_id"))
        if not node_id:
            return target, None, {"ok": False, "error": _unhosted_env_error(target.get("id") or env_id)}
        return target, node_id, None

    @app.get("/api/live/env/authorized")
    async def live_env_authorized(agent_id: str = "", project_id: str | None = None) -> dict[str, Any]:
        envs = _broker_authorized_envs_for(agent_id) if project_id is None else _project_envs_for(agent_id, project_id)
        return {"agent_id": agent_id, "authorized_envs": envs}

    @app.post("/api/live/env/probe")
    async def live_env_probe(body: dict[str, Any], request: Request) -> dict[str, Any]:
        target, node_id, refused = _target(body)
        if refused is not None:
            return refused
        return await sched.agent_probe(
            node_id=node_id, env=target, timeout_sec=float(body.get("timeout_sec", ENV_CHECK_SEC)), gone=request.is_disconnected,
        )

    @app.post("/api/live/env/exec")
    async def live_env_exec(body: dict[str, Any], request: Request) -> dict[str, Any]:
        target, node_id, refused = _target(body)
        if refused is not None:
            return refused
        return await sched.run_on_env_node(
            node_id=node_id, env=target, command=str(body.get("command") or ""),
            permission=str(target.get("permission") or "inspect-only"), timeout_sec=body.get("timeout_sec"),
            gone=request.is_disconnected,
        )

    @app.get("/api/live/env-commands")
    async def live_env_commands(request: Request) -> dict[str, Any]:
        return for_phone(request, "env_commands", sched.env_commands())

    @app.get("/api/live/env-commands/{command_id}/text")
    async def live_env_command_text(command_id: str, response: Response) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        try:
            return await sched.env_command_text(command_id)
        except StateConflictError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/live/env-commands/{command_id}/dismiss")
    async def live_dismiss_env_command(command_id: str) -> dict[str, Any]:
        try:
            return sched.dismiss_env_command(command_id)
        except StateConflictError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
