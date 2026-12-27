"""Looking for a newer BrainSwat (F102): what counts as newer, how often is asked, what the page is told and what a click does.
A small web server on this computer stands in for GitHub."""

from __future__ import annotations

import asyncio
import http.server
import json
import os
import re
import threading
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from ma_core import desktop, diagnostics, service, updates, version
from ma_core.config import BrokerConfig
from ma_core.serve import create_unified_app

pytestmark = pytest.mark.anyio
PAGE = {"Origin": "http://localhost", "X-BSwat-Lang": "en"}
DAY = 86400


@pytest.fixture
def anyio_backend():
    return "asyncio"


def release(number, *files, **more):
    names = files or (f"brainswat-{number}-py3-none-any.whl", f"BrainSwat-{number}-setup.exe")
    return {"tag_name": f"v{number}", "draft": False, "assets": [{"name": name} for name in names], **more}


@pytest.fixture
def github(monkeypatch):
    """Answers with `releases` at the new name of the repository; the old one, which the program knows, leads there."""
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")  # a proxy set in Windows would answer for the port where nobody is

    class Handler(http.server.BaseHTTPRequestHandler):
        releases: object = []
        status = 200
        asked: list[dict[str, str]] = []

        def log_message(self, *_): pass

        def do_GET(self):
            if self.path.startswith("/old"):
                self.send_response(301)
                self.send_header("Location", self.path.replace("/old", "/new"))
                self.end_headers()
                return
            Handler.asked.append(dict(self.headers))
            body = json.dumps(Handler.releases).encode() if Handler.status == 200 else b"{}"
            self.send_response(Handler.status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    Handler.asked, Handler.releases, Handler.status = [], [], 200
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    for name in ("http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(updates, "RELEASES", f"http://127.0.0.1:{server.server_port}/old/releases?per_page=10")
    monkeypatch.setattr(updates, "package_version", lambda: "0.6.0b3")
    monkeypatch.delenv(updates.OFF_ENV)
    monkeypatch.delenv(desktop.INSTANCE_ENV, raising=False)
    yield Handler
    server.shutdown()
    server.server_close()


class Clock:
    now = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
async def server(tmp_path, github, anyio_backend):
    """The routes, with a click in the page (`PAGE`) or without."""
    app = create_unified_app(BrokerConfig(data_dir=tmp_path), auto_seed_project=False, look_for_updates=True)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as client:
        yield client
    app.state.storage.close()


# ---- what is newer


def test_trial_versions_come_before_the_one_they_try():
    numbers = ["0.5.0b5", "0.6.0a3", "0.6.0b3.dev1", "0.6.0b3.dev2", "0.6.0b3", "0.6.0b10", "0.6.0rc1", "0.6.0", "0.10.0"]
    assert sorted(reversed(numbers), key=updates.order) == numbers
    assert not any(updates.order(text) for text in ("dev", "", "0.6", "0.6.0b4; rm -rf ~", "0.6.0b4\n", "v0.6.0", "٠.6.0"))


@pytest.mark.parametrize(("now", "offered"), [
    ("0.6.0b2", "0.6.0b4"), ("0.6.0b4.dev1", "0.6.0b4"), ("0.6.0b4", None), ("0.6.0b5.dev1", None), ("0.6.0", None), ("", None), ("dev", None),
])
def test_the_newest_release_is_offered_when_it_is_newer(now, offered):
    found = updates.newest([release("0.6.0b3"), release("0.6.0b4"), release("0.5.0"), release("0.9.0", draft=True)], "command", now)
    assert (found and found["version"]) == offered


def test_a_release_counts_only_with_the_file_this_installation_needs():
    releases = [release("0.6.0b4", "BrainSwat-0.6.0b4-setup.exe"), release("0.6.0b5", "brainswat-0.6.0b5-py3-none-any.whl"),
                release("0.6.0b6", "BrainSwat-0.6.0b5-setup.exe"), {**release("0.6.0b7"), "tag_name": "nightly"}]
    assert updates.newest(releases, "windows", "0.6.0b3")["version"] == "0.6.0b4"
    assert updates.newest(releases, "command", "0.6.0b3")["version"] == "0.6.0b5"


def test_a_finished_version_is_not_led_to_a_test_version():
    releases = [release("0.6.1"), release("0.7.0b1")]
    assert updates.newest(releases, "command", "0.6.0")["version"] == "0.6.1"
    assert updates.newest(releases, "command", "0.6.0b3")["version"] == "0.7.0b1"


# ---- how often


async def test_it_looks_once_a_day_also_after_a_restart(github, tmp_path):
    github.releases, clock = [release("0.6.0b4", body="x")], Clock()
    mine = updates.Updates(tmp_path, app=False, looks=True, clock=clock)
    assert mine.due()
    await mine.look()
    assert mine.offered() == "0.6.0b4" and len(github.asked) == 1, "and it went along to the repository's new name"
    assert github.asked[0]["User-Agent"] == "BrainSwat" and "0.6.0" not in json.dumps(github.asked[0])
    clock.now += DAY - 10
    again = updates.Updates(tmp_path, app=False, looks=True, clock=clock)
    assert not again.due() and again.offered() == "0.6.0b4"
    clock.now += 10
    assert again.due()
    clock.now -= 5 * DAY  # the clock was set back
    assert again.due()


async def test_without_an_answer_it_tries_again_after_an_hour_and_keeps_what_it_knew(github, tmp_path, monkeypatch):
    github.releases, clock = [release("0.6.0b4")], Clock()
    mine = updates.Updates(tmp_path, app=False, looks=True, clock=clock)
    await mine.look()
    clock.now += DAY
    monkeypatch.setattr(updates, "RELEASES", "http://127.0.0.1:9/")
    await mine.look()
    assert mine.view("en")["failed"] and mine.offered() == "0.6.0b4"
    clock.now += 3000
    assert not updates.Updates(tmp_path, app=False, looks=True, clock=clock).due()
    clock.now += 600
    assert mine.due()


@pytest.mark.parametrize(("status", "releases"), [(403, []), (200, {"message": "Not what it was"}), (200, [{"tag_name": None}, 5])])
async def test_an_answer_that_is_no_list_is_the_look_of_this_day(github, tmp_path, status, releases):
    github.status, github.releases, clock = status, releases, Clock()
    mine = updates.Updates(tmp_path, app=False, looks=True, clock=clock)
    await mine.look()
    clock.now += DAY - 10
    assert mine.view("en")["failed"] and not mine.due() and len(github.asked) == 1


async def test_the_loop_waits_a_minute_and_looks_only_when_it_is_time(github, tmp_path, monkeypatch):
    clock, rests = Clock(), []
    mine = updates.Updates(tmp_path, app=False, looks=True, clock=clock)
    real = asyncio.sleep

    async def sleep(seconds):
        rests.append((seconds, len(github.asked)))
        clock.now += seconds
        if len(rests) == 27:
            mine.set(on=False)
        if len(rests) == 60:
            raise asyncio.CancelledError
        await real(0)

    monkeypatch.setattr(updates.asyncio, "sleep", sleep)
    mine.start()
    await asyncio.gather(mine._loop, return_exceptions=True)
    assert rests[:2] == [(60.0, 0), (3600.0, 1)]
    assert [asked for _, asked in rests][24:27] == [1, 2, 2], "a day later the second one"
    assert rests[-1][1] == 2, "and none after it was switched off"


async def test_switched_off_by_the_administrator_nothing_asks(github, tmp_path, monkeypatch):
    for value, off in (("1", True), ("0", False), ("", False)):
        monkeypatch.setenv(updates.OFF_ENV, value)
        assert updates.forbidden() is off
    monkeypatch.setenv(updates.OFF_ENV, "1")
    mine = updates.Updates(tmp_path, app=False, looks=True)
    mine.start()
    await mine.look()
    assert mine._loop is None and not github.asked and mine.view("en")["allowed"] is False


async def test_a_demo_and_a_build_without_a_version_never_ask(github, tmp_path, monkeypatch):
    for looks, number in ((False, "0.6.0b3"), (True, None), (True, "dev")):
        monkeypatch.setattr(updates, "package_version", lambda number=number: number)
        mine = updates.Updates(tmp_path, app=False, looks=looks)
        mine.start()
        await mine.look()
        assert mine._loop is None and not github.asked and mine.view("en")["looks"] is False


async def test_stopping_does_not_wait_for_an_answer_that_never_comes(tmp_path, github, monkeypatch):
    held = asyncio.Event()
    silent = await asyncio.start_server(lambda reader, writer: held.set(), "127.0.0.1", 0)
    monkeypatch.setattr(updates, "RELEASES", f"http://127.0.0.1:{silent.sockets[0].getsockname()[1]}/")
    monkeypatch.setattr(updates, "FIRST_LOOK_SEC", 0)
    mine = updates.Updates(tmp_path, app=False, looks=True)
    mine.start()
    await asyncio.wait_for(held.wait(), 10)
    await asyncio.wait_for(mine.stop(), 2)
    silent.close()


# ---- what the page is told


NOTES = """## 中文

**BrainSwat 0.6.0b4：标题**

**怎么装**

- Windows：下载。

**新功能**

- **手机上用。** 在「连接」里打开。
- 修好了[很多](https://example.com/x)问题。

## English

**What is new**

- **Undo,** as long as it is not delivered.
- See [the guide](javascript:alert`1`) and `bswat`.
<img src=x onerror=alert(1)>\u202e
"""


def test_the_words_of_a_release_come_in_the_language_of_the_page_and_as_plain_text():
    assert updates.what_changes(NOTES, "zh") == "• 手机上用\n• 修好了很多问题。"
    assert updates.what_changes(NOTES, "en") == "• Undo\n• See the guide and bswat.\n<img src=x onerror=alert(1)>"
    long = updates.what_changes("\n".join(f"- {n} {'x' * 900}" for n in range(30)), "en").split("\n")
    assert len(long) == 9 and long[-1] == "…" and max(map(len, long)) == 200


async def test_the_page_offers_the_command_and_a_version_can_be_put_aside(github, server, monkeypatch):
    monkeypatch.setattr(service, "running_as", lambda: "bswat")
    monkeypatch.setattr(updates, "os", SimpleNamespace(name="posix", environ=os.environ))
    github.releases = [release("0.6.0b4", body=NOTES)]
    before = (await server.get("/api/live/updates")).json()
    assert before["version"] is None and before["looks"] and before["on"] and before["asked_at"] is None
    seen = (await server.post("/api/live/updates/look")).json()
    assert (seen["version"], seen["now"], seen["hidden"], seen["kind"]) == ("0.6.0b4", "0.6.0b3", False, "command")
    assert seen["steps"]["command"] == f"curl -fsSL https://raw.githubusercontent.com/{version.REPOSITORY}/main/install.sh | BSWAT_VERSION=0.6.0b4 bash"
    assert seen["steps"]["restart"] == "bswat service restart"
    assert seen["page"] == f"https://github.com/{version.REPOSITORY}/releases/tag/v0.6.0b4"
    assert (await server.put("/api/live/updates", json={"hidden": "0.6.0b4"})).json()["hidden"] is True
    assert (await server.put("/api/live/updates", json={"on": False})).json()["on"] is False
    await server.post("/api/live/updates/look")
    assert len(github.asked) == 1, "a click does not ask twice within a minute"


def test_after_the_update_the_note_of_it_is_not_offered_again(github, tmp_path, monkeypatch):
    (tmp_path / "updates.json").write_text(json.dumps({"release": {"version": "0.6.0b4", "notes": ""}}))
    assert updates.Updates(tmp_path, app=False, looks=True).offered() == "0.6.0b4"
    monkeypatch.setattr(updates, "package_version", lambda: "0.6.0b4")
    assert updates.Updates(tmp_path, app=False, looks=True).view("en")["version"] is None
    (tmp_path / "updates.json").write_text("{broken")
    assert updates.Updates(tmp_path, app=False, looks=True).due()


def test_the_commands_for_windows_and_for_a_service_with_a_name_of_its_own(monkeypatch):
    monkeypatch.setattr(service, "running_as", lambda: "second")
    monkeypatch.setattr(updates, "os", SimpleNamespace(name="nt", environ=os.environ))
    assert updates.steps("0.6.0b4") == {
        "system": "windows", "service": True, "restart": None,  # the script does that itself
        "command": f"$env:BSWAT_VERSION = '0.6.0b4'; irm https://raw.githubusercontent.com/{version.REPOSITORY}/main/install.ps1 | iex"}
    monkeypatch.setattr(updates, "os", SimpleNamespace(name="posix", environ=os.environ))
    assert updates.steps("0.6.0b4")["restart"] == "bswat service restart --name second"
    monkeypatch.setattr(service, "running_as", lambda: None)
    assert updates.steps("0.6.0b4")["restart"] is None


def test_a_server_knows_whether_it_is_the_service(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "ON_WINDOWS", False)
    monkeypatch.setattr(service, "CGROUP", tmp_path / "cgroup")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert service.running_as() is None
    unit = service.unit_path("mine")
    unit.parent.mkdir(parents=True)
    unit.write_text(service.render_unit(["/x/bin/bswat", "serve", "--port", "1"], {}), encoding="utf-8")
    (tmp_path / "cgroup").write_text("0::/user.slice/user-1000.slice/user@" "1000.service/app.slice/mine.service\n", encoding="utf-8")
    assert service.running_as() == "mine"
    unit.write_text("[Service]\nExecStart=/usr/bin/tmux new-session\n", encoding="utf-8")
    assert service.running_as() is None, "a terminal that systemd started is not to be restarted"
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    state = service.windows_service._state_path("bswat")
    state.parent.mkdir(parents=True)
    state.write_text(json.dumps({"server_pid": service.os.getppid()}), encoding="utf-8")
    monkeypatch.setattr(service, "ON_WINDOWS", True)
    assert service.running_as() == "bswat"


# ---- the click in the page and the window program


async def test_from_the_command_line_there_is_no_program_to_click_for(github, server):
    github.releases = [release("0.6.0b4")]
    await server.post("/api/live/updates/look")
    assert (await server.post("/api/live/updates/start", headers=PAGE)).status_code == 409


@pytest.fixture
async def program(tmp_path, github, monkeypatch, anyio_backend):
    monkeypatch.setenv(desktop.INSTANCE_ENV, "ours")
    app = create_unified_app(BrokerConfig(data_dir=tmp_path), auto_seed_project=False, look_for_updates=True)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as client:
        client.ask = lambda known: client.post("/api/live/app/news", json={"instance": "ours", "update": known}, timeout=40)
        yield client
    app.state.storage.close()


async def test_the_window_program_hears_of_a_version_and_of_each_click_once(github, program, monkeypatch):
    github.releases = [release("0.6.0b4", "BrainSwat-0.6.0b4-setup.exe")]
    start = "/api/live/updates/start"
    assert (await program.post(start, headers=PAGE)).status_code == 409, "nothing to install"
    waiting = asyncio.create_task(program.ask(None))
    await asyncio.sleep(0.05)
    seen = (await program.post("/api/live/updates/look")).json()
    assert seen["kind"] == "windows" and seen["steps"] is None
    assert (await waiting).json() == {"news": None, "update": "0.6.0b4", "start_update": False}

    waiting = asyncio.create_task(program.ask("0.6.0b4"))
    await asyncio.sleep(0.05)
    assert (await program.post(start)).status_code in (401, 403), "not from a page of ours"
    assert not waiting.done()
    assert (await program.post(start, headers=PAGE)).json() == {"started": True}
    assert (await waiting).json() == {"news": None, "update": "0.6.0b4", "start_update": True}

    monkeypatch.setattr(updates, "CLICK_SEC", 0.05)
    refused = await program.post(start, headers=PAGE)
    assert refused.status_code == 503 and "Right-click its icon" in refused.json()["detail"], "nobody asks for news"
    monkeypatch.setattr("ma_core.serve_routes.live_app.NEWS_WAIT_SEC", 0.05)
    assert (await program.ask("0.6.0b4")).json() == {"news": None, "update": "0.6.0b4"}, "that click is over"


# ---- the name of the repository


def test_the_name_of_the_repository_stands_in_one_place():
    root = Path(updates.__file__).resolve().parents[2]
    files = [*(root / "src").rglob("*.py"), *(root / "app" / "src").glob("*.ts*")]
    named = [path.name for path in files if re.search(r"BrainSwat/brainswat(-beta)?\b", path.read_text(encoding="utf-8"))]
    assert named == ["version.py"]
    for script, line in (("install.sh", f'REPO="{version.REPOSITORY}"'), ("install.ps1", f"$repo = '{version.REPOSITORY}'")):
        text = (root / script).read_text(encoding="utf-8")
        assert line in text and set(re.findall(r"BrainSwat/[\w-]+", text)) == {version.REPOSITORY}


def test_the_page_leads_to_documentation_that_is_there():
    root = Path(__file__).resolve().parents[1]
    base = diagnostics.about()["docs_url"].removeprefix(f"https://github.com/{version.REPOSITORY}/blob/main/")
    settings = (root / "app/src/Settings.tsx").read_text(encoding="utf-8")
    pages = re.search(r'docs_url}\$\{T\("([^"]+)", "([^"]+)"\)', settings).groups()
    assert all((root / base / page).is_file() for page in pages)
