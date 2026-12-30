"""Git repositories that a command left inside a worktree.

Git looks into each repository that the worktree's index names as a submodule, and follows that repository's own settings
while it does: `core.fsmonitor` and `filter.<name>.clean` name programs, for a fetch also `remote.<name>.uploadpack`, and
`git status` starts its hook `post-index-change`. So `git status`, `git fetch` or a second `git add -A`, run by the Worker,
would start what the command had written there, outside the command's sandbox. Settings on the command line are
not enough: a filter may have any name, and `.gitmodules` overrides `diff.ignoreSubmodules`.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from collections.abc import Iterable
from pathlib import Path

_HARMLESS = re.compile(
    r"core\.(repositoryformatversion|filemode|bare|logallrefupdates|ignorecase|symlinks|precomposeunicode|worktree)"
    r"|remote\..*\.(url|pushurl|fetch|push|tagopt|prune|mirror)|branch\..*\.(remote|merge|rebase|pushremote)"
    r"|user\.(name|email)|submodule\..*\.(url|active)", re.IGNORECASE | re.DOTALL,
)
_PLAIN = "[core]\n\trepositoryformatversion = 0\n\tfilemode = true\n\tbare = false\n\tlogallrefupdates = true\n"


def disarm_nested_repositories(worktree: Path, writable: Iterable[Path], *, itself: bool = False) -> list[Path]:
    """Give each such repository with other than everyday settings plain ones and take its hooks away; answers which those
    were. Call it when the
    command and all it started have ended, and before any other git command. `writable`: where the command could write; a
    repository elsewhere is the user's and stays as it is. `itself`: the folder was no repository before, so one that it is
    now is the command's, too."""
    places = [path.resolve() for path in writable]
    found: list[Path] = []
    seen: set[Path] = set()
    waiting = [worktree] if itself else _nested(worktree)
    while waiting:
        repo = waiting.pop()
        for data in _git_dirs(repo):
            config = data / "config"
            if data in seen or not any(data.is_relative_to(place) for place in places):
                continue
            seen.add(data)
            armed, hooked = _armed(config), _drop_hooks(data / "hooks")
            if armed:
                config.unlink(missing_ok=True)  # it may be a link
                config.write_text(_PLAIN, encoding="utf-8")
            if armed or hooked:
                found.append(repo)
            waiting += _nested(repo)
    return found


def _nested(repo: Path) -> list[Path]:
    """The repositories one level down: submodules in the index, and those a `git add -A` would make one of. Listing files
    does not look into them."""
    names = []
    for args in (("-s",), ("-o", "--exclude-standard")):
        listed = subprocess.run(
            ["git", "-c", "core.fsmonitor=false", "-C", str(repo), "ls-files", "-z", *args],
            stdin=subprocess.DEVNULL, capture_output=True, timeout=60, check=False,
        )
        for entry in map(os.fsdecode, listed.stdout.split(b"\0")):
            if args == ("-s",) and entry.startswith("160000 "):
                names.append(repo / entry.partition("\t")[2])
            elif args != ("-s",) and entry.endswith("/"):
                names.append(repo / entry)
    return names


def _git_dirs(repo: Path) -> list[Path]:
    """Where its settings are: `.git`, the folder a `.git` file names, and the one that folder shares settings with."""
    data = repo / ".git"
    try:
        if data.is_file():
            data = repo / data.read_text(encoding="utf-8").removeprefix("gitdir: ").rstrip("\r\n")  # as git does: no other blanks go
        shared = data / "commondir"
        both = [data, data / shared.read_text(encoding="utf-8").rstrip("\r\n")] if shared.is_file() else [data]
        return [one.resolve() for one in both if one.is_dir()]
    except (OSError, UnicodeDecodeError):
        return []


def _drop_hooks(hooks: Path) -> bool:
    if hooks.is_symlink():
        hooks.unlink()
        return True
    if not hooks.is_dir() or all(hook.suffix == ".sample" for hook in hooks.iterdir()):
        return False
    shutil.rmtree(hooks)
    return True


def _armed(config: Path) -> bool:
    if config.is_symlink():
        return True
    if not config.exists():
        return False
    listed = subprocess.run(
        ["git", "config", "--file", str(config), "--no-includes", "--list", "--name-only", "-z"],
        stdin=subprocess.DEVNULL, capture_output=True, timeout=60, check=False,
    )
    names = [os.fsdecode(name) for name in listed.stdout.split(b"\0") if name]
    return listed.returncode != 0 or not all(_HARMLESS.fullmatch(name) for name in names)
