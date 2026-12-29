"""A git clone, fetch or push that may take long: how far it is, whether it broke, and stopping it when asked (F98, B212).

There is no limit for the whole of it, only for the silence: without new data for `STALL_SEC` the connection is taken as
broken. Git measures that itself while it is connected (`http.lowSpeedTime`; what a server says while it packs counts as
data), and `run_transfer` watches the time before and between. A broken one starts again by itself a few times. Git cannot
go on in the middle of a pack, so each time begins from what the repository holds complete.

Call it on a thread, never on an event loop.
"""

from __future__ import annotations

import atexit
import os
import queue
import re
import signal
import subprocess
import threading
import time
from collections.abc import Mapping
from typing import IO, Any, Protocol

STALL_SEC = 120.0
RETRY_PAUSES_SEC = (3.0, 10.0, 30.0)
_NETWORK_STEPS = ("connect", "prepare", "receive")
_STEPS = {
    "Enumerating": "prepare", "Counting": "prepare", "Compressing": "prepare", "Receiving": "receive", "Unpacking": "receive",
    "Writing": "receive", "Resolving": "check", "Checking": "check", "Updating": "check",
}
# "remote: Compressing objects:  45% (9/20)", "Receiving objects:  45% (450/1000), 12.30 MiB | 1.20 MiB/s"
_PROGRESS = re.compile(rf"(?:remote: )?({'|'.join(_STEPS)}) [a-z ]+: +(?:(\d+)% \(|\d)")
_AMOUNT = re.compile(r", ([\d.]+) (bytes|[KMGT]iB)(?: \| ([\d.]+) (bytes|[KMGT]iB)/s)?")
_UNITS = {"bytes": 1, "KiB": 1024, "MiB": 1024**2, "GiB": 1024**3, "TiB": 1024**4}
_TOO_SLOW = re.compile(r"operation too slow", re.I)
# What git and curl say when the connection was not made or was lost. A refusal, a wrong address or a full disk is not
# here: it would be the same the next time.
_BROKEN = re.compile(
    r"could not resolve host|failed to connect|couldn't connect|connection (refused|reset|timed out|was reset|died)|timed out"
    r"|network is unreachable|no route to host|empty reply from server|transfer closed|remote end hung up|early eof|rpc failed"
    r"|unexpected disconnect|recv failure|send failure|returned error: 5\d\d|ssl_error_syscall|gnutls_handshake|unexpected eof",
    re.I,
)
_REFUSED = re.compile(r"(returned error:|HTTP) 4\d\d")


class Watch(Protocol):
    """Who is told how far it is and may stop it: a `Handle` of `ma_broker.scheduling.activities`, or a Worker's own."""

    cancelled: threading.Event

    def report(self, *, step: str | None = None, **numbers: float | None) -> None: ...


class Unwatched:
    def __init__(self) -> None:
        self.cancelled = threading.Event()

    def report(self, *, step: str | None = None, **numbers: float | None) -> None:
        pass


class TransferError(RuntimeError):
    """`code`: "stalled" (no new data), "timeout" (only where a caller set one), "cancelled", or what the caller of
    `run_transfer` makes of git's own words."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def connection_lost(said: str) -> bool:
    """Whether git's words say that the line broke, not that it was refused: the same may work the next time."""
    return _BROKEN.search(said) is not None and _REFUSED.search(said) is None


def progress_of(line: str) -> dict[str, Any] | None:
    """The step and numbers of one progress line of git; None for any other line. `percent` counts objects, as git does."""
    found = _PROGRESS.match(line)
    if not found:
        return None
    step = _STEPS[found[1]]
    if step == "prepare":  # several counts one after the other, each from 0 to 100
        return {"step": step}
    now: dict[str, Any] = {"step": step, "percent": int(found[2]) if found[2] else None}
    if step == "receive" and (amount := _AMOUNT.search(line)):
        now["bytes"] = int(float(amount[1]) * _UNITS[amount[2]])
        now["rate"] = int(float(amount[3]) * _UNITS[amount[4]]) if amount[3] else None
    return now


def own_group() -> dict[str, Any]:
    """`Popen` options with which `kill_group` ends git and its helpers together, and no window opens on Windows."""
    if os.name == "nt":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW}
    return {"start_new_session": True}


def kill_group(process: subprocess.Popen[Any], *, gently: bool = False) -> None:
    """End git and its helpers: killing `git` alone would leave `git-remote-https` running with the token in its
    environment. `gently`: git gets a moment to remove its lock files, where the system can ask it to."""
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True, check=False, timeout=15,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        else:
            if gently:
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
            os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except (OSError, subprocess.SubprocessError):
        process.kill()


def run_transfer(
    args: list[str], *, env: Mapping[str, str], watch: Watch | None = None, stall_sec: float | None = None,
    timeout: float | None = None, pauses: tuple[float, ...] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run `git … fetch|clone|push --progress …` and return how it ended, with what git said except its progress. Raises
    TransferError when it was stopped or nothing more came, and OSError when git cannot be started. `timeout` is for a
    caller somebody waits for."""
    watch = watch or Unwatched()
    stall_sec = STALL_SEC if stall_sec is None else stall_sec
    ends = None if timeout is None else time.monotonic() + timeout
    args = [
        args[0],
        # Together these are git's own rule: less than one byte a second for this long.
        "-c", "http.lowSpeedLimit=1", "-c", f"http.lowSpeedTime={max(1, round(stall_sec))}",
        # Git unpacks a fetch of less than 100 objects without a word, however large they are.
        "-c", "fetch.unpackLimit=1", *args[1:],
    ]
    for pause in (*(RETRY_PAUSES_SEC if pauses is None else pauses), None):
        stalled, process = _run_once(args, dict(env, LC_ALL="C"), watch, stall_sec * 1.25, ends)
        broke = process.returncode != 0 and connection_lost(process.stderr)
        if not stalled and not broke:
            return process
        if pause is None or (ends is not None and time.monotonic() + pause >= ends):
            if stalled:
                raise TransferError("stalled", f"No new data came for {round(stall_sec)} seconds")
            return process
        watch.report(step="retry")
        if watch.cancelled.wait(pause):
            raise TransferError("cancelled", "It was stopped")
    raise AssertionError("unreachable")


_at_work: set[subprocess.Popen[Any]] = set()
_interrupted: set[subprocess.Popen[Any]] = set()
_exiting = threading.Event()


@atexit.register
def _interrupt_at_exit() -> None:
    """Only daemon threads are left by now. One that went on would soon say that it was interrupted, and Python aborts
    (SIGABRT) when it ends while such a thread is writing to stderr: `_run_once` holds them instead."""
    _exiting.set()
    interrupt_all()


def interrupt_all() -> None:
    """When the program stops: a git left behind would go on writing into a repository in which the next start begins
    again. The server calls it itself, since a signal ends it without `atexit`."""
    for process in tuple(_at_work):
        _interrupted.add(process)
        kill_group(process, gently=True)


def _run_once(
    args: list[str], env: dict[str, str], watch: Watch, silence_sec: float, ends: float | None,
) -> tuple[bool, subprocess.CompletedProcess[str]]:
    watch.report(step="connect")
    process = subprocess.Popen(
        args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env=env, **own_group(),
    )
    _at_work.add(process)
    lines: queue.Queue[str | None] = queue.Queue()
    threading.Thread(target=_read_lines, args=(process.stderr, lines), name="git-progress", daemon=True).start()
    said: list[str] = []
    step, heard, over = "connect", time.monotonic(), False
    try:
        while True:
            if watch.cancelled.is_set():
                raise TransferError("cancelled", "It was stopped")
            if ends is not None and time.monotonic() >= ends:
                raise TransferError("timeout", "Git did not finish in time and was stopped")
            try:
                line = lines.get(timeout=0.2)
            except queue.Empty:
                silent = time.monotonic() - heard
                if over and silent > 5:  # git has ended; a helper that outlived it still holds the pipe
                    break
                if process.poll() is not None and not over:
                    over, heard = True, time.monotonic()
                elif step in _NETWORK_STEPS and silent > silence_sec and not over:
                    return True, subprocess.CompletedProcess(args, 1, "", "\n".join(said))
                continue
            if line is None:
                break
            heard = time.monotonic()
            if now := progress_of(line):
                step = now["step"]
                watch.report(**now)
                if step == "receive" and line.rstrip().endswith("done."):
                    step = "check"  # what follows happens here, and says nothing for a while in a large repository
            elif line.strip():
                said = [*said[-50:], line.strip()]
        code = process.wait()
    finally:
        if process.poll() is None:
            kill_group(process, gently=True)
            process.wait()
        _at_work.discard(process)
        interrupted = process in _interrupted
        _interrupted.discard(process)
        if interrupted and _exiting.is_set():
            threading.Event().wait()  # for ever: the program ends without this thread
    if interrupted:
        raise TransferError("interrupted", "BrainSwat was stopped")
    text = "\n".join(said)
    return code != 0 and _TOO_SLOW.search(text) is not None, subprocess.CompletedProcess(args, code, "", text)


def _read_lines(pipe: IO[bytes], lines: queue.Queue[str | None]) -> None:
    rest = b""
    try:
        while chunk := pipe.read1(65536):  # type: ignore[attr-defined]
            *whole, rest = re.split(rb"[\r\n]", rest + chunk)
            for line in whole:
                lines.put(line.decode("utf-8", "replace"))
    except (OSError, ValueError):
        pass
    lines.put(rest.decode("utf-8", "replace"))
    lines.put(None)
