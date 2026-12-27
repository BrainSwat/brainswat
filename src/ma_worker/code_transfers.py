"""A project's code on its way to this computer (F98, B212).

One git runs per project. A planner's turn, a task and a fetch ahead that want the same code wait for the same one, and
each reports its numbers to the Broker as its own. It is stopped when nobody waits for it any more.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from concurrent.futures import Future
from typing import Any

from ma_git.transfer import TransferError


class CodeWait:
    """What one turn, task or fetch ahead waits for, by project; `_report_progress` sends it when `version` changed."""

    def __init__(self) -> None:
        self.version = 0
        self.projects: dict[str, dict[str, Any]] = {}
        self.given_up = asyncio.Event()  # nobody wants what waits here any more

    def said(self, project_id: str, now: dict[str, Any]) -> None:
        self.projects = {**self.projects, project_id: now}
        self.version += 1

    def ended(self, project_id: str, error: dict[str, Any] | None = None) -> None:
        """Only what was really waited for has an end."""
        if project_id in self.projects:
            self.said(project_id, {"state": "failed", "error": error} if error else {"state": "done"})

    def live(self) -> dict[str, Any]:
        return {"transfer": self.projects}


class _Running:
    """One git at work: the `Watch` of `ma_git.transfer`, told from its thread."""

    def __init__(self, project_id: str) -> None:
        self.cancelled = threading.Event()
        self.waiting: set[CodeWait] = set()
        self.now: dict[str, Any] = {"step": "connect"}
        self._project_id = project_id

    def report(self, *, step: str | None = None, **numbers: float | None) -> None:
        self.now = {**(self.now if step in (None, self.now["step"]) else {"step": step}), **numbers}
        for one in tuple(self.waiting):
            one.said(self._project_id, self.now)


class CodeTransfers:
    def __init__(self, fetch: Callable[..., Any]) -> None:
        self._fetch = fetch  # (project_id, remote_path, watch), on a thread
        self._running: dict[str, tuple[asyncio.Future[Any], _Running]] = {}

    async def bring(
        self, project_id: str, remote_path: str, *, there: Callable[[], bool] | None, wait: CodeWait | None = None,
        goes_on: bool = False,
    ) -> None:
        """Return once `there()` is true (asked on a thread) or a fetch for this caller is done; with None there is one
        in any case, for what the Broker has now. Raises what git ended with. `goes_on`: a caller that gives up leaves
        the fetch running, for the next one."""
        wait = wait or CodeWait()
        while there is None or not await asyncio.to_thread(there):
            found = self._running.get(project_id)
            if found is None:
                await self._joined(*self._start(project_id, remote_path), wait, goes_on)
                return
            work, running = found
            if running.cancelled.is_set():  # nobody waited for it any more, and it is ending
                await asyncio.wait({work})
            else:
                await self._joined(work, running, wait, goes_on)

    def _start(self, project_id: str, remote_path: str) -> tuple[asyncio.Future[Any], _Running]:
        running = _Running(project_id)
        done: Future[Any] = Future()

        def work() -> None:
            try:
                done.set_result(self._fetch(project_id, remote_path, running))
            except BaseException as exc:  # noqa: BLE001 - whoever waits gets it
                done.set_exception(exc)

        future = asyncio.wrap_future(done)
        self._running[project_id] = (future, running)

        def over(ended: asyncio.Future[Any]) -> None:
            self._running.pop(project_id, None)
            if not ended.cancelled():
                ended.exception()  # it may be that nobody waits for it any more

        future.add_done_callback(over)
        # A thread of its own: this takes as long as the line needs, and the loop's shared threads are few.
        threading.Thread(target=work, name=f"code-{project_id}", daemon=True).start()
        return future, running

    @staticmethod
    async def _joined(work: asyncio.Future[Any], running: _Running, wait: CodeWait, goes_on: bool) -> None:
        running.waiting.add(wait)
        wait.said(running._project_id, running.now)
        given_up = asyncio.create_task(wait.given_up.wait())
        try:
            await asyncio.wait({work, given_up}, return_when=asyncio.FIRST_COMPLETED)
            if not work.done():
                raise TransferError("cancelled", "It was stopped")
            work.result()
        finally:
            given_up.cancel()
            running.waiting.discard(wait)
            if not running.waiting and not goes_on and not work.done():
                running.cancelled.set()
