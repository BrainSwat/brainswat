"""What `ma-env` and the server agree on about a command on an environment (F101): `ma-env` says it with the Env lock's calls,
the server checks and stores it (`ma_broker/scheduling/env_commands.py`). Never the command itself or what it printed."""

from __future__ import annotations

from typing import Any

from ma_core.security import hide_secrets

ENV_COMMAND_CAPABILITY = "env.command_text"  # the Worker finds the text of a command in its own log when the operator opens it
OPS = ("exec", "upload", "sync", "download")
# How one ends. `nothing`: exit code 1 of a program that searched or compared. `not_run`: it never started. `lost`: nobody knows.
ENDS = ("ok", "failed", "nothing", "not_run", "lost")
MAX_DESCRIPTION_CHARS = 80


def described(text: Any) -> str:
    """An executor's few words as they may be stored and shown: one line, no secrets, no control or direction characters."""
    shown = "".join(ch if ch.isprintable() else " " for ch in hide_secrets(text[:4000])) if isinstance(text, str) else ""
    return " ".join(shown.split())[:MAX_DESCRIPTION_CHARS]


def whole(value: Any, most: int = 2**31) -> int | None:
    return value if type(value) is int and -most <= value <= most else None
