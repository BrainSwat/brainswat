"""Executor progress summary sent with EXECUTING_AGENT heartbeats (F38).

Only short summaries leave the Worker (invariant 4): start time, change counts, one line about the latest
adapter event and when it arrived. Change counts are read-only: nothing here writes the index or the worktree.
"""

from __future__ import annotations

import asyncio
import logging
import os
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

from ma_core.config import utc_now_iso
from ma_git.held_files import HELD, held_now
from ma_worker.sandbox_placeholders import is_placeholder


logger = logging.getLogger(__name__)

LAST_ACTION_MAX_CHARS = 160
DIFF_STATS_INTERVAL_SEC = 60.0
_GIT_TIMEOUT_SEC = 30
_UNTRACKED_LINE_COUNT_MAX_FILES = 2000
_UNTRACKED_LINE_COUNT_MAX_BYTES = 2 * 1024 * 1024


def _git_readonly(worktree: Path, *args: str, git_dir: Path | None = None) -> bytes:
    env = dict(os.environ)
    # Read-only: skip the opportunistic index refresh git may otherwise write.
    env["GIT_OPTIONAL_LOCKS"] = "0"
    proc = subprocess.run(
        ["git", "--no-optional-locks", "-C", str(worktree),
         *(["--git-dir", str(git_dir), "--work-tree", str(worktree)] if git_dir else []), *args],
        capture_output=True, env=env, timeout=_GIT_TIMEOUT_SEC, check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.decode("utf-8", "replace")[:200])
    return proc.stdout


def _count_lines(path: Path) -> int:
    try:
        if not path.is_file() or path.stat().st_size > _UNTRACKED_LINE_COUNT_MAX_BYTES:
            return 0
        data = path.read_bytes()
    except OSError:
        return 0
    if not data or b"\0" in data[:8000]:
        return 0
    return data.count(b"\n") + (0 if data.endswith(b"\n") else 1)


def workspace_diff_stats(worktree: Path, base_commit: str, git_dir: Path | None = None) -> dict[str, int]:
    """Files changed and lines added/deleted in the worktree relative to `base_commit`, untracked files included.

    Runs only `git diff` and `git ls-files`, so the index stays untouched. The agent is at work meanwhile: git must not
    follow a `.git` file it may have changed (`git_dir`), nor look into repositories inside, whose settings can name
    programs (B245).
    """
    # Files that were only put away for as long as the agent runs are no change of its own (B248).
    names = {"/".join(name.split("/")[:2]) for name in held_now(git_dir / HELD if git_dir else None)}  # not each file of a plugin
    held = [f":(exclude,literal){name}" for name in sorted(names)]
    numstat = _git_readonly(
        worktree, "diff", "--numstat", "-z", "--no-renames", "--ignore-submodules=all", base_commit, "--", *held,
        git_dir=git_dir,
    )
    files = additions = deletions = 0
    for record in numstat.split(b"\0"):
        parts = record.split(b"\t", 2)
        if len(parts) != 3:
            continue
        files += 1
        if parts[0].isdigit():
            additions += int(parts[0])
        if parts[1].isdigit():
            deletions += int(parts[1])
    untracked = [
        p for p in _git_readonly(worktree, "ls-files", "--others", "--exclude-standard", "-z", git_dir=git_dir).split(b"\0")
        if p and not is_placeholder(worktree / os.fsdecode(p))
    ]
    files += len(untracked)
    for rel in untracked[:_UNTRACKED_LINE_COUNT_MAX_FILES]:
        additions += _count_lines(worktree / os.fsdecode(rel))
    return {"files_changed": files, "additions": additions, "deletions": deletions}


def summarize_action(message: str) -> str:
    return " ".join(str(message or "").split())[:LAST_ACTION_MAX_CHARS]


class ExecutionProgress:
    """Tracks one attempt's execution so heartbeats can say whether the executor is moving."""

    def __init__(
        self,
        worktree: Path,
        base_commit: str,
        *,
        git_dir: Path | None = None,
        started_at: str | None = None,
        clock: Callable[[], float] = time.monotonic,
        stats_interval_sec: float = DIFF_STATS_INTERVAL_SEC,
    ) -> None:
        self.worktree = worktree
        self.base_commit = base_commit
        self.git_dir = git_dir
        self.started_at = started_at or utc_now_iso()
        self.last_action = ""
        self.last_output_at: str | None = None
        self.fix_round = 0  # how often its checks sent it back to work within this attempt
        self._clock = clock
        self._stats_interval = stats_interval_sec
        self._stats: dict[str, int] | None = None
        self._stats_at: float | None = None

    def note_event(self, message: str) -> None:
        self.last_output_at = utc_now_iso()
        action = summarize_action(message)
        if action:
            self.last_action = action

    async def _diff_stats(self) -> dict[str, int] | None:
        now = self._clock()
        if self._stats_at is not None and now - self._stats_at < self._stats_interval:
            return self._stats
        self._stats_at = now
        try:
            self._stats = await asyncio.to_thread(workspace_diff_stats, self.worktree, self.base_commit, self.git_dir)
        except Exception:
            logger.debug("Could not count worktree changes in %s", self.worktree, exc_info=True)
            self._stats = None
        return self._stats

    async def snapshot(self) -> dict[str, Any]:
        out: dict[str, Any] = {"started_at": self.started_at}
        stats = await self._diff_stats()
        if stats:
            out.update(stats)
        if self.last_action:
            out["last_action"] = self.last_action
        if self.last_output_at:
            out["last_output_at"] = self.last_output_at
        if self.fix_round:
            out["fix_round"] = self.fix_round
        return out
