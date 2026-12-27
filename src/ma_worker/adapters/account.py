"""Account probe results and bounded reads of official CLI stdout."""

from __future__ import annotations

import asyncio
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, NotRequired, TypedDict

from ma_core.config import utc_now_iso
from ma_worker.win_job import spawn_managed_process


class QuotaWindow(TypedDict):
    name: str
    remaining_percent: float | None
    resets_at: str | None
    group: NotRequired[str]  # B53: set when only one of several model groups applies and which one is unknown


class Balance(TypedDict):
    """Money left on an account paid by use (`ma_worker/balance.py`). `state`: `ok`, `low`, or `empty` when it no longer
    answers requests."""

    amounts: list[dict[str, str]]  # {"currency": "CNY", "amount": "12.30"}, the one with the most left first
    state: str
    read_at: str


class Identity(TypedDict):
    """Whose account it is, as the CLI's own official command says it. The whole address never leaves the Worker."""

    email: NotRequired[str]  # r***@example.com
    plan: NotRequired[str]  # the vendor's word: "max", "plus"
    organization: NotRequired[str]
    expires_at: NotRequired[str]  # when the sign-in ends at the latest


class ExecutorAccount(TypedDict):
    auth_mode: str
    windows: list[QuotaWindow]
    balance: NotRequired[Balance]
    identity: NotRequired[Identity]
    checked_at: str
    observed_at: NotRequired[str]
    source: str
    error: NotRequired[str]


def account_result(
    source: str,
    auth_mode: str = "unknown",
    *,
    windows: list[QuotaWindow] | None = None,
    checked_at: str | None = None,
    observed_at: str | None = None,
    error: str | None = None,
    balance: Balance | None = None,
    identity: Identity | None = None,
) -> ExecutorAccount:
    result: ExecutorAccount = {
        "source": source,
        "auth_mode": auth_mode,
        "windows": windows or [],
        "checked_at": checked_at or utc_now_iso(),
    }
    if observed_at is not None:
        result["observed_at"] = observed_at
    if error:
        result["error"] = error
    if balance is not None:
        result["balance"] = balance
    if identity:
        result["identity"] = identity
    return result


_ADDRESS = re.compile(r"([^\s@])[^\s@]*@([A-Za-z0-9.-]{1,80})")


def identity_from(*, email: Any = None, plan: Any = None, organization: Any = None, expires_at: Any = None) -> Identity:
    """What a CLI said about its account, as far as it may be shown. The address is cut here, before anything is kept."""
    found: Identity = {}
    if isinstance(email, str) and (address := _ADDRESS.fullmatch(email.strip())):
        found["email"] = f"{address[1]}***@{address[2]}"
    if isinstance(plan, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _.+-]{0,39}", plan) and plan.lower() not in ("unknown", "none"):
        found["plan"] = plan
    # A personal account's organisation is named after its address, and says nothing more.
    if isinstance(organization, str) and "@" not in organization and (name := " ".join(organization.split())[:80]).isprintable() and name:
        found["organization"] = name
    if isinstance(expires_at, str) and (ends := normalize_utc(expires_at)):
        found["expires_at"] = ends
    return found


def normalize_utc(value: str) -> str | None:
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is not None:
            return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    except (ValueError, OverflowError):
        pass
    return None


async def read_account_cli(command: list[str], *, merge_stderr: bool = False) -> tuple[str, str | None]:
    """Return stdout (plus stderr when `merge_stderr`) or a fixed diagnostic that never includes CLI output.

    `codex login status` prints its result on stderr, so its caller merges the streams.
    """
    try:
        managed = await spawn_managed_process(
            command,
            cwd=Path.cwd(),
            stderr=asyncio.subprocess.STDOUT if merge_stderr else asyncio.subprocess.DEVNULL,
        )
    except OSError:
        return "", "CLI could not start"
    try:
        stdout, _ = await asyncio.wait_for(managed.proc.communicate(), timeout=15)
        if managed.proc.returncode != 0:
            return "", f"CLI exited with code {managed.proc.returncode}"
        return stdout.decode("utf-8", errors="replace"), None
    except asyncio.TimeoutError:
        await managed.terminate_tree()
        return "", "CLI timed out"
    except asyncio.CancelledError:
        await managed.terminate_tree()
        raise
    finally:
        managed.close_handle()
