"""F98: what runs, failed or was just done, as one list read from the records that exist, and the signal of each change."""

from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest

from ma_broker.scheduling import activities
from ma_broker.scheduling.activities import Activities, Source, activity, shown
from ma_core.config import BrokerConfig, utc_now_iso
from ma_core.messages import msg
from ma_core.serve import create_unified_app
from slow_git import GitServer, SlowLine, make_repository
from test_upstream import Upstream, wait_job

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


def make_app(tmp_path):
    return create_unified_app(BrokerConfig(data_dir=tmp_path / "broker"), auto_seed_project=False)


@pytest.fixture
async def server(tmp_path):
    app = make_app(tmp_path)
    try:
        async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost",
            headers={"X-BSwat-Lang": "zh", "Origin": "http://localhost"},
        ) as client:
            yield app, client
    finally:
        app.state.storage.close()


async def listed(client):
    return (await client.get("/api/live/activities")).json()["activities"]


# ------------------------------------------------------------------ the list itself


def test_a_new_step_begins_without_the_numbers_of_the_one_before():
    running = Activities()
    handle = running.begin("import:shop", "import:shop", "import", subject="Shop", step="connect", can_cancel=True)
    handle.report(step="receive", percent=40, bytes=4_000_000, rate=1000)
    handle.report(percent=45)
    (now,) = running.view()
    assert (now["step"], now["percent"], now["bytes"], now["rate"]) == ("receive", 45, 4_000_000, 1000)
    handle.report(step="check", percent=3)
    (now,) = running.view()
    assert (now["step"], now["percent"], now["bytes"]) == ("check", 3, None)
    assert shown(now)["can_cancel"] and not shown(now)["can_retry"]
    handle.end("failed", {"code": "stalled", "message": msg("transfer.stalled")})
    handle.report(percent=50)  # a late number of a thread that has not noticed
    (now,) = running.view()
    assert now["state"] == "failed" and now["percent"] == 3 and now["ended_at"]
    assert "连接断了" in shown(now, "zh")["error"]["message"] and "broke" in shown(now, "en")["error"]["message"]


@pytest.mark.parametrize("states, seen", [
    ([("failed", timedelta(hours=2))], ["failed"]),
    ([("failed", timedelta(hours=25))], []),
    ([("cancelled", timedelta(hours=2))], ["cancelled"]),
    ([("done", timedelta(seconds=20))], ["done"]),
    ([("done", timedelta(seconds=90))], []),
    ([("failed", timedelta(hours=2)), ("done", timedelta(hours=1))], []),  # it worked since
    ([("done", timedelta(hours=2)), ("failed", timedelta(hours=1))], ["failed"]),
    ([("failed", timedelta(hours=2)), ("running", None)], ["running"]),
])
def test_only_the_newest_of_a_key_is_listed_and_not_for_ever(states, seen):
    now = datetime.now(timezone.utc)
    times = [(state, (now - before).isoformat() if before else None) for state, before in states]
    records = [
        activity(f"x:{n}", "one", "import", subject="s", started_at=ended or utc_now_iso(), state=state, ended_at=ended)
        for n, (state, ended) in enumerate(times)
    ]
    view = Activities()
    view.add_source("x", Source(lambda: records))
    assert [found["state"] for found in view.view()] == seen


async def test_pages_hear_of_every_step_and_of_at_most_one_number_a_second(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(activities, "time", SimpleNamespace(time=time.time, monotonic=lambda: clock[0]))
    view, heard = Activities(), []
    view.tell(asyncio.get_running_loop(), heard.append)

    def work():
        handle = view.begin("a", "a", "download", subject="s", step="connect")
        for percent in range(5):
            handle.report(step="receive", percent=percent)
        clock[0] += 1
        handle.report(percent=80)
        handle.report(percent=81)
        handle.end()

    await asyncio.to_thread(work)
    await asyncio.sleep(0)
    assert [(one["state"], one["step"], one["percent"]) for one in heard] == [
        ("running", "connect", None), ("running", "receive", 0), ("running", "receive", 80), ("done", "receive", 81),
    ]


# ------------------------------------------------------------------ what a Worker does


@pytest.fixture
def installs(server):
    app, client = server
    sched = app.state.scheduler
    sched.register_worker({
        "schema_version": "1.0", "node_id": "one", "host_os": "linux", "reported_at": utc_now_iso(), "executors": [],
    })
    return sched, client


async def test_an_installation_is_followed_from_the_request_to_its_end(installs):
    sched, client = installs
    sched.tell_activities()
    pages = sched.subscribe_events(page=True)
    asked = await client.post("/api/live/nodes/one/cli/dsh/install")
    assert asked.status_code == 200, asked.text
    diag = asked.json()
    (now,) = await listed(client)
    assert (now["id"], now["key"], now["kind"], now["subject"], now["node_id"], now["state"], now["step"]) == (
        f"diag:{diag['diag_id']}", "install:one:dsh", "install", "dsh", "one", "running", None)
    sched.get_worker_runtime_config("one")  # the Worker takes it
    sched.record_diagnostic_progress(
        diag_id=diag["diag_id"], progress={"install": {"step": "node", "percent": 31, "mb": 45}}, reporting_node_id="one")
    (now,) = await listed(client)
    assert (now["step"], now["percent"], now["total"], now["bytes"]) == ("node", 31, 45_000_000, None)
    assert not now["can_cancel"] and not now["can_retry"]

    refused = await client.post(f"/api/live/activities/{now['id']}/cancel")
    assert refused.status_code == 409 and "停不下来" in refused.json()["detail"]
    sched.record_diagnostic_result(diag_id=diag["diag_id"], result={"status": "FAILED", "summary": "failed: no network"})
    (now,) = await listed(client)
    assert now["state"] == "failed" and now["can_retry"] and now["error"]["message"] == "failed: no network"

    again = (await client.post(f"/api/live/activities/{now['id']}/retry")).json()["activity"]
    assert again["state"] == "running" and again["id"] != now["id"] and [one["id"] for one in await listed(client)] == [again["id"]]
    assert (await client.post(f"/api/live/activities/{now['id']}/retry")).status_code == 404
    sched.record_diagnostic_result(diag_id=again["id"].removeprefix("diag:"), result={"status": "PASSED"})
    assert [one["state"] for one in await listed(client)] == ["done"]

    await asyncio.sleep(0)
    told = []
    while not pages.empty():
        event = pages.get_nowait()
        if event["event_type"] == "activity":
            assert "seq" not in event and event["project_id"] == "_global"
            told.append((event["activity"]["state"], event["activity"]["step"]))
    assert told == [("running", None), ("running", "node"), ("failed", None), ("running", None), ("done", None)]


# ------------------------------------------------------------------ what the server does


async def test_a_failed_import_says_why_and_can_be_started_again(server, tmp_path):
    app, client = server
    remote = Upstream(tmp_path)
    made = await client.post("/api/live/projects", json={"project_id": "shop", "name": "Shop", "source": "url", "url": str(remote.bare)})
    assert made.status_code == 200 and (await wait_job(client))["outcome"] == "imported"
    (done,) = await listed(client)
    assert (done["id"], done["kind"], done["state"], done["from"], done["to"], done["subject"]) == (
        "import:shop", "import", "done", "folder", "server", "Shop")

    away = remote.bare.with_name("away.git")
    remote.bare.rename(away)
    assert (await client.post("/api/live/projects/shop/upstream/sync")).status_code == 200
    await wait_job(client)
    failed = next(one for one in await listed(client) if one["kind"] == "sync")
    assert failed["state"] == "failed" and failed["can_retry"] and failed["error"]["message"]
    away.rename(remote.bare)
    again = await client.post("/api/live/activities/sync:shop/retry")
    assert again.status_code == 200 and again.json()["activity"]["id"] == "sync:shop"
    await wait_job(client)
    assert next(one for one in await listed(client) if one["kind"] == "sync")["state"] == "done"


async def test_an_import_the_server_did_not_live_to_finish_is_shown_as_interrupted(server, tmp_path):
    app, client = server
    remote = Upstream(tmp_path)
    await client.post("/api/live/projects", json={"project_id": "shop", "source": "url", "url": str(remote.bare)})
    await wait_job(client)
    # As the record is while an import runs.
    with app.state.storage.transaction() as conn:
        job = json.loads(conn.execute("SELECT value FROM broker_meta WHERE key = 'upstream_job:shop'").fetchone()["value"])
        job.update(status="running", step="fetch", finished_at=None, result=None)
        conn.execute("UPDATE broker_meta SET value = ? WHERE key = 'upstream_job:shop'", (json.dumps(job),))
    later = make_app(tmp_path)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=later), base_url="http://localhost", headers={"X-BSwat-Lang": "zh"},
        ) as page:
            (found,) = await listed(page)
            assert (found["id"], found["state"], found["error"]["code"]) == ("import:shop", "failed", "interrupted")
            assert "中途停了" in found["error"]["message"] and found["can_retry"]
            job = (await page.get("/api/live/projects/shop/upstream/job")).json()["job"]
            assert job["status"] == "done" and job["result"]["outcome"] == "failed"
    finally:
        later.state.storage.close()


async def test_several_places_are_one_activity_that_names_the_project_at_the_end(server, tmp_path):
    app, client = server
    for name in ("web", "api"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "a.txt").write_text(name, encoding="utf-8")
    (tmp_path / "api").rename(tmp_path / "gone")
    body = {"name": "Both", "idempotency_key": "k", "sources": [
        {"place": str(tmp_path / name), "folder": name} for name in ("web", "api")]}

    async def end_of(id):
        job_id = id.removeprefix("sources:")
        await asyncio.to_thread(app.state.source_import_threads[job_id].join, 60)
        return next(one for one in await listed(client) if one["id"] == id)

    job = (await client.post("/api/live/source-imports", json=body)).json()["job"]
    failed = await end_of(f"sources:{job['job_id']}")
    assert failed["state"] == "failed" and failed["subject"] == "Both" and "api" in failed["error"]["message"]
    (tmp_path / "gone").rename(tmp_path / "api")
    again = (await client.post(f"/api/live/activities/{failed['id']}/retry")).json()["activity"]
    done = await end_of(again["id"])
    assert done["state"] == "done" and done["project_id"] == "both" and len(await listed(client)) == 1


async def test_an_opening_that_failed_can_be_taken_off_the_list(server, tmp_path):
    app, client = server

    async def opened(name):
        job = (await client.post("/api/live/source-imports", json={"name": name, "idempotency_key": name, "sources": [{"place": str(tmp_path / name)}]})).json()["job"]
        await asyncio.to_thread(app.state.source_import_threads[job["job_id"]].join, 60)
        return f"/api/live/source-imports/{job['job_id']}"

    (tmp_path / "there").mkdir()
    (tmp_path / "there" / "a.txt").write_text("a", encoding="utf-8")
    there, gone = await opened("there"), await opened("gone")
    assert {one["subject"]: one["state"] for one in await listed(client)} == {"there": "done", "gone": "failed"}
    assert (await client.delete(gone)).status_code == 200 and (await client.delete(there)).status_code == 409
    assert [one["subject"] for one in await listed(client)] == ["there"]
    assert (await client.get(gone)).status_code == 404 and (await client.get(there)).status_code == 200


async def test_an_import_shows_its_amount_can_be_stopped_and_be_started_again(server, tmp_path):
    app, client = server
    root = tmp_path / "host"
    root.mkdir()
    commit = make_repository(root / "shop.git", kilobytes=400)
    host = GitServer(root)
    line = SlowLine(host.port, rate=150_000)

    async def until(state, **has):
        for _ in range(400):
            found = next(iter(await listed(client)), None)
            if found and found["state"] == state and all(found[key] for key in has):
                return found
            await asyncio.sleep(0.02)
        raise AssertionError(found)

    try:
        url = f"http://127.0.0.1:{line.port}/shop.git"
        assert (await client.post("/api/live/projects", json={"project_id": "shop", "source": "url", "url": url})).status_code == 200
        now = await until("running", bytes=True)
        assert now["step"] == "receive" and now["from"] == "git" and now["rate"] and now["total"] is None and now["can_cancel"]
        assert (await client.post("/api/live/activities/import:shop/cancel")).status_code == 200
        stopped = await until("cancelled")
        assert stopped["error"] is None and stopped["can_retry"]
        assert app.state.scheduler.get_project("shop")["integration_commit"] is None
        line.rate = None
        assert (await client.post("/api/live/activities/import:shop/retry")).status_code == 200
        await until("done")
        assert app.state.scheduler.get_project("shop")["integration_commit"] == commit
    finally:
        line.close()
        host.close()
