"""Changes nobody has committed yet come along when a project is opened, and results go back into the folder that still
has them. The folders are real; what BrainSwat may not touch is compared byte for byte (`fingerprint`)."""

from __future__ import annotations

import asyncio
import os
import subprocess
import time

import pytest

from ma_broker.scheduling import source_places
from ma_git import compose
from test_open_places import ME, commit, fingerprint, repository, write
from test_project_import import git
from test_source_sync import anyio_backend, broker, open_project, places  # noqa: F401  (fixtures)

pytestmark = pytest.mark.anyio
PASSES = [{"name": "ok", "cmd": 'python -c "pass"', "required": True, "timeout_sec": 60}]
PID = "shop"


def shown(repo, *args) -> bytes:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True).stdout


class Opened:
    """The project `shop`, opened from one folder with its uncommitted changes."""

    def __init__(self, broker, folder) -> None:
        _, self.client, self.sched = broker
        self.folder, self.bare = folder, self.sched.config.bare_repos_dir / f"{PID}.git"

    async def open(self, **source) -> dict:
        job = await open_project(self.client, [{"place": str(self.folder), "uncommitted": True, **source}])
        self.sched.get_project(PID) and self.sched.set_default_verification_commands(PID, PASSES)
        return job

    @property
    def head(self) -> str:
        return self.sched.get_project(PID)["integration_commit"]

    def has(self, name: str) -> bytes:
        return shown(self.bare, "show", f"{self.head}:{name}")

    def work(self, changes: dict[str, str | None]) -> str:
        """An accepted task's commit."""
        tree = self.bare.with_suffix(".work")
        if not tree.exists():
            git(self.bare, "worktree", "add", "-q", "--detach", str(tree), self.head)
        git(tree, "checkout", "-q", "--detach", self.head)
        for name, content in changes.items():
            if content is None:
                (tree / name).unlink()
            else:
                write(tree, {name: content})
        made = commit(tree, "work\n\nBrainSwat-Task: t-1")
        self.sched.fast_forward_integration(PID, made, "operator")
        return made

    async def get(self, path: str) -> dict:
        answer = await self.client.get(f"/api/live/projects/{PID}/{path}")
        assert answer.status_code == 200, answer.text
        return answer.json()

    async def deliver(self) -> dict:
        started = await self.client.post(f"/api/live/projects/{PID}/integration/land-main")
        assert started.status_code == 200, started.text
        for _ in range(3000):
            job = (await self.get("integration/land-main"))["job"]
            if job["status"] == "done":
                return job["result"]
            await asyncio.sleep(0.02)
        raise AssertionError("the delivery did not end")


BEFORE = {
    "a.txt": "a\n", "staged.txt": "s\n", "partly.txt": "1\n2\n3\n", "gone.txt": "g\n", "old name.txt": "same content here\n" * 5,
    "run.sh": "echo\n", "crlf.txt": "one\r\ntwo\r\n", ".gitignore": "*.log\n", "still.txt": "still\n", "dir/as-dir.txt": "d\n",
}


@pytest.fixture
def dirty(tmp_path):
    """A repository with every kind of change there is."""
    repo = repository(tmp_path / "shop", BEFORE)
    git(repo, "config", "core.autocrlf", "false")
    write(repo, {"a.txt": "a, changed\n", "staged.txt": "s, staged\n", "partly.txt": "1 staged\n2\n3\n"})
    git(repo, "add", "staged.txt", "partly.txt")
    write(repo, {"partly.txt": "1 staged\n2\n3 not staged\n", "new é.txt": "new\n", "build.log": "ignored\n", ".git/info/exclude": "mine/\n",
                 "mine/x": "ignored too\n", "crlf.txt": "one\r\ntwo, changed\r\n", "big.bin": os.urandom(3_000_000)})
    (repo / "gone.txt").unlink()
    git(repo, "mv", "old name.txt", "new name.txt")
    (repo / "dir" / "as-dir.txt").unlink()
    (repo / "dir").rmdir()
    write(repo, {"dir": "now a file\n"})
    if os.name != "nt":
        (repo / "run.sh").chmod(0o755)
        (repo / "link").symlink_to("a.txt")
    return repo


async def test_everything_comes_along_as_one_commit_and_the_folder_stays_as_it_was(broker, dirty):
    git(dirty, "config", "user.name", "Me")
    git(dirty, "config", "user.email", "me@example.test")
    git(dirty, "config", "core.safecrlf", "true")
    head = git(dirty, "rev-parse", "HEAD")
    later = time.time() + 5
    os.utime(dirty / "still.txt", (later, later))
    before = fingerprint(dirty)
    shop = Opened(broker, dirty)
    job = await shop.open()
    assert job["status"] == "DONE" and "came along (" in job["sources"][0]["message"], job
    assert fingerprint(dirty) == before

    assert git(shop.bare, "rev-parse", f"{shop.head}^") == head and git(shop.bare, "show", "-s", "--format=%an <%ae>", shop.head) == "Me <me@example.test>"
    names = shown(shop.bare, "ls-tree", "-r", "-z", "--name-only", shop.head).decode().strip("\0").split("\0")
    linked = ["link"] if os.name != "nt" else []
    assert sorted(names) == sorted([".gitignore", "a.txt", "big.bin", "crlf.txt", "dir", "new name.txt", "new é.txt", "partly.txt", "run.sh",
                                    "staged.txt", "still.txt", *linked])
    for name in names:
        if name not in linked:
            assert shop.has(name) == (dirty / name).read_bytes(), name
    if os.name != "nt":
        assert git(shop.bare, "ls-tree", shop.head, "run.sh", "link").split()[::4] == ["120000", "100755"]
    # Only the user's own changes: nothing to deliver, and they are told apart.
    assert (await shop.get("sync"))["ahead"] == 0
    batch = await shop.get("integration/diff")
    assert batch["tasks"] == [] and "a.txt" in batch["yours"] and "still.txt" not in batch["yours"]


async def test_line_endings_are_taken_as_a_commit_there_would_take_them(broker, tmp_path):
    repo = repository(tmp_path / "shop", {"a.txt": "one\ntwo\n"})
    git(repo, "config", "core.autocrlf", "true")
    git(repo, "config", "core.safecrlf", "true")
    write(repo, {"a.txt": "one\r\ntwo\r\nthree\r\n"})
    before = fingerprint(repo)
    shop = Opened(broker, repo)
    assert (await shop.open())["status"] == "DONE"
    assert shop.has("a.txt") == b"one\ntwo\nthree\n" and fingerprint(repo) == before
    shop.work({"a.txt": "zero\none\ntwo\nthree\n"})
    assert (await shop.deliver())["outcome"] == "landed"
    assert (repo / "a.txt").read_bytes() == b"zero\r\none\r\ntwo\r\nthree\r\n" and git(repo, "status", "--porcelain") == ""


async def test_what_cannot_be_taken_stays_and_is_said(broker, tmp_path):
    repo = repository(tmp_path / "shop", {"a.txt": "a", "big.bin": "p", ".gitattributes": "*.bin filter=mine\n", "hidden.txt": "h"})
    marker = tmp_path / "ran"
    git(repo, "config", "filter.mine.clean", f"touch {marker.as_posix()} && cat")
    git(repo, "config", "filter.mine.required", "true")
    git(repo, "config", "core.hooksPath", str(tmp_path / "hooks"))
    write(tmp_path / "hooks", {"post-index-change": f"#!/bin/sh\ntouch {marker.as_posix()}\n"})
    (tmp_path / "hooks" / "post-index-change").chmod(0o755)
    git(repo, "update-index", "--assume-unchanged", "hidden.txt")
    module = repository(tmp_path / "module", {"m.txt": "m"})
    git(repo, "-c", "protocol.file.allow=always", "submodule", "--quiet", "add", str(module), "module")
    git(repo, *ME, "commit", "-q", "-m", "module")
    write(repo, {"a.txt": "b", "big.bin": "content", ".env": "TOKEN=1", "hidden.txt": "mine", "module/m.txt": "changed"})
    repository(repo / "inner", {"i.txt": "i"})
    marker.unlink(missing_ok=True)
    before = fingerprint(repo)
    shop = Opened(broker, repo)
    job = await shop.open()
    assert job["status"] == "DONE" and "stay where they are: .env, big.bin" in job["sources"][0]["message"], job
    assert fingerprint(repo) == before and not marker.exists()
    assert git(shop.bare, "diff-tree", "-r", "--name-only", f"{shop.head}^", shop.head) == "a.txt"


async def test_a_folder_that_moves_while_it_is_read_opens_nothing(broker, tmp_path, monkeypatch):
    repo = repository(tmp_path / "shop", {"a.txt": "a"})
    write(repo, {"a.txt": "b"})
    real = source_places.take

    def take(*args):
        commit(repo, "meanwhile")
        return real(*args)

    monkeypatch.setattr(source_places, "take", take)
    shop = Opened(broker, repo)
    job = await shop.open()
    assert job["status"] == "FAILED" and "changed while it was read" in job["message"], job
    assert shop.sched.get_project(PID) is None and not shop.bare.exists()


async def test_without_the_question_they_stay_out(broker, dirty):
    shop = Opened(broker, dirty)
    assert (await shop.open(uncommitted=False))["status"] == "DONE"
    assert shop.head == git(dirty, "rev-parse", "HEAD")


# ---------------------------------------------------------------- and back


async def test_a_result_goes_back_into_the_folder_that_still_has_the_changes(broker, dirty):
    shop = Opened(broker, dirty)
    await shop.open()
    shop.work({"a.txt": "a, changed, and more\n", "crlf.txt": "one\r\ntwo, changed\r\nthree\r\n", "agent.txt": "new\n", "still.txt": "moved\n"})
    batch = await shop.get("integration/diff")
    assert {"a.txt", "crlf.txt"} <= set(batch["yours"]) and "agent.txt" not in batch["yours"]
    assert sorted(batch["tasks"][0]["files"]) == ["a.txt", "agent.txt", "crlf.txt", "still.txt"]
    ignored = {name: (dirty / name).read_bytes() for name in ("build.log", "mine/x")}
    kept = {name: (dirty / name).stat().st_mtime_ns for name in ("staged.txt", "partly.txt", "big.bin", "new é.txt", "new name.txt")}

    result = await shop.deliver()
    assert result["outcome"] == "landed", result
    assert git(dirty, "rev-parse", "main") == result["main_commit"] and git(dirty, "symbolic-ref", "HEAD") == "refs/heads/main"
    assert git(dirty, "status", "--porcelain") == ""  # all of it is committed now, theirs and the agents'
    assert (dirty / "a.txt").read_text() == "a, changed, and more\n" and (dirty / "crlf.txt").read_bytes().endswith(b"three\r\n")
    assert {name: (dirty / name).read_bytes() for name in ignored} == ignored
    assert {name: (dirty / name).stat().st_mtime_ns for name in kept} == kept  # not even written again
    log = git(dirty, "log", "--format=%s", "--first-parent", "main^2").splitlines()
    assert log == ["work", "Changes that were not committed when BrainSwat opened the project", "first"]
    # `partly.txt` was staged in a version that is nowhere else: it is kept.
    assert shown(dirty, "show", f"{result['kept_staged']}:partly.txt") == b"1 staged\n2\n3\n"
    assert (await shop.get("sync"))["ahead"] == 0 and (await shop.get("integration/diff"))["files"] == []


async def test_files_edited_since_are_left_alone_where_that_is_safe(broker, tmp_path):
    repo = repository(tmp_path / "shop", {"a.txt": "a\n", "b.txt": "b\n", "c.txt": "c\n"})
    write(repo, {"a.txt": "a2\n", "b.txt": "b2\n", "n.txt": "n\n"})
    shop = Opened(broker, repo)
    await shop.open()
    shop.work({"a.txt": "a3\n"})
    write(repo, {"b.txt": "b3\n", "c.txt": "c3\n", "later.txt": "x\n"})
    result = await shop.deliver()
    assert result["outcome"] == "landed", result
    assert (repo / "a.txt").read_text() == "a3\n" and shown(repo, "show", "main:b.txt") == b"b2\n"
    assert shown(repo, "status", "--porcelain").decode().splitlines() == [" M b.txt", " M c.txt", "?? later.txt"]
    assert ((repo / "b.txt").read_text(), (repo / "c.txt").read_text()) == ("b3\n", "c3\n")


@pytest.mark.parametrize("theirs, agents, named", [
    ({"a.txt": "a4\n"}, {"a.txt": "a3\n"}, "a.txt"),  # both went on with the same file
    ({"c.txt": "c3\n"}, {"c.txt": "agents\n"}, "c.txt"),  # one that had not been changed
    ({"fresh.txt": "mine\n"}, {"fresh.txt": "agents\n"}, "fresh.txt"),  # a new file of the same name
    ({"out.log": "mine\n"}, {"out.log": "agents\n"}, "out.log"),  # an ignored one, which `git merge` would overwrite
    ({"c.txt": "c3\n"}, {"c.txt": None}, "c.txt"),
])
async def test_files_edited_since_that_a_result_would_overwrite_stop_it_before_anything_is_written(broker, tmp_path, theirs, agents, named):
    repo = repository(tmp_path / "shop", {"a.txt": "a\n", "c.txt": "c\n", ".gitignore": "*.log\n"})
    write(repo, {"a.txt": "a2\n", "n.txt": "n\n"})
    shop = Opened(broker, repo)
    await shop.open()
    if "out.log" in agents:
        shop.work({".gitignore": "nothing\n"})
    shop.work(agents)
    write(repo, theirs)
    before = fingerprint(repo)
    result = await shop.deliver()
    assert result["outcome"] == "refused" and f"overwrite them: {named}." in result["message"], result
    assert fingerprint(repo) == before


async def test_the_users_own_commit_of_the_same_changes_is_no_conflict(broker, tmp_path):
    repo = repository(tmp_path / "shop", {"a.txt": "".join(f"{n}\n" for n in range(30))})
    text = (repo / "a.txt").read_text()
    write(repo, {"a.txt": text.replace("3\n", "three\n", 1), "n.txt": "n\n"})
    shop = Opened(broker, repo)
    await shop.open()
    shop.work({"a.txt": (repo / "a.txt").read_text().replace("25\n", "agents\n")})
    commit(repo, "my own commit")
    assert (await shop.get("sync"))["behind"] == 1
    synced = await shop.client.post(f"/api/live/projects/{PID}/sync")
    assert synced.json()["outcome"] == "merged", synced.text
    assert (await shop.deliver())["outcome"] == "landed"
    assert "three" in (repo / "a.txt").read_text() and "agents" in (repo / "a.txt").read_text() and git(repo, "status", "--porcelain") == ""


async def test_a_branch_that_is_not_checked_out_is_delivered_to_without_touching_the_files(broker, tmp_path):
    repo = repository(tmp_path / "shop", {"a.txt": "a\n"})
    git(repo, "branch", "next")
    write(repo, {"a.txt": "mine\n"})
    shop = Opened(broker, repo)
    job = await shop.open(branch="next")
    assert job["status"] == "FAILED" and "you chose another branch" in job["message"]
    job = await open_project(shop.client, [{"place": str(repo), "branch": "next"}], key="k2")
    assert job["status"] == "DONE"
    shop.sched.set_default_verification_commands(PID, PASSES)
    shop.work({"a.txt": "agents\n"})
    result = await shop.deliver()
    assert result["outcome"] == "landed", result
    assert shown(repo, "show", "next:a.txt") == b"agents\n" and (repo / "a.txt").read_text() == "mine\n"


async def test_in_a_project_of_several_places_each_ones_changes_are_a_commit_on_its_own_history(broker, places):
    _, client, sched = broker
    write(places.tools, {"t.txt": "mine\n", "n.txt": "n\n"})
    before = fingerprint(places.tools)
    sources = places.sources()
    sources[1]["uncommitted"] = True
    assert (await open_project(client, sources))["status"] == "DONE"
    assert fingerprint(places.tools) == before
    sched.set_default_verification_commands(PID, PASSES)
    shop = Opened(broker, places.tools)
    item = {one["folder"]: one for one in sched.source_items(PID)}["tools"]
    head = git(places.tools, "rev-parse", "HEAD")
    assert item["taken_commit"] == head and shop.has("tools/t.txt") == b"mine\n"
    own = compose.project(shop.bare, shop.head, compose.Source(item["source_id"], "tools"))
    assert git(shop.bare, "rev-parse", f"{own}^") == head and shown(shop.bare, "show", f"{own}:n.txt") == b"n\n"

    plan = await shop.get("delivery")  # nothing but their own changes
    assert plan["reason_code"] == "nothing" and {one["folder"]: one["kind"] for one in plan["details"]["items"]}["tools"] == "unchanged"
    shop.work({"tools/t.txt": "mine\nagents\n"})
    tools = {one["folder"]: one for one in (await shop.get("delivery"))["details"]["items"]}["tools"]
    assert (tools["kind"], tools["files"], tools["yours"], tools["commits"]) == ("branch", 2, 2, 2)
    assert (await shop.get("integration/diff"))["yours"] == ["tools/n.txt", "tools/t.txt"]

    # New code there does not take them back out.
    git(places.tools, "stash", "-q", "-u")
    write(places.tools, {"more.txt": "m\n"})
    commit(places.tools, "more")
    synced = await client.post(f"/api/live/projects/{PID}/sync")
    assert synced.json()["outcome"] in ("merged", "synced"), synced.text
    assert shop.has("tools/t.txt") == b"mine\nagents\n" and shop.has("tools/more.txt") == b"m\n" and shop.has("tools/n.txt") == b"n\n"
