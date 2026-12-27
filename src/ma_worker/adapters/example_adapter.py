"""The executor of the example project (`ma_core/example.py`): it writes the prepared files of the example's tasks and
calls no model. Everything around it is the ordinary Worker: worktree, checks, commit and report."""

from __future__ import annotations

import asyncio
import re
from typing import AsyncIterator

from ma_core.example_story import STORY, find_part
from ma_worker.adapters.base import ExecutionEvent, ExecutionHandle, ExecutorOutputSummary
from ma_worker.adapters.mock_adapter import MockAdapter


class ExampleAdapter(MockAdapter):
    PAUSE_SEC = 3.0  # after each file, so that a person can follow

    async def stream_events(self, handle: ExecutionHandle) -> AsyncIterator[ExecutionEvent]:
        run = handle.invocation
        yield ExecutionEvent(kind="started", message=f"Started {run.task_id}")
        try:
            found = find_part(run.title or run.task_spec.get("title") or "")
            if found and run.sandbox_mode != "read-only":
                story, part = found
                again = handle.backend_ref["round"] > 0 or bool(run.followup_prompt)
                files = part.files if again or not part.first_try else part.first_try
                for name, text in files.items():
                    known = (run.worktree_path / name).is_file()
                    yield ExecutionEvent(kind="progress", message=story["looks" if known else "writes"].format(name=name))
                    await asyncio.sleep(self.PAUSE_SEC)
                    if handle.cancelled:
                        yield ExecutionEvent(kind="cancelled", message="Cancelled", stage="CANCELLED")
                        return
                    (run.worktree_path / name).write_text(text, encoding="utf-8", newline="\n")
                    if known:
                        yield ExecutionEvent(kind="progress", message=story["writes"].format(name=name))
                key = part.key if files is part.files else f"{part.key}_first"
                handle.backend_ref["said"] = story["said"][key]
            yield ExecutionEvent(kind="finished", message="Finished")
        finally:
            self.current_load = max(0, self.current_load - 1)

    async def collect_summary(self, handle: ExecutionHandle) -> ExecutorOutputSummary:
        if handle.cancelled:
            return ExecutorOutputSummary(executor_status="CANCELLED", summary="Execution cancelled")
        if said := handle.backend_ref.get("said"):
            return ExecutorOutputSummary(executor_status="SUCCESS", summary=said)
        why = STORY["zh" if re.search("[\u4e00-\u9fff]", handle.invocation.title) else "en"]["unknown"]
        return ExecutorOutputSummary(executor_status="BLOCKED_NEEDS_DECISION", summary=why, blockers=[why])
