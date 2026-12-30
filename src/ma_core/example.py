"""The example project (B201 ①): the workbench at work for somebody who has signed in to no agent yet.

One click makes a small Git repository of ours in the data directory, opens it like any project, puts two agents on its
canvas and says one thing to the planner. From there on everything is real (the batch, the worktrees, the checks, the
merges, the delivery into that repository) except the agents: the executor writes prepared files
(`ma_worker/adapters/example_adapter.py`), and the planner is `advance` below, which says prepared sentences and does what
a Brain does through the scheduler. No model is called.

What was made stands in one `broker_meta` row, written before anything is made, so that a restart goes on with the example
or takes back a half-made one. `remove` takes all of it back.
"""

from __future__ import annotations

import asyncio
import logging
import os
import subprocess
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ma_broker.scheduler import BrokerScheduler
from ma_broker.scheduling.lifecycle import OPEN_RUN_STATUSES
from ma_broker.scheduling.project_deletion import ProjectDeletionBlocked, _remove_tree
from ma_core.example_story import CHECK, EXAMPLE_BINARY, PARTS, START, STORY
from ma_core.serve_routes._support import _publish_canvas_policies, project_card_entity, remove_project_from_studio
from ma_studio.auto_team import TeamPlan, place_team
from ma_studio.models import StudioStore

logger = logging.getLogger(__name__)
META = "example"  # broker_meta
TRIES = 5
PRESENT_SEC = 300.0  # how often the planner is noted as seen


class Example:
    PAUSE_SEC = 1.0  # between two things the planner does, so that a person can follow
    IDLE_SEC = 5.0

    def __init__(
        self, sched: BrokerScheduler, store: StudioStore, *, open_places: Callable[[dict[str, Any], str], dict[str, Any]],
        import_job: Callable[[str], dict[str, Any] | None], delivering: Callable[[str], bool], worker: Callable[[], Any],
    ) -> None:
        self.sched, self.store, self.worker = sched, store, worker
        self.open_places, self.import_job, self.delivering = open_places, import_job, delivering
        self._making = asyncio.Lock()
        self._loop: asyncio.Task[None] | None = None
        self._seen = 0.0

    # ---- what is there

    def record(self) -> dict[str, Any] | None:
        row = self.sched.storage.query_one("SELECT value FROM broker_meta WHERE key = ?", (META,))
        return self.sched.storage.loads(row["value"], None) if row else None

    def _save(self, record: dict[str, Any] | None) -> None:
        with self.sched.storage.transaction() as conn:
            if record is None:
                conn.execute("DELETE FROM broker_meta WHERE key = ?", (META,))
            else:
                conn.execute("INSERT OR REPLACE INTO broker_meta (key, value) VALUES (?, ?)", (META, self.sched.storage.dumps(record)))

    def view(self) -> dict[str, Any]:
        record = self.record() or {}
        shown = record if record.get("made") else {}
        return {"project_id": shown.get("project_id"), "conversation_id": shown.get("conversation_id"), "removing": bool(record.get("removing"))}

    # ---- making it

    async def make(self, lang: str) -> dict[str, Any]:
        async with self._making:
            if (record := self.record()) and not record["removing"]:
                return self.view()
            await self._gone()
            mark = uuid.uuid4().hex[:6]
            record = {
                "lang": lang, "mark": mark, "made": False, "removing": False, "project_id": None, "job_id": None,
                "planner": f"example-planner-{mark}", "executor": f"example-executor-{mark}",
                "node_id": self.worker().config.node_id, "canvases": {item["id"]: item["name"] for item in self.store.get_state()["canvases"]},
            }
            self._save(record)
            try:
                await self._make(record, STORY[lang])
            except BaseException:
                self.remove()
                raise
            self._run()
            return self.view()

    async def _make(self, record: dict[str, Any], story: dict[str, Any]) -> None:
        sched, planner, executor = self.sched, record["planner"], record["executor"]
        folder = self._folder(record) / "split-a-bill"
        await asyncio.to_thread(self._write_repository, folder, story)
        job = self.open_places({"name": story["project"], "idempotency_key": f"example-{record['mark']}", "open_again": True,
                                "sources": [{"place": str(folder)}]}, f"example-{record['mark']}")
        record["job_id"] = job["job_id"]
        self._save(record)
        while job["status"] == "RUNNING":
            await asyncio.sleep(0.1)
            job = self.import_job(job["job_id"]) or {"status": "FAILED", "message": ""}
        if job["status"] != "DONE":
            raise RuntimeError(job["message"])
        project_id = record["project_id"] = job["project_id"]
        self._save(record)
        sched.set_default_verification_commands(project_id, [CHECK])

        members = [{
            "agent_id": agent_id, "name": story[role], "executor_type": "mock", "adapter_mode": "mock",
            "binary": EXAMPLE_BINARY, "max_concurrency": 2, "enabled": True,
        } for agent_id, role in ((planner, "planner"), (executor, "executor"))]
        for member in members:
            sched.upsert_node_executor(record["node_id"], member)
        sched.create_brain(planner, story["planner"], [project_id])
        entity = project_card_entity(sched.get_project(project_id) or {}, path=str(folder))

        def place(state: dict[str, Any]) -> None:
            place_team(state, project_id=project_id, project_entity=entity, plan=TeamPlan(members, planner),
                       node_id=record["node_id"], task_language="zh-CN" if record["lang"] == "zh" else "en")
            next(a for a in state["inventory"]["agents"] if a["id"] == planner).update(brain_id=planner, brain_ready=True)

        self.store.mutate(place)
        _publish_canvas_policies(self.store.get_state(), sched)
        talk = sched.create_conversation(project_id=project_id, brain_id=planner, title=story["goal"])
        sched.post_conversation_message(talk["conversation_id"], story["asked"])
        record.update(made=True, conversation_id=talk["conversation_id"])
        self._save(record)

    def _folder(self, record: dict[str, Any]) -> Path:
        return self.sched.config.data_dir / "example" / record["mark"]

    @staticmethod
    def _write_repository(folder: Path, story: dict[str, Any]) -> None:
        folder.mkdir(parents=True)
        for name, text in {**START, "README.md": story["readme"]}.items():
            (folder / name).write_text(text, encoding="utf-8", newline="\n")
        for command in (["init", "-q"], ["symbolic-ref", "HEAD", "refs/heads/main"], ["add", "."],
                        ["-c", "user.name=BrainSwat", "-c", "user.email=example@brainswat.invalid", "-c", "commit.gpgsign=false",
                         "commit", "-q", "-m", story["project"]]):
            subprocess.run(["git", "-C", str(folder), *command], check=True, capture_output=True, stdin=subprocess.DEVNULL)

    # ---- the planner

    def start(self) -> None:
        """At a start of the server: go on with the example there is, or take back one that was not finished."""
        if record := self.record():
            if not record["made"]:
                self.remove()
            else:
                self._run()

    async def stop(self) -> None:
        if self._loop is not None:
            self._loop.cancel()
            await asyncio.gather(self._loop, return_exceptions=True)

    def _run(self) -> None:
        if self._loop is None or self._loop.done():
            self._loop = asyncio.create_task(self._work())

    async def _work(self) -> None:
        planner, failures = (self.record() or {}).get("planner"), 0
        events = self.sched.subscribe_events()
        self.sched.brain_awaiting[planner] += 1  # it is there, like a Brain that waits for events
        try:
            while record := self.record():
                try:
                    did = self._take_back(record) if record["removing"] else self.advance(record)
                except Exception:  # noqa: BLE001 - the next look finds the state as it is then
                    logger.exception("The example could not go on")
                    if (failures := failures + 1) == TRIES:  # until the next click or start
                        self._save({**record, "removing": False})
                        return
                    await asyncio.sleep(self.IDLE_SEC)
                    continue
                failures = 0
                if did:
                    await asyncio.sleep(self.PAUSE_SEC)
                    continue
                try:
                    await asyncio.wait_for(events.get(), self.PAUSE_SEC if record["removing"] else self.IDLE_SEC)
                    while not events.empty():
                        events.get_nowait()
                except asyncio.TimeoutError:
                    pass
        finally:
            self.sched.unsubscribe_events(events)
            self.sched.brain_awaiting[planner] -= 1
            if not self.sched.brain_awaiting[planner]:
                del self.sched.brain_awaiting[planner]

    def advance(self, record: dict[str, Any]) -> bool:
        """The next thing the planner does, read from the state as it is. False: nothing now."""
        sched, planner, project_id, story = self.sched, record["planner"], record["project_id"], STORY[record["lang"]]
        if time.time() - self._seen > PRESENT_SEC:
            sched.touch_brain(planner)
            self._seen = time.time()
        message = sched.storage.query_one(
            "SELECT message_id, conversation_id FROM brain_messages m WHERE brain_id = ? AND direction = 'to_brain' AND NOT EXISTS"
            " (SELECT 1 FROM brain_messages r WHERE r.in_reply_to = m.message_id) ORDER BY created_at, rowid", (planner,),
        )
        run = sched.storage.query_one("SELECT * FROM runs WHERE owner_brain_id = ? ORDER BY started_at LIMIT 1", (planner,))
        if message:
            first = run is None and message["conversation_id"] == record["conversation_id"]
            sched.reply_from_brain(planner, project_id, story["answer" if first else "canned"], in_reply_to=message["message_id"],
                                   notify_only=True)
            if first:
                sched.start_conversation_run(record["conversation_id"], goal=story["goal"])
            return True
        if run is None:
            return False
        tasks = sched.storage.query_all("SELECT task_id, status FROM tasks WHERE run_id = ?", (run["run_id"],))
        if not tasks and run["status"] in OPEN_RUN_STATUSES:
            online = {agent["agent_id"] for node in sched.list_workers() for agent in node["executors"]}
            if record["executor"] not in online:
                return False  # it registers in a moment
            sched.submit_task_dag(project_id=project_id, run_id=run["run_id"], brain_id=planner, tasks=self._tasks(record, run["run_id"]))
            return True
        for task in tasks:
            if task["status"] == "IN_REVIEW":
                sched.accept_and_merge_task(project_id=project_id, task_id=task["task_id"], brain_id=planner, review_summary=story["accepted"])
                return True
        if run["status"] not in OPEN_RUN_STATUSES and not record.get("told"):
            whole = run["status"] == "COMPLETED" and all(task["status"] == "ACCEPTED" for task in tasks)
            sched.reply_from_brain(planner, project_id, story["done" if whole else "stopped"], run_id=run["run_id"], notify_only=True)
            self._save({**record, "told": True})
            return True
        return False

    @staticmethod
    def _tasks(record: dict[str, Any], run_id: str) -> list[dict[str, Any]]:
        story, name = STORY[record["lang"]], f"example-{record['mark']}-{{}}".format
        return [{
            "schema_version": "1.0", "project_id": record["project_id"], "run_id": run_id, "task_id": name(part.key),
            "title": story["tasks"][part.key][0], "task_type": "IMPLEMENT", "sandbox_mode": "workspace-write",
            "target_agent": record["executor"], "depends_on": [name(key) for key in part.after],
            "objective": {"summary": story["tasks"][part.key][1], "acceptance_criteria": [story["tasks"][part.key][2]]},
            "scope": {"paths": sorted(part.files)}, "verification": {"commands": [CHECK]},
        } for part in PARTS]

    # ---- removing it

    def remove(self) -> dict[str, Any]:
        if record := self.record():
            self._save({**record, "removing": True})
            self._run()
        return self.view()

    async def _gone(self) -> None:
        while self.record() is not None:
            await asyncio.sleep(0.2)

    def _take_back(self, record: dict[str, Any]) -> bool:
        """Everything the example made. What is still at work is stopped first, and looked at again with the next step."""
        sched, project_id = self.sched, record["project_id"]
        agents = {record["planner"], record["executor"]}
        if project_id and sched.get_project(project_id):
            runs = sched.storage.query_all("SELECT run_id, status FROM runs WHERE project_id = ?", (project_id,))
            stopped = [sched.cancel_run(project_id=project_id, run_id=run["run_id"]) for run in runs if run["status"] in OPEN_RUN_STATUSES]
            if delivery := sched.open_delivery(project_id):
                sched.cancel_delivery(project_id, delivery["delivery_id"])
            # The Worker would write files and send records again after they were cleared. A task handed out this moment
            # is known to it by the next step.
            if stopped or (worker := self.worker()) and any(task.startswith(f"example-{record['mark']}-") for task in list(worker._lease_tasks.values())):
                return False
            sched.set_project_archived(project_id=project_id, archived=True)
            try:
                sched.delete_project(
                    project_id, before_commit=lambda: self.store.mutate(lambda state: self._clear_studio(state, record, agents)),
                    also_running=lambda: [{"code": "delivery_running", "message": "a delivery is still going"}]
                    if self.delivering(project_id) else [],
                )
            except ProjectDeletionBlocked as exc:
                logger.info("The example is not idle yet: %s", exc)
                return False
            _publish_canvas_policies(self.store.get_state(), sched)
        for agent_id in agents:
            sched.delete_node_executor(record["node_id"], agent_id)
        with sched.storage.transaction() as conn:
            conn.execute("DELETE FROM brain_instructions WHERE brain_id = ?", (record["planner"],))
            conn.execute("DELETE FROM brains WHERE brain_id = ?", (record["planner"],))
            conn.execute("DELETE FROM deleted_projects WHERE project_id = ?", (project_id,))  # no Worker has its files, and no ID is made twice
            conn.execute("DELETE FROM broker_meta WHERE key = ?", (f"source_import:{record['job_id']}",))
        self._clear_disk(record)
        self._save(None)
        return True

    @staticmethod
    def _clear_studio(state: dict[str, Any], record: dict[str, Any], agents: set[str]) -> None:
        remove_project_from_studio(state, record["project_id"])
        state["inventory"]["agents"] = [agent for agent in state["inventory"]["agents"] if agent["id"] not in agents]
        for canvas in state["canvases"]:
            canvas["cards"] = [card for card in canvas["cards"] if card["entity_id"] not in agents]
            canvas["edges"] = [edge for edge in canvas["edges"] if not agents & {edge["source"], edge["target"]}]
            if not canvas["cards"]:  # an empty one that was there before took the example's name
                canvas["name"] = record["canvases"].get(canvas["id"], "")
        kept = [canvas for canvas in state["canvases"] if canvas["cards"] or canvas["id"] in record["canvases"]]
        state["canvases"] = kept or state["canvases"][:1]
        if state.get("active_canvas_id") not in {canvas["id"] for canvas in state["canvases"]}:
            state["active_canvas_id"] = state["canvases"][0]["id"]

    def _clear_disk(self, record: dict[str, Any]) -> None:
        paths = [self._folder(record)]
        if project_id := record["project_id"]:
            paths.append(self.sched.config.logs_dir / project_id)
            if worker := self.worker():
                for part in PARTS:
                    worker.workspace.cleanup_task_worktrees(project_id, f"example-{record['mark']}-{part.key}")
                paths += [worker.config.repos_dir / project_id, worker.config.artifacts_dir / project_id]
        for path in paths:
            if os.path.lexists(path) and (error := _remove_tree(path)):
                logger.warning("Could not remove %s of the example: %s", path, error)
        try:
            (self.sched.config.data_dir / "example").rmdir()
        except OSError:
            pass
