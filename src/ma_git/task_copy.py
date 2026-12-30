"""A task's worktree after an agent has worked in it, before the Worker runs git there (B245). Files of the project that were
kept away from the agent come back here, too (B248).

An agent's sandbox lets it write the worktree, so it can leave there what makes git start programs, and the Worker's git
runs outside that sandbox. Three things can: the settings and hooks of a repository inside (`nested_repos.py`), a
`.git` file inside that leads to a repository elsewhere, for example in the temporary folder, and another `.git` in place of
the worktree's own.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from ma_git.held_files import HELD, is_link, put_back, remove
from ma_git.nested_repos import _git_dirs, _nested, disarm_nested_repositories


def own_git_dir(repository: Path, worktree: Path) -> Path | None:
    """Where the git data of a linked worktree is, by what `repository` noted when it was added. The worktree's `.git` file
    says the same, but an agent can change that. None for a folder that is no worktree of it."""
    try:
        entries = list((repository / ".git" / "worktrees").iterdir())
    except OSError:
        return None
    for entry in entries:
        try:
            noted = entry / (entry / "gitdir").read_text(encoding="utf-8").strip()  # newer git may note a relative path
        except (OSError, UnicodeDecodeError):
            continue
        if os.path.normcase(noted.parent.resolve()) == os.path.normcase(worktree.resolve()):
            return entry.resolve()
    return None


def make_safe(repository: Path, worktree: Path) -> None:
    """Call it when the agent and all it started have ended. Raises when it could not be done: then no git command may run
    there. Nothing outside the worktree is changed: what a way leads to may be the user's, so only the way there goes."""
    if is_link(worktree):
        raise OSError(f"{worktree} is a link now")
    own = [worktree.resolve()]
    if git_dir := own_git_dir(repository, worktree):
        own.append((repository / ".git").resolve())
        pointer = worktree / ".git"
        if pointer.is_symlink() or _git_dirs(worktree)[:1] != [git_dir]:
            remove(pointer)
            pointer.write_text(f"gitdir: {git_dir.as_posix()}\n", encoding="utf-8", newline="\n")
        put_back(worktree, git_dir / HELD)
    # Again until nothing changes: with one of them gone, git sees those behind it.
    while _close_ways_out(worktree, own) or disarm_nested_repositories(worktree, [worktree]):
        pass


def _close_ways_out(worktree: Path, own: list[Path]) -> bool:
    """Whether there was one."""
    found = False
    waiting = [worktree]
    while waiting:
        repo = waiting.pop()
        for nested in _nested(repo):
            if not nested.is_relative_to(repo) or nested == repo or ".." in nested.relative_to(repo).parts:
                if repo == worktree:
                    raise OSError(f"The index of {worktree} names {nested}")
                remove(repo / ".git")  # git writes no such index, but reads it and would go there
                found = True
                break
            if not nested.is_dir() or not os.path.lexists(nested / ".git"):
                continue
            steps = [*reversed(nested.relative_to(worktree).parents), nested.relative_to(worktree)][1:]
            link = next((worktree / step for step in steps if is_link(worktree / step)), None)
            if link is None and _stays_inside(nested, own):
                waiting.append(nested)
            else:  # git 2.25 goes through a link in the place of a submodule
                remove(link or nested / ".git")
                found = True
    return found


def _stays_inside(nested: Path, own: list[Path]) -> bool:
    """Whether the repository's files are where it is and its data in one of `own`, as git itself reads its `.git`."""
    asked = subprocess.run(
        ["git", "-C", str(nested), "--git-dir=.git", "rev-parse", "--show-toplevel", "--absolute-git-dir", "--git-common-dir"],
        stdin=subprocess.DEVNULL, capture_output=True, timeout=60, check=False,
    )
    lines = os.fsdecode(asked.stdout).split("\n")
    if asked.returncode or len(lines) != 4:
        return False
    files, *data = [(nested / line).resolve() for line in lines[:3]]
    return files == nested.resolve() and all(any(one.is_relative_to(place) for place in own) for one in data)
