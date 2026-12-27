"""B211: a team chosen while the project's code is still on its way (`live_team.py`)."""

from __future__ import annotations

import subprocess

import pytest

from slow_git import GitServer, SlowLine, make_repository
from test_auto_team import server, wait_for  # noqa: F401  (the fixture)

pytestmark = pytest.mark.slow  # a real server


@pytest.fixture
def slow_shop(tmp_path):
    """A repository whose own files name a check, behind a line that lets nearly nothing through."""
    root = tmp_path / "host"
    root.mkdir()
    make_repository(root / "shop.git", kilobytes=200)
    work = tmp_path / "work"
    subprocess.run(["git", "clone", "-q", str(root / "shop.git"), str(work)], check=True)
    (work / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(work), "add", "."], check=True)
    subprocess.run(["git", "-C", str(work), "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-qm", "check"], check=True)
    subprocess.run(["git", "-C", str(work), "push", "-q", "origin", "HEAD"], check=True)
    host = GitServer(root)
    line = SlowLine(host.port, rate=2000)
    try:
        yield line, f"http://127.0.0.1:{line.port}/shop.git"
    finally:
        line.close()
        host.close()


def checks(app, project_id):
    return [check["cmd"] for check in app.state.scheduler.get_project(project_id)["config"].get("default_verification_commands") or []]


def test_a_project_without_code_gets_its_team_at_once_and_its_checks_with_the_code(server, slow_shop):  # noqa: F811
    app, client = server
    line, url = slow_shop
    assert client.post("/api/live/projects", json={"project_id": "shop", "source": "url", "url": url}).status_code == 200
    team = client.post("/api/live/projects/shop/team", json={"include_mock": True})
    assert team.status_code == 200, team.text

    def view():
        return client.get("/api/live/projects/shop/team").json()

    assert wait_for(lambda: view()["stage"] == "ready")
    assert view()["waits_for_code"] and view()["verification"] is None and checks(app, "shop") == []
    # Work that needs the code still says so, in the page's language.
    started = client.post("/api/live/runs", json={"project_id": "shop", "title": "x"}, headers={"X-BSwat-Lang": "zh"})
    assert started.status_code == 409 and "代码还没有到齐" in started.json()["detail"], started.text
    line.rate = None
    wait_for(lambda: checks(app, "shop") == ["python -m pytest -q"])
    assert not view()["waits_for_code"] and view()["verification"]["source"] == "pytest.ini"


def test_the_team_chosen_while_a_project_is_opened_is_kept_until_it_is_there(server, slow_shop):  # noqa: F811
    app, client = server
    line, url = slow_shop
    asked = {"name": "Shop", "idempotency_key": "k", "sources": [{"place": url}]}
    job_id = client.post("/api/live/source-imports", json=asked).json()["job"]["job_id"]
    chosen = f"/api/live/source-imports/{job_id}/team"
    assert client.get(chosen).json()["choice"] is None and client.get(chosen).json()["offers"]
    assert client.put(chosen, json={"include_mock": True}, headers={"X-BSwat-Lang": "zh"}).json()["project_id"] is None

    # Stopped by the user and opened again: the choice goes along.
    assert client.post(f"/api/live/activities/sources:{job_id}/cancel").status_code == 200
    wait_for(lambda: [one["state"] for one in client.get("/api/live/activities").json()["activities"]] == ["cancelled"])
    retried = client.post(f"/api/live/activities/sources:{job_id}/retry", headers={"Origin": str(client.base_url)})
    assert retried.status_code == 200, retried.text
    again = retried.json()["activity"]["id"].partition(":")[2]
    assert client.get(chosen).json()["choice"] is None
    assert client.get(f"/api/live/source-imports/{again}/team").json()["choice"]["include_mock"]

    line.rate = None
    wait_for(lambda: app.state.scheduler.get_project("shop"))
    team = wait_for(lambda: (now := client.get("/api/live/projects/shop/team").json())["stage"] == "ready" and now)
    assert [member["agent_id"] for member in team["members"]] == ["local-mock-1"] and not team["waits_for_code"]
    wait_for(lambda: checks(app, "shop") == ["python -m pytest -q"])
    (card,) = client.get("/api/state").json()["inventory"]["projects"]
    assert card["task_language"] == "zh-CN"  # the language it was chosen in
    # Taken once: a team removed by hand later does not come back.
    assert client.get(f"/api/live/source-imports/{again}/team").json()["choice"] is None


def test_a_choice_that_cannot_be_carried_out_is_told_by_the_team(server, slow_shop, monkeypatch):  # noqa: F811
    _, client = server
    line, url = slow_shop
    assert client.put("/api/live/source-imports/imp-none/team", json={}).status_code == 404
    job_id = client.post("/api/live/source-imports", json={
        "name": "Shop", "idempotency_key": "k", "sources": [{"place": url}],
    }).json()["job"]["job_id"]
    chosen = f"/api/live/source-imports/{job_id}/team"
    assert client.put(chosen, json={"from_project_id": "gone"}).status_code == 404
    assert client.put(chosen, json={}, headers={"X-BSwat-Lang": "zh"}).status_code == 200  # no real agent is here
    line.rate = None
    team = wait_for(lambda: (response := client.get("/api/live/projects/shop/team")).status_code == 200
                    and response.json()["stage"] == "failed" and response.json())
    assert "没有可用的 Agent" in team["error"]
    assert client.post("/api/live/projects/shop/team", json={"include_mock": True}).status_code == 200  # tried again
