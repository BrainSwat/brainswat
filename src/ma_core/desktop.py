"""What the window program of the application asks for: `python -m ma_core.desktop <action>`, one JSON line back.
Only `watch` stays, and prints a line for each notification.

The window program (`desktop/`) shows a window, a tray icon and the questions; every decision is made here. The server
itself is the background service of `windows_service.py` under a name of its own, with its own port and data, so it
never meets a BrainSwat that was installed from the command line. It runs in Windows or, when the operator chose that, in
WSL (`desktop_wsl.py`). On macOS `desktop_mac.py` takes the place of `windows_service.py`; notifications, installing an
update and starting at sign-in are on Windows only.

For trying it out beside a real installation: `BSWAT_APP_NAME`, `BSWAT_APP_DATA` and `BSWAT_APP_NO_SIGN_IN=1`; in WSL
`BSWAT_APP_WSL_DIR`, a folder there.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from ma_core import desktop_wsl as wsl
from ma_core import updates
from ma_core.version import build_id, package_version

MAC = sys.platform == "darwin"
if MAC:
    from ma_core import desktop_mac as service
else:
    from ma_core import windows_service as service

INSTANCE_ENV = "BSWAT_APP_INSTANCE"
PORTS = range(8460, 8480)
START_TIMEOUT_SEC = 90.0  # the first start on a slow disk, with an antivirus reading every file
MAX_SETUP_BYTES = 300 * 1024 * 1024
MIN_GIT = (2, 25)
NEWS_WAIT_SEC = 25.0  # how long the server holds the question for news (`serve_routes/live_app.py`)
APP_ID = "dev.brainswat.app"  # the name Windows knows our notifications by, as `identifier` in desktop/tauri.conf.json
BUSY = 10  # what `is-busy` ends with: the installer reads no JSON
DATA_IN_WSL = 11  # what `uninstall` ends with: the installer asks about it then
LOOK_SEC = 15.0  # how long the first question may wait for WSL

WORDS = {
    "open": ("打开 BrainSwat", "Open BrainSwat"),
    "sign_in": ("登录 Windows 时启动", "Start when I sign in"),
    "check": ("检查更新", "Check for updates"),
    "quit": ("退出", "Quit"),
    "starting": ("正在启动…", "Starting…"),
    "waiting": ("做完手头的就退出", "Quits when the work is done"),
    "stay": ("不退出了", "Keep running"),
    "quit_title": ("还有任务在跑", "Work is still going on"),
    "quit_wait": ("等做完再退出", "Quit when done"),
    "quit_now": ("现在停止", "Stop now"),
    "cancel": ("取消", "Cancel"),
    "ok": ("好", "OK"),
    "answers": (
        "「等做完再退出」：不再开始新的，手头的做完就退出；排队的下次打开接着做。\n"
        "「现在停止」：正在跑的会断掉，下次打开时重新跑，并算作用掉一次重试。",
        "Quit when done: nothing new starts and it quits when the running work is finished; what is queued goes on next time.\n"
        "Stop now: running work is cut off. It runs again next time and uses up one retry."),
    "cut_off": ("更新会让它断掉，之后重新跑，并算作用掉一次重试。", " The update cuts it off; it runs again afterwards and uses up one retry."),
    "failed": ("没能启动", "It could not start"),
    "retry": ("再试一次", "Try again"),
    "newest": ("已经是最新版本", "This is the newest version"),
    "update_title": ("有新版本", "A new version"),
    "update_now": ("更新并重开", "Update and restart"),
    "later": ("以后再说", "Later"),
    "no_check": ("现在查不到更新，请稍后再试", "Could not look for updates. Try again later"),
    "no_checks": ("这台电脑的管理员关掉了检查更新", "Looking for updates is switched off on this computer"),
    "no_answer": ("后台服务启动了，但一直没有回答。日志在：{log}", "The background service started but did not answer. Its log: {log}"),
    "where": ("在哪里运行…", "Where it runs…"),
    "where_title": ("BrainSwat 在哪里运行？", "Where should BrainSwat run?"),
    "where_first": ("你的 Agent 和代码在哪边，就选哪边。以后可以在屏幕右下角图标的菜单里换。",
                    "Choose the side your agents and your code are on. You can change it later in the menu of the icon at the bottom right of the screen."),
    "where_change": ("你的 Agent 和代码在哪边，就选哪边。两边各有各的项目、对话和设置：换了不会搬过去，换回来都还在。",
                     "Choose the side your agents and your code are on. Each side has its own projects, conversations and settings: they do not move along, and are still there when you change back."),
    "where_cut_off": ("换过去会让它断掉；下次在这边运行时重新跑，并算作用掉一次重试。", " Changing cuts it off; it runs again the next time you use this side, and uses up one retry."),
    "in_windows": ("在 Windows 里", "In Windows"),
    "in_wsl": ("在 WSL（{name}）里", "In WSL ({name})"),
    "agents_found": ("找到 {agents}", "Found {agents}"),
    "agents_none": ("没有找到 Agent", "No agents found"),
    "agents_unknown": ("没能看到里面有什么", "Could not see what is in it"),
    "wsl_first": ("会在里面装一份 BrainSwat，要联网", "BrainSwat is installed in it, which needs the internet"),
    "wsl_not_two": ("是 WSL 1，用不了。先在 PowerShell 里运行 {command}", "It is WSL 1, which does not work. First run {command} in PowerShell"),
    "go_on": ("继续", "Continue"),
    "change": ("换到这里", "Change"),
    "run_in_windows": ("在 Windows 里运行", "Run on Windows instead"),
    "copy": ("复制", "Copy"),
    "bad_download": ("下载的安装包校验不对，没有安装", "The downloaded installer does not match its checksum; nothing was installed"),
}

WORDS.update(wsl.WORDS)


def _chinese() -> bool:
    if MAC:
        return service.chinese()
    if os.name != "nt":
        return os.environ.get("LANG", "").startswith("zh")
    import ctypes

    # The language Windows itself is shown in, as the installer takes it; not the one of dates and numbers.
    return ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == 0x04


if MAC:
    WORDS |= service.WORDS


def say(key: str, **values: Any) -> str:
    return WORDS[key][0 if _chinese() else 1].format(**values)


def service_name() -> str:
    name = os.environ.get("BSWAT_APP_NAME") or "app"
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,40}", name):
        raise ValueError("BSWAT_APP_NAME may contain letters, digits, '.', '_' and '-' only")
    return name


def app_dir() -> Path:
    return Path(os.environ.get("BSWAT_APP_DATA") or service.services_dir().parent / service_name())


def data_dir() -> Path:
    return app_dir() / "data"


def program_dir() -> Path:
    """Where the application was installed: `BrainSwat.exe`, `python/` and `git/`."""
    return Path(sys.executable).resolve().parent.parent


def _settings() -> dict[str, Any]:
    try:
        data = json.loads((app_dir() / "app.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _remember(**values: Any) -> None:
    app_dir().mkdir(parents=True, exist_ok=True)
    (app_dir() / "app.json").write_text(json.dumps({**_settings(), **values}), encoding="utf-8")


# ---- the server


def ask(url: str, path: str, body: Any = None, timeout: float = 3.0) -> dict[str, Any] | None:
    request = urllib.request.Request(url + path, data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
    direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never through the computer's proxy
    try:
        with direct.open(request, timeout=timeout) as response:
            data = json.load(response)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def is_free(port: int) -> bool:
    """Nobody listens there, in Windows or behind it (WSL answers on the same address)."""
    try:
        socket.create_connection(("127.0.0.1", port), timeout=0.3).close()
        return False
    except OSError:
        pass
    with socket.socket() as probe:
        if os.name != "nt":  # the port of a server that has just stopped is free; Windows sees it so by itself
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def _pick_port(last: int | None, free_there: Callable[[int], bool] = lambda port: True) -> int:
    """The last one while it can be had: what the page remembers (language, theme, drafts) belongs to the address."""
    for port in [*([last] if last else []), *PORTS]:
        if is_free(port) and free_there(port):
            return port
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _known() -> dict[str, Any] | None:
    """The address and the mark of the server as it was last started."""
    definition = service.read_definition(service_name())
    if definition is None:
        return None
    args = [str(arg) for arg in definition["serve_args"]]
    port = int(args[args.index("--port") + 1])
    env = definition.get("env") or {}
    return {"port": port, "url": f"http://127.0.0.1:{port}", "instance": env.get(INSTANCE_ENV), "env": env}


def _state(known: dict[str, Any] | None) -> dict[str, Any] | None:
    """What our own server says; None when it does not answer or another program does."""
    if not known:
        return None
    state = ask(known["url"], "/api/live/app")
    return state if state and known["instance"] and state.get("instance") == known["instance"] else None


def _this_build() -> str:
    return f"{package_version() or 'dev'} {build_id() or ''}".strip()


def open_app() -> dict[str, Any]:
    """See that the server runs, this installation's one, and say where. What is in the way comes as a `page`."""
    try:
        answer = _open()
    except wsl.Trouble as exc:
        answer = {"ok": False, "message": say(exc.key, **exc.values), "command": exc.command, "detail": exc.detail}
    except Exception as exc:  # noqa: BLE001 - the window has nothing but this to show
        answer = {"ok": False, "message": f"{type(exc).__name__}: {exc}"}
    if not answer["ok"] and "page" not in answer:
        answer["page"] = {
            "title": say("failed"), "text": answer["message"], "command": answer.get("command", ""), "copy": say("copy"),
            "detail": answer.get("detail", ""),
            "buttons": [button for button in (
                ["remedy", answer.get("remedy")], ["retry", say("retry")],
                ["where?side=windows", _chosen() and say("run_in_windows")], ["quit", say("quit")]) if button[1]],
        }
    return answer


def _progress(key: str, **values: Any) -> None:
    print(json.dumps({"progress": say(key, **values)}), flush=True)


def _open() -> dict[str, Any]:
    if _asks_where():
        return {"ok": False, "page": where_page()}
    name, known, inside = service_name(), _known(), _chosen()
    if MAC:
        service.belongs_to(name, os.getppid())
    if service.is_running(name):
        state = _wait_for(known) if _settings().get("build") == _this_build() else None
        if state is not None:
            if state["winding_down"]:
                ask(known["url"], "/api/live/app/winding-down", {"on": False})
            return _opened(known)
        if inside:
            _progress("wsl_starting", name=inside)
        if not service.stop(name):  # an older version, or one that does not answer
            return {"ok": False, "message": say("no_answer", log=data_dir() / "logs" / "service.log")}
    last = known["port"] if known else None
    if MAC and (obstacle := service.obstacle()):
        remedy = obstacle.get("remedy")
        return {"ok": False, "message": say(obstacle.pop("key"), **obstacle), "remedy": remedy and say(remedy)}
    if inside:
        place = wsl.ready(inside, _this_build(), program_dir() / "wsl", data_dir() / "logs" / "wsl-install.log", _progress)
        port = _pick_port(last, lambda port: wsl.is_free_there(inside, place, port))
        data, command = f"{place}/data", [*wsl.command(inside, *wsl.python_there(place)), "serve"]
    else:
        port, data, command = _pick_port(last), str(data_dir()), None
    where = {"command": command} if command else {}
    env = {key: value for key, value in os.environ.items() if key.startswith("BSWAT_APP_") or key in ("MA_DISABLE_MOCK", updates.OFF_ENV)}
    env = {"MA_DISABLE_MOCK": "1", **env, INSTANCE_ENV: secrets.token_urlsafe(16)}
    if inside:
        named = [*env, *filter(None, [os.environ.get("WSLENV")])]  # what is named there goes along into WSL
        env |= {"WSL_UTF8": "1", "WSLENV": ":".join(named)}
    service.write_definition(name, ["--port", str(port), "--data-dir", data], env, data_dir() / "logs", git_dir=program_dir() / "git", **where)
    used = _settings().get("inside", [])
    _remember(build=_this_build(), where=_side(inside), inside=sorted({*used, inside}) if inside else used)
    if not MAC and "sign_in" not in _settings():
        set_sign_in(not os.environ.get("BSWAT_APP_NO_SIGN_IN"))
    service.start(name)
    known = _known()
    if _wait_for(known, START_TIMEOUT_SEC) is None:
        if inside and service.is_running(name) and wsl.answers_there(inside, place, port, known["instance"]):
            raise wsl.Trouble("wsl_forwarding", wsl.RESTART, name=inside)
        return {"ok": False, "message": say("no_answer", log=data_dir() / "logs" / "service.log")}
    return _opened(known)


def _opened(known: dict[str, Any]) -> dict[str, Any]:
    return {"ok": True, "url": f"{known['url']}/app/", "origin": known["url"], "sign_in": signs_in()}


def _wait_for(known: dict[str, Any] | None, seconds: float = 20.0) -> dict[str, Any] | None:
    name, deadline, seen = service_name(), time.monotonic() + seconds, False
    while True:
        if state := _state(known):
            return state
        running = service.is_running(name)
        seen = seen or running
        if time.monotonic() > deadline or (seen and (not running or service.read_state(name).get("failures", 0) >= 2)):
            return None
        time.sleep(0.25)


def status() -> dict[str, Any]:
    known = _known()
    state = _state(known) if service.is_running(service_name()) else None
    return {"ok": True, "running": state is not None, "sign_in": signs_in(), **(state or {"busy": False, "tasks": 0}),
            "question": f"{_what_runs(state)}\n\n{say('answers')}" if state and state["busy"] else "",
            "cut_off": f"{_what_runs(state)}{say('cut_off')}" if state and state["busy"] else ""}


def _what_runs(state: dict[str, Any]) -> str:
    tasks, planning, other = state["tasks"], state["planning"], state["other"]
    if _chinese():
        parts = [f"有 {tasks} 个任务在跑" if tasks else "", "规划者正在工作" if planning else "", f"有 {other} 项检查或交付没做完" if other else ""]
        return "现在" + "，".join(p for p in parts if p) + "。"
    parts = [f"{tasks} {'task is' if tasks == 1 else 'tasks are'} running" if tasks else "",
             "the orchestrator is working" if planning else "", f"{other} checks or deliveries are not finished" if other else ""]
    text = ", ".join(p for p in parts if p)
    return text[0].upper() + text[1:] + "."


def wind_down(on: bool) -> dict[str, Any]:
    known = _known()
    state = ask(known["url"], "/api/live/app/winding-down", {"on": on}) if _state(known) else None
    return {"ok": state is not None, "busy": bool(state and state["busy"])}


def stop() -> dict[str, Any]:
    return {"ok": service.stop(service_name())}


# ---- in Windows or in WSL


def _side(distribution: str | None) -> str:
    return f"wsl:{distribution}" if distribution else "windows"


def _chosen() -> str | None:
    """The distribution it runs in; None: in Windows."""
    kind, _, name = str(_settings().get("where") or "").partition(":")
    return name if kind == "wsl" and name else None


def _asks_where() -> bool:
    """Only before anything was done here. Whoever has used it in Windows goes on there, and changes it in the menu."""
    used = _settings().get("where") or _settings().get("build") or (data_dir() / "broker.db").exists()
    return not used and any(one.version == 2 for one in wsl.distributions())


def where_page(change: bool = False) -> dict[str, Any]:
    """The question, with what is on each side. Asking a distribution starts it, so nobody waits long for the answer."""
    there = wsl.distributions()
    here = [title for name, title in wsl.AGENTS.items() if shutil.which(name)]
    pool = ThreadPoolExecutor(4)
    looks = {one.name: pool.submit(wsl.look, one.name, limit=LOOK_SEC) for one in there if one.version == 2}
    choices = [{"value": "windows", "name": say("in_windows"), "note": _agents(here)}]
    best = (len(here), "windows")
    for one in there:
        value, usable, note = _side(one.name), one.version == 2, ""
        if usable:
            try:
                found = looks[one.name].result()
                note = _agents(found.agents) + ("" if found.installed else ("。" if _chinese() else ". ") + say("wsl_first"))
                best = max(best, (len(found.agents), value), key=lambda item: item[0])
            except wsl.Trouble:
                note = say("agents_unknown")
        else:
            note = say("wsl_not_two", command=wsl.convert(one.name))
        choices.append({"value": value, "name": say("in_wsl", name=one.name), "note": note, "usable": usable})
    pool.shutdown(wait=False)
    state = _state(_known()) if change and service.is_running(service_name()) else None
    return {
        "title": say("where_title"), "text": say("where_change" if change else "where_first"), "choices": choices,
        "chosen": _side(_chosen()) if change else best[1],
        "warn": f"{_what_runs(state)}{say('where_cut_off')}" if state and state["busy"] else "",
        "buttons": [["where", say("change" if change else "go_on")], *([["back", say("cancel")]] if change else [])],
    }


def _agents(found: list[str]) -> str:
    return say("agents_found", agents=("、" if _chinese() else ", ").join(found)) if found else say("agents_none")


def set_where(value: str) -> dict[str, Any]:
    """Both sides keep what they have. The server of the other side is stopped; `open` starts the one that is chosen now."""
    if value != "windows" and value not in [_side(one.name) for one in wsl.distributions()]:
        raise ValueError("no such place")
    if value != _side(_chosen()) and not service.stop(service_name()):
        return {"ok": False, "message": say("no_answer", log=data_dir() / "logs" / "service.log")}
    _remember(where=value)
    return {"ok": True}


# ---- starting at sign-in: the window program, which shows only its tray icon then


def _sign_in_command() -> list[str]:
    return [str(program_dir() / "BrainSwat.exe"), "--hidden"]


def signs_in() -> bool:
    return service.starts_at_sign_in(service_name())


def set_sign_in(on: bool) -> dict[str, Any]:
    if on:
        service.enable_at_sign_in(service_name(), _sign_in_command())
    else:
        service.disable_at_sign_in(service_name())
    _remember(sign_in=on)
    return {"ok": True, "sign_in": signs_in()}


# ---- updates


def check_update() -> dict[str, Any]:
    """The version that can be installed, as the server knows it; while it knows of none, it is asked to look. Without a
    server this process looks itself: the update may be what makes it start again."""
    now = package_version() or ""
    if updates.forbidden():
        return {"ok": True, "version": None, "message": say("no_checks")}
    try:
        known = _known()
        url = known["url"] if _state(known) else None
    except ValueError:
        url = None
    view = ask(url, "/api/live/updates") if url else None
    if view and not view.get("version"):
        view = ask(url, "/api/live/updates/look", {}, timeout=updates.LOOK_LIMIT_SEC + 5)
    if view:
        version, failed = view.get("version"), view.get("failed")
    else:
        try:
            version, failed = (asyncio.run(updates.find("windows", now)) or {}).get("version"), False
        except updates.NoList:
            version, failed = None, True
    if not version:
        return {"ok": not failed, "version": None, "message": say("no_check" if failed else "newest")}
    return {"ok": True, "version": version, "message": (
        f"可以从 {now} 更新到 {version}。更新时会停一下后台服务，数据会先备份。" if _chinese()
        else f"{now} can be updated to {version}. The background service stops for a moment; your data is backed up first.")}


def _fetch(url: str, limit: int) -> bytes:
    return asyncio.run(updates.fetch(url, limit))


def get_update(version: str) -> dict[str, Any]:
    """Download the installer and compare it with the release's checksum file."""
    if not updates.order(version):
        raise ValueError("not a version")
    name = updates.FILES["windows"].format(version=version)
    folder = app_dir() / "updates"
    try:
        sums = _fetch(f"{updates.DOWNLOADS}v{version}/SHA256SUMS", 100_000).decode("utf-8", "replace")
        wanted = next((parts[0].lower() for line in sums.splitlines()
                       if len(parts := line.split()) == 2 and parts[1].lstrip("*") == name), None)
        content = _fetch(f"{updates.DOWNLOADS}v{version}/{name}", MAX_SETUP_BYTES) if wanted else b""
    except updates.NoList:
        return {"ok": False, "message": say("no_check")}
    if not wanted or hashlib.sha256(content).hexdigest() != wanted:
        return {"ok": False, "message": say("bad_download")}
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("BrainSwat-*-setup.exe"):
        old.unlink(missing_ok=True)
    (folder / name).write_bytes(content)
    return {"ok": True, "installer": str(folder / name)}


# ---- news: what is new for the operator, which the window program shows while none of its windows is in front; and
# {"update": <version or null>, "start_update": <a click in the page>}, for its menu and its update


def _news() -> Iterator[dict[str, Any]]:
    """What there is to tell, as it comes up; never ends. Looks at each round where the server is: it may have been
    started again at another address."""
    rest, offered = 0.0, None
    while True:
        try:
            known = _known()
        except ValueError:
            known = None
        asked = {"instance": known["instance"], "lang": "zh" if _chinese() else "en", "update": offered,
                 "blocked": windows_shows_none()} if known else {}
        answer = ask(known["url"], "/api/live/app/news", asked, timeout=NEWS_WAIT_SEC + 15) if known and known["instance"] else None
        if answer and (answer.get("start_update") or answer.get("update") != offered):
            offered = answer.get("update")
            yield {"update": offered, "start_update": bool(answer.get("start_update"))}
        if answer and answer.get("news"):
            yield answer["news"]
        rest = 1.0 if answer is not None else min(max(rest * 2, 1.0), 30.0)
        time.sleep(rest)


def watch() -> dict[str, Any]:
    """Ends with the window program: its end of our input closes then, also when it crashed."""
    def ended() -> None:
        sys.stdin.buffer.read()
        os._exit(0)  # the question for news may still be open

    threading.Thread(target=ended, daemon=True).start()
    _tell_windows_our_name()
    for news in _news():
        print(json.dumps(news), flush=True)
    return {"ok": True}


def app_id() -> str:
    name = os.environ.get("BSWAT_APP_NAME")
    return f"{APP_ID}.{name}" if name else APP_ID


def _name_key() -> str:
    return rf"Software\Classes\AppUserModelId\{app_id()}"


def _tell_windows_our_name() -> None:
    """The name and the icon on our notifications. Written at each start, so they are right after a move or an update."""
    if os.name != "nt":
        return
    import winreg

    name = os.environ.get("BSWAT_APP_NAME")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _name_key()) as key:
        winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, f"BrainSwat ({name})" if name else "BrainSwat")
        winreg.SetValueEx(key, "IconUri", 0, winreg.REG_SZ, str(program_dir() / "BrainSwat.png"))


def _take_our_name_back() -> None:
    if os.name != "nt":
        return
    import winreg

    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, _name_key())
    except FileNotFoundError:
        pass


def windows_shows_none() -> bool:
    """The user has switched notifications off in Windows, all of them or ours. Read only: it is theirs to change."""
    if os.name != "nt":
        return False
    import winreg

    base = r"Software\Microsoft\Windows\CurrentVersion"
    for path, value in ((rf"{base}\PushNotifications", "ToastEnabled"), (rf"{base}\Notifications\Settings\{app_id()}", "Enabled")):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
                if winreg.QueryValueEx(key, value)[0] == 0:
                    return True
        except OSError:
            pass  # never set: they are shown
    return False


# ---- called by the uninstaller


def uninstall() -> dict[str, Any]:
    """Stop the server and take away what starts it. The data stays; the uninstaller asks about it.

    The Node.js that BrainSwat got for itself, and the agents installed with it, are programs and go in any case. Windows'
    installer could not delete them with the data: their paths are too long for it."""
    from ma_worker import private_node

    name = service_name()
    stopped = service.stop(name)
    service.disable_at_sign_in(name)
    _take_our_name_back()
    if stopped:
        service.remove_definition(name)
        worker = data_dir() / "local_worker"
        _end_all(private_node.folder(worker))  # a sign-in left open in a terminal
        private_node.remove(worker)
    return {"ok": stopped, "data": str(app_dir()), "data_in_wsl": _in_each_wsl(wsl.remove)}


def _in_each_wsl(act: Callable[[str], bool]) -> bool:
    """In every distribution this application was ever put into. One that is gone or does not answer holds nothing up."""
    left = False
    for name in _settings().get("inside", []):
        try:
            left = act(name) or left
        except wsl.Trouble:
            pass
    return left


def make_way() -> dict[str, Any]:
    """Before the program's files are replaced or removed: stop the server, then end whatever still runs from them.

    That is the window program and the tool servers of agent sessions left open in a terminal; Windows replaces no
    file that is in use."""
    if not service.stop(service_name()):
        return {"ok": False}
    return {"ok": _end_all(program_dir())}


def _end_all(folder: Path) -> bool:
    """End whatever runs from `folder`. True when nothing does any more."""
    for pid in _running_from(folder):
        _end(pid)
    deadline = time.monotonic() + 10
    while (left := _running_from(folder)) and time.monotonic() < deadline:
        time.sleep(0.2)
    return not left


def _running_from(folder: Path) -> list[int]:
    """The processes whose program lies in `folder`, without this one."""
    if os.name != "nt":
        return []
    import ctypes
    from ctypes import wintypes

    import win32process

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    inside = os.path.normcase(str(folder.resolve())) + os.sep
    found = []
    for pid in win32process.EnumProcesses():
        handle = pid and pid != os.getpid() and kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            continue
        name, size = ctypes.create_unicode_buffer(32768), wintypes.DWORD(32768)
        if kernel.QueryFullProcessImageNameW(handle, 0, name, ctypes.byref(size)) and os.path.normcase(name.value).startswith(inside):
            found.append(pid)
        kernel.CloseHandle(handle)
    return found


def _end(pid: int) -> None:
    import win32api

    try:
        handle = win32api.OpenProcess(1, False, pid)  # PROCESS_TERMINATE
        win32api.TerminateProcess(handle, 0)
    except win32api.error:
        pass  # it ended by itself, or is not ours to end; the caller looks again


# ---- which Git the server and the agents use


def with_git(env: dict[str, str], git_dir: Path) -> dict[str, str]:
    """The user's own Git, which holds their sign-ins; the one we bring when theirs is missing, too old or incomplete."""
    if not (git_dir / "cmd").is_dir() or _git_is_fine(env):
        return env
    path = next((key for key in env if key.upper() == "PATH"), "PATH")
    # First, not last: an old Git of theirs would be found before it.
    return {**env, path: os.pathsep.join(part for part in (str(git_dir / "cmd"), env.get(path, "")) if part)}


def _git_is_fine(env: dict[str, str]) -> bool:
    options: dict[str, Any] = {"env": env, "capture_output": True, "text": True, "encoding": "utf-8", "errors": "replace",
                               "timeout": 20, "stdin": subprocess.DEVNULL}
    if os.name == "nt":
        options["creationflags"] = subprocess.CREATE_NO_WINDOW
    git = shutil.which("git", path=next((value for key, value in env.items() if key.upper() == "PATH"), ""))
    if not git:
        return False
    try:
        version = re.search(r"(\d+)\.(\d+)", subprocess.run([git, "--version"], **options).stdout)
        where = subprocess.run([git, "--exec-path"], **options).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return False
    return bool(version and (int(version[1]), int(version[2])) >= MIN_GIT and where
                and any((Path(where) / file).is_file() for file in ("git-http-backend.exe", "git-http-backend")))


ACTIONS = {
    "words": lambda _: {
        "ok": True, "words": {key: say(key) for key, value in WORDS.items() if "{" not in value[0]},
        "sign_in": signs_in(), "where": any(one.version == 2 for one in wsl.distributions()), "webview": str(app_dir() / "webview"), "app_id": app_id(),
    },
    "open": lambda _: open_app(),
    "where-page": lambda _: {"ok": True, "page": where_page(change=True)},
    "where": lambda value: set_where(value or ""),
    "status": lambda _: status(),
    "wind-down": lambda value: wind_down(value == "on"),
    "stop": lambda _: stop(),
    "remedy": lambda _: service.remedy(),
    "watch": lambda _: watch(),
    "sign-in": lambda value: set_sign_in(value == "on"),
    "check-update": lambda _: check_update(),
    "get-update": lambda value: get_update(value or ""),
    "is-busy": lambda _: {**status(), "ok": True},
    "make-way": lambda _: make_way(),
    "uninstall": lambda _: uninstall(),
    "uninstall-wsl-data": lambda _: {"ok": not _in_each_wsl(wsl.remove_data)},
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ma_core.desktop")
    parser.add_argument("action", choices=ACTIONS)
    parser.add_argument("value", nargs="?")
    args = parser.parse_args(argv)
    try:
        answer = ACTIONS[args.action](args.value)
    except Exception as exc:  # noqa: BLE001 - the window has nothing but this line to show
        answer = {"ok": False, "message": f"{type(exc).__name__}: {exc}"}
    print(json.dumps(answer), flush=True)  # ASCII only: a pipe has the system's code page
    if args.action == "is-busy" and answer.get("busy"):
        return BUSY
    if answer.get("data_in_wsl"):
        return DATA_IN_WSL
    return 0 if answer["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
