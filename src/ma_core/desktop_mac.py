"""What `desktop.py` needs of macOS: the background service (`windows_service.py` with the calls of macOS), Git, and the words of
the menu at the top of the screen.

The supervisor is a process of its own, as on Windows, and not a job of launchd: started by the application, everything the
agents do counts as done by BrainSwat when macOS asks whether a folder may be read. It ends when the application has ended,
in whatever way. Nothing here starts at sign-in.

`python -m ma_core.desktop_mac <name>` is the supervisor.
"""

from __future__ import annotations

import collections
import fcntl
import functools
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import IO, Any

from ma_core import windows_service
from ma_core.login_env import login_env
from ma_core.windows_service import (  # noqa: F401  (`desktop.py` takes them from here)
    STOP_TIMEOUT_SEC,
    Supervisor,
    open_log,
    read_definition,
    read_state,
    remove_definition,
    services_dir,
)

MODULE = "ma_core.desktop_mac"
MODULE_OF_SERVER = "ma_core.serve"
LOOK_SEC = 0.5
STUB = "/usr/bin/git"  # offers to install Apple's tools while they are missing, whatever it is asked
# Where agents and tools put themselves without telling a shell that was started before.
USUAL = ("/opt/homebrew/bin", "/usr/local/bin", "~/.local/bin", "~/.npm-global/bin", "~/.bun/bin", "~/.cargo/bin")

WORDS = {
    "about": ("关于 BrainSwat", "About BrainSwat"),
    "hide": ("隐藏 BrainSwat", "Hide BrainSwat"),
    "hide_others": ("隐藏其他", "Hide Others"),
    "show_all": ("全部显示", "Show All"),
    "quit_app": ("退出 BrainSwat", "Quit BrainSwat"),
    "edit": ("编辑", "Edit"),
    "undo": ("撤销", "Undo"),
    "redo": ("重做", "Redo"),
    "cut": ("剪切", "Cut"),
    "copy": ("拷贝", "Copy"),
    "paste": ("粘贴", "Paste"),
    "select_all": ("全选", "Select All"),
    "window": ("窗口", "Window"),
    "minimize": ("最小化", "Minimize"),
    "zoom": ("缩放", "Zoom"),
    "fullscreen": ("进入全屏幕", "Enter Full Screen"),
    "close": ("关闭窗口", "Close Window"),
    "not_moved": (
        "BrainSwat 还没有安装：先把它拖进「应用程序」文件夹，再从那里打开。",
        "BrainSwat is not installed yet. Drag it into the Applications folder, then open it from there."),
    "no_git": (
        "BrainSwat 用 Git 管理代码，这台 Mac 上还没有。它在苹果的「命令行开发者工具」里。\n"
        "点「安装」，在苹果的窗口里同意；装完再点「再试一次」。",
        "BrainSwat keeps the code with Git, which this Mac does not have yet. It is part of Apple's command line developer tools.\n"
        "Choose Install and agree in Apple's window; when that is done, choose Try again."),
    "bad_git": (
        "{git} 用不了：版本要在 2.25 以上，而且要带 git-http-backend。可以用 Homebrew 装一个新的，再试一次。",
        "{git} cannot be used: it has to be version 2.25 or newer and to bring git-http-backend. Install a newer one, for example with Homebrew, and try again."),
    "install": ("安装", "Install"),
}


def chinese() -> bool:
    """The language macOS itself is shown in; a program opened from the Finder gets no LANG."""
    asked = subprocess.run(["/usr/bin/defaults", "read", "-g", "AppleLanguages"], capture_output=True,
                           encoding="utf-8", errors="replace", check=False).stdout
    first = asked.replace("(", " ").replace('"', " ").split()
    return bool(first) and first[0].startswith("zh")


# ---- the environment, and what has to be there


@functools.cache
def environment() -> dict[str, str]:
    """What the operator's own terminal would have. The Finder gives a program next to nothing."""
    env = login_env() or dict(os.environ)
    path = env.get("PATH", os.defpath).split(os.pathsep)
    path += [folder for folder in map(os.path.expanduser, USUAL) if folder not in path and os.path.isdir(folder)]
    if not any(env.get(key) for key in ("LC_ALL", "LC_CTYPE", "LANG")):
        env["LANG"] = "en_US.UTF-8"  # every Mac has it, and without any, some programs take names of files for ASCII
    return {**env, "PATH": os.pathsep.join(path)}


def _tools_are_there() -> bool:
    return subprocess.run(["/usr/bin/xcode-select", "-p"], capture_output=True, check=False).returncode == 0


def obstacle() -> dict[str, Any] | None:
    """What keeps the server from starting: the key of its words, what they need, and the key of what can be done about it."""
    from ma_core.desktop import _git_is_fine

    if os.statvfs(sys.executable).f_flag & os.ST_RDONLY:  # in the disk image, or in the place macOS runs a download from
        return {"key": "not_moved"}
    git = shutil.which("git", path=environment()["PATH"])
    if git in (None, STUB) and not _tools_are_there():
        return {"key": "no_git", "remedy": "install"}
    return None if _git_is_fine(environment()) else {"key": "bad_git", "git": git}


def remedy() -> dict[str, Any]:
    """Apple's own window with the question; it comes back at once."""
    return {"ok": subprocess.run(["/usr/bin/xcode-select", "--install"], capture_output=True, check=False).returncode == 0}


# ---- the service


def write_definition(name: str, serve_args: list[str], env: dict[str, str], log_dir: Path, *, git_dir: Path | None = None) -> None:
    """The logs go where macOS keeps those of all programs; a trial beside a real installation leaves them with its data."""
    if "BSWAT_APP_NAME" not in os.environ and not log_dir.exists():
        real = Path.home() / "Library" / "Logs" / "BrainSwat"
        real.mkdir(parents=True, exist_ok=True)
        log_dir.parent.mkdir(parents=True, exist_ok=True)
        log_dir.unlink(missing_ok=True)  # a link to a folder that was deleted
        log_dir.symlink_to(real)
    windows_service.write_definition(name, serve_args, env, log_dir)


def starts_at_sign_in(name: str) -> bool:
    return False


def _lock(name: str) -> IO[str] | None:
    """Held by the supervisor for as long as it lives. None: somebody has it."""
    path = services_dir() / f"{name}.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    held = path.open("a+", encoding="utf-8")
    try:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        held.close()
        return None
    return held


def is_running(name: str) -> bool:
    held = _lock(name)
    if held is not None:
        held.close()
    return held is None


def _owner_path(name: str) -> Path:
    return services_dir() / f"{name}.owner"


def belongs_to(name: str, pid: int) -> None:
    """The server ends with this process, the window program."""
    _owner_path(name).parent.mkdir(parents=True, exist_ok=True)
    _owner_path(name).write_text(str(pid), encoding="ascii")


def _owner_is_gone(name: str) -> bool:
    try:
        os.kill(int(_owner_path(name).read_text(encoding="ascii")), 0)
    except ProcessLookupError:
        return True
    except (OSError, ValueError):
        pass  # none was noted, or it is being written
    return False


def start(name: str) -> None:
    if is_running(name):
        return
    left = read_state(name).get("server_pid")
    if left and MODULE_OF_SERVER in _command_of(left):  # the supervisor was killed, so nobody ended it
        _end_group(left)
    windows_service._state_path(name).unlink(missing_ok=True)
    subprocess.Popen([sys.executable, "-P", "-m", MODULE, name], env=environment(), cwd=Path.home(), start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _command_of(pid: int) -> str:
    return subprocess.run(["/bin/ps", "-o", "command=", "-p", str(pid)], capture_output=True,
                          encoding="utf-8", errors="replace", check=False).stdout


def stop(name: str) -> bool:
    """Ask the supervisor to stop the server and end; True once both are gone."""
    pid = read_state(name).get("supervisor_pid")
    deadline = time.monotonic() + STOP_TIMEOUT_SEC + 10
    asked = False
    while is_running(name):
        if time.monotonic() > deadline:
            return False
        if pid and not asked:
            os.kill(pid, signal.SIGTERM)
            asked = True
        pid = pid or read_state(name).get("supervisor_pid")  # it has only just started
        time.sleep(0.1)
    return True


# ---- the supervisor itself


class _Supervisor(Supervisor):
    def __init__(self, name: str, definition: dict[str, Any], stopping: threading.Event, log: Any) -> None:
        self.name, self.stop_event, self.log = name, stopping, log
        self.command = [sys.executable, "-P", "-m", MODULE_OF_SERVER, *definition["serve_args"]]
        self.env = {**os.environ, "PYTHONUNBUFFERED": "1", **(definition.get("env") or {})}

    def _stopped_within(self, seconds: float) -> bool:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if self.stop_event.wait(LOOK_SEC) or _owner_is_gone(self.name):
                return True
        return False

    def _run_once(self) -> tuple[int | None, str]:
        tail: collections.deque[str] = collections.deque(maxlen=40)
        proc = subprocess.Popen(self.command, env=self.env, cwd=Path.home(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, encoding="utf-8", errors="replace", start_new_session=True)
        # The server keeps its own log; this keeps what it says when it cannot even start.
        reader = threading.Thread(target=lambda: tail.extend(line.rstrip() for line in proc.stdout), daemon=True)
        reader.start()
        self.log.info("Server started (process %s).", proc.pid)
        self._write_state(server_pid=proc.pid)
        while proc.poll() is None:
            if self._stopped_within(LOOK_SEC):
                proc.terminate()
                try:
                    proc.wait(STOP_TIMEOUT_SEC)
                except subprocess.TimeoutExpired:
                    self.log.warning("The server did not end when asked; ending it now.")
                _end_group(proc.pid)
                return None, ""
        _end_group(proc.pid)
        reader.join(timeout=2)
        return proc.returncode, "\n".join(tail)


def _end_group(pid: int) -> None:
    """What the server started and did not give a group of its own ends with it."""
    try:
        os.killpg(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass  # nothing is left; macOS says "not permitted" when only dead ones are


def main(argv: list[str]) -> int:
    name = argv[0]
    stopping = threading.Event()
    for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(number, lambda *_: stopping.set())
    definition = read_definition(name)
    deadline = time.monotonic() + 3
    while (held := _lock(name)) is None:  # somebody may be looking whether it runs
        if time.monotonic() > deadline:
            return 0  # it does
        time.sleep(0.05)
    with held:
        if definition is None:
            return 1
        log = open_log(definition)
        try:
            _Supervisor(name, definition, stopping, log).run()
        except Exception:
            log.exception("The supervisor failed.")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
