"""The application on macOS (`ma_core/desktop_mac.py`): the real supervisor with a stand-in for the server, on any POSIX system."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

if os.name == "nt":
    pytest.skip("POSIX processes", allow_module_level=True)

from ma_core import desktop, desktop_mac

SERVER = '''
import http.server, json, os, pathlib, signal, socketserver, subprocess, sys
port, data = int(sys.argv[sys.argv.index("--port") + 1]), pathlib.Path(sys.argv[sys.argv.index("--data-dir") + 1])
data.mkdir(parents=True, exist_ok=True)
runs = data / "runs"
runs.open("a").write("run ")
if (data / "broken").exists():
    (data / "broken").unlink()
    sys.exit("broken start")
helper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
(data / "helper").write_text(str(helper.pid))
(data / "env").write_text(json.dumps(dict(os.environ)))

class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_): pass
    def do_GET(self):
        if self.path == "/restart":
            os._exit(75)
        body = json.dumps({"instance": os.environ["BSWAT_APP_INSTANCE"], "winding_down": False, "busy": False}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

def end(*_):
    runs.open("a").write("asked ")
    sys.exit(0)

class Server(http.server.HTTPServer):
    # Its own one looks up the name of 127.0.0.1 before it listens. On a Mac that can take longer than a test waits.
    server_bind = socketserver.TCPServer.server_bind

signal.signal(signal.SIGTERM, end)
Server(("127.0.0.1", port), Handler).serve_forever()
'''


@pytest.fixture
def mac(tmp_path, monkeypatch):
    """A Mac with BrainSwat in its Applications folder; `owner` is the window program."""
    stand_in = tmp_path / "stand in" / "ma_core"
    stand_in.mkdir(parents=True)
    source = Path(desktop.__file__).parent
    for file in source.iterdir():
        if file.name == "windows_service.py":
            (stand_in / file.name).write_text(file.read_text(encoding="utf-8").replace("RESTART_DELAY_SEC = 5.0", "RESTART_DELAY_SEC = 0.1"), encoding="utf-8")
        elif file.name not in ("serve.py", "__pycache__"):
            (stand_in / file.name).symlink_to(file)
    (stand_in / "serve.py").write_text(SERVER, encoding="utf-8")
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("LOCALAPPDATA", str(home / "Library" / "Application Support"))
    monkeypatch.setenv("PYTHONPATH", str(stand_in.parent))
    for name in ("BSWAT_APP_NAME", "BSWAT_APP_DATA"):
        monkeypatch.delenv(name, raising=False)
    # Tests that run at the same time must not take the port that another one has just found free.
    first = 28460 + 20 * int(os.environ.get("PYTEST_XDIST_WORKER", "gw0")[2:])
    monkeypatch.setattr(desktop, "PORTS", range(first, first + 20))
    monkeypatch.setattr(desktop, "MAC", True)
    monkeypatch.setattr(desktop, "service", desktop_mac)
    monkeypatch.setattr(desktop, "WORDS", desktop.WORDS | desktop_mac.WORDS)
    monkeypatch.setattr(desktop_mac, "chinese", lambda: False)
    monkeypatch.setattr(desktop_mac, "login_env", lambda: dict(os.environ))
    monkeypatch.setattr(desktop_mac, "_tools_are_there", lambda: True)
    desktop_mac.environment.cache_clear()
    owner = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
    monkeypatch.setattr(os, "getppid", lambda: owner.pid)
    yield SimpleNamespace(data=home / "Library" / "Application Support" / "BrainSwat" / "app" / "data", home=home, owner=owner)
    desktop_mac.stop("app")
    owner.kill()
    owner.wait()
    desktop_mac.environment.cache_clear()


def until(done, seconds=20):
    deadline = time.monotonic() + seconds
    while not (found := done()):
        assert time.monotonic() < deadline
        time.sleep(0.05)
    return found


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # A process whose parent has not looked yet is dead all the same (nobody does in a container).
    return "Z" not in subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True, check=False).stdout


def test_the_server_lives_beside_the_application_and_ends_when_asked(mac):
    opened = desktop.open_app()
    assert opened["ok"], opened
    assert desktop.open_app()["url"] == opened["url"] and (mac.data / "runs").read_text() == "run "
    assert desktop.status()["running"] and opened["sign_in"] is False
    assert (mac.home / "Library/Logs/BrainSwat/service.log").is_file() and (mac.data / "logs").is_symlink()
    helper = int((mac.data / "helper").read_text())
    assert desktop.stop()["ok"] and not desktop_mac.is_running("app")
    assert (mac.data / "runs").read_text() == "run asked "
    until(lambda: not alive(helper))


def test_it_is_started_again_after_a_failure_and_when_it_asks_for_it(mac):
    mac.data.mkdir(parents=True)
    (mac.data / "broken").touch()
    opened = desktop.open_app()
    assert opened["ok"] and (mac.data / "runs").read_text() == "run run "
    assert "broken start" in (mac.data / "logs" / "service.log").read_text(encoding="utf-8")
    desktop.ask(opened["origin"], "/restart")
    until(lambda: (mac.data / "runs").read_text() == "run run run " and desktop._state(desktop._known()))


def test_it_ends_with_the_application_however_that_ends(mac):
    assert desktop.open_app()["ok"]
    mac.owner.kill()
    mac.owner.wait()
    until(lambda: not desktop_mac.is_running("app"))
    assert (mac.data / "runs").read_text() == "run asked "


def test_a_server_whose_supervisor_was_killed_does_not_stay_beside_the_next(mac):
    assert desktop.open_app()["ok"]
    state = desktop_mac.read_state("app")
    os.kill(state["supervisor_pid"], 9)
    until(lambda: not desktop_mac.is_running("app"))
    assert alive(state["server_pid"])
    assert desktop.open_app()["ok"]
    assert desktop_mac.read_state("app")["server_pid"] != state["server_pid"]
    until(lambda: not alive(state["server_pid"]))


def test_what_is_missing_is_said_before_anything_starts(mac, monkeypatch):
    monkeypatch.setattr(desktop_mac, "STUB", desktop_mac.shutil.which("git"))
    monkeypatch.setattr(desktop_mac, "_tools_are_there", lambda: False)
    monkeypatch.setattr(desktop, "_git_is_fine", lambda env: pytest.fail("this git would open Apple's window"))
    answer = desktop.open_app()
    assert not answer["ok"] and answer["remedy"] == "Install" and "command line developer tools" in answer["message"]
    monkeypatch.setattr(desktop_mac, "_tools_are_there", lambda: True)
    monkeypatch.setattr(desktop, "_git_is_fine", lambda env: False)
    answer = desktop.open_app()
    assert not answer["ok"] and not answer["remedy"] and desktop_mac.STUB in answer["message"]
    monkeypatch.setattr(os, "statvfs", lambda path: SimpleNamespace(f_flag=os.ST_RDONLY))
    assert "Applications folder" in desktop.open_app()["message"]
    assert not desktop_mac.is_running("app") and not mac.data.exists()


def test_the_environment_is_that_of_a_terminal(mac, monkeypatch):
    homebrew, own = mac.home / "homebrew", mac.home / ".local" / "bin"
    homebrew.mkdir()
    own.mkdir(parents=True)
    monkeypatch.setattr(desktop_mac, "USUAL", (str(homebrew), "~/.local/bin", "~/nowhere"))
    monkeypatch.setattr(desktop_mac, "login_env", lambda: {"PATH": f"/from/the/shell:{homebrew}", "https_proxy": "http://proxy"})
    found = desktop_mac.environment()
    assert found["PATH"].split(":") == ["/from/the/shell", str(homebrew), str(own)]
    assert found["https_proxy"] == "http://proxy" and found["LANG"].endswith("UTF-8")
    desktop_mac.environment.cache_clear()
    monkeypatch.setattr(desktop_mac, "login_env", lambda: None)
    monkeypatch.setenv("PATH", "/usr/bin")
    assert desktop_mac.environment()["PATH"].split(":") == ["/usr/bin", str(homebrew), str(own)]


def test_the_menu_has_its_words_in_both_languages(mac, monkeypatch, capsys):
    assert desktop.main(["words"]) == 0
    words = json.loads(capsys.readouterr().out)["words"]
    source = Path(__file__).resolve().parent.parent / "desktop" / "src" / "mac.rs"
    if not source.is_file():
        pytest.skip("not a source checkout")
    import re

    wanted = set(re.findall(r'say\("(\w+)"\)', source.read_text(encoding="utf-8")))
    assert len(wanted) > 10 and wanted <= set(words)
