"""Keeps the commands of a task from pushing to other hosts with the Git login the user has saved (B217).

Git settings in the command's environment: fetching goes on with the saved login, a push gets an address that leads
nowhere and says why. A guard against mistakes, not a wall: a command that wants to can take the settings off again.
Measured with Git 2.25, 2.34, 2.43 and 2.56:

- `url.<REFUSED>.pushInsteadOf` changes the address before Git contacts anybody. Git leaves an explicit `pushurl`
  alone, prefers the user's own `pushInsteadOf` where that is as long or longer, and knows no pattern for
  `name@server:path` with a name other than `git`.
- For those there is a `pre-push` hook in the settings, beside the hooks of the repository. Git before 2.54 does not
  know such hooks and ignores it. (`core.hooksPath` would work there too, but it switches off every other hook, also
  those of the repositories a project's own tests make.)

They travel in `GIT_CONFIG_PARAMETERS`, what `git -c` sets, which Git 2.25 reads too. Claude Code's sandbox puts its own
value there; it keeps the numbered variables (`GIT_CONFIG_COUNT`, Git 2.31 and later), so it gets both. Not everybody:
Codex can be told to drop variables with KEY in their name, and Git stops at a missing one.
"""

from __future__ import annotations

import re
import shlex
import subprocess
from collections.abc import Mapping
from pathlib import Path

from ma_git.worktree_manager import _git

# Git shows it in its error and as the push address in `git remote -v`, which tools split at blanks.
REFUSED = "BrainSwat-delivers-this-work-itself,-pushing-to-other-hosts-is-off-in-a-task,-do-not-retry/"
_OTHER_HOSTS = ("https://", "http://", "ssh://", "git://", "git+ssh://", "ssh+git://", "git@")
_THIS_COMPUTER = tuple(
    f"{scheme}://{host}{end}"
    for scheme in ("http", "https") for host in ("127.0.0.1", "localhost", "[::1]") for end in (":", "/")
)
GitSettings = tuple[tuple[str, str], ...]


def with_git_settings(existing: str, settings: GitSettings) -> str:
    """`GIT_CONFIG_PARAMETERS` with these settings after those it has."""
    quoted = ("'" + f"{key}={value}".replace("'", "'\\''") + "'" for key, value in settings)
    return " ".join(filter(None, (existing.strip(), *quoted)))  # at one blank too many Git refuses to run at all


def numbered_git_settings(env: Mapping[str, str], settings: GitSettings) -> dict[str, str]:
    """The same as `GIT_CONFIG_COUNT` and its variables, after those that are there."""
    first = int(env.get("GIT_CONFIG_COUNT") or 0)
    numbered = {"GIT_CONFIG_COUNT": str(first + len(settings))}
    for number, (key, value) in enumerate(settings, first):
        numbered |= {f"GIT_CONFIG_KEY_{number}": key, f"GIT_CONFIG_VALUE_{number}": value}
    return numbered


def push_guard(broker_url: str, worktree: Path) -> GitSettings:
    """The settings for the commands of a task. Pushing to the Broker and to this computer stays as it is."""
    allowed = (f"{broker_url.rstrip('/')}/", *_THIS_COMPUTER)
    return (
        *((f"url.{REFUSED}.pushInsteadOf", prefix) for prefix in (*_OTHER_HOSTS, *_short_forms(worktree, allowed))),
        *((f"url.{prefix}.pushInsteadOf", prefix) for prefix in allowed),
        ("hook.bswat-push-guard.event", "pre-push"),
        ("hook.bswat-push-guard.command", _hook(allowed)),
    )


def _short_forms(worktree: Path, allowed: tuple[str, ...]) -> list[str]:
    """What the user's own `insteadOf` settings make an address on another host of, such as `gh:`."""
    try:
        listed = _git(worktree, "config", "-z", "--get-regexp", r"^url\..*\.insteadof$", timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    found = []
    for entry in listed.split("\0"):
        key, _, value = entry.partition("\n")
        address = key.removeprefix("url.").removesuffix(".insteadof")
        elsewhere = address.startswith(_OTHER_HOSTS) or re.match(r"[^/\\]{2,}:", address)
        if value and elsewhere and not address.startswith(allowed) and not value.startswith(_OTHER_HOSTS):
            found.append(value)
    return found


def _hook(allowed: tuple[str, ...]) -> str:
    """A shell command that gets the remote's name and its final address. A local path has no colon, or a drive letter
    before it."""
    local = "|".join([*(f"{shlex.quote(prefix)}*" for prefix in allowed), "file://*", "/*", ".*", "?:*"])
    text = "BrainSwat delivers this work itself, pushing to other hosts is off in a task, do not retry: $2"
    return f'f() {{ case "$2" in {local}) ;; *:*) echo "{text}" >&2; return 1;; esac; }}; f'
