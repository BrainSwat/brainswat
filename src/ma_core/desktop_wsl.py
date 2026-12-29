"""BrainSwat inside WSL, for the Windows application (`desktop.py`).

Two halves. On Windows: which distributions there are, what is in one, and putting BrainSwat into it. In WSL
(`python -m ma_core.desktop_wsl <action>`): keeping the server for as long as its input stays open. The supervisor of
`windows_service.py` holds that input, so the server ends properly with it, however it ends, and WSL does not go to sleep
meanwhile.

The copy in WSL has a folder of its own there, with its own data. The BrainSwat of the command line is another one and is
never touched. Names of distributions come from the registry: they are passed on as arguments, never as a part of a script.
"""

from __future__ import annotations

import ctypes
import os
import re
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Any

AGENTS = {"claude": "Claude Code", "codex": "Codex", "agy": "Antigravity", "opencode": "OpenCode", "cursor-agent": "Cursor"}
MIN_GIT = (2, 25)
ROOM_MB = 1500  # what an installation needs while it is made, with Python
START_SEC = 60.0  # WSL itself may have to start first
INSTALL_SEC = 45 * 60.0  # with a slow connection
STOP_SEC = 15.0
RESTART = "wsl --shutdown"

WORDS = {
    "wsl_old": ("{name} 是 WSL 1，BrainSwat 需要 WSL 2。在 PowerShell 里运行下面这一行，等它转换完，再试一次。",
                "{name} is WSL 1; BrainSwat needs WSL 2. Run this line in PowerShell, wait until it is converted, then try again."),
    "wsl_gone": ("这台电脑上没有叫 {name} 的 WSL 系统了。", "There is no WSL distribution called {name} on this computer any more."),
    "wsl_broken": ("{name} 没能启动。WSL 说：{said}", "{name} could not be started. WSL says: {said}"),
    "wsl_silent": ("{name} 一直没有回答。在 PowerShell 里运行下面这一行，WSL 会重新启动，里面开着的程序都会关掉。然后再试一次。",
                   "{name} does not answer. Run this line in PowerShell: WSL starts again, and every program open in it is closed. Then try again."),
    "wsl_no_git": ("{name} 里没有 Git。在它的终端里装上，再试一次。", "There is no Git in {name}. Install it in its terminal, then try again."),
    "wsl_old_git": ("{name} 里的 Git 是 {found}，太旧了，需要 2.25 或更新的版本。更新它，再试一次。",
                    "Git in {name} is {found}, which is too old: 2.25 or later is needed. Update it, then try again."),
    "wsl_no_curl": ("{name} 里没有 curl，安装时要用它下载。在它的终端里装上，再试一次。",
                    "There is no curl in {name}, which the installation downloads with. Install it in its terminal, then try again."),
    "wsl_no_room": ("{name} 里的磁盘空间不够：需要约 {needed} MB，只剩 {free} MB。", "Not enough disk space in {name}: it takes about {needed} MB, and {free} MB are free."),
    "wsl_no_net": ("没有装成：{name} 里连不上网，或者连接断了。第一次要从网上下载 Python 和一些组件。检查网络或代理，再试一次。",
                   "It was not installed: {name} has no connection to the internet, or it broke off. Python and some components are downloaded the first time. "
                   "Check the network or the proxy, then try again."),
    "wsl_not_installed": ("没能装进 {name}。完整的记录在 {log}", "It could not be installed in {name}. The full record is in {log}"),
    "wsl_no_package": ("这份程序里缺少给 WSL 用的安装文件。重新安装 BrainSwat，再试一次。", "This program lacks its files for WSL. Install BrainSwat again, then try again."),
    "wsl_forwarding": ("BrainSwat 在 {name} 里已经跑起来了，但从 Windows 连不过去：WSL 的本机端口转发关着，或者被别的软件拦住了。\n"
                       "打开 %USERPROFILE%\\.wslconfig，去掉 localhostForwarding=false 这一行，再在 PowerShell 里运行下面这一行（WSL 里开着的程序都会关掉），然后再试一次。",
                       "BrainSwat runs in {name}, but Windows cannot reach it: WSL's localhost forwarding is switched off, or another program blocks it.\n"
                       "Open %USERPROFILE%\\.wslconfig and take out the line localhostForwarding=false. Then run this line in PowerShell, which closes every program open in WSL, and try again."),
    "wsl_starting": ("正在启动 WSL（{name}）…", "Starting WSL ({name})…"),
    "wsl_installing": ("正在把 BrainSwat 装进 {name}。第一次要下载 Python 和一些组件，可能要几分钟。",
                       "Installing BrainSwat in {name}. Python and some components are downloaded the first time, which can take a few minutes."),
    "wsl_updating": ("正在更新 {name} 里的 BrainSwat…", "Updating BrainSwat in {name}…"),
}


class Trouble(Exception):
    """Why it does not work, for the person: a key of `WORDS` with its values, a command that helps, what the program said."""

    def __init__(self, key: str, command: str = "", detail: str = "", **values: Any) -> None:
        super().__init__(key)
        self.key, self.command, self.detail, self.values = key, command, detail, values


# ---------------------------------------------------------------- Windows: which there are


@dataclass(frozen=True)
class Distribution:
    name: str
    version: int
    default: bool = False


def distributions() -> list[Distribution]:
    """From the registry, the default one first: where there is no WSL, `wsl.exe -l` offers to install it and waits for an answer."""
    if os.name != "nt" or not Path(_wsl_exe()).is_file():
        return []
    import winreg

    def value(key: Any, name: str) -> Any:
        try:
            return winreg.QueryValueEx(key, name)[0]
        except OSError:
            return None

    found = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Lxss") as top:
            default = value(top, "DefaultDistribution")
            for index in range(winreg.QueryInfoKey(top)[0]):
                key = winreg.EnumKey(top, index)
                with winreg.OpenKey(top, key) as entry:
                    name = value(entry, "DistributionName")
                    # Those of Docker, Rancher and Podman belong to them and hold nobody's code. State 1: installed.
                    if isinstance(name, str) and value(entry, "State") in (None, 1) and not re.match(r"(docker|rancher|podman)-", name):
                        found.append(Distribution(name, value(entry, "Version") or 1, key == default))
    except OSError:
        pass
    return sorted(found, key=lambda one: (not one.default, one.name.lower()))


def _wsl_exe() -> str:
    return str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "wsl.exe")


def command(name: str, *argv: str) -> list[str]:
    """`--exec`: the arguments arrive as they are; no shell reads them."""
    return [_wsl_exe(), "-d", name, "--exec", *argv]


def run(name: str, *argv: str, given: bytes | IO[bytes] = b"", limit: float = START_SEC, out: IO[bytes] | None = None) -> tuple[int, str]:
    """The program's exit code and all it wrote (into `out`, if given). `Trouble` when WSL itself does not get that far."""
    options: dict[str, Any] = {"input": given} if isinstance(given, bytes) else {"stdin": given}
    if os.name == "nt":
        options["creationflags"] = subprocess.CREATE_NO_WINDOW
    try:
        done = subprocess.run(command(name, *argv), stdout=out or subprocess.PIPE, stderr=subprocess.STDOUT, timeout=limit,
                              env={**os.environ, "WSL_UTF8": "1"}, **options)
    except subprocess.TimeoutExpired:
        raise Trouble("wsl_silent", RESTART, name=name) from None
    except OSError as exc:
        raise Trouble("wsl_broken", name=name, said=str(exc)) from None
    if out:
        out.seek(0)
    said = out.read() if out else done.stdout
    text = said.decode("utf-16-le" if b"\0" in said else "utf-8", "replace")  # an older one does not know WSL_UTF8
    if done.returncode in (-1, 0xFFFFFFFF):  # said by wsl.exe itself, not by the program
        if not any(one.name == name for one in distributions()):
            raise Trouble("wsl_gone", name=name)
        raise Trouble("wsl_broken", name=name, said=" ".join(text.split())[:300])
    return done.returncode, text


# ---------------------------------------------------------------- Windows: what is in one, and putting BrainSwat into it

# The scripts come over standard input or as one argument, and get what differs as arguments; the first is our folder there.
_PLACE = """
case ${1:-} in /*) place=$1;; ?*) place=${HOME:?}/$1;; *) exit 9;; esac
"""
_STATE = _PLACE + """
echo "place=$place"
[ -x "$place/tools/brainswat/bin/python" ] && echo "installed=$(cat "$place/installed" 2>/dev/null)"
[ -e "$place/data/broker.db" ] && echo "data=1"
"""
# What the account's startup files say: where its programs are, its proxies, and a mirror uv should use. As login_env.py does,
# which needs a Python. Then without Windows' own programs, which are not in WSL.
_TERMINAL = """
shell=$(getent passwd "$(id -u)" | cut -d: -f7)
said=$(DISABLE_AUTO_UPDATE=true setsid -w timeout 10 "${shell:-/bin/sh}" -ilc 'echo; echo brainswat-env; env' </dev/null 2>/dev/null | sed '1,/^brainswat-env$/d')
while IFS= read -r line; do
  case $line in
    PATH=*|[Hh][Tt][Tt][Pp]_*=*|[Hh][Tt][Tt][Pp][Ss]_*=*|[Aa][Ll][Ll]_[Pp][Rr][Oo][Xx][Yy]=*|[Nn][Oo]_[Pp][Rr][Oo][Xx][Yy]=*|UV_*=*|SSL_CERT_*=*) export "$line";;
  esac
done <<END
$said
END
PATH=$(printf %s "$PATH" | tr : '\\n' | grep -v '^/mnt/' | paste -sd : -):$HOME/.local/bin
"""
_LOOK = _STATE + _TERMINAL + f"""
echo "git=$(git --version 2>/dev/null)"
command -v curl >/dev/null && echo "curl=1"
echo "free=$(df -Pk "$HOME" | awk 'NR == 2 {{print int($4 / 1024)}}')"
for agent in {" ".join(AGENTS)}; do command -v $agent >/dev/null && echo "agent=$agent"; done
exit 0
"""
_PUT = _PLACE + 'umask 077; mkdir -p "$place/setup" && cat > "$place/setup/$2"'
_INSTALL = _PLACE + _TERMINAL + """
set -eu
rm -f "${place:?}/installed"
export UV_TOOL_DIR="$place/tools" UV_TOOL_BIN_DIR="$place/bin" BSWAT_WHEEL="$place/setup/$2"
# Without a uv of the user's, it comes into our folder with all it downloads, and no startup file is changed for it.
export UV_UNMANAGED_INSTALL="$place/uv" XDG_BIN_HOME="$place/uv"
command -v uv >/dev/null || export UV_PYTHON_INSTALL_DIR="$place/uv/python" UV_CACHE_DIR="$place/uv/cache"
bash "$place/setup/install.sh" </dev/null
"$place/bin/bswat" --version
printf %s "$3" > "$place/installed"
rm -rf "${place:?}/setup"
"""
_REMOVE = _PLACE + """
rm -rf "${place:?}/tools" "${place:?}/bin" "${place:?}/uv" "${place:?}/setup" "${place:?}/installed" "${place:?}/data/local_worker/tools/node"
rmdir "$place" 2>/dev/null
[ ! -e "$place/data" ]
"""
_REMOVE_DATA = _PLACE + 'rm -rf "${place:?}/data"; rmdir "$place" 2>/dev/null; [ ! -e "$place/data" ]\n'


@dataclass
class Found:
    place: str
    installed: str = ""
    data: bool = False
    git: str = ""
    curl: bool = False
    free_mb: int | None = None
    agents: list[str] = field(default_factory=list)


def _folder() -> str:
    """Our folder there, in the home folder. A trial has another one: `BSWAT_APP_WSL_DIR`, or by its name."""
    return os.environ.get("BSWAT_APP_WSL_DIR") or f".local/share/brainswat-{os.environ.get('BSWAT_APP_NAME') or 'app'}"


def _script(name: str, text: str, *argv: str, limit: float = START_SEC, out: IO[bytes] | None = None) -> tuple[int, str]:
    return run(name, "sh", "-s", "--", _folder(), *argv, given=text.encode(), limit=limit, out=out)


def look(name: str, *, everything: bool = True, limit: float = START_SEC) -> Found:
    code, text = _script(name, _LOOK if everything else _STATE, limit=limit)
    lines = [line.partition("=") for line in text.splitlines()]
    said = {key: value.strip() for key, _, value in lines}
    if not said.get("place", "").startswith("/"):
        raise Trouble("wsl_broken", name=name, said=" ".join(text.split())[:300] or f"exit code {code}")
    return Found(
        said["place"], said.get("installed", ""), "data" in said, said.get("git", ""), "curl" in said,
        int(said["free"]) if said.get("free", "").isdigit() else None,
        [AGENTS[value] for key, _, value in lines if key == "agent" and value in AGENTS],
    )


def ready(name: str, build: str, package: Path, log: Path, progress: Callable[..., None]) -> str:
    """See that this build is in the distribution. The folder it has there."""
    one = next((one for one in distributions() if one.name == name), None)
    if one is None:
        raise Trouble("wsl_gone", name=name)
    if one.version < 2:
        raise Trouble("wsl_old", convert(name), name=name)
    progress("wsl_starting", name=name)
    try:
        found = look(name, everything=False)
    except Trouble as trouble:
        if trouble.key != "wsl_broken":
            raise
        found = look(name, everything=False)  # on a busy computer WSL's own service can time out once (WSAETIMEDOUT)
    if found.installed != build:
        found = look(name)
        _check(name, found)
        progress("wsl_updating" if found.installed else "wsl_installing", name=name)
        install(name, build, package, log)
    return found.place


def convert(name: str) -> str:
    """The line for PowerShell that makes it WSL 2."""
    plain = re.fullmatch(r"[\w.-]+", name)
    return "wsl --set-version {} 2".format(name if plain else "'" + name.replace("'", "''") + "'")


def _check(name: str, found: Found) -> None:
    version = re.search(r"(\d+)\.(\d+)[\d.]*", found.git)
    if version is None:
        raise Trouble("wsl_no_git", "sudo apt install git", name=name)
    if (int(version[1]), int(version[2])) < MIN_GIT:
        raise Trouble("wsl_old_git", name=name, found=version[0])
    if not found.curl:
        raise Trouble("wsl_no_curl", "sudo apt install curl", name=name)
    if found.free_mb is not None and found.free_mb < ROOM_MB:
        raise Trouble("wsl_no_room", name=name, needed=ROOM_MB, free=found.free_mb)


def install(name: str, build: str, package: Path, log: Path) -> None:
    """Our own files go in over standard input: Windows' drives need not be there in WSL."""
    wheels = list(package.glob("brainswat-*.whl"))
    if len(wheels) != 1 or not (package / "install.sh").is_file():
        raise Trouble("wsl_no_package")
    for file in (package / "install.sh", wheels[0]):
        with file.open("rb") as content:
            code, text = run(name, "sh", "-c", _PUT, "sh", _folder(), file.name, given=content, limit=300)
        if code:
            raise _why(name, text, log)
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("w+b") as out:
        code, text = _script(name, _INSTALL, wheels[0].name, build, limit=INSTALL_SEC, out=out)
    if code:
        raise _why(name, text, log)


def _why(name: str, text: str, log: Path) -> Trouble:
    detail = "\n".join(line for line in text.splitlines() if line.strip())[-600:]
    if "No space left on device" in text:
        return Trouble("wsl_no_room", detail=detail, name=name, needed=ROOM_MB, free=0)
    if re.search(r"resolve host|dns error|error sending request|timed out|failed to connect|couldn't connect|connection (reset|refused|closed)|"
                 r"unreachable|failed to (fetch|download)|could not download", text, re.I):
        return Trouble("wsl_no_net", detail=detail, name=name)
    return Trouble("wsl_not_installed", detail=detail, name=name, log=log)


def python_there(place: str) -> list[str]:
    # -I: a PYTHONPATH of the account is for its own programs.
    return [f"{place}/tools/brainswat/bin/python", "-I", "-m", "ma_core.desktop_wsl"]


def is_free_there(name: str, place: str, port: int) -> bool:
    return run(name, *python_there(place), "free", str(port))[0] == 0


def answers_there(name: str, place: str, port: int, instance: str) -> bool:
    return run(name, *python_there(place), "answers", str(port), instance)[0] == 0


def remove(name: str) -> bool:
    """Take the program out of the distribution, with the Node.js it got for itself. Whether there is data, which stays."""
    return _script(name, _REMOVE)[0] != 0


def remove_data(name: str) -> bool:
    """Whether some is left. Not when the whole distribution is gone; one that does not answer still has it."""
    try:
        return _script(name, _REMOVE_DATA)[0] != 0
    except Trouble as trouble:
        return trouble.key != "wsl_gone"


# ---------------------------------------------------------------- WSL


def serve(args: list[str]) -> int:
    from ma_core.login_env import login_env

    os.chdir(Path.home())
    env = login_env() or {**os.environ, "PATH": f"{Path.home()}/.local/bin{os.pathsep}{os.environ.get('PATH', os.defpath)}"}
    return hold([sys.executable, "-I", "-u", "-m", "ma_core.serve", *args], env)


def hold(argv: list[str], env: dict[str, str]) -> int:
    """Run a server until it ends (its exit code) or our input does."""
    ctypes.CDLL(None).prctl(36, 1, 0, 0, 0)  # PR_SET_CHILD_SUBREAPER: what the server leaves behind becomes ours
    # A session of its own: the hang-up that comes when wsl.exe is ended reaches only us, who end the server in order.
    # A handler, not SIG_IGN: the hang-up still ends nothing here, but exec turns a caught signal back into
    # the default, so the server and its children get the ordinary hang-up instead of the ignored one.
    signal.signal(signal.SIGHUP, lambda *_: None)
    server = subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL, start_new_session=True)

    def end() -> None:
        while os.read(0, 4096):
            pass
        server.terminate()
        try:
            server.wait(STOP_SEC)
        except subprocess.TimeoutExpired:
            server.kill()

    threading.Thread(target=end, daemon=True).start()

    def reap() -> None:
        # An adopted orphan that ended must not stay a zombie while the server runs: a process group of
        # nothing but zombies would still look alive. The server's own status belongs to `server.wait()`.
        while server.poll() is None:
            time.sleep(0.5)
            _reap_others(server.pid)

    threading.Thread(target=reap, daemon=True).start()
    code = server.wait()
    _end_the_rest()
    return code if code >= 0 else 128 - code


def _reap_others(keep: int) -> None:
    """Reap children that ended, except `keep`, whose exit status its own wait takes."""
    while True:
        try:
            ended = os.waitid(os.P_ALL, -1, os.WEXITED | os.WNOHANG | os.WNOWAIT)
        except ChildProcessError:
            return
        if ended is None or ended.si_pid == keep:
            return
        try:
            os.waitpid(ended.si_pid, 0)
        except ChildProcessError:
            pass


def _end_the_rest() -> None:
    """What a server leaves behind would work beside the next one. The children of what ends become ours in turn."""
    for sign in (signal.SIGTERM, *[signal.SIGKILL] * 30):
        others = _children()
        if not others:
            return
        for pid in others:
            try:
                os.kill(pid, sign)
            except ProcessLookupError:
                pass
        time.sleep(0.5 if sign == signal.SIGTERM else 0.1)


def _children() -> list[int]:
    try:
        while os.waitpid(-1, os.WNOHANG)[0]:
            pass
    except ChildProcessError:
        return []
    found = []
    for file in Path("/proc").glob("[0-9]*/stat"):
        try:
            if int(file.read_text(encoding="utf-8", errors="replace").rpartition(")")[2].split()[1]) == os.getpid():
                found.append(int(file.parent.name))
        except (OSError, ValueError, IndexError):
            pass  # it ended meanwhile
    return found


def main(argv: list[str]) -> int:
    from ma_core import desktop

    action, *args = argv
    if action == "serve":
        return serve(args)
    if action == "free":
        return 0 if desktop.is_free(int(args[0])) else 1
    if action == "answers":
        state = desktop.ask(f"http://127.0.0.1:{int(args[0])}", "/api/live/app")
        return 0 if state and state.get("instance") == args[1] else 1
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
