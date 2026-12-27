"""The data of a BrainSwat used from the command line, taken over by the application (B201 ⑥)."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ma_broker.scheduler import BrokerScheduler
from ma_broker.storage import BrokerStorage
from ma_core import desktop, service, takeover, windows_service
from ma_core.config import BrokerConfig
from ma_core.serve import create_unified_app
from tests.helpers import sample_project_cfg


def contents(folder: Path) -> dict[str, str]:
    return {str(path.relative_to(folder)): hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "folder"
            for path in sorted(folder.rglob("*"))}


@pytest.fixture
def old(tmp_path, monkeypatch) -> Path:
    """As a server that was killed leaves it: what it did last stands only in the write-ahead log."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "home" / "AppData" / "Local"))
    live, folder = tmp_path / "live", tmp_path / "home" / ".ma" / "broker"
    folder.parent.mkdir(parents=True)
    config = BrokerConfig(data_dir=folder)
    storage = BrokerStorage(live / "broker.db")
    sched = BrokerScheduler(storage, config)
    storage._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    sched.register_project(sample_project_cfg("shop"))
    home = folder / "local_worker" / "brains" / "planner"
    for brain, workdir in (("planner", home), ("mine", tmp_path / "checkout")):
        sched.create_brain(brain, brain, ["shop"])
        talk = sched.create_conversation(project_id="shop", brain_id=brain, title=f"About {folder / 'repos'}")
        with storage.transaction() as conn:
            conn.execute("UPDATE brains SET managed_workdir = ?, session_id = 's' WHERE brain_id = ?", (str(workdir), brain))
            conn.execute("UPDATE conversations SET session_id = 's' WHERE conversation_id = ?", (talk["conversation_id"],))
            conn.execute(
                "INSERT INTO node_diagnostics (diag_id, node_id, kind, agent_id, payload_json, status, created_at) VALUES (?, 'n', 'provision_brain', ?, ?, 'PASSED', '')",
                (f"d-{brain}", brain, json.dumps({"brain_id": brain, "project_dir": str(workdir), "broker_url": "http://127.0.0.1:8443"})),
            )
    storage._conn.commit()
    for name, text in {
        "secrets/git-credentials.json": "{}", "local_worker/brain_tokens/planner": "token", "local_worker/brains/planner/.mcp.json": "{}",
        "local_worker/wt/a1/file": "a work copy", "logs/serve.log": "log", "backups/last_build": "0.4.0+abc", "tailnet.json": "{}",
        "studio_state.json": json.dumps({"inventory": {"agents": [{"id": "planner", "brain_dir": str(home)}]}, "canvases": []}),
    }.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text, encoding="utf-8")
    if os.name != "nt":
        (folder / "secrets/git-credentials.json").chmod(0o600)
    for suffix in ("", "-wal"):
        shutil.copyfile(live / f"broker.db{suffix}", folder / f"broker.db{suffix}")
    storage.close()
    with closing(sqlite3.connect(f"file:{(folder / 'broker.db').as_posix()}?mode=ro&immutable=1", uri=True)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM projects").fetchone() == (0,)  # so only the log knows it
    return folder


@pytest.fixture
def own(tmp_path) -> Path:
    """The application's own data after its first start."""
    folder = tmp_path / "app" / "data"
    BrokerStorage(folder / "broker.db").close()
    (folder / "studio_state.json").write_text('{"mine": true}', encoding="utf-8")
    (folder / "logs").mkdir()
    (folder / "logs" / "serve.log").write_text("mine", encoding="utf-8")
    return folder


def rows(folder: Path, sql: str) -> list[tuple]:
    with closing(sqlite3.connect(folder / "broker.db")) as conn:
        return conn.execute(sql).fetchall()


def test_everything_arrives_and_the_old_folder_stays_as_it_was(old, own):
    before = contents(old)
    assert takeover.look(own) == [{"folder": str(old), "service": None, "running": False, "projects": 1, "newer": None}]
    numbers = []
    takeover.prepare(old, own, lambda done, total: numbers.append((done, total)))
    assert numbers[-1][0] == numbers[-1][1] > 0 and rows(own, "SELECT * FROM projects") == []
    takeover.confirm(old, own)
    takeover.finish(own)
    assert contents(old) == before

    assert rows(own, "SELECT project_id FROM projects") == [("shop",)]
    home = str(own / "local_worker" / "brains" / "planner")
    checkout = str(old.parents[2] / "checkout")
    # A planner of ours works in the copy, and its session, which belongs to the folder, begins anew.
    assert rows(own, "SELECT managed_workdir, session_id FROM brains ORDER BY brain_id") == [(checkout, "s"), (home, None)]
    assert rows(own, "SELECT brain_id, session_id FROM conversations ORDER BY brain_id") == [("mine", "s"), ("planner", None)]
    for (payload,), folder in zip(rows(own, "SELECT payload_json FROM node_diagnostics ORDER BY agent_id"), (checkout, home), strict=True):
        assert json.loads(payload) == {"brain_id": json.loads(payload)["brain_id"], "project_dir": folder}  # and asks this server
    assert rows(own, "SELECT DISTINCT title FROM conversations") == [(f"About {old / 'repos'}",)]  # what somebody wrote stays
    assert json.loads((own / "studio_state.json").read_text(encoding="utf-8"))["inventory"]["agents"][0]["brain_dir"] == home
    assert (own / "local_worker/brain_tokens/planner").read_text() == "token" and (own / "local_worker/brains/planner/.mcp.json").exists()
    if os.name != "nt":
        assert (own / "secrets/git-credentials.json").stat().st_mode & 0o777 == 0o600 and (own / "secrets").stat().st_mode & 0o777 == 0o700
    assert (own / "logs/serve.log").read_text() == "mine"
    assert not any((own / name).exists() for name in ("local_worker/wt", "tailnet.json", "backups", "takeover"))
    assert json.loads((own / "before-takeover/studio_state.json").read_text()) == {"mine": True}
    assert takeover.remembered(own)["from"] == str(old)


def test_a_server_that_still_has_it_open_is_seen(old, own):
    """Whatever port it uses. SQLite's locks count between processes only, so the server is another one here."""
    code = "import sqlite3, sys; c = sqlite3.connect(sys.argv[1]); c.execute('SELECT 1 FROM projects'); print('open', flush=True); sys.stdin.read()"
    with subprocess.Popen([sys.executable, "-c", code, str(old / "broker.db")], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as server:
        server.stdout.readline()
        assert [item["running"] for item in takeover.look(own)] == [True]
        with pytest.raises(takeover.TakeoverError, match="in_use"):
            takeover.prepare(old, own, lambda *_: None)
        server.stdin.close()
    assert not takeover.is_running(old)


def test_what_a_newer_version_wrote_is_refused(old, own, monkeypatch):
    monkeypatch.setattr(takeover, "package_version", lambda: "0.3.0")
    assert takeover.look(own)[0]["newer"] == "0.4.0"
    with pytest.raises(takeover.TakeoverError, match="newer"):
        takeover.prepare(old, own, lambda *_: None)


@pytest.mark.parametrize("moves", range(1, 8))
def test_a_start_cut_off_in_the_middle_is_finished_by_the_next(old, own, monkeypatch, moves):
    takeover.prepare(old, own, lambda *_: None)
    takeover.confirm(old, own)
    move, done = takeover._move, []

    def cut_off(source, target):
        if len(done) == moves:
            raise KeyboardInterrupt
        done.append(target)
        move(source, target)

    monkeypatch.setattr(takeover, "_move", cut_off)
    with pytest.raises(KeyboardInterrupt):
        takeover.finish(own)
    monkeypatch.setattr(takeover, "_move", move)
    takeover.finish(own)
    assert rows(own, "SELECT project_id FROM projects") == [("shop",)] and (own / "secrets/git-credentials.json").exists()
    assert json.loads((own / "before-takeover/studio_state.json").read_text()) == {"mine": True} and not (own / "takeover").exists()


def test_a_file_that_cannot_be_moved_leaves_everything_as_it_was(old, own, monkeypatch):
    takeover.prepare(old, own, lambda *_: None)
    takeover.confirm(old, own)
    replace = os.replace

    def held(source, target):
        if Path(source).name == "secrets" and "new" in Path(source).parts:
            raise PermissionError("held by a scanner")
        replace(source, target)

    monkeypatch.setattr(takeover.time, "sleep", lambda _: None)
    monkeypatch.setattr(takeover.os, "replace", held)
    takeover.finish(own)
    assert rows(own, "SELECT * FROM projects") == [] and json.loads((own / "studio_state.json").read_text()) == {"mine": True}
    assert not (own / "local_worker").joinpath("brains").exists() and not (own / "takeover").exists()
    assert "from" not in takeover.remembered(own) and takeover.remembered(own)["error"]["key"] == "takeover.not_placed"


def test_a_project_begun_meanwhile_is_not_replaced(old, own):
    takeover.prepare(old, own, lambda *_: None)
    takeover.confirm(old, own)
    storage = BrokerStorage(own / "broker.db")
    BrokerScheduler(storage, BrokerConfig(data_dir=own)).register_project(sample_project_cfg("new"))
    storage.close()
    takeover.finish(own)
    assert rows(own, "SELECT project_id FROM projects") == [("new",)] and takeover.remembered(own)["error"]["key"] == "takeover.not_empty"


def test_its_background_service_is_found_and_our_own_is_not(old, own, tmp_path, monkeypatch):
    other = tmp_path / "elsewhere"
    shutil.copytree(old, other)
    shutil.copytree(old, quick_start := Path.home() / "ma-data")
    windows_service.write_definition("work", ["--port", "8443", "--data-dir", str(other)], {}, other / "logs")
    windows_service.write_definition("app", ["--data-dir", str(old)], {desktop.INSTANCE_ENV: "x"}, old / "logs")
    assert takeover.places(own) == {other: "work", quick_start: None, old: None}


@pytest.mark.skipif(os.name == "nt", reason="systemd")
def test_its_systemd_service_is_found_and_stopped_for_good(old, own, tmp_path, monkeypatch):
    units = tmp_path / "config" / "systemd" / "user"
    units.mkdir(parents=True)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    shutil.copytree(old, other := tmp_path / "数据 100%")
    (units / "work.service").write_text(service.render_unit(["/x/bswat", "serve", "--port", "8443", "--data-dir", str(other)], {}), encoding="utf-8")
    (units / "mine.service").write_text(f'[Service]\nExecStart="/x/bswat" "serve" "--data-dir" "{old}"\n', encoding="utf-8")
    assert takeover.places(own) == {other: "work", old: None}
    asked = []
    monkeypatch.setattr(service, "_systemctl", lambda *args: asked.append(args) or subprocess.CompletedProcess(args, 0))
    assert takeover.stop_service("work") and asked == [("disable", "--now", "work")]


def test_the_page_offers_it_and_a_click_takes_it_over(old, tmp_path, monkeypatch):
    monkeypatch.delenv(desktop.INSTANCE_ENV, raising=False)
    app = create_unified_app(BrokerConfig(data_dir=tmp_path / "data"), auto_seed_project=False)
    restarted = []
    app.state.restart = lambda: restarted.append(True)
    monkeypatch.setattr("ma_core.serve_routes.live_takeover.RESTART_AFTER_SEC", 0)
    page = {"Origin": "http://127.0.0.1:8443", "Host": "127.0.0.1:8443", "X-BSwat-Lang": "zh"}
    with TestClient(app, client=("127.0.0.1", 5000), base_url="http://127.0.0.1:8443", headers=page) as client:
        assert client.get("/api/live/takeover").json()["found"] == []  # a server from the command line gets a folder from who starts it
        assert client.post("/api/live/takeover", json={"folder": str(old)}).status_code == 404
        monkeypatch.setenv(desktop.INSTANCE_ENV, "x")
        view = client.get("/api/live/takeover").json()
        assert view["found"][0]["projects"] == 1 and view["empty"] and view["taken"] is None and not view["declined"]
        client.post("/api/live/takeover/decline")
        assert client.get("/api/live/takeover").json()["declined"]

        monkeypatch.setattr(takeover, "prepare", lambda *_: (_ for _ in ()).throw(OSError("the disk is gone")))
        client.post("/api/live/takeover", json={"folder": str(old)})
        assert "the disk is gone" in ended(client)["error"] and not restarted
        monkeypatch.undo()
        monkeypatch.setenv(desktop.INSTANCE_ENV, "x")
        monkeypatch.setattr("ma_core.serve_routes.live_takeover.RESTART_AFTER_SEC", 0)
        monkeypatch.setattr(Path, "home", lambda: old.parents[1])

        assert client.post("/api/live/takeover", json={"folder": str(tmp_path)}).status_code == 404
        assert client.post("/api/live/takeover", json={"folder": str(old)}).json()["state"] == "copying"
        assert ended(client)["state"] == "restarting"
        app.state.scheduler.register_project(sample_project_cfg("new"))
        assert client.get("/api/live/takeover").json()["empty"] is False
        assert client.post("/api/live/takeover", json={"folder": str(old)}).status_code == 409
    assert restarted == [True]


def ended(client) -> dict:
    deadline = time.monotonic() + 20
    while (view := client.get("/api/live/takeover").json())["state"] == "copying":
        assert time.monotonic() < deadline
        time.sleep(0.02)
    return view
