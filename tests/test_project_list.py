"""The list behind the page "Projects", and archiving, putting back and deleting several projects at once."""

from __future__ import annotations

import pytest

from ma_broker.scheduling import project_list
from ma_core import phone_views
from ma_git.worktree_manager import remove_tree
from test_open_places import commit, repository, write
from test_project_import import git
from test_source_sync import anyio_backend, broker, open_project, places  # noqa: F401  (fixtures)
from test_uncommitted import PASSES, PID, Opened

pytestmark = pytest.mark.anyio


async def listed(client) -> dict[str, dict]:
    answer = await client.get("/api/live/projects")
    assert answer.status_code == 200, answer.text
    return {project["project_id"]: project for project in answer.json()["projects"]}


async def test_a_project_is_listed_with_its_place_and_what_waits_to_be_delivered(broker, tmp_path, monkeypatch):
    app, client, sched = broker
    repo = repository(tmp_path / "shop", {"a.txt": "a\n", "b.txt": "b\n"})
    write(repo, {"a.txt": "a, mine\n", "n.txt": "n\n"})
    shop = Opened(broker, repo)
    await shop.open()
    row = (await listed(client))[PID]
    assert row["places"] == [{"source_id": "main", "folder": None, "kind": "git_dir", "path": str(repo), "url": None, "branch": "main",
                              "node_id": None, "missing": False}]
    assert (row["undelivered"], row["archived"], row["has_code"], row["team"]) == (0, False, True, [])  # their own changes are no work

    counted = []
    real = project_list.undelivered_files
    monkeypatch.setattr(project_list, "undelivered_files", lambda *args: counted.append(1) or real(*args))
    shop.work({"b.txt": "agents\n"})
    assert (await listed(client))[PID]["undelivered"] == 1
    shop.work({"a.txt": "a, mine and the agents'\n", "new.txt": "x\n"})
    assert (await listed(client))[PID]["undelivered"] == 3  # of the user's own files only the one the agents went on with
    looked = len(counted)
    assert (await listed(client))[PID]["undelivered"] == 3 and len(counted) == looked  # nothing moved: not counted again

    assert (await shop.deliver())["outcome"] == "landed"
    assert (await listed(client))[PID]["undelivered"] == 0
    write(repo, {"later.txt": "l\n"})
    commit(repo, "the user goes on")
    assert (await listed(client))[PID]["undelivered"] == 0

    assert remove_tree(repo)
    gone = (await listed(client))[PID]
    assert gone["places"][0]["missing"] and gone["undelivered"] is None


async def test_several_places_are_added_up_and_a_phone_does_not_hear_where_they_are(broker, places):
    app, client, sched = broker
    assert (await open_project(client, places.sources()))["status"] == "DONE"
    sched.set_default_verification_commands(PID, PASSES)
    shop = Opened(broker, places.tools)
    shop.work({"api/a.txt": "x\n", "docs/d.txt": "y\n", "docs/e.txt": "z\n"})
    row = (await listed(client))[PID]
    assert row["undelivered"] == 3
    assert [(place["folder"], place["kind"]) for place in row["places"]] == [("api", "git_url"), ("tools", "git_dir"), ("docs", "folder")]
    said = str(phone_views.projects(app, {"projects": [row]}))
    assert str(places.tools) not in said and places.api.bare.as_uri() not in said and "'tools'" in said


async def test_a_project_that_cannot_be_read_does_not_take_the_list_with_it(broker, places, tmp_path):
    _, client, sched = broker
    assert (await open_project(client, places.sources()))["status"] == "DONE"
    shop = Opened(broker, places.tools)
    shop.work({"docs/d.txt": None})  # the last file of that place
    repo = repository(tmp_path / "one", {"a.txt": "a\n"})
    assert (await open_project(client, [{"place": str(repo)}], name="one", key="k2"))["status"] == "DONE"
    git(repo, "branch", "-m", "main", "renamed")
    rows = await listed(client)
    assert (rows[PID]["undelivered"], rows["one"]["undelivered"]) == (None, None) and rows["one"]["places"][0]["branch"] == "main"


async def test_the_result_on_a_branch_of_its_own_has_arrived(broker, tmp_path):
    _, client, sched = broker
    repo = repository(tmp_path / "shop", {"a.txt": "a\n"})
    shop = Opened(broker, repo)
    await shop.open()
    head = shop.work({"a.txt": "agents\n"})
    assert (await listed(client))[PID]["undelivered"] == 1
    git(repo, "fetch", "-q", str(shop.bare), f"{head}:refs/heads/agent/integration")
    assert (await listed(client))[PID]["undelivered"] == 0
    shop.work({"c.txt": "c\n"})
    assert (await listed(client))[PID]["undelivered"] == 1


async def test_work_that_goes_on_and_the_team_are_in_the_list(broker, tmp_path):
    app, client, sched = broker
    shop = Opened(broker, repository(tmp_path / "shop", {"a.txt": "a\n"}))
    await shop.open()
    sched.create_or_update_run(project_id=PID, run_id="run-1", title="Pay", goal="Pay")

    def fill(state):
        state["inventory"]["projects"].append({"id": "p1", "kind": "project", "project_id": PID, "name": "Shop"})
        state["inventory"]["agents"] += [
            {"id": "a1", "agent_id": "codex-1", "kind": "agent", "name": "Codex", "role": "worker", "provider": {"type": "codex"}},
            {"id": "a2", "agent_id": "claude-1", "kind": "agent", "name": "Claude", "role": "brain", "provider": {"type": "claude_code"}}]
        state["canvases"].append({"id": "c9", "name": "Shop", "edges": [], "cards": [
            {"entity_id": one, "kind": kind, "x": 0, "y": 0} for one, kind in (("a1", "agent"), ("a2", "agent"), ("p1", "project"))]})
        state["project_canvas"] = {PID: "c9"}

    app.state.studio_store.mutate(fill)
    row = (await listed(client))[PID]
    assert (row["open_runs"], row["running"], row["planning"], row["waiting"]) == (1, 0, False, 0)
    assert row["team"] == [{"agent_id": "claude-1", "name": "Claude", "type": "claude_code", "planner": True},
                           {"agent_id": "codex-1", "name": "Codex", "type": "codex", "planner": False}]


async def test_several_projects_are_archived_put_back_and_deleted_each_by_itself(broker, tmp_path):
    _, client, sched = broker
    for name in ("one", "two", "three"):
        repo = repository(tmp_path / name, {"a.txt": name})
        assert (await open_project(client, [{"place": str(repo)}], name=name, key=name))["status"] == "DONE"
    sched.create_or_update_run(project_id="two", run_id="run-2", title="Pay", goal="Pay")

    async def ask(what, status=200, **body):
        answer = await client.post(f"/api/live/projects/{what}", json=body)
        assert answer.status_code == status, answer.text
        return {one["project_id"]: one for one in answer.json().get("results", [])}

    done = await ask("archive", project_ids=["one", "two", "three", "none"])
    assert {name: one["ok"] for name, one in done.items()} == {"one": True, "two": False, "three": True, "none": False}
    assert "run-2" in done["two"]["message"]
    assert {name for name, row in (await listed(client)).items() if row["archived"]} == {"one", "three"}
    assert (await ask("archive", project_ids=["one"], archived=False))["one"]["ok"]

    gone = await ask("delete", project_ids=["one", "three"])
    assert (gone["one"]["ok"], [one["code"] for one in gone["one"]["blockers"]]) == (False, ["not_archived"])
    assert gone["three"] == {"project_id": "three", "ok": True, "message": None, "blockers": [], "leftovers": []}
    assert set(await listed(client)) == {"one", "two"} and (tmp_path / "three" / "a.txt").exists()
    for wrong in ({}, {"project_ids": []}, {"project_ids": "one"}, {"project_ids": [1]}):
        await ask("delete", 400, **wrong)
        await ask("archive", 400, **wrong)


async def test_a_project_gets_another_name_everywhere_and_keeps_its_id(broker, tmp_path):
    app, client, sched = broker
    shop = Opened(broker, repository(tmp_path / "shop", {"a.txt": "a\n"}))
    await shop.open()
    app.state.studio_store.mutate(lambda state: state["inventory"]["projects"].append(
        {"id": "p1", "kind": "project", "project_id": PID, "name": "Shop"}))
    head = shop.head
    answer = await client.patch(f"/api/live/projects/{PID}", json={"name": "  The new\n shop "})
    assert answer.status_code == 200 and answer.json()["name"] == "The new shop", answer.text
    assert (await listed(client))[PID]["name"] == "The new shop" and sched.get_project(PID)["config"]["name"] == "The new shop"
    assert [one["name"] for one in app.state.studio_store.get_state()["inventory"]["projects"] if one["project_id"] == PID] == ["The new shop"]
    assert shop.head == head
    for name, status in ((" ", 400), ("x" * 121, 400), (None, 400)):
        assert (await client.patch(f"/api/live/projects/{PID}", json={"name": name})).status_code == status
    assert (await client.patch("/api/live/projects/none", json={"name": "x"})).status_code == 404
