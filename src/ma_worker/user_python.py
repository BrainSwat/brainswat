"""The Python a person gets by typing `python` in a terminal, for the tasks of projects that prepare no environment.

An installed copy of BrainSwat brings a Python with BrainSwat's own packages and nothing else: a pytest that the user installed
is in theirs. Which of the two a task gets is decided in one place, `harness.task_python`; here theirs is found and put in reach.
The server's PATH is the terminal's already: `login_env.py` asks the shell for it, a service was given it when it was set up, and
on Windows the system hands it to every program.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from ma_worker import private_node
from ma_worker.discovery import resolve_verification_program, verification_path_entries

ASK_SEC = 15.0
ASK_AGAIN_SEC = 60.0  # one that did not run may have been repaired
# Runs in any Python, also a very old one. A batch file (pyenv-win) passes on only the first line of an argument, and reads
# `"` and `%` in it, so it is handed over as one line without them.
_ASK = "exec('" + """
import json, sys
try:
    import importlib.util, site
    pytest, own = importlib.util.find_spec('pytest') is not None, site.getusersitepackages()
except Exception:
    pytest, own = False, ''
print(json.dumps([sys.executable, pytest, [sys.prefix, getattr(sys, 'base_prefix', ''), own]]))
""".strip().replace("'", "\\'").replace("\n", "\\n") + "')"


@dataclass(frozen=True)
class Answer:
    executable: str
    has_pytest: bool
    folders: tuple[str, ...]  # where it and its packages are


_answers: dict[tuple[str, int], tuple[float, Answer | None]] = {}


def ask(program: Path, env: dict[str, str], *, again: bool = False) -> Answer | None:
    """What this Python says of itself; None when it does not run. The `python` that Windows puts where none is installed only
    opens the Store, and one that was installed from the Store is a file of the same kind: starting it tells them apart."""
    try:
        key = (str(program), program.stat().st_mtime_ns)
    except OSError:
        return None
    if not again and key in _answers:
        asked_at, known = _answers[key]
        if known or time.monotonic() - asked_at < ASK_AGAIN_SEC:
            return known
    options = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    try:
        done = subprocess.run(
            [str(program), "-c", _ASK], env=env, capture_output=True, stdin=subprocess.DEVNULL, timeout=ASK_SEC, check=True,
            encoding="utf-8", errors="replace", **options,
        )
        executable, has_pytest, folders = json.loads(done.stdout.strip().splitlines()[-1])
        answer = Answer(executable, has_pytest, tuple(filter(None, folders))) if executable else None
    except (OSError, subprocess.SubprocessError, ValueError, IndexError, TypeError):
        answer = None
    _answers[key] = (time.monotonic(), answer)
    return answer


def _same(path: Path | str) -> str:
    return os.path.normcase(os.path.realpath(path))


def _shim_dir() -> Path | None:
    return private_node.beside("python")


def _is_ours(directory: Path) -> bool:
    prefix = Path(sys.prefix)
    ours = [Path(sys.executable).parent, prefix, prefix / "bin", prefix / "Scripts", _shim_dir()]
    return _same(directory) in {_same(path) for path in ours if path}


def _only_offers_to_install(program: Path) -> bool:
    """macOS: without Apple's developer tools, starting this one opens a window that offers them."""
    return sys.platform == "darwin" and program.parent == Path("/usr/bin") and subprocess.run(
        ["/usr/bin/xcode-select", "-p"], capture_output=True, check=False,
    ).returncode != 0


def _on_path(name: str, env: dict[str, str]) -> Iterator[Path]:
    rest = {key: value for key, value in env.items() if key.upper() != "PATH"}
    for directory in dict.fromkeys(verification_path_entries(env)):
        if directory.is_absolute() and not _is_ours(directory):
            program = resolve_verification_program(name, env={**rest, "PATH": str(directory)}, cwd=None)
            if program:
                yield program


def find(env: dict[str, str]) -> str | None:
    """The user's Python on this PATH, or None. `python3` counts where there is no `python`."""
    for name in ("python", "python3"):
        for program in _on_path(name, env):
            answer = None if _only_offers_to_install(program) else ask(program, env)
            if answer:
                # A batch file (pyenv-win) cannot be started without a shell; what it starts can.
                return answer.executable if program.suffix.lower() in (".bat", ".cmd") else str(program)
    return None


def _shim(python: str) -> Path | None:
    """A folder with nothing but a `python` that starts this one."""
    folder = _shim_dir()
    if folder is None:
        return None
    if os.name == "nt":
        file, lines = folder / "python.cmd", [f'@"{python}" %*']
    else:
        file, lines = folder / "python", ["#!/bin/sh", f'exec {shlex.quote(python)} "$@"']
    text = "".join(line + os.linesep for line in lines).encode("utf-8")
    try:
        if not file.is_file() or file.read_bytes() != text:
            folder.mkdir(parents=True, exist_ok=True)
            new = folder / f".new-{os.getpid()}-{time.monotonic_ns()}"
            new.write_bytes(text)
            new.chmod(0o755)
            new.replace(file)
    except OSError:
        return None
    return folder


def put_in_reach(env: dict[str, str], python: str) -> dict[str, str]:
    """Make `python` on this PATH start `python`. The user's other programs keep their order, so the folder of their Python is
    not simply moved to the front: `/usr/bin` there would hide their newer Node.js. Our own folder goes last, where `ma-env`
    and the like are still found."""
    key = next((name for name in env if name.upper() == "PATH"), "PATH") if os.name == "nt" else "PATH"
    entries = [entry for entry in env.get(key, "").split(os.pathsep) if entry and not _is_ours(Path(entry.strip('"')))]
    entries.append(str(Path(sys.executable).parent))
    env[key] = os.pathsep.join(entries)
    chosen = Path(python)
    first = resolve_verification_program("python", env=env, cwd=None)
    if first is None or first.stem.lower() != chosen.stem.lower() or _same(first.parent) != _same(chosen.parent):
        by_folder = os.name == "nt" and chosen.stem.lower() == "python"
        folder = chosen.parent if by_folder else _shim(python) or chosen.parent
        env[key] = os.pathsep.join([str(folder), *entries])
    return env


def folders(env: dict[str, str], python: str) -> list[Path]:
    """What a sandbox must let a command read, so that this Python starts and finds its packages."""
    program = Path(python)
    answer = ask(program, env)
    found = [Path(folder) for folder in answer.folders] if answer else []
    if program.parent.name == "shims":  # pyenv and asdf: the program itself is elsewhere in their folder
        found.append(program.parent.parent)
    return [folder for folder in found if folder != Path("/usr")]  # a sandbox shows the system's own
