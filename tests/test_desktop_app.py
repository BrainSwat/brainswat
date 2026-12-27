"""The Windows application's own part (`ma_core/desktop.py`), with the Windows calls replaced by stand-ins."""

from __future__ import annotations

import hashlib
import http.server
import json
import os
import shutil
import socket
import subprocess
import sys
import threading

import pytest

from ma_core import desktop, updates, windows_service


class Machine:
    """One computer: a service that runs or not, the server behind it, and the sign-in entry."""

    def __init__(self) -> None:
        self.running = False
        self.starts = 0
        self.sign_in: list[str] | None = None
        self.state = {"winding_down": False, "busy": False, "tasks": 0, "planning": 0, "other": 0}
        self.server: http.server.ThreadingHTTPServer | None = None
        self.posted: list[object] = []
        self.news: list[object] = []  # each question for news gets the next one, and None at the end
        self.update: dict[str, object] = {}  # what goes with it about a new version
        self.looked: dict[str, object] = {}  # what a look for one finds

    def serve(self, port: int, instance: str | None) -> http.server.ThreadingHTTPServer:
        machine = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_): pass

            def answer(self):
                body = json.dumps({"instance": instance, **machine.state}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = answer

            def do_POST(self):
                asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path.endswith("/news"):
                    machine.posted.append(asked)
                    mine = asked["instance"] == instance
                    body = json.dumps({"news": machine.news.pop(0) if machine.news else None, "update": asked["update"], **machine.update}).encode()
                    self.send_response(200 if mine else 409)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if self.path.endswith("/look"):
                    machine.state.update(machine.looked)
                    return self.answer()
                machine.posted.append(asked)
                machine.state["winding_down"] = asked["on"]
                self.answer()

        server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server

    def start(self, name: str) -> None:
        definition = windows_service.read_definition(name)
        port = int(definition["serve_args"][definition["serve_args"].index("--port") + 1])
        self.server = self.serve(port, definition["env"]["BSWAT_APP_INSTANCE"])
        self.running, self.starts = True, self.starts + 1

    def stop(self, name: str) -> bool:
        if self.server:
            self.server.shutdown()
            self.server.server_close()
        self.running, self.server = False, None
        return True


@pytest.fixture
def machine(tmp_path, monkeypatch):
    it = Machine()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("LANG", "zh_CN.UTF-8")
    monkeypatch.setattr(desktop, "_chinese", lambda: os.environ["LANG"].startswith("zh"))  # Windows would be asked for its own
    monkeypatch.setattr(desktop, "MAC", False)
    monkeypatch.setattr(desktop, "service", windows_service)
    # Without a name of its own, a test that uninstalls would take the installed program's name out of the registry.
    real = desktop._take_our_name_back
    monkeypatch.setattr(desktop, "_take_our_name_back", lambda: real() if os.environ.get("BSWAT_APP_NAME") else None)
    for name in ("BSWAT_APP_NAME", "BSWAT_APP_DATA", "BSWAT_APP_NO_SIGN_IN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(windows_service, "start", it.start)
    monkeypatch.setattr(windows_service, "stop", it.stop)
    monkeypatch.setattr(windows_service, "is_running", lambda name: it.running)
    monkeypatch.setattr(windows_service, "starts_at_sign_in", lambda name: it.sign_in is not None)
    monkeypatch.setattr(windows_service, "enable_at_sign_in", lambda name, argv=None: setattr(it, "sign_in", argv))
    monkeypatch.setattr(windows_service, "disable_at_sign_in", lambda name: setattr(it, "sign_in", None))
    monkeypatch.setattr(desktop, "START_TIMEOUT_SEC", 3.0)
    monkeypatch.setattr(desktop.wsl, "distributions", list)  # whatever the computer these tests run on has
    with socket.socket() as free:  # a stretch of ports of its own: test runs side by side would take each other's
        free.bind(("127.0.0.1", 0))
        first = min(free.getsockname()[1], 65000)
    monkeypatch.setattr(desktop, "PORTS", range(first, first + 20))
    yield it
    it.stop("app")


def test_the_first_start_sets_up_a_server_of_its_own(machine, tmp_path):
    opened = desktop.open_app()
    assert opened["ok"] and opened["url"].endswith("/app/") and opened["sign_in"] is True
    definition = windows_service.read_definition("app")
    assert definition["serve_args"][-1] == str(tmp_path / "local" / "BrainSwat" / "app" / "data")
    assert machine.sign_in[-1] == "--hidden" and machine.sign_in[0].endswith("BrainSwat.exe")
    assert windows_service.read_definition("bswat") is None, "the command line's service is another one"


def test_opening_again_finds_the_running_server_and_takes_back_a_pending_quit(machine):
    first = desktop.open_app()
    machine.state["winding_down"] = True
    assert desktop.open_app()["url"] == first["url"]
    assert machine.starts == 1 and machine.posted == [{"on": False}]


def test_another_program_on_our_port_is_not_taken_for_our_server(machine):
    first = desktop.open_app()
    port = int(first["origin"].rsplit(":", 1)[1])
    machine.stop("app")
    other = machine.serve(port, "someone else")  # for example a BrainSwat in WSL, which answers on the same address
    try:
        again = desktop.open_app()
        assert again["ok"] and again["origin"] != first["origin"]
    finally:
        other.shutdown()
        other.server_close()


def test_a_new_version_restarts_the_server_and_leaves_sign_in_as_it_was(machine, monkeypatch):
    first = desktop.open_app()
    desktop.set_sign_in(False)
    monkeypatch.setattr(desktop, "_this_build", lambda: "0.6.1 abc")
    again = desktop.open_app()
    assert (machine.starts, again["origin"], again["sign_in"]) == (2, first["origin"], False)


def test_a_server_that_does_not_come_up_is_told_with_its_log(machine, monkeypatch):
    monkeypatch.setattr(windows_service, "start", lambda name: setattr(machine, "running", True))
    monkeypatch.setattr(windows_service, "read_state", lambda name: {"failures": 2})
    answer = desktop.open_app()
    assert not answer["ok"] and "service.log" in answer["message"]


def test_quitting_says_what_would_be_cut_off(machine, monkeypatch):
    desktop.open_app()
    assert desktop.status()["question"] == ""
    machine.state.update(busy=True, tasks=2, planning=1)
    assert desktop.status()["question"].startswith("现在有 2 个任务在跑，规划者正在工作。")
    monkeypatch.setenv("LANG", "en_US.UTF-8")
    assert desktop.status()["question"].startswith("2 tasks are running, the orchestrator is working.")
    assert desktop.wind_down(True) == {"ok": True, "busy": True}


def test_a_trial_keeps_its_own_name_place_and_no_sign_in(machine, tmp_path, monkeypatch):
    monkeypatch.setenv("BSWAT_APP_NAME", "trial")
    monkeypatch.setenv("BSWAT_APP_DATA", str(tmp_path / "trial"))
    monkeypatch.setenv("BSWAT_APP_NO_SIGN_IN", "1")
    assert desktop.open_app()["sign_in"] is False
    assert machine.sign_in is None and windows_service.read_definition("app") is None
    assert windows_service.read_definition("trial")["serve_args"][-1] == str(tmp_path / "trial" / "data")


def test_uninstalling_leaves_the_data(machine, tmp_path):
    desktop.open_app()
    kept = desktop.data_dir() / "broker.db"
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_text("x")
    assert desktop.uninstall() == {"ok": True, "data": str(desktop.app_dir()), "data_in_wsl": False}
    assert (machine.running, machine.sign_in, windows_service.read_definition("app")) == (False, None, None)
    assert kept.is_file()


def test_the_installer_asks_before_it_cuts_work_off_and_then_everything_makes_way(machine, monkeypatch):
    assert desktop.main(["is-busy"]) == 0, "nothing runs, or nothing was installed yet"
    desktop.open_app()
    assert desktop.main(["is-busy"]) == 0
    machine.state.update(busy=True, tasks=1)
    assert desktop.main(["is-busy"]) == desktop.BUSY
    left = [41, 42]
    monkeypatch.setattr(desktop, "_running_from", lambda folder: list(left))
    monkeypatch.setattr(desktop, "_end", left.remove)
    assert desktop.main(["make-way"]) == 0 and not left and not machine.running


def test_what_can_be_installed_comes_from_the_server_and_without_one_from_the_list_itself(machine, monkeypatch):
    monkeypatch.setenv("LANG", "en_US.UTF-8")
    monkeypatch.setattr(desktop, "package_version", lambda: "0.6.0b1")
    assert "switched off" in desktop.check_update()["message"], "by the administrator: nobody is asked"
    monkeypatch.delenv(updates.OFF_ENV)
    asked, release = [], {"version": "0.6.0b3"}

    async def find(kind, now):
        asked.append((kind, now))
        if release is None:
            raise updates.NoList("no network", answered=False)
        return release

    monkeypatch.setattr(updates, "find", find)
    assert desktop.check_update()["version"] == "0.6.0b3" and asked == [("windows", "0.6.0b1")]
    release = None
    assert desktop.check_update() == {"ok": False, "version": None, "message": desktop.say("no_check")}
    desktop.open_app()
    asked.clear()
    machine.state["version"] = "0.6.0b2"
    assert desktop.check_update()["message"].startswith("0.6.0b1 can be updated to 0.6.0b2.")
    machine.state["version"] = None
    machine.looked = {"version": None, "failed": False}
    assert desktop.check_update() == {"ok": True, "version": None, "message": desktop.say("newest")}
    machine.looked = {"version": "0.6.0b4"}
    assert desktop.check_update()["version"] == "0.6.0b4" and not asked


def test_a_download_that_does_not_match_is_not_kept(machine, monkeypatch):
    name, content = "BrainSwat-0.6.0b1-setup.exe", b"installer"
    sums = f"{hashlib.sha256(content).hexdigest()}  {name}\n"
    files = {"SHA256SUMS": sums.encode(), name: content}
    monkeypatch.setattr(desktop, "_fetch", lambda url, limit: files[url.rsplit("/", 1)[1]])
    assert open(desktop.get_update("0.6.0b1")["installer"], "rb").read() == content
    files[name] = b"something else"
    assert desktop.get_update("0.6.0b1")["ok"] is False
    with pytest.raises(ValueError):
        desktop.get_update("../../evil")


@pytest.mark.skipif(os.name == "nt", reason="the stand-in for Git is a shell script")
def test_the_users_git_is_used_when_it_will_do(tmp_path):
    ours, empty = tmp_path / "git", tmp_path / "empty"
    (ours / "cmd").mkdir(parents=True)
    empty.mkdir()
    real = {"PATH": os.path.dirname(shutil.which("git"))}
    assert desktop.with_git(real, ours) == real
    assert desktop.with_git({"Path": str(empty)}, ours)["Path"] == f"{ours / 'cmd'}{os.pathsep}{empty}"
    old = tmp_path / "old"
    old.mkdir()
    (old / "git").write_text("#!/bin/sh\necho git version 2.20.1\n")
    (old / "git").chmod(0o755)
    assert desktop.with_git({"PATH": str(old)}, ours)["PATH"].startswith(str(ours)), "before an old one, or it would win"


def test_the_answer_is_one_line_of_plain_ascii(machine, capsys):
    assert desktop.main(["words"]) == 0
    line = capsys.readouterr().out
    assert line.isascii() and json.loads(line)["words"]["quit"] == "退出"
    assert sys.modules["ma_core.desktop"] is desktop


def test_watching_hands_on_the_news_and_rests_longer_while_nobody_answers(machine, monkeypatch):
    rests = []
    monkeypatch.setattr(desktop.time, "sleep", rests.append)
    monkeypatch.setattr(desktop, "windows_shows_none", lambda: True)
    desktop.open_app()
    machine.news = [{"title": "one"}, None, {"title": "two"}]
    news = desktop._news()
    assert [next(news), next(news)] == [{"title": "one"}, {"title": "two"}]
    assert machine.posted[-1] == {"instance": windows_service.read_definition("app")["env"]["BSWAT_APP_INSTANCE"], "lang": "zh", "update": None, "blocked": True}
    machine.stop("app")
    rests.clear()

    def back(rest: float) -> None:
        rests.append(rest)
        if len(rests) == 8:  # started again, at another address
            desktop.open_app()
            machine.news = [{"title": "three"}]

    monkeypatch.setattr(desktop.time, "sleep", back)
    assert next(news) == {"title": "three"}
    assert rests[:8] == [1.0, 2.0, 4.0, 8.0, 16.0, 30.0, 30.0, 30.0]


def test_watching_tells_of_a_new_version_once_and_of_every_click(machine, monkeypatch):
    monkeypatch.setattr(desktop.time, "sleep", lambda rest: None)
    desktop.open_app()
    news = desktop._news()
    machine.update = {"update": "0.6.0b4", "start_update": False}
    assert next(news) == {"update": "0.6.0b4", "start_update": False}
    machine.news = [None, {"title": "one"}]  # the version is known now: only this is new
    assert next(news) == {"title": "one"} and machine.posted[-1]["update"] == "0.6.0b4"
    machine.update["start_update"] = True
    assert [next(news), next(news)] == [{"update": "0.6.0b4", "start_update": True}] * 2


def test_watching_ends_when_the_window_program_does(machine, monkeypatch):
    monkeypatch.setenv("BSWAT_APP_NAME", "pytest")  # on Windows it writes its name into the registry: not over a real one
    desktop.open_app()
    machine.news = [{"title": "等你验收", "text": "", "project": None}]
    source = os.path.dirname(os.path.dirname(os.path.abspath(desktop.__file__)))
    with subprocess.Popen([sys.executable, "-m", "ma_core.desktop", "watch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          env={**os.environ, "PYTHONPATH": source}) as child:
        line = child.stdout.readline()
        assert line.isascii() and json.loads(line)["title"] == "等你验收"
        child.stdin.close()
        assert child.wait(60) == 0
    desktop._take_our_name_back()


def test_a_trial_has_a_name_of_its_own_in_windows_too(machine, monkeypatch):
    assert desktop.app_id() == "dev.brainswat.app"
    monkeypatch.setenv("BSWAT_APP_NAME", "trial")
    assert desktop.app_id() == "dev.brainswat.app.trial"
    assert json.loads((desktop.Path(desktop.__file__).parents[2] / "desktop/tauri.conf.json").read_text())["identifier"] == desktop.APP_ID


@pytest.mark.skipif(os.name != "nt", reason="the registry of Windows")
def test_the_name_in_windows_is_taken_back(machine, monkeypatch):
    import winreg

    monkeypatch.setenv("BSWAT_APP_NAME", "pytest")
    desktop._tell_windows_our_name()
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, desktop._name_key()) as key:
        assert winreg.QueryValueEx(key, "DisplayName")[0] == "BrainSwat (pytest)"
    desktop._take_our_name_back()
    desktop._take_our_name_back()
    with pytest.raises(FileNotFoundError):
        winreg.OpenKey(winreg.HKEY_CURRENT_USER, desktop._name_key())
