"""Files of a project that make an agent's CLI start programs or send the user's key elsewhere, kept away from it while it
runs (B247, B248).

AGY starts the hooks, MCP servers and plugins of a project as soon as it is started, outside its sandbox and at every level.
WorkBuddy sends the user's key to the address a project's `models.json` names. Neither has a switch against it, so the files
are moved out of the task's worktree before each start of the CLI and come back when it has ended, before git looks there.

They wait in the worktree's own git data, which no agent's sandbox may write and no CLI reads. That place follows from the
worktree alone, so a Worker that was killed meanwhile finds them again (`task_copy.make_safe` puts them back).
"""

from __future__ import annotations

import os
import shutil
import stat
from collections.abc import Callable, Iterator
from pathlib import Path

HELD = "bswat-held"  # in the worktree's git data

# The folders AGY 1.6.5 reads in a project. What it only passes on to the model stays; all else is taken, also what a later
# version may read. Its helper agents read the folders again, see `agy_adapter.GUARDED_TOOLS`.
_AGY_FOLDERS = (".agents", ".agent", "_agents", "_agent")
_AGY_TEXTS = ("rules", "skills", "workflows", "agents")
# WorkBuddy (CodeBuddy Code 2.191.6), beside `--setting-sources user`, which leaves this one out.
_WORKBUDDY_FOLDER, _WORKBUDDY_FILE = ".codebuddy", "models.json"


def of_agy(folder: str, name: str) -> bool:
    return folder.lower() in _AGY_FOLDERS and name.lower() not in _AGY_TEXTS and not name.lower().endswith(".md")


def of_workbuddy(folder: str, name: str) -> bool:
    return folder.lower() == _WORKBUDDY_FOLDER and name.lower() == _WORKBUDDY_FILE


Which = Callable[[str, str], bool]  # whether to hold what is called so (second) in a folder of the project (first)


def take_away(worktree: Path, held: Path | None, which: Which) -> list[str]:
    """Move them to `held` and return what is there now, as paths in the project. OSError when one could not be moved, or
    when there is one and no place for it: then the CLI must not start.

    What was held before and is there again is newer: the agent wrote it.
    """
    for path in list(_found(worktree, which)):
        if held is None:
            raise OSError(f"no place to keep {path.relative_to(worktree).as_posix()}")
        _move(path, held / path.relative_to(worktree), newer=True)
    return held_now(held)


def leave_out(copy: Path, which: Which) -> list[str]:
    """Delete them from a directory of BrainSwat's own that is made anew each time. Returns the deleted paths."""
    found = list(_found(copy, which))
    for path in found:
        remove(path)
    return [path.relative_to(copy).as_posix() for path in found]


def held_now(held: Path | None) -> list[str]:
    if held is None or not held.is_dir():
        return []
    return sorted(path.relative_to(held).as_posix() for path in held.rglob("*") if is_link(path) or not path.is_dir())


def put_back(worktree: Path, held: Path) -> None:
    """What the agent made in the same place stays as it is: that is its work."""
    if not held.is_dir():
        return
    for folder in list(held.iterdir()):
        _move(folder, worktree / folder.name, newer=False)
    remove(held)


def _found(worktree: Path, which: Which) -> Iterator[Path]:
    for folder in sorted(worktree.iterdir()):
        try:
            names = os.listdir(folder)
        except (NotADirectoryError, FileNotFoundError):  # a file, or a link to nothing
            continue
        chosen = [folder / name for name in sorted(names) if which(folder.name, name)]
        # A link may lead to files of the user's own: never move those, only the way there.
        yield from [folder] if chosen and is_link(folder) else chosen


def _move(source: Path, target: Path, *, newer: bool) -> None:
    """One file, link or folder. Folders are joined; where both have a file, the `newer` one stays."""
    there = os.path.lexists(target)
    if _is_folder(source) and (not there or _is_folder(target)):
        target.mkdir(parents=True, exist_ok=True)
        for one in list(source.iterdir()):
            _move(one, target / one.name, newer=newer)
        source.rmdir()
        return
    if there and not newer:
        remove(source)
        return
    if there:
        remove(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(source, target)


def is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def remove(path: Path) -> None:
    """A file, a link (not what it leads to) or a folder."""

    def writable(function, name, _exc) -> None:  # Windows deletes no read-only file, and git's objects are
        os.chmod(name, stat.S_IWRITE)
        function(name)

    if _is_folder(path):
        shutil.rmtree(path, onexc=writable if os.name == "nt" else None)
    else:
        path.unlink(missing_ok=True)


def _is_folder(path: Path) -> bool:
    return path.is_dir() and not is_link(path)
