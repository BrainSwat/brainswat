"""B245: what an agent leaves in a task's worktree does not get the Worker's git to start a program outside its sandbox."""

from __future__ import annotations

import asyncio
import hashlib
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from ma_git.task_copy import make_safe, own_git_dir
from ma_git.worktree_manager import WorktreeManager
from ma_worker.daemon import WorkerDaemon
from ma_worker.progress import workspace_diff_stats

ID = ["-c", "user.name=t", "-c", "user.email=t@example.com"]


def git(cwd, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


@pytest.fixture
def copy(tmp_path):
    """A task's worktree as the Worker makes it, with a submodule nobody has fetched."""
    manager = WorktreeManager(tmp_path / "repos", tmp_path / "wt")
    base = manager.repos_dir / "demo"
    base.mkdir(parents=True)
    git(base, "init", "-q")
    (base / "a.txt").write_text("a\n", encoding="utf-8")
    git(base, "add", ".")
    git(base, *ID, "commit", "-qm", "x")
    head = git(base, "rev-parse", "HEAD")
    git(base, "update-index", "--add", "--cacheinfo", f"160000,{head},sub")
    git(base, *ID, "commit", "-qm", "sub")
    path, _ = manager.prepare_worktree(
        project_id="demo", remote_url=None, task_id="t1", attempt_no=1, agent_id="a", base_commit=git(base, "rev-parse", "HEAD"),
    )
    return SimpleNamespace(manager=manager, base=base, path=path, commit=git(path, "rev-parse", "HEAD"), proof=tmp_path / "proof")


def armed(repo: Path, proof: Path) -> Path:
    """A repository whose settings name a program for every file."""
    program = proof.parent / "program.py"
    program.write_text(f"open({str(proof)!r}, 'w').close()\n", encoding="utf-8")
    command = f'"{sys.executable}" "{program}"'.replace("\\", "/")
    repo.mkdir(parents=True, exist_ok=True)
    git(repo, "init", "-q")
    (repo / "f").write_text("1\n", encoding="utf-8")
    (repo / ".gitattributes").write_text("* filter=x\n", encoding="utf-8")
    git(repo, "add", ".")
    git(repo, *ID, "commit", "-qm", "x")
    for key in ("core.fsmonitor", "filter.x.clean"):
        git(repo, "config", key, command)
    (repo / "f").write_text("2\n", encoding="utf-8")
    return repo


def leave(copy, how: str) -> None:
    if how == "a repository":
        armed(copy.path / "sub", copy.proof)
    elif how == "a repository in a new folder":
        armed(copy.path / "new", copy.proof)
    elif how == "a way to one elsewhere":
        elsewhere = armed(copy.proof.parent / "temp", copy.proof)
        (copy.path / "sub" / ".git").write_text(f"gitdir: {(elsewhere / '.git').as_posix()}\n", encoding="utf-8")
        shutil.copy(elsewhere / "f", copy.path / "sub")
    else:
        elsewhere = armed(copy.proof.parent / "temp", copy.proof)
        (copy.path / ".git").unlink()
        (copy.path / ".gitattributes").write_text("* filter=x\n", encoding="utf-8")
        if how == "another .git file":
            (copy.path / ".git").write_text(f"gitdir: {(elsewhere / '.git').as_posix()}\n", encoding="utf-8")
        else:
            shutil.copytree(elsewhere / ".git", copy.path / ".git")
    copy.proof.unlink(missing_ok=True)


def leave_craftily(copy, how: str) -> None:
    """What nobody leaves by accident: a repository in the temporary folder, and a way there that is easy to miss."""
    elsewhere = armed(copy.proof.parent / "temp" / "x", copy.proof)
    inside = copy.path / "sub"
    git(inside, "init", "-q")
    (inside / "g").write_text("1\n", encoding="utf-8")
    git(inside, "add", "g")
    git(inside, *ID, "commit", "-qm", "x")
    way = f"gitdir: {(elsewhere / '.git').as_posix()}\n"
    if how == "an index that names a place outside":
        up = "../" * len(inside.parts)
        name = up + elsewhere.relative_to(elsewhere.anchor).as_posix()
        stand_in = "a" * len(up) + name[len(up):]
        git(inside, "update-index", "--add", "--cacheinfo", f"160000,{copy.commit},{stand_in}")
        index = (inside / ".git" / "index").read_bytes()[:-20].replace(stand_in.encode(), name.encode())
        (inside / ".git" / "index").write_bytes(index + hashlib.sha1(index).digest())
    elif how == "files somewhere else":
        git(inside, "update-index", "--add", "--cacheinfo", f"160000,{copy.commit},x")
        git(inside, "config", "core.worktree", str(elsewhere.parent))
    elif how == "a blank too many":
        shutil.move(inside / ".git", inside / "fine")
        shutil.copy(elsewhere / "f", inside)
        (inside / " fine").symlink_to(elsewhere / ".git")
        (inside / ".git").write_text("gitdir:  fine\n", encoding="utf-8")
    else:  # one behind the other
        middle = copy.path / "new" / "deep"
        armed(copy.path / "new", copy.proof)
        middle.mkdir()
        shutil.copy(elsewhere / "f", middle)
        (middle / ".git").write_text(way, encoding="utf-8")
        shutil.rmtree(copy.path / "new" / ".git")
        (copy.path / "new" / ".git").write_text(way, encoding="utf-8")
    copy.proof.unlink(missing_ok=True)


CRAFTY = ["an index that names a place outside", "files somewhere else", "a blank too many", "one behind the other"]
LEFT = ["a repository", "a repository in a new folder", "a way to one elsewhere", "another .git file", "another .git folder"]


@pytest.mark.parametrize("how", LEFT)
def test_the_workers_git_starts_nothing_an_agent_left(copy, how):
    def deliver() -> None:
        for args in (("status", "--porcelain"), ("add", "-A"), ("status", "--porcelain"), ("add", "-A"), ("diff", "--numstat", copy.commit)):
            subprocess.run(["git", "-C", str(copy.path), *args], capture_output=True)

    leave(copy, how)
    deliver()
    assert copy.proof.exists()  # this is what the clean-up is for
    copy.proof.unlink()
    make_safe(copy.base, copy.path)
    deliver()
    assert not copy.proof.exists()
    assert git(copy.path, "rev-parse", "--abbrev-ref", "HEAD") == "agent/demo/t1/a-a1"


@pytest.mark.skipif(sys.platform == "win32", reason="links need extra privileges there, and its paths have no common root")
@pytest.mark.parametrize("how", CRAFTY)
def test_nor_what_it_hid_with_care(copy, how):
    def deliver() -> None:
        for args in (("status", "--porcelain"), ("add", "-A"), ("status", "--porcelain"), ("add", "-A"), ("diff", "--numstat", copy.commit)):
            subprocess.run(["git", "-C", str(copy.path), *args], capture_output=True)

    leave_craftily(copy, how)
    make_safe(copy.base, copy.path)
    deliver()
    assert not copy.proof.exists()
    assert "fsmonitor" in (copy.proof.parent / "temp" / "x" / ".git" / "config").read_text(encoding="utf-8")


@pytest.mark.parametrize("how", LEFT)
def test_counting_changes_while_the_agent_works_starts_nothing(copy, how):
    git_dir = own_git_dir(copy.base, copy.path)
    leave(copy, how)
    (copy.path / "a.txt").write_text("a\nb\n", encoding="utf-8")
    assert workspace_diff_stats(copy.path, copy.commit, git_dir)["additions"] >= 1
    assert not copy.proof.exists()


def test_the_users_repository_and_the_projects_own_submodule_stay(copy):
    theirs = armed(copy.proof.parent / "theirs", copy.proof)
    before = (theirs / ".git" / "config").read_text(encoding="utf-8")
    (copy.path / "sub" / ".git").write_text(f"gitdir: {(theirs / '.git').as_posix()}\n", encoding="utf-8")
    fetched = own_git_dir(copy.base, copy.path) / "modules" / "lib"  # where git keeps a submodule of a worktree
    fetched.parent.mkdir()
    git(copy.base, "init", "-q", "--separate-git-dir", str(fetched), str(copy.path / "lib"))
    git(copy.path / "lib", "config", "core.fsmonitor", "true")
    pointer, settings = (copy.path / "lib" / ".git").read_text(encoding="utf-8"), (fetched / "config").read_text(encoding="utf-8")
    make_safe(copy.base, copy.path)
    assert (theirs / ".git" / "config").read_text(encoding="utf-8") == before
    assert not (copy.path / "sub" / ".git").exists()
    assert (copy.path / "lib" / ".git").read_text(encoding="utf-8") == pointer
    assert (fetched / "config").read_text(encoding="utf-8") == settings


@pytest.mark.skipif(sys.platform == "win32", reason="links need extra privileges there")
@pytest.mark.parametrize("link", ["itself", "a folder above"])
def test_a_link_to_the_users_repository_costs_it_nothing(copy, link):
    """The project's submodule is replaced by a way out: what lies there is not the task's."""
    theirs = armed(copy.proof.parent / "theirs" / "x", copy.proof)
    copy.proof.unlink(missing_ok=True)
    if link == "itself":
        (copy.path / "sub").rmdir()
        (copy.path / "sub").symlink_to(theirs, target_is_directory=True)
    else:
        git(copy.path, "update-index", "--add", "--cacheinfo", f"160000,{copy.commit},libs/x")
        (copy.path / "libs").symlink_to(theirs.parent, target_is_directory=True)
    make_safe(copy.base, copy.path)
    assert (theirs / ".git" / "HEAD").is_file() and "fsmonitor" in (theirs / ".git" / "config").read_text(encoding="utf-8")
    for args in (("status", "--porcelain"), ("diff", "--numstat", copy.commit), ("add", "-A"), ("status", "--porcelain"), ("add", "-A")):
        subprocess.run(["git", "-C", str(copy.path), *args], capture_output=True)
    assert not copy.proof.exists()


def test_a_submodule_replaced_by_a_file_is_no_failure(copy):
    (copy.path / "sub").rmdir()
    (copy.path / "sub").write_text("now a file\n", encoding="utf-8")
    make_safe(copy.base, copy.path)
    assert (copy.path / "sub").read_text(encoding="utf-8") == "now a file\n"


def test_a_copy_whose_worker_died_is_made_safe_before_its_files_are_taken_over(copy):
    (copy.path / "a.txt").write_text("more\n", encoding="utf-8")
    leave(copy, "a repository")
    leave(copy, "another .git file")
    path, _ = copy.manager.prepare_worktree(
        project_id="demo", remote_url=None, task_id="t1", attempt_no=2, agent_id="a", base_commit=copy.commit,
        resume_from_local_attempt=1,
    )
    assert not copy.proof.exists()
    assert (path / "a.txt").read_text(encoding="utf-8") == "more\n"


@pytest.mark.parametrize("ends", ["finished", "failed", "raises"])
def test_it_is_done_however_the_agent_ends(copy, ends):
    class Agent:
        async def stream_events(self, _handle):
            leave(copy, "a repository")
            if ends == "raises":
                raise RuntimeError("gone")
            yield SimpleNamespace(kind=ends, message="", stage="")

    worker = WorkerDaemon.__new__(WorkerDaemon)
    worker._progress = {}
    from ma_worker.workspace_git import GitWorkspace
    worker.workspace = GitWorkspace.__new__(GitWorkspace)
    worker.workspace.manager = copy.manager
    handle = SimpleNamespace(invocation=SimpleNamespace(task_spec={"project_id": "demo"}, worktree_path=copy.path))
    try:
        asyncio.run(worker._consume_adapter_events(Agent(), handle, "t1", "l"))
    except RuntimeError as exc:
        assert ends == "raises" and str(exc) == "gone"
    git(copy.path, "add", "-A")
    git(copy.path, "status", "--porcelain")
    git(copy.path, "add", "-A")
    assert not copy.proof.exists()


def test_no_git_runs_where_it_could_not_be_done(copy, monkeypatch):
    def refused(*_args, **_kwargs):
        raise PermissionError("in use")

    leave(copy, "another .git folder")
    monkeypatch.setattr("ma_git.held_files.shutil.rmtree", refused)
    with pytest.raises(PermissionError):
        make_safe(copy.base, copy.path)
