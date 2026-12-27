"""Opening a project from one place or several: what is said about a place beforehand, and that looking changes nothing
there. Real repositories on this machine; nothing outside it is contacted."""

from __future__ import annotations

import hashlib
import os
import stat
import subprocess
import time
from pathlib import Path

import pytest

from ma_broker.scheduling import source_places
from ma_core.serve_routes.live_source_imports import _as_activity
from test_project_import import git
from test_source_sync import (  # noqa: F401  (fixtures)
    PID, URL, Places, anyio_backend, broker, open_project, places, start_import,
)

pytestmark = pytest.mark.anyio
ME = ("-c", "user.name=Me", "-c", "user.email=me@example.test")


def fingerprint(folder: Path) -> dict[str, tuple]:
    """Every file, link and folder below it with its mode and content, `.git` with the index and all refs included."""
    seen = {}
    for root, folders, files in os.walk(folder):
        for name in [*folders, *files]:
            path = Path(root, name)
            info = path.lstat()
            what = os.readlink(path) if path.is_symlink() else hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""
            seen[path.relative_to(folder).as_posix()] = (stat.S_IFMT(info.st_mode), stat.S_IMODE(info.st_mode), what)
    return seen


def repository(folder: Path, files: dict[str, str | bytes], branch: str = "main") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", str(folder)], check=True)
    git(folder, "checkout", "-q", "-b", branch)
    write(folder, files)
    commit(folder, "first")
    return folder


def write(folder: Path, files: dict[str, str | bytes]) -> None:
    for name, content in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode())


def commit(folder: Path, message: str) -> str:
    git(folder, "add", "-A")
    git(folder, *ME, "commit", "-q", "-m", message)
    return git(folder, "rev-parse", "HEAD")


async def check(client, *asked, **headers):
    listed = [one if isinstance(one, dict) else {"place": str(one)} for one in asked]
    answer = await client.post(f"{URL}/check", json={"places": listed}, headers=headers)
    assert answer.status_code == 200, answer.text
    return answer.json()["places"]


async def test_an_address_tells_its_branches_and_a_search_asks_the_host_once(broker, places, monkeypatch):
    _, client, _ = broker
    for name in ("feature/pay", "feature/search", "fix/a", "fix/b", "zz"):
        git(places.api.bare, "branch", name, "trunk")
    asked = []
    real = source_places.probe_upstream
    monkeypatch.setattr(source_places, "probe_upstream", lambda url, **more: asked.append(url) or real(url, **more))
    monkeypatch.setattr(source_places, "BRANCHES_SHOWN", 3)
    address = places.api.bare.as_uri()
    (found,) = await check(client, address)
    assert (found["branch"], found["default_branch"], found["branch_count"]) == ("trunk", "trunk", 6)
    assert [one["name"] for one in found["branches"]] == ["trunk", "feature/pay", "feature/search", "fix/a"]
    assert found["branches"][0] == {"name": "trunk", "commit": places.api.head("trunk"), "date": None}

    (found,) = await check(client, {"place": address, "find": "FIX"})
    assert [one["name"] for one in found["branches"]] == ["trunk", "fix/a", "fix/b"] and found["branch_count"] == 2
    (found,) = await check(client, {"place": address, "find": "search", "branch": "zz"})
    assert [one["name"] for one in found["branches"]] == ["zz", "trunk", "feature/search"] and found["branch"] == "zz"
    assert asked == [address]  # the searches read the first answer
    await check(client, address)
    assert len(asked) == 2  # looking again asks again


async def test_a_repository_tells_its_branches_with_the_default_and_the_checked_out_one(broker, tmp_path, monkeypatch):
    _, client, _ = broker
    repo = repository(tmp_path / "shop", {"a.txt": "a"})
    for number in range(5):
        git(repo, "checkout", "-q", "-b", f"old-{number}", "main")
        git(repo, *ME, "commit", "-q", "--allow-empty", "-m", "x", "--date=2020-01-01T00:00:00")
    git(repo, "branch", "work", "old-0")
    git(repo, "checkout", "-q", "work")
    monkeypatch.setattr(source_places, "BRANCHES_SHOWN", 1)
    (found,) = await check(client, {"place": str(repo), "branch": "old-3", "find": "old-1"})
    assert [one["name"] for one in found["branches"]] == ["old-3", "main", "work", "old-1"]
    assert (found["branch"], found["default_branch"], found["checked_out"], found["branch_count"]) == ("old-3", "main", "work", 1)
    assert found["branches"][1]["commit"] == git(repo, "rev-parse", "main") and found["branches"][1]["date"][:2] == "20"
    assert found["uncommitted"] is None
    assert "no branch called gone" in (await check(client, {"place": str(repo), "branch": "gone"}))[0]["error"]


async def test_uncommitted_changes_are_told_and_nothing_in_the_folder_moves(broker, tmp_path):
    _, client, _ = broker
    repo = repository(tmp_path / "shop", {
        "a.txt": "a", "b.txt": "b", "gone.txt": "g", "same.txt": "s", "hidden.txt": "h", ".gitignore": "*.log\n",
        "big.bin": "pointer", ".gitattributes": "*.bin filter=mine\n",
    })
    marker = tmp_path / "ran"
    git(repo, "config", "filter.mine.clean", f"touch {marker.as_posix()} && cat")
    git(repo, "config", "filter.mine.required", "true")
    git(repo, "config", "core.fsmonitor", f"touch {marker.as_posix()}; false")
    git(repo, "update-index", "--assume-unchanged", "hidden.txt")
    write(repo, {"a.txt": "changed", "new.txt": "12345", "dir/more.txt": "1", "left.log": "x", ".env": "TOKEN=1", "hidden.txt": "mine",
                 ".env.example": "TOKEN=", "big.bin": "content", ".git/info/exclude": "private/\n", "private/x": "x"})
    git(repo, "add", "new.txt")
    write(repo, {"new.txt": "123456"})  # partly staged
    (repo / "gone.txt").unlink()
    repository(repo / "inner", {"i.txt": "i"})
    marker.unlink(missing_ok=True)
    later = time.time() + 5  # the index is behind the files: an ordinary `git status` would write it
    os.utime(repo / "same.txt", (later, later))
    before = fingerprint(repo)
    (found,) = await check(client, repo, **{"X-BSwat-Lang": "zh"})
    assert fingerprint(repo) == before and not marker.exists()
    told = found["uncommitted"]
    assert (told["changed"], told["new"], told["deleted"], told["count"]) == (1, 3, 1, 5)
    assert told["bytes"] == len("changed") + 6 + 1 + len("TOKEN=") and told["available"] and told["reason"] is None
    assert set(told["names"]) <= {"a.txt", "new.txt", "dir/more.txt", ".env.example", "gone.txt"} and len(told["names"]) == 5
    assert told["left_out"] == {"keys": [".env"], "key_count": 1, "filtered": ["big.bin"], "filtered_count": 1}

    git(repo, "branch", "other")
    (found,) = await check(client, {"place": str(repo), "branch": "other"})
    assert not found["uncommitted"]["available"] and "These changes are on main" in found["uncommitted"]["reason"]


async def test_changes_in_the_middle_of_a_merge_cannot_come_along(broker, tmp_path):
    _, client, _ = broker
    repo = repository(tmp_path / "shop", {"a.txt": "a\n"})
    git(repo, "checkout", "-q", "-b", "side")
    write(repo, {"a.txt": "side\n"})
    commit(repo, "side")
    git(repo, "checkout", "-q", "main")
    write(repo, {"a.txt": "main\n"})
    commit(repo, "main")
    subprocess.run(["git", "-C", str(repo), *ME, "merge", "side"], capture_output=True, check=False)
    (found,) = await check(client, repo)
    assert not found["uncommitted"]["available"] and "unresolved conflicts (a.txt)" in found["uncommitted"]["reason"]
    write(repo, {"a.txt": "both\n"})
    git(repo, "add", "a.txt")
    (found,) = await check(client, repo)
    assert not found["uncommitted"]["available"] and "unfinished merge" in found["uncommitted"]["reason"]


async def test_the_repositories_inside_a_repository_are_named_with_the_commit_it_records(broker, tmp_path):
    _, client, _ = broker
    outer = repository(tmp_path / "shop", {"a.txt": "a"})
    module = repository(tmp_path / "module", {"m.txt": "m"})
    git(module, "checkout", "-q", "-b", "release")
    write(module, {"m.txt": "released"})
    released = commit(module, "release")
    git(outer, "-c", "protocol.file.allow=always", "submodule", "--quiet", "add", "-b", "release", str(module), "libs/module")
    git(outer, *ME, "commit", "-q", "-m", "module")
    inner = outer / "libs" / "module"
    git(inner, "branch", "main", released + "^")
    git(inner, "checkout", "-q", "--detach")  # as `git submodule update` leaves it
    repository(outer / "tool", {"t.txt": "t"})

    (found,) = await check(client, outer)
    assert [(one["name"], one["branch"], one["recorded"]) for one in found["repositories"]] == [
        ("libs/module", "release", released), ("tool", "main", None)]
    assert found["warnings"] == []  # `repositories` says it; one without files here is warned of (test_source_sync.py)
    job = await open_project(client, [{"place": str(outer)}], name="Outer")
    assert "It has submodules (1: libs/module)" in job["sources"][0]["message"]  # after the opening nothing else says it
    (wrong, right) = await check(
        client, {"place": str(inner), "branch": "main", "recorded": released}, {"place": str(outer / "tool")},
    )
    assert f"records commit {released[:8]} for it, which is not on main. It is on: release." in wrong["warnings"][0]
    assert right["warnings"] == []
    (fits,) = await check(client, {"place": str(inner), "branch": "release", "recorded": released})
    assert fits["warnings"] == []


async def test_one_place_opens_like_several_and_its_files_lie_at_the_top(broker, tmp_path, places):
    _, client, sched = broker
    repo = repository(tmp_path / "work", {"a.txt": "a"})
    git(repo, "checkout", "-q", "-b", "next")
    write(repo, {"b.txt": "b"})
    head = commit(repo, "next")
    git(repo, "checkout", "-q", "main")
    before = fingerprint(repo)

    job = await open_project(client, [{"place": str(repo), "branch": "next"}], name="Local")
    assert (job["status"], job["project_id"], job["sources"][0]["folder"]) == ("DONE", "local", "work"), job
    project = sched.get_project("local")
    assert (project["integration_commit"], project["config"]["git"]["protected_branches"]) == (head, ["next"])
    source = sched.project_source("local")
    assert (source["kind"], source["path"], source["is_git"]) == ("local_dir", str(repo), True)
    assert sched.integration_lag("local", branch="next", source_path=str(repo))["behind"] == 0
    assert fingerprint(repo) == before

    job = await open_project(client, [{"place": places.api.bare.as_uri()}], name="Remote", key="k2")
    assert job["status"] == "DONE", job
    assert sched.project_source("remote") == {"kind": "upstream", "url": places.api.bare.as_uri(), "branch": "trunk"}
    assert sched.upstream_local_commit("remote", "trunk") == places.api.head("trunk") == sched.get_project("remote")["integration_commit"]

    job = await open_project(client, [{"place": str(places.docs)}], name="Files", key="k3")
    source = sched.project_source("files")
    assert job["status"] == "DONE" and not source["is_git"] and source["commit"] == sched.get_project("files")["integration_commit"]
    assert git(sched.config.bare_repos_dir / "files.git", "for-each-ref", "--format=%(refname)", "refs/heads/import") == ""


async def test_a_place_that_is_open_already_is_named_and_opens_again_only_when_meant(broker, places):
    _, client, sched = broker
    sources = [{"place": places.api.bare.as_uri(), "folder": "api"}, {"place": str(places.tools), "folder": "tools"}]
    assert (await open_project(client, sources))["status"] == "DONE"
    tools, api, docs = await check(client, places.tools, places.api.bare.as_uri(), places.docs)
    assert tools["open_in"] == [{"project_id": PID, "name": "Shop", "archived": False, "branch": "main", "folder": "tools"}]
    assert api["open_in"][0]["folder"] == "api" and docs["open_in"] == []
    asked = {"places": [{"place": str(places.tools)}], "project_id": PID}  # for a change of that very project
    assert (await client.post(f"{URL}/check", json=asked)).json()["places"][0]["open_in"] == []

    # The first click, sent again, is not a second project.
    assert (await start_import(client, sources)).json()["job"]["project_id"] == PID
    refused = await start_import(client, [{"place": str(places.tools)}], name="Tools", key="k2")
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "open_already"
    assert [one["project_id"] for one in refused.json()["detail"]["projects"]] == [PID] and "“Shop”" in refused.json()["detail"]["message"]
    meant = await open_project(client, [{"place": str(places.tools)}], name="Tools", key="k3", open_again=True)
    assert meant["project_id"] == "tools"
    assert {one["project_id"] for one in (await check(client, places.tools))[0]["open_in"]} == {PID, "tools"}
    sched.set_project_archived(project_id="tools", archived=True)
    assert [one["archived"] for one in (await check(client, places.tools))[0]["open_in"] if one["project_id"] == "tools"] == [True]


def test_an_opening_tells_from_what_kind_of_place_it_comes():
    def told(*named):
        return _as_activity({"job_id": "j", "asked": "k", "name": "Shop", "project_id": None, "sources": [{"place": one} for one in named]})["from"]

    assert told("https://github.com/a/b") == told("https://github.com/a/b", "https://GitHub.com/a/c") == "github"
    assert (told("https://github.com.example.test/a/b"), told("/home/me/shop"), told(r"D:\shop")) == ("git", "folder", "folder")
    assert told("https://github.com/a/b", "/home/me/shop") is None
