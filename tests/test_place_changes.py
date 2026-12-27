"""Changing the places of an open project (F99): one more, one less, another branch, a folder that moved, and back.
Real repositories; the "remote" is a local bare one."""

from __future__ import annotations

import asyncio
import shutil

import pytest

from helpers import sample_task
from ma_broker.scheduler import BrokerScheduler, StateConflictError
from ma_broker.scheduling.common import PolicyViolationError
from ma_broker.scheduling.source_items import SYNC_REF
from ma_broker.storage import BrokerStorage
from ma_core.config import BrokerConfig
from ma_git import compose
from ma_git.worktree_manager import remove_tree
from test_open_places import commit, fingerprint, repository, write
from test_project_import import git
from test_source_sync import (  # noqa: F401  (fixtures)
    LINES, PID, anyio_backend, bare, bgit, broker, deliver, edit, integration, items, open_project, opened, places, sync, task,
)
from test_task_undo import Shop
from test_uncommitted import PASSES, Opened

pytestmark = pytest.mark.anyio
URL = f"/api/live/projects/{PID}/places"


def files(sched, commit: str | None = None) -> list[str]:
    return bgit(sched, "ls-tree", "-r", "--name-only", commit or integration(sched)).splitlines()


def history(sched, commit: str | None = None) -> list[str]:
    return bgit(sched, "log", "--format=%s", commit or integration(sched)).splitlines()


def alone(sched, folder: str) -> str:
    """The place's own commit, as a delivery would send it."""
    return compose.project(bare(sched), integration(sched), compose.Source(items(sched)[folder]["source_id"], folder))


async def ok(answer) -> dict:
    assert answer.status_code == 200, answer.text
    return answer.json()


async def refused(answer, code: str, *words: str) -> dict:
    assert answer.status_code == 409, answer.text
    detail = answer.json()["detail"]
    assert detail["code"] == code and all(word in detail["message"] for word in words), detail
    return detail


async def pushed(client, **body) -> dict:
    """The result of a push to the address the project came from."""
    await ok(await client.post(f"/api/live/projects/{PID}/upstream/push", json=body))
    for _ in range(500):
        job = (await ok(await client.get(f"/api/live/projects/{PID}/upstream")))["job"]
        if job["status"] != "running":
            return job["result"]
        await asyncio.sleep(0.02)
    raise AssertionError("the push did not end")


def state(sched) -> tuple:
    """Everything a refused or failed change must leave alone."""
    refs = [line for line in bgit(sched, "for-each-ref", "--format=%(refname) %(objectname)").splitlines() if "/compose/" not in line]
    return (sched.get_project(PID)["config"], integration(sched), refs, sched.storage.query_all("SELECT * FROM project_sources"),
            sched.storage.query_all("SELECT * FROM project_source_items ORDER BY source_id"))


# ------------------------------------------------------------------ another branch


async def test_another_branch_of_the_only_place_and_back(broker, tmp_path):
    app, client, sched = broker
    repo = repository(tmp_path / "shop", {"a.txt": "a\n", "b.txt": "b\n"})
    git(repo, "branch", "release")
    write(repo, {"a.txt": "a, mine\n"})
    before = fingerprint(repo)
    shop = Opened(broker, repo)
    await shop.open()
    shop.work({"b.txt": "agents\n"})
    was = state(sched)

    detail = await refused(await client.put(f"{URL}/main", json={"branch": "release"}), "undelivered", "1 file")
    assert detail["places"] == [{"source_id": "main", "folder": None, "files": 1}] and state(sched) == was
    listed = await ok(await client.get(URL))
    assert (listed["places"][0]["undelivered"], listed["blocked"], listed["last_change"]) == (1, None, None)

    answer = await ok(await client.put(f"{URL}/main", json={"branch": "release", "discard": True}))
    assert answer["places"][0]["branch"] == "release" and answer["places"][0]["undelivered"] == 0
    assert "are no longer in the project. Your folder was not touched" in answer["change"]["said"] and answer["last_change"]["can_undo"]
    assert integration(sched) == git(repo, "rev-parse", "release") and shop.has("b.txt") == b"b\n"
    assert bgit(sched, "rev-parse", answer["change"]["kept_ref"]) == was[1]
    assert fingerprint(repo) == before

    shop.work({"new.txt": "n\n"})  # and everything that follows from the source goes there
    git(repo, "stash", "-q")
    git(repo, "checkout", "-q", "release")
    assert (await shop.deliver())["outcome"] == "landed" and git(repo, "show", "release:new.txt") == "n"
    assert sorted(git(repo, "log", "--no-merges", "--format=%s", "release").splitlines()) == ["first", "work"]
    await refused(await client.post(f"{URL}/undo"), "moved_on", answer["change"]["kept_ref"])


async def test_a_change_is_taken_back_with_all_that_belonged_to_it(broker, tmp_path):
    app, client, sched = broker
    repo = repository(tmp_path / "shop", {"a.txt": "a\n"})
    git(repo, "branch", "release")
    shop = Opened(broker, repo)
    await shop.open()
    shop.work({"a.txt": "agents\n"})
    await refused(await client.post(f"{URL}/undo"), "nothing")
    config, head, _, source, rows = state(sched)
    await ok(await client.put(f"{URL}/main", json={"branch": "release", "discard": True}))
    sched.set_default_verification_commands(PID, [])  # set since, and no part of the change
    undone = await ok(await client.post(f"{URL}/undo"))
    now = state(sched)
    assert (now[1], now[3], now[4]) == (head, source, rows) and undone["last_change"] is None
    assert now[0]["git"] == config["git"] and not now[0].get("default_verification_commands")
    assert undone["places"][0]["undelivered"] == 1
    await refused(await client.post(f"{URL}/undo"), "nothing")


async def test_another_branch_at_an_address(broker, places):
    app, client, sched = broker
    address = places.api.bare.as_uri()
    git(places.api.work, "checkout", "-q", "-b", "next")
    places.api.work.joinpath("next.txt").write_text("next\n")
    tip = commit(places.api.work, "next one")
    git(places.api.work, "push", "-q", str(places.api.bare), "next")
    assert (await open_project(client, [{"place": address}]))["status"] == "DONE"
    task(sched, {"given-up.txt": "x\n"})
    waits = await pushed(client)
    answer = await ok(await client.put(f"{URL}/main", json={"branch": "next"}))  # it was delivered: nothing to give up
    assert answer["places"][0]["branch"] == "next" and integration(sched) == tip == bgit(sched, "rev-parse", "refs/heads/next")
    project = sched.get_project(PID)
    assert project["config"]["upstream"] == {"url": address, "branch": "next"} and project["config"]["git"]["protected_branches"][0] == "next"
    assert sched.project_upstream(PID)["local_branch"] == "next"
    await refused(await client.put(f"{URL}/main", json={"branch": "none"}), "place", "no branch called none")
    head = task(sched, {"new.txt": "x\n"})
    assert (await pushed(client))["outcome"] == "rejected"  # what waits on the old result branch is not overwritten
    assert git(places.api.bare, "rev-parse", waits["branch"]) == waits["commit"]
    assert (await pushed(client, branch="bswat/next"))["commit"] == head
    await refused(await client.post(f"{URL}/undo"), "moved_on")
    await ok(await client.put(f"{URL}/main", json={"branch": "next", "discard": True}))
    back = await ok(await client.post(f"{URL}/undo"))
    assert back["places"][0]["branch"] == "next" and integration(sched) == head


# ------------------------------------------------------------------ several places


async def test_a_place_leaves_with_its_work_and_the_others_keep_theirs(broker, places):
    app, client, sched = broker
    await opened(client, places)
    sched.set_default_verification_commands(PID, [{**PASSES[0], "name": "tools", "cwd_relative": "tools"}, {**PASSES[0], "name": "all"}])
    task(sched, {"tools/t.txt": edit(3, "GIVEN UP"), "tools/secret.txt": "GIVEN UP\n"})
    task(sched, {"api/a.txt": edit(5, "agents")})
    api, tools = items(sched)["api"], items(sched)["tools"]
    kept = alone(sched, "api")
    detail = await refused(await client.delete(f"{URL}/{tools['source_id']}"), "undelivered", "2 files")
    assert detail["places"] == [{"source_id": tools["source_id"], "folder": "tools", "files": 2}]

    answer = await ok(await client.delete(f"{URL}/{tools['source_id']}", params={"discard": True}))
    assert files(sched) == ["api/a.txt", "api/app.py", "docs/d.txt"] and "task" in history(sched)
    assert answer["change"]["moved"]["checks_gone"] == ["tools"]
    assert [one["name"] for one in sched.get_project(PID)["config"]["default_verification_commands"]] == ["all"]
    assert [(one["folder"], one["undelivered"]) for one in answer["places"]] == [("api", 1), ("docs", 0)]
    assert alone(sched, "api") == kept and items(sched)["api"] == api  # its work is the very same commit
    assert not bgit(sched, "log", "--format=%H", "-S", "GIVEN UP", integration(sched))
    assert sched._source_work(sched.get_project(PID), items(sched)["api"])["rewritten"] is False

    places.commit("api", "a.txt", edit(20, "theirs"))
    assert (await sync(client))["outcome"] in ("merged", "fast_forward")
    assert "agents" in bgit(sched, "show", f"{integration(sched)}:api/a.txt") and "theirs" in bgit(sched, "show", f"{integration(sched)}:api/a.txt")
    left = await ok(await client.delete(f"{URL}/{items(sched)['docs']['source_id']}"))
    assert files(sched) == ["api/a.txt", "api/app.py"]
    await refused(await client.delete(f"{URL}/{left['places'][0]['source_id']}", params={"discard": True}), "last_one")
    assert (await client.delete(f"{URL}/src-0000000000")).status_code == 404


@pytest.mark.parametrize("change", ["remove", "branch"])
async def test_a_place_that_left_comes_back_with_all_its_work(broker, places, change):
    app, client, sched = broker
    git(places.tools, "branch", "release")
    await opened(client, places)
    sched.set_default_verification_commands(PID, [{**PASSES[0], "name": "tools", "cwd_relative": "tools"}])
    task(sched, {"tools/t.txt": edit(3, "agents"), "api/a.txt": edit(5, "agents")})
    deliver(sched, "api")
    task(sched, {"docs/new.txt": "agents\n"})
    was, own = state(sched), {folder: alone(sched, folder) for folder in items(sched)}
    url = f"{URL}/{items(sched)['tools']['source_id']}"
    await ok(await client.delete(url, params={"discard": True}) if change == "remove"
             else await client.put(url, json={"branch": "release", "discard": True}))
    assert state(sched)[4] != was[4]
    undone = await ok(await client.post(f"{URL}/undo"))
    now = state(sched)
    assert (now[0], now[1]) == (was[0], was[1])
    assert [row for row in now[4] if not row["removed_at"]] == was[4]
    assert {folder: alone(sched, folder) for folder in items(sched)} == own
    assert [(one["folder"], one["undelivered"]) for one in undone["places"]] == [("api", 0), ("tools", 1), ("docs", 1)]
    assert (await sync(client))["outcome"] == "up_to_date"
    # What comes next builds on the sync of before, not on the one that was taken back.
    assert sched._is_ancestor(PID, sched.last_source_sync(PID), integration(sched))
    more = repository(places.tools.parent / "more", {"m.txt": "m\n"})
    await ok(await client.post(URL, json={"place": str(more), "folder": "more"}))
    assert (await sync(client))["outcome"] == "up_to_date"


async def test_given_up_work_never_comes_back_with_a_later_delivery(broker, places):
    """The folder's name is used again: by another branch of the same place, and by another repository."""
    app, client, sched = broker
    git(places.tools, "branch", "release")
    await opened(client, places)
    task(sched, {"tools/t.txt": edit(3, "GIVEN UP")})
    was = items(sched)["tools"]
    git(places.tools, "checkout", "-q", "release")
    tip = places.commit("tools", "r.txt", "release\n")
    answer = await ok(await client.put(f"{URL}/{was['source_id']}", json={"branch": "release", "discard": True}))
    now = items(sched)["tools"]
    assert now["source_id"] != was["source_id"] and (now["branch"], now["taken_commit"], now["position"]) == ("release", tip, was["position"])
    task(sched, {"tools/r.txt": "agents\n"})
    made = alone(sched, "tools")
    assert bgit(sched, "rev-list", "--parents", "-1", made).split() == [made, tip]
    assert "GIVEN UP" not in bgit(sched, "log", "-p", "--format=%s", made) and [one["undelivered"] for one in answer["places"]] == [0, 0, 0]

    await ok(await client.delete(f"{URL}/{now['source_id']}", params={"discard": True}))
    other = repository(places.tools.parent / "other", {"o.txt": "o\n"})
    await ok(await client.post(URL, json={"place": str(other), "folder": "tools"}))
    task(sched, {"tools/o.txt": "agents again\n"})
    made = alone(sched, "tools")
    assert history(sched, made) == ["task", "first"]


async def test_one_more_place_with_its_uncommitted_changes(broker, places, tmp_path):
    app, client, sched = broker
    await opened(client, places)
    task(sched, {"api/a.txt": edit(5, "agents")})
    head = integration(sched)
    web = repository(tmp_path / "Web", {"w.txt": "w\n", "package.json": '{"scripts": {"test": "vitest run"}}'})
    write(web, {"w.txt": "w, mine\n", "n.txt": "n\n"})
    before = fingerprint(web)
    answer = await ok(await client.post(URL, json={"place": str(web), "uncommitted": True}))
    assert fingerprint(web) == before
    assert (answer["suggested_check"]["folder"], answer["suggested_check"]["command"]["cwd_relative"]) == ("Web", "Web")
    assert [(one["folder"], one["undelivered"]) for one in answer["places"]] == [("api", 1), ("tools", 0), ("docs", 0), ("Web", 0)]
    assert bgit(sched, "show", f"{integration(sched)}:Web/w.txt") == "w, mine" and "came along (2)" in answer["change"]["said"]
    assert bgit(sched, "merge-base", head, integration(sched)) == head  # nothing was given up: earlier tasks can be undone as before
    assert bgit(sched, "rev-parse", SYNC_REF) == sched.last_source_sync(PID)
    assert (await sync(client))["outcome"] == "up_to_date"
    commit(web, "the user commits it")
    assert (await sync(client))["outcome"] in ("merged", "fast_forward", "up_to_date")

    was = state(sched)
    await refused(await client.post(URL, json={"place": str(web), "folder": "again"}), "place", "listed twice")
    await refused(await client.post(URL, json={"place": str(repository(tmp_path / "x", {"x": "x"})), "folder": "API"}), "place", "API")
    await refused(await client.post(URL, json={"place": str(tmp_path / "nowhere")}), "place")
    assert state(sched) == was


async def test_words_when_a_place_cannot_be_read_and_about_your_own_changes(broker, places, tmp_path):
    app, client, sched = broker
    write(places.tools, {"t.txt": "mine\n"})
    job = await open_project(client, [{**one, "uncommitted": True} for one in places.sources()])
    assert job["status"] == "DONE", job
    tools, docs = items(sched)["tools"]["source_id"], items(sched)["docs"]["source_id"]
    answer = await ok(await client.delete(f"{URL}/{tools}"))
    assert "are no longer in the project. Your folder was not touched" in answer["change"]["said"]
    assert (places.tools / "t.txt").read_text() == "mine\n"
    task(sched, {"docs/d.txt": None})
    was = state(sched)
    await refused(await client.delete(f"{URL}/{items(sched)['api']['source_id']}"), "undelivered", "cannot be told")
    await refused(await client.delete(f"{URL}/{items(sched)['api']['source_id']}", params={"discard": True}), "place", "has been removed")
    assert state(sched) == was
    await ok(await client.delete(f"{URL}/{docs}", params={"discard": True}))
    assert set(items(sched)) == {"api"}


async def test_a_folder_that_is_gone_refuses_a_second_place_in_words(broker, tmp_path):
    app, client, sched = broker
    repo = repository(tmp_path / "shop", {"a.txt": "a\n"})
    await Opened(broker, repo).open()
    assert remove_tree(repo)
    was = state(sched)
    assert (await refused(await client.post(URL, json={"place": str(repository(tmp_path / "w", {"w": "w"}))}), "failed"))["message"]
    assert state(sched) == was and not sched._syncing()


async def test_a_delivered_place_stays_delivered_when_another_one_leaves(broker, places):
    app, client, sched = broker
    await opened(client, places)
    task(sched, {"api/a.txt": edit(5, "agents")})
    sent = deliver(sched, "api")
    task(sched, {"api/more.txt": "more\n"})
    answer = await ok(await client.delete(f"{URL}/{items(sched)['tools']['source_id']}"))
    assert [(one["folder"], one["undelivered"]) for one in answer["places"]] == [("api", 1), ("docs", 0)]
    assert bgit(sched, "merge-base", sent, alone(sched, "api")) == sent


# ------------------------------------------------------------------ one place becomes several


@pytest.mark.parametrize("kind", ["git_dir", "git_url", "folder"])
async def test_the_only_place_gets_a_second_one(broker, places, tmp_path, kind):
    app, client, sched = broker
    first = {"git_dir": str(places.tools), "git_url": places.api.bare.as_uri(), "folder": str(places.docs)}[kind]
    name = {"git_dir": "tools", "git_url": "a", "folder": "docs"}[kind]
    file = {"git_dir": "t.txt", "git_url": "a.txt", "folder": "d.txt"}[kind]
    assert (await open_project(client, [{"place": first}]))["status"] == "DONE"
    sched.set_default_verification_commands(PID, [{**PASSES[0], "name": "t"}, {**PASSES[0], "name": "u", "cwd_relative": "sub"}])
    sched.set_protected_paths(PID, ["secrets/**"])
    app.state.studio_store.mutate(lambda state: state["inventory"]["projects"].append(
        {"id": "p1", "kind": "project", "project_id": PID, "name": "Shop", "path": "" if kind == "git_url" else first, "protected_branches": ["x"]}))
    task(sched, {"agents.txt": "agents\n"})
    before = state(sched)
    web = repository(tmp_path / "web", {"w.txt": "w\n"})
    answer = await ok(await client.post(URL, json={"place": str(web), "folder": "web", "first_folder": name}))
    assert {*files(sched)} - {"a/app.py"} == {f"{name}/{file}", f"{name}/agents.txt", "web/w.txt"}
    assert [(one["folder"], one["kind"], one["undelivered"]) for one in answer["places"]] == [(name, kind, 1), ("web", "git_dir", 0)]
    config = sched.get_project(PID)["config"]
    assert [one["cwd_relative"] for one in config["default_verification_commands"]] == [name, f"{name}/sub"]
    assert config["guardrails"]["protected_paths"] == [f"{name}/secrets/**"] and "upstream" not in config
    assert answer["change"]["moved"] == {"folder": name, "checks": ["t", "u"], "paths": [f"{name}/secrets/**"]}
    (card,) = [one for one in app.state.studio_store.get_state()["inventory"]["projects"] if one.get("project_id") == PID]
    assert (card["path"], card["protected_branches"]) == ("", ["main"])
    work = sched._source_work(sched.get_project(PID), items(sched)[name])
    assert work["commit"] == before[1] and not work["rewritten"] and not work["unchanged"]  # the agents' commit itself is delivered
    assert (await sync(client))["outcome"] == "up_to_date"

    back = await ok(await client.post(f"{URL}/undo"))
    now = state(sched)
    assert now[0] == before[0] and (now[1], now[3]) == (before[1], before[3]) and back["places"][0]["source_id"] == "main"
    assert not sched.source_items(PID)


# ------------------------------------------------------------------ the same code elsewhere


async def test_a_folder_that_moved_is_found_again(broker, places, tmp_path):
    app, client, sched = broker
    repo = repository(tmp_path / "old", {"a.txt": "a\n"})
    write(repo, {"a.txt": "a, mine\n"})
    shop = Opened(broker, repo)
    await shop.open()
    app.state.studio_store.mutate(lambda state: state["inventory"]["projects"].append(
        {"id": "p1", "kind": "project", "project_id": PID, "name": "Shop", "path": str(repo)}))
    head = shop.work({"b.txt": "agents\n"})
    new = tmp_path / "new"
    shutil.move(repo, new)
    assert (await ok(await client.get(URL)))["places"][0]["missing"]
    other = repository(tmp_path / "other", {"a.txt": "a\n", "z.txt": "z\n"})
    await refused(await client.put(f"{URL}/main", json={"place": str(other)}), "other_code")
    await refused(await client.put(f"{URL}/main", json={"place": places.api.bare.as_uri()}), "other_kind")
    await refused(await client.put(f"{URL}/main", json={"place": str(places.docs)}), "other_kind")
    answer = await ok(await client.put(f"{URL}/main", json={"place": str(new)}))
    assert (answer["places"][0]["path"], answer["places"][0]["missing"], answer["places"][0]["undelivered"]) == (str(new), False, 1)
    assert integration(sched) == head
    (card,) = [one for one in app.state.studio_store.get_state()["inventory"]["projects"] if one.get("project_id") == PID]
    assert card["path"] == str(new)
    assert (await client.put(f"{URL}/main", json={"place": str(new), "branch": "main"})).status_code == 400


async def test_only_what_fetches_is_an_activity(broker, places, tmp_path):
    app, client, sched = broker

    async def listed():
        found = (await ok(await client.get("/api/live/activities")))["activities"]
        return [one["state"] for one in found if one["id"] == f"places:{PID}"]

    assert (await open_project(client, [{"place": str(places.tools)}]))["status"] == "DONE"
    await refused(await client.put(f"{URL}/main", json={"branch": "none"}), "place")
    await refused(await client.put(f"{URL}/main", json={"place": str(places.docs)}), "other_kind")
    await refused(await client.post(URL, json={"place": str(tmp_path / "nowhere")}), "place")
    assert await listed() == []
    git(places.tools, "branch", "release")
    await ok(await client.put(f"{URL}/main", json={"branch": "release"}))
    assert await listed() == ["done"]


async def test_what_waits_at_the_first_place_is_not_delivered_twice(broker, places, tmp_path):
    app, client, sched = broker
    assert (await open_project(client, [{"place": places.api.bare.as_uri()}]))["status"] == "DONE"
    sent = task(sched, {"a.txt": edit(5, "agents")})
    assert (await pushed(client))["outcome"] == "pushed"
    task(sched, {"more.txt": "more\n"})
    web = repository(tmp_path / "web", {"w.txt": "w\n"})
    answer = await ok(await client.post(URL, json={"place": str(web), "first_folder": "api"}))
    assert items(sched)["api"]["delivered_commit"] == sent
    assert [(one["folder"], one["undelivered"]) for one in answer["places"]] == [("api", 1), ("web", 0)]
    assert not sched._source_work(sched.get_project(PID), items(sched)["api"])["rewritten"]
    assert (await sync(client))["outcome"] == "up_to_date"
    places.commit("api", "a.txt", edit(20, "theirs"))
    assert (await sync(client))["outcome"] in ("merged", "fast_forward")


async def test_a_plain_folder_and_an_address_that_moved_in_a_project_of_several(broker, places, tmp_path):
    app, client, sched = broker
    await opened(client, places)
    docs, api = items(sched)["docs"], items(sched)["api"]
    head = integration(sched)
    moved = tmp_path / "docs moved"
    shutil.move(places.docs, moved)
    await ok(await client.put(f"{URL}/{docs['source_id']}", json={"place": str(moved)}))
    assert items(sched)["docs"] == {**docs, "path": str(moved)} and integration(sched) == head
    (moved / "d.txt").write_text("other\n")
    again = tmp_path / "docs again"
    shutil.move(moved, again)
    await refused(await client.put(f"{URL}/{docs['source_id']}", json={"place": str(again)}), "other_files")
    mirror = tmp_path / "mirror.git"
    shutil.copytree(places.api.bare, mirror)
    await ok(await client.put(f"{URL}/{api['source_id']}", json={"place": mirror.as_uri()}))
    assert items(sched)["api"] == {**api, "url": mirror.as_uri()}
    await refused(await client.put(f"{URL}/{api['source_id']}", json={"place": str(places.tools)}), "other_kind")


# ------------------------------------------------------------------ not while anything is at work, and all or nothing


async def test_nothing_changes_while_work_goes_on_or_when_a_step_fails(broker, places, tmp_path, monkeypatch):
    app, client, sched = broker
    await opened(client, places)
    task(sched, {"api/a.txt": edit(5, "agents")})
    tools = items(sched)["tools"]["source_id"]
    url = f"{URL}/{tools}"
    was = state(sched)
    sched.create_or_update_run(project_id=PID, run_id="r-1", goal="work")
    await refused(await client.delete(url), "busy", "not finished")
    assert (await ok(await client.get(URL)))["blocked"]["code"] == "busy"
    with sched.storage.transaction() as conn:
        conn.execute("UPDATE runs SET status = 'COMPLETED'")
    sched._syncing().add(PID)
    await refused(await client.delete(url), "busy")
    sched._syncing().discard(PID)
    assert state(sched) == was

    with monkeypatch.context() as patch:  # the code moved while the places were put together
        real = sched._make_places

        def slow(*args):
            made = real(*args)
            sched.fast_forward_integration(PID, bgit(sched, "commit-tree", f"{was[1]}^{{tree}}", "-p", was[1], "-m", "meanwhile"), "operator")
            return made

        patch.setattr(sched, "_make_places", slow)
        await refused(await client.delete(url), "moved")
    head = integration(sched)
    assert history(sched)[0] == "meanwhile" and set(items(sched)) == {"api", "tools", "docs"}
    with monkeypatch.context() as patch:  # the last step fails: the branch goes back
        patch.setattr(sched, "_change_record", lambda *args: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            await client.delete(url)
    assert integration(sched) == head and set(items(sched)) == {"api", "tools", "docs"}
    assert not sched._syncing()


# ------------------------------------------------------------------ what is older than the change


@pytest.fixture
def older(tmp_path):
    """A project from the folder `mine`, whose first run merged a task, explored, undid a task and gave one up."""
    storage = BrokerStorage(tmp_path / "b" / "broker.db")
    shop = Shop(tmp_path, BrokerScheduler(storage, BrokerConfig(data_dir=tmp_path / "b")))
    mine = tmp_path / "mine"
    git(tmp_path, "clone", "-q", "-b", "main", str(shop.bare), str(mine))
    git(mine, "checkout", "-q", "-b", "release")
    write(mine, {"release.txt": "r\n"})
    shop.release, shop.first = commit(mine, "release"), git(mine, "rev-parse", "main")
    with storage.transaction() as conn:
        conn.execute('INSERT OR REPLACE INTO project_sources (project_id, kind, path, is_git, "commit", recorded_at)'
                     " VALUES (?, 'local_dir', ?, 1, ?, '2026')", (PID, str(mine), shop.first))
    shop.plan("one", {**sample_task(project_id=PID, run_id="r1", task_id="look", title="Look"), "explore": True}, "two", "three")
    lines = {"one": 3, "look": 8, "two": 13, "three": 23}
    for _ in range(4):
        claim = shop.claim()
        name = claim["task_spec"]["task_id"]
        shop.work(claim, {lines[name]: f"from {name}"}, accept=name in ("one", "two"))
    shop.sched.accept_and_merge_task(project_id=PID, task_id="look")
    shop.undo("two", unchecked=True)
    shop.sched.cancel_task(project_id=PID, task_id="three")
    assert shop.sched.get_run("r1")["status"] == "COMPLETED"
    yield shop
    storage.close()


async def test_no_older_run_task_or_exploration_brings_back_what_was_given_up(older):
    sched = older.sched
    change = {"change": "branch", "source_id": "main", "branch": "release", "discard": True}
    explore = {**sample_task(project_id=PID, run_id="r2", task_id="go-on", title="Go on"), "base_from_task": "look"}

    def commit_of_the_run():
        with sched.storage.transaction() as conn:
            return sched.pull_request_commit(conn, "r1")

    assert sched.latest_delivered_run(PID) == "r1" and commit_of_the_run()
    await sched.change_places(PID, change)
    assert older.head() == older.release

    assert sched.latest_delivered_run(PID) is None
    with pytest.raises(StateConflictError, match="no longer has"):
        commit_of_the_run()
    with pytest.raises(StateConflictError, match="no longer has"):
        older.undo("two", restore=True)
    with pytest.raises(PolicyViolationError, match="can no longer be continued"):
        older.plan(explore, run="r2")
    with pytest.raises(StateConflictError, match="no longer has"):
        sched.retry_failed_task(project_id=PID, task_id="three", resume_from_attempt=1)
    sched.retry_failed_task(project_id=PID, task_id="three")
    claim = older.claim()
    spec = claim["task_spec"]
    assert spec["base_commit"] == older.release and "resume_from_branch" not in spec["context_pack"]
    assert "changed the project's branch or places" in str(spec["context_pack"])
    older.work(claim, {23: "from three"})
    assert older.lines() == ["from three"] and git(older.bare, "show", "agent/integration:release.txt") == "r"


async def test_nothing_older_is_gone_on_with_or_merged(older):
    sched = older.sched
    await sched.change_places(PID, {"change": "branch", "source_id": "main", "branch": "release", "discard": True})
    with pytest.raises(PolicyViolationError, match="can no longer be continued"):
        sched.continue_task_session(project_id=PID, task_id="look", message="go on")
    with sched.storage.transaction() as conn:  # one that was left to be reviewed, however that came about
        conn.execute("UPDATE tasks SET status = 'IN_REVIEW' WHERE task_id = 'three'")
    with pytest.raises(StateConflictError, match="no longer has"):
        older.accept("three")
    assert older.head() == older.release
    with sched.storage.transaction() as conn:
        conn.execute("UPDATE tasks SET status = 'CANCELLED' WHERE task_id = 'three'")
    again = sched.continue_task_session(project_id=PID, task_id="three", message="and the last line")
    assert again["resumed_branch"] is None
    claim = older.claim()
    assert claim["task_spec"]["base_commit"] == older.release and "resume_from_branch" not in claim["task_spec"]["context_pack"]


async def test_everything_older_goes_on_when_the_change_is_taken_back(older):
    sched = older.sched
    head = older.head()
    await sched.change_places(PID, {"change": "branch", "source_id": "main", "branch": "release", "discard": True})
    sched.undo_places_change(PID)
    assert older.head() == head and sched.latest_delivered_run(PID) == "r1"
    assert older.undo("two", restore=True)["status"] and older.lines() == ["from one", "from two"]
    sched.retry_failed_task(project_id=PID, task_id="three", resume_from_attempt=1)
    assert older.claim()["task_spec"]["context_pack"]["resume_from_branch"]
