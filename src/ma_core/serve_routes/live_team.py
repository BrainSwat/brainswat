"""`/api/live/projects/{id}/team`: set up a project's team without drawing anything (0.6.0).

POST enables the agents installed on this machine, puts them on a canvas connected to the project, fills in a
verification command the project's own files name, and activates the planner. Connections are permissions, so the
canvas is saved and published exactly like the operator's own edit. `/team/copy` takes another project's team over
instead. Bringing agents online and connecting the
planner takes seconds: that part is a background job, read with GET.

B211: none of it waits for the project's code. What needs the code, or the project itself while it is still being opened
(`PUT /api/live/source-imports/{job_id}/team`), is kept in `broker_meta` and done when the code is here.
"""

from __future__ import annotations

import asyncio
import json
import logging
import subprocess
from collections import Counter
from collections.abc import Coroutine, Iterable
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Response
from pydantic import BaseModel, ConfigDict, StrictBool

from ma_broker.scheduler import BrokerScheduler, StateConflictError
from ma_broker.scheduling.brain_turns import ONE_PLANNER_EXECUTORS
from ma_core.config import BrokerConfig
from ma_core.messages import current_lang, localize, msg, tr, use_lang
from ma_core.serve_routes._support import (
    _publish_brain_instructions, _publish_canvas_policies, _require_registered_project, brain_projects_from_canvases,
    new_planner_id, operator_task_language, planner_on, planner_refusal, project_card_entity, queue_brain_activation,
)
from ma_core.serve_routes.live_source_imports import TEAM_WAITS_KEY, _load as import_job
from ma_studio.auto_team import (
    PLANNER_CLI, TeamPlan, add_members, copy_team, governing_team, let_plan, offers, place_team, plain_executors, plan_team,
    stop_planning, suggest_verification,
)
from ma_studio.models import StudioStore, resolve_project_canvases
from ma_studio.sync_engine import is_brain_agent
from ma_worker.harness import fits_this_computer

logger = logging.getLogger(__name__)
AGENTS_ONLINE_TIMEOUT_SEC = 60.0
PLANNER_TIMEOUT_SEC = 90.0
DIVIDE_POLL_SEC = 15.0
DIVIDE_TRIES = 3  # for one canvas; the next start tries again
POLL_SEC = 0.2
# Test functions and classes that need no `unittest`, or a mention of pytest itself: unittest would not run these.
_PYTEST_ONLY = r"^(async )?def test_|^class Test[A-Za-z0-9_]*(\(\))?:|^[[:space:]]*(import|from) pytest"
_TEST_FILES = tuple(f":(glob){folder}{name}" for folder in ("", "tests/**/", "test/**/") for name in ("test_*.py", "*_test.py"))


class SetUpTeamRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agreed: list[str] = []  # agents the operator lets join, by program: "opencode", "codex"
    node_id: str | None = None  # the computer `agreed` is about; without it the Broker's own
    include_mock: StrictBool = False  # the built-in executor that calls no model: tests and demonstrations


class CopyTeamRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    from_project_id: str


class ChooseTeamRequest(BaseModel):
    """As `SetUpTeamRequest`, or, with a project to copy from, as `CopyTeamRequest`."""

    model_config = ConfigDict(extra="forbid")

    agreed: list[str] = []
    include_mock: StrictBool = False
    from_project_id: str | None = None


class PlannerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent_id: str
    plans: StrictBool


def read_project_files(repo: Path, commit: str, folder: str = "") -> dict[str, Any] | None:
    """`suggest_verification` on the project's root at `commit`, or on one of its top-level folders."""
    def git(*args: str) -> str | None:
        done = subprocess.run(
            ["git", "--git-dir", str(repo), *args], capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=30, check=False,
        )
        return done.stdout if done.returncode == 0 else None

    tree = f"{commit}:{folder}" if folder else commit
    names = set((git("ls-tree", "--name-only", "-z", tree) or "").split("\0")) - {""}

    def pytest_files() -> list[str]:
        found = git("grep", "-z", "-l", "-I", "-E", _PYTEST_ONLY, tree, "--", *_TEST_FILES) or ""
        return [name[len(tree) + 1:] for name in found.split("\0") if name]  # after a `:`, or a `/` in newer versions

    return suggest_verification(lambda name: git("show", f"{tree}/{name}" if folder else f"{tree}:{name}"), names, pytest_files)


def suggest_source_checks(repo: Path, commit: str, folders: Iterable[str]) -> list[dict[str, Any]]:
    """For a project with several sources: the check each source's own files name, to run in its folder. `repo` is the
    git directory that holds the composed `commit`; nothing needs to be checked out. A folder that names no check is
    left out. Each: `folder`, `command` (as `default_verification_commands` stores it) and `source`. Runs git."""
    checks = []
    for folder in folders:
        if found := read_project_files(repo, commit, folder):
            command = found["command"]
            checks.append({
                "folder": folder, "source": f"{folder}/{found['source']}",
                "command": {**command, "name": f"{folder}: {command['name']}", "cwd_relative": folder},
            })
    return checks


def register_live_team_routes(
    app: FastAPI, *, cfg: BrokerConfig, store: StudioStore, sched: BrokerScheduler, broker_url: str,
) -> None:
    jobs: dict[str, dict[str, Any]] = {}  # project ID -> its latest set-up; kept until the process restarts
    running: set[asyncio.Task[None]] = set()
    switching: set[str] = set()  # projects whose new planner is being activated

    def view(project_id: str) -> dict[str, Any]:
        job, canvas = jobs.get(project_id), governing_team(store.get_state(), project_id)
        node = local_node()
        joined = frozenset(
            (ex.get("command") or [""])[0] for ex in (node["configured_executors"] if node and canvas else [])
            if ex.get("executor_type") == "acp" and any(card["entity_id"] == ex["agent_id"] for card in canvas["cards"])
        )
        found = offers(node["discovered_tools"], agreed=joined) if node else []
        present = [card["entity_id"] for card in canvas["cards"] if card["kind"] == "agent"] if canvas else []
        # B211: a team can be set up before the code is here; the planner answers once it is.
        more = {"offers": found, "present": present, "waits_for_code": not (sched.get_project(project_id) or {}).get("integration_commit")}
        if job is not None:
            return {**localize(job), **more}
        return {"project_id": project_id, "stage": "ready" if canvas else "none", "canvas_id": canvas and canvas["id"], **more}

    def keep_waiting(waits: str, choice: dict[str, Any]) -> None:
        """What is done when the code is here, also after a restart. `waits`: the project, or the job that opens one."""
        with sched.storage.transaction() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO broker_meta (key, value) VALUES (?, ?)", (TEAM_WAITS_KEY + waits, json.dumps(choice)),
            )

    def waiting_choice(waits: str) -> dict[str, Any] | None:
        row = sched.storage.query_one("SELECT value FROM broker_meta WHERE key = ?", (TEAM_WAITS_KEY + waits,))
        return json.loads(row["value"]) if row else None

    async def go_on_with_code() -> None:
        """Go on with every team that waited for code which is here now."""
        for row in sched.storage.query_all("SELECT key FROM broker_meta WHERE key LIKE ?", (TEAM_WAITS_KEY + "%",)):
            waits = row["key"].removeprefix(TEAM_WAITS_KEY)
            job = import_job(sched, waits)
            if job and job["status"] != "DONE":
                continue
            project = sched.get_project(job["project_id"] if job else waits)
            if project and not project["integration_commit"]:
                continue
            choice = waiting_choice(waits)
            with sched.storage.transaction() as conn:
                taken = conn.execute("DELETE FROM broker_meta WHERE key = ?", (row["key"],)).rowcount
            if project and choice is not None and taken:
                try:
                    await (set_up_as_chosen(project["project_id"], choice) if job else look_for_checks(project))
                except Exception:  # the others go on
                    logger.exception("Could not go on with the team of %s", project["project_id"])

    async def look_for_checks(project: dict[str, Any]) -> None:
        canvas = governing_team(store.get_state(), project["project_id"])
        cards = [{"agent_id": card["entity_id"]} for card in (canvas or {}).get("cards", []) if card["kind"] == "agent"]
        await find_verification(jobs.get(project["project_id"]) or {"members": cards}, project)

    async def set_up_as_chosen(project_id: str, choice: dict[str, Any]) -> None:
        team = choice["team"]
        with use_lang(choice["lang"]):
            try:
                if team["from_project_id"]:
                    await live_copy_team(project_id, CopyTeamRequest(from_project_id=team["from_project_id"]))
                else:
                    await live_set_up_team(project_id, SetUpTeamRequest(agreed=team["agreed"], include_mock=team["include_mock"]))
            except HTTPException as exc:  # nobody waits for this answer: the page reads it from the team
                detail = exc.detail["message"] if isinstance(exc.detail, dict) else exc.detail
                jobs[project_id] = {
                    "project_id": project_id, "stage": "failed", "canvas_id": None, "planner_id": None, "members": [],
                    "verification": None, "error": detail,
                }

    def code_came(_project_id: str) -> None:
        try:
            task = asyncio.create_task(go_on_with_code())
        except RuntimeError:  # not on the server's loop: whoever reads the team next does it
            return
        running.add(task)
        task.add_done_callback(running.discard)

    sched.code_listeners.append(code_came)

    def local_node() -> dict[str, Any] | None:
        daemon = getattr(app.state, "embedded_worker", None)
        return next((
            node for node in sched.list_nodes_overview()
            if daemon is not None and node["node_id"] == daemon.config.node_id and node["node_status"] == "ONLINE"
        ), None)

    def planner_place(agent_id: str) -> tuple[dict[str, Any] | None, str | None, bool]:
        """The computer that has this agent, what kind of agent it is, and whether that is this computer. This one comes
        first, then one that is connected."""
        daemon = getattr(app.state, "embedded_worker", None)
        own = daemon.config.node_id if daemon is not None else None
        found = [
            (node, config["executor_type"]) for node in sched.list_nodes_overview()
            for config in node["configured_executors"] if config["agent_id"] == agent_id
        ]
        found.sort(key=lambda item: (item[0]["node_id"] != own, item[0]["node_status"] != "ONLINE"))
        node, executor_type = found[0] if found else (None, None)
        return node, executor_type, node is not None and node["node_id"] == own

    def at_work(brain_id: Any, brains: dict[str, dict[str, Any]]) -> bool:
        """Whether the Brain can still plan: not revoked, and its background work not stopped."""
        brain = brains.get(str(brain_id))
        return brain is not None and not brain["revoked_at"] and not brain["stood_down"] and (brain["managed"] or not brain["turn_executor"])

    def start(project_id: str, canvas_id: str, plan: TeamPlan, node: dict[str, Any], planner: dict[str, Any] | None,
              members: list[dict[str, Any]]) -> dict[str, Any]:
        job = jobs[project_id] = {
            "project_id": project_id, "stage": "starting_agents", "canvas_id": canvas_id, "planner_id": plan.planner_id,
            "members": [{key: member[key] for key in ("agent_id", "name", "executor_type")} for member in members],
            "verification": None, "error": None,
        }
        go_on(finish(job, [{**planner, "node_id": node["node_id"], "here": True}] if planner else []))
        return job

    def go_on(work: Coroutine[Any, Any, None]) -> None:
        task = asyncio.create_task(work)
        running.add(task)
        task.add_done_callback(running.discard)

    async def wait_online(agent_ids: list[str]) -> list[str]:
        """The agents still offline when the time is up."""
        deadline = asyncio.get_running_loop().time() + AGENTS_ONLINE_TIMEOUT_SEC
        while True:
            online = {ex["agent_id"] for node in sched.list_workers() for ex in node["executors"]}
            missing = [agent_id for agent_id in agent_ids if agent_id not in online]
            if not missing or asyncio.get_running_loop().time() >= deadline:
                return missing
            await asyncio.sleep(POLL_SEC)

    async def activate(
        project_ids: list[str], planner: dict[str, Any], node_id: str, here: bool, brain_id: str, *,
        canvas_id: str | None, instead_of: str | None = None,
    ) -> str | None:
        """Why it failed, or None. `instead_of`: it takes this canvas over from that planner once it can work itself."""
        agent_id = planner["agent_id"]
        home = app.state.embedded_worker.config.local_root / "brains" / brain_id if here else None
        folder = str(home) if home is not None else f"brains/{brain_id}"  # there: only its name, for the operator
        if home is not None:
            home.mkdir(parents=True, exist_ok=True)
        diag = queue_brain_activation(
            store, sched, brain_id=brain_id, name=planner["name"], node_id=node_id, agent_id=agent_id,
            project_ids=project_ids, broker_url=broker_url, cli_type=PLANNER_CLI[planner["executor_type"]],
            scope="project", project_dir=folder, canvas_id=None if instead_of else canvas_id, only_these=instead_of is not None,
        )
        deadline = asyncio.get_running_loop().time() + PLANNER_TIMEOUT_SEC
        while (diag := sched.get_diagnostic(diag["diag_id"])) and diag["status"] not in ("PASSED", "FAILED"):
            if asyncio.get_running_loop().time() >= deadline:
                return tr("team.timeout")
            await asyncio.sleep(POLL_SEC)
        if not diag or diag["status"] == "FAILED":
            return str(((diag or {}).get("result") or {}).get("summary") or "")

        def remember(state: dict[str, Any]) -> None:
            for agent in state["inventory"]["agents"]:
                if agent["id"] == agent_id:
                    # The state names a planner only where it is one on all canvases; else the Broker knows (`planner_on`).
                    agent.update(brain_ready=True, brain_scope="project", brain_dir=folder,
                                 **({"brain_id": brain_id} if canvas_id is None else {}))

        store.mutate(remember)
        if instead_of:
            assert canvas_id is not None
            while next(brain["lease_holder"] for brain in sched.list_brains() if brain["brain_id"] == instead_of):
                await asyncio.sleep(POLL_SEC)
            sched.set_brain_managed(brain_id, enabled=True, workdir=folder)
            sched.divide_planner(instead_of, brain_id, canvas_id=canvas_id, project_ids=project_ids)
            return None
        # One card per agent: the planner is an executor too and may give itself tasks. Accepting its own work
        # stays off, so the operator approves those.
        sched.update_brain_config(brain_id, allow_self_edit=True)
        sched.set_brain_managed(brain_id, enabled=True, workdir=folder)
        return None

    async def connect_planner(project_id: str, planner: dict[str, Any], node_id: str, here: bool) -> str | None:
        """Activate the planner of the project's canvas and let the Broker drive it. Returns why it failed, or None.

        It is one of its own (F111), whatever the same agent does on other canvases, and runs in a directory of its own,
        registered for that directory only, so nothing is written into the user's CLI configuration or project; it reads
        the code from the copy each turn brings. On another computer (not `here`) the Worker chooses the directory.
        """
        agent_id = planner["agent_id"]
        state = store.get_state()
        entity = next(a for a in state["inventory"]["agents"] if a["id"] == agent_id)
        canvas_id = resolve_project_canvases(state).get(project_id)
        own = sched.canvas_planners()
        brains = {brain["brain_id"]: brain for brain in sched.list_brains()}
        brain_id = own.get((agent_id, canvas_id or ""))
        if brain_id is None:
            shared = planner_on(entity, canvas_id, {})
            if planner["executor_type"] in ONE_PLANNER_EXECUTORS:
                canvas_id, brain_id = None, shared
            elif shared in brains and shared not in own.values() and shared_canvases(state, entity, own) == [canvas_id]:
                brain_id = shared
                sched.bind_planner(brain_id, agent_id, canvas_id)
        if brain_id is None or brain_id in brains and brains[brain_id]["revoked_at"]:  # a revoked one never works again
            brain_id = new_planner_id(agent_id, state, sched)
        known = brains.get(brain_id)
        if known and known["managed"] and known["managed_node_id"] not in (None, node_id):
            sched.stand_down_brain(brain_id)  # its agent is on another computer now
            known = None
        if not (known and known.get("managed") and not known.get("revoked_at")):
            connected = False
            try:
                reason = await activate([project_id], planner, node_id, here, brain_id, canvas_id=canvas_id)
                if reason is not None:
                    return reason
                connected = True
            finally:
                if not connected and not here:  # its token may be there, or still on the way
                    sched.stand_down_brain(brain_id)
        elif known["turn_executor"] and known["driver_state"] == "CIRCUIT_OPEN":
            sched.wake_brain(brain_id)  # it had stopped: switching it on again is asking it to try again (B230)
        _publish_canvas_policies(store.get_state(), sched)
        _publish_brain_instructions(store.get_state(), sched)
        return None

    def shared_canvases(state: dict[str, Any], entity: dict[str, Any], own: dict[tuple[str, str], str]) -> list[str]:
        """The canvases with a project where this agent plans and has no planner of that canvas."""
        ids = {agent["id"] for agent in state["inventory"]["agents"]}
        governing = set(resolve_project_canvases(state).values())
        return [
            canvas["id"] for canvas in state["canvases"] if canvas["id"] in governing and (entity["id"], canvas["id"]) not in own
            and any(card["entity_id"] == entity["id"] for card in canvas["cards"]) and is_brain_agent(entity, canvas, ids)
        ]

    async def divide_planners() -> None:
        """After the update to 0.6.0b5: an agent that was one planner in all its projects becomes one in each. What it was
        keeps the canvas it worked on last; the others get planners of their own, one after another, as soon as its
        computer is there and it is in no turn. Until then it goes on as before."""
        tries: Counter[tuple[str, str]] = Counter()

        def last_talk(project_ids: list[str]) -> str:
            marks = ", ".join("?" for _ in project_ids)
            row = sched.storage.query_one(
                f"SELECT MAX(updated_at) AS at FROM conversations WHERE project_id IN ({marks})", tuple(project_ids))
            return (row or {}).get("at") or ""

        while waiting := sched.planners_to_divide():
            left = done = False
            for row in waiting:
                state, own = store.get_state(), sched.canvas_planners()
                entity = next((a for a in state["inventory"]["agents"] if a["id"] == row["agent_id"]), None)
                on = shared_canvases(state, entity, own) if entity and entity.get("brain_id") == row["brain_id"] else []
                if not on:
                    continue  # it plans nowhere now, or is a planner the operator set up by hand
                if len(on) == 1:
                    sched.bind_planner(row["brain_id"], row["agent_id"], on[0])
                    continue
                governing = resolve_project_canvases(state)
                projects = {
                    canvas_id: [pid for pid, by in governing.items() if by == canvas_id and sched.get_project(pid)] for canvas_id in on
                }
                canvas_id = min(on, key=lambda item: last_talk(projects[item]))
                if tries[row["agent_id"], canvas_id] >= DIVIDE_TRIES:
                    continue
                left = True
                node, executor_type, here = planner_place(row["agent_id"])
                if node is None or executor_type is None or planner_refusal(node, executor_type, here=here):
                    continue
                if row["lease_holder"] or switching.intersection(projects[canvas_id]):
                    continue
                tries[row["agent_id"], canvas_id] += 1
                begun = next((  # by a try that did not end well
                    brain["brain_id"] for brain in sched.list_brains() if brain["agent_id"] == row["agent_id"]
                    and brain["canvas_id"] is None and not brain["managed"] and not brain["revoked_at"]
                    and brain["brain_id"].startswith(f"{row['agent_id'][:27]}-b")
                ), None)
                switching.update(projects[canvas_id])  # the operator's click there has to wait, or it had two planners
                try:
                    reason = await activate(
                        projects[canvas_id], {
                            "agent_id": row["agent_id"], "name": str(entity.get("name") or row["agent_id"]), "executor_type": executor_type,
                        }, node["node_id"], here, begun or new_planner_id(row["agent_id"], state, sched),
                        canvas_id=canvas_id, instead_of=row["brain_id"],
                    )
                except Exception as exc:  # noqa: BLE001 - the others still get theirs
                    reason = f"{type(exc).__name__}: {exc}"
                finally:
                    switching.difference_update(projects[canvas_id])
                if reason is None:
                    done = True
                    _publish_canvas_policies(store.get_state(), sched)
                else:
                    logger.warning("Could not give %s a planner of its own on %s: %s", row["agent_id"], canvas_id, reason)
            if not left:
                return
            if not done:
                await asyncio.sleep(DIVIDE_POLL_SEC)

    app.state.divide_planners = divide_planners

    async def finish(job: dict[str, Any], planners: list[dict[str, Any]], *, wait: bool = True) -> None:
        def fail(key: str, **params: Any) -> None:
            job.update(stage="failed", error=tr(key, **params), error_i18n=msg(key, **params))

        name = ""
        try:
            missing = await wait_online([member["agent_id"] for member in job["members"]]) if wait else []
            if missing:
                fail("team.agents_offline", agents=", ".join(missing))
                return
            for planner in planners:
                job["stage"], name = "connecting_planner", planner["name"]
                reason = planner.get("refused") or await connect_planner(
                    job["project_id"], planner, planner["node_id"], planner["here"])
                if reason is not None:
                    fail("team.planner_failed", agent=name, reason=reason)
                    return
            job["stage"] = "ready"
        except (StateConflictError, LookupError, ValueError, OSError) as exc:
            fail("team.planner_failed", agent=name, reason=str(exc)[:300])
        except Exception as exc:  # noqa: BLE001 - the job must end in a state the operator can see
            logger.exception("Setting up the team of %s failed", job["project_id"])
            fail("team.planner_failed", agent=name, reason=type(exc).__name__)

    @app.put("/api/live/projects/{project_id}/planner")
    async def live_set_planner(project_id: str, body: PlannerRequest) -> dict[str, Any]:
        """Let an agent of the project's team plan, or make a planner a plain executor, on the canvas of this
        project only (B236). A new planner is activated before this answers. A run stays with the planner that started it,
        so one with open runs in a project of this canvas cannot step back. One on another computer that plans on no canvas
        any more also loses its token (`sync_brain_projects`)."""
        _require_registered_project(app, project_id, code=False)
        if (jobs.get(project_id) or {}).get("stage") in ("starting_agents", "connecting_planner") or project_id in switching:
            raise HTTPException(status_code=409, detail=tr("team.busy"))
        state = store.get_state()
        canvas = governing_team(state, project_id)
        on_canvas = {card["entity_id"] for card in (canvas or {}).get("cards", []) if card["kind"] == "agent"}
        agents = {agent["id"]: agent for agent in state["inventory"]["agents"]}
        entity = agents.get(body.agent_id)
        if canvas is None or entity is None or body.agent_id not in on_canvas:
            raise HTTPException(status_code=404, detail=f"Agent '{body.agent_id}' is not on this project's canvas")
        name = str(entity.get("name") or body.agent_id)

        if not body.plans:
            own = sched.canvas_planners()
            brain_id = planner_on(entity, canvas["id"], own) or body.agent_id
            brains = {brain["brain_id"]: brain for brain in sched.list_brains()}
            if not any(
                agent_id != body.agent_id and agents[agent_id].get("brain_ready")
                and at_work(planner_on(agents[agent_id], canvas["id"], own), brains) and is_brain_agent(agents[agent_id], canvas, set(agents))
                for agent_id in on_canvas & set(agents)
            ):
                raise HTTPException(status_code=409, detail=tr("team.last_planner"))
            covers = {project for project, governed_by in resolve_project_canvases(state).items() if governed_by == canvas["id"]}
            if sched.open_runs_of_brain(brain_id, covers):
                raise HTTPException(status_code=409, detail=tr("team.planner_has_runs", agent=name))
            store.mutate(lambda draft: stop_planning(draft, canvas["id"], body.agent_id))
            state = store.get_state()
            _publish_canvas_policies(state, sched)
            _publish_brain_instructions(state, sched)
            # Publishing does it, unless a canvas does not compile. Work it still has elsewhere is finished first.
            if (brain_id in sched.joined_brains() and not sched.open_runs_of_brain(brain_id)
                    and not brain_projects_from_canvases(state, own, {brain_id: body.agent_id})[brain_id]):
                sched.stand_down_brain(brain_id)
            return {"agent_id": body.agent_id, "plans": False}

        node, executor_type, here = planner_place(body.agent_id)
        if refusal := planner_refusal(node, executor_type or (entity.get("provider") or {}).get("type") or "", here=here):
            raise HTTPException(status_code=409, detail=refusal["text"])
        assert node is not None and executor_type is not None
        switching.add(project_id)
        try:
            undo = store.mutate(lambda draft: let_plan(draft, canvas["id"], body.agent_id))
            try:
                reason = await connect_planner(
                    project_id, {"agent_id": body.agent_id, "name": name, "executor_type": executor_type},
                    node["node_id"], here,
                )
            except (StateConflictError, LookupError, ValueError, OSError) as exc:
                reason = str(exc)[:300]
            if reason is not None:
                store.mutate(undo)
                _publish_canvas_policies(store.get_state(), sched)  # the activation may have given it this project already
                raise HTTPException(status_code=409, detail=tr("team.planner_failed", agent=name, reason=reason))
        finally:
            switching.discard(project_id)
        return {"agent_id": body.agent_id, "plans": True}

    @app.get("/api/live/projects/{project_id}/team")
    async def live_team(project_id: str, response: Response) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        if not sched.get_project(project_id):
            raise HTTPException(status_code=404, detail=f"Project '{project_id}' not found")
        await go_on_with_code()
        return view(project_id)

    @app.get("/api/live/source-imports/{job_id}/team")
    async def live_chosen_team(job_id: str, response: Response) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        if import_job(sched, job_id) is None:
            raise HTTPException(status_code=404, detail=tr("places.no_job"))
        node = local_node()
        return {"choice": (waiting_choice(job_id) or {}).get("team"), "offers": offers(node["discovered_tools"], agreed=frozenset()) if node else []}

    @app.put("/api/live/source-imports/{job_id}/team")
    async def live_choose_team(job_id: str, body: ChooseTeamRequest) -> dict[str, Any]:
        """B211: choose the team of a project that is still being opened. It is set up as soon as the project is there;
        `POST /api/live/projects/{id}/team` and `.../team/copy` do the same for a project that exists."""
        job = import_job(sched, job_id)
        if job is None:
            raise HTTPException(status_code=404, detail=tr("places.no_job"))
        if body.from_project_id is not None and not sched.get_project(body.from_project_id):
            raise HTTPException(status_code=404, detail=tr("team.copy_missing"))
        team = body.model_dump()
        keep_waiting(job_id, {"team": team, "lang": current_lang()})
        await go_on_with_code()  # when it was opened in the meantime
        return {"choice": team, "project_id": job["project_id"] if job["status"] == "DONE" else None}

    @app.post("/api/live/projects/{project_id}/team")
    async def live_set_up_team(project_id: str, body: SetUpTeamRequest | None = None) -> dict[str, Any]:
        """Set the team up. A project whose canvas already has an agent is left alone, except after a failed set-up,
        which this finishes, and for an agent in `agreed`, which joins the others. One of another computer (`node_id`)
        can only join a team that is there."""
        _require_registered_project(app, project_id, code=False)
        previous = jobs.get(project_id)
        if previous and previous["stage"] not in ("ready", "failed"):
            raise HTTPException(status_code=409, detail=tr("team.busy"))
        state = store.get_state()
        existing = governing_team(state, project_id)
        joining = bool(existing) and not (previous and previous["stage"] == "failed")
        if joining and not (body and body.agreed):
            return view(project_id)

        node = local_node()
        here = body is None or body.node_id is None or (node is not None and node["node_id"] == body.node_id)
        if not here:
            if not joining:
                raise HTTPException(status_code=409, detail=tr("team.none_yet"))
            node = next((
                node for node in sched.list_nodes_overview()
                if node["node_id"] == body.node_id and node["node_status"] == "ONLINE"
            ), None)
            if node is None:
                raise HTTPException(status_code=409, detail=tr("team.node_offline", node=body.node_id))
        if node is None:
            raise HTTPException(status_code=409, detail={"code": "no_node", "message": tr("team.no_node")})
        agreed = frozenset(body.agreed if body else ())
        plan = plan_team(
            sched.with_free_names(node["node_id"], node["discovered_tools"]), node["configured_executors"] or node["executors"],
            include_mock=bool(body and body.include_mock), agreed=agreed,
            executor_only=plain_executors(state),
        )
        if not plan.members:
            raise HTTPException(status_code=409, detail={
                "code": "no_agents", "message": tr("team.no_agents"), "offers": offers(node["discovered_tools"], agreed=agreed),
            })
        if joining:
            present = {card["entity_id"] for card in existing["cards"]}
            members = [m for m in plan.members if m["binary"] in agreed and m["agent_id"] not in present]
            if not members:
                return view(project_id)
            if not here:
                members = [{**m, "name": tr("team.agent_at", agent=m["name"], node=node["node_id"])} for m in members]
        else:
            members = plan.members
        for member in members:
            if not member["configured"]:
                sched.upsert_node_executor(node["node_id"], member)

        project = sched.get_project(project_id)
        if joining:
            canvas_id = existing["id"]
            store.mutate(lambda draft: add_members(
                draft, canvas_id, project_id, members, node_id=node["node_id"], here=here,
            ))
            _publish_canvas_policies(store.get_state(), sched)
            start(project_id, canvas_id, plan, node, None, members)
            return view(project_id)
        if existing:
            canvas_id = existing["id"]
        else:
            source = sched.project_source(project_id) or {}
            entity = project_card_entity(project, path=str(source.get("path") or ""))
            canvas_id = store.mutate(lambda draft: place_team(
                draft, project_id=project_id, project_entity=entity, plan=plan, node_id=node["node_id"],
                task_language=operator_task_language(),
            ))
            _publish_canvas_policies(store.get_state(), sched)

        # The job exists before the first wait, so a second request finds the set-up already running.
        planner = next((member for member in members if member["agent_id"] == plan.planner_id), None)
        job = start(project_id, canvas_id, plan, node, planner, members)
        await find_verification(job, project)
        return view(project_id)

    async def find_verification(job: dict[str, Any], project: dict[str, Any]) -> None:
        if project["config"].get("default_verification_commands"):
            return
        if not project["integration_commit"]:  # looked for when the code is here
            keep_waiting(project["project_id"], {})
            return
        repo = cfg.bare_repos_dir / f"{project['project_id']}.git"
        folders = [item["folder"] for item in sched.source_items(project["project_id"])]
        if folders:
            checks = await asyncio.to_thread(suggest_source_checks, repo, project["integration_commit"], folders)
        else:
            found = await asyncio.to_thread(read_project_files, repo, project["integration_commit"])
            checks = [found] if found else []
        node = local_node()
        here = {ex["agent_id"] for ex in [*node["executors"], *node["configured_executors"]]} if node else set()
        if any(member["agent_id"] in here for member in job["members"]):  # else it runs where nothing can be looked up
            forms = [(check, fits_this_computer(check["command"], configured=not check["source"].endswith(".py"))) for check in checks]
            job["check_missing"] = [check["command"]["cmd"] for check, form in forms if form is None]
            checks = [{**check, "command": form} for check, form in forms if form]
        if checks:
            job["verification"] = {"command": checks[0]["command"], "source": checks[0]["source"]}
            if folders:
                job["source_checks"] = checks
            sched.set_default_verification_commands(project["project_id"], [check["command"] for check in checks])

    @app.post("/api/live/projects/{project_id}/team/copy")
    async def live_copy_team(project_id: str, body: CopyTeamRequest) -> dict[str, Any]:
        """Take over another project's team and the way it works, instead of the automatic team. The agents are the
        same ones, so nothing is started; repeating the request returns what the first one did.

        The check command is not copied: like the automatic team's, it comes from this project's own files.
        """
        _require_registered_project(app, project_id, code=False)
        source_id = body.from_project_id
        if source_id == project_id:
            raise HTTPException(status_code=400, detail=tr("team.copy_same"))
        source = sched.get_project(source_id)
        if source is None:
            raise HTTPException(status_code=404, detail=tr("team.copy_missing"))
        previous = jobs.get(project_id)
        if previous and previous["stage"] not in ("ready", "failed"):
            raise HTTPException(status_code=409, detail=tr("team.busy"))
        if previous and (previous.get("copied") or {}).get("from_project_id") == source_id and governing_team(
            store.get_state(), project_id,
        ):
            return view(project_id)

        # Read before the store's lock is taken. An agent exists while a computer has it or it holds a planner's identity.
        brains = {brain["brain_id"]: brain for brain in sched.list_brains()}
        live_brains = {brain_id for brain_id in brains if at_work(brain_id, brains)}
        planning = {brains[brain_id]["agent_id"] or brain_id for brain_id in live_brains}
        executors = {
            ex["agent_id"] for node in sched.list_nodes_overview() for ex in [*node["executors"], *node["configured_executors"]]
        }
        usable = {
            agent["id"] for agent in store.get_state()["inventory"]["agents"]
            if (agent.get("agent_id") or agent["id"]) in executors or agent["id"] in planning
        }
        project = sched.get_project(project_id)
        path = str((sched.project_source(project_id) or {}).get("path") or "")

        def place(draft: dict[str, Any]) -> dict[str, Any]:
            if governing_team(draft, project_id):
                raise HTTPException(status_code=409, detail=tr("team.copy_has_team"))
            placed = copy_team(
                draft, from_project_id=source_id, project_id=project_id,
                project_entity=project_card_entity(project, path=path), usable=usable,
                task_language=operator_task_language(),
            )
            if placed is None:  # raising leaves the store as it was
                raise HTTPException(status_code=409, detail=tr("team.copy_no_team", project=source["name"]))
            return placed

        placed = store.mutate(place)
        sched.copy_working_settings(source_id, project_id)
        state = store.get_state()
        _publish_canvas_policies(state, sched)
        canvas = governing_team(state, project_id)
        agents = {agent["id"]: agent for agent in state["inventory"]["agents"]}
        # Whoever plans over there plans here too, as a planner of its own (F111). One the operator runs in a session of
        # their own is a single one.
        planners, planner_id = [], None
        own, there = sched.canvas_planners(), resolve_project_canvases(state).get(source_id)
        for member in placed["members"]:
            agent_id = member["agent_id"]
            brain_id = planner_on(agents[agent_id], there, own)
            if brain_id not in live_brains or not is_brain_agent(agents[agent_id], canvas, set(agents)):
                continue
            planner_id = planner_id or agent_id
            if not brains[brain_id]["managed"]:
                continue
            node, executor_type, here = planner_place(agent_id)
            refusal = planner_refusal(node, executor_type or member["executor_type"], here=here)
            planners.append({**member, "executor_type": executor_type or member["executor_type"], "here": here,
                             "node_id": node and node["node_id"], "refused": refusal and refusal["text"]})
        job = jobs[project_id] = {
            "project_id": project_id, "stage": "connecting_planner" if planners else "ready", "canvas_id": placed["canvas_id"],
            "planner_id": planner_id,
            "members": placed["members"], "verification": None, "error": None,
            "copied": {"from_project_id": source_id, "envs": placed["envs"], "missing": placed["missing"]},
        }
        if planners:
            go_on(finish(job, planners, wait=False))
        await find_verification(job, project)
        return view(project_id)
