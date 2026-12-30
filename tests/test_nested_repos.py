"""A repository that a task leaves in its worktree does not get the Worker's git to start its programs."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

import pytest

from ma_git.nested_repos import disarm_nested_repositories
from ma_worker.progress import workspace_diff_stats

ID = ["-c", "user.name=t", "-c", "user.email=t@example.com"]


def git(cwd, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    return done.stdout


def repository(path, content: str):
    path.mkdir(parents=True)
    git(path, "init", "-q")
    (path / "file").write_text(content, encoding="utf-8")
    (path / ".gitattributes").write_text("* filter=x\n", encoding="utf-8")
    git(path, "add", "-A")
    git(path, *ID, "commit", "-qm", "x")
    return path


@pytest.fixture
def worktree(tmp_path):
    """A worktree with two nested repositories, one inside the other, that `.gitmodules` asks Git to look into."""
    work = repository(tmp_path / "work", "a")
    outer = repository(work / "sub", "b")
    repository(outer / "deeper", "c")
    (work / ".gitmodules").write_text('[submodule "sub"]\n\tpath = sub\n\turl = ./sub\n\tignore = none\n', encoding="utf-8")
    git(outer, "add", "-A")
    git(outer, *ID, "commit", "-qm", "y")
    return work


def arm(repo, tmp_path, key: str):
    proof = tmp_path / "proof"
    program = tmp_path / "program.py"
    program.write_text(f"open({str(proof)!r}, 'w').close()\n", encoding="utf-8")
    command = f'"{sys.executable}" "{program}"'.replace("\\", "/")
    git(repo, "config", key, command)
    (repo / "file").write_text("changed", encoding="utf-8")
    return proof


@pytest.mark.parametrize("key", ["core.fsmonitor", "filter.x.clean"])
@pytest.mark.parametrize("where", ["sub", "sub/deeper"])
def test_the_programs_of_nested_repositories_do_not_run(worktree, tmp_path, key, where):
    proof = arm(worktree / where, tmp_path, key)
    assert disarm_nested_repositories(worktree, [worktree]) == [worktree / where]
    git(worktree, "add", "-A")
    (worktree / where / "file").write_text("again", encoding="utf-8")
    git(worktree, "status", "--porcelain")
    git(worktree, "add", "-A")
    assert not proof.exists()
    assert disarm_nested_repositories(worktree, [worktree]) == []


@pytest.mark.skipif(sys.platform == "win32", reason="the hook is a POSIX script")
@pytest.mark.parametrize("linked", [False, True])
def test_their_hooks_do_not_run(worktree, tmp_path, linked):
    """`git status` starts `post-index-change` in each of them once a file there looks changed."""
    proof, data = tmp_path / "proof", worktree / "sub/.git"
    hooks = worktree / "programs" if linked else data / "hooks"
    hooks.mkdir(exist_ok=True)
    if linked:
        shutil.rmtree(data / "hooks", ignore_errors=True)
        (data / "hooks").symlink_to(hooks)
    (hooks / "post-index-change").write_text(f"#!/bin/sh\ntouch '{proof}'\n", encoding="utf-8")
    (hooks / "post-index-change").chmod(0o755)

    def status() -> bool:
        os.utime(worktree / "sub/file", (1, os.stat(worktree / "sub/file").st_mtime + 5))
        git(worktree, "status", "--porcelain")
        return proof.exists()

    git(worktree, "add", "-A")
    assert status()  # this is what the clean-up is for
    proof.unlink()
    assert disarm_nested_repositories(worktree, [worktree]) == [worktree / "sub"]
    assert not status() and disarm_nested_repositories(worktree, [worktree]) == []


def test_a_program_named_for_a_fetch_goes_and_the_address_may_stay(worktree):
    git(worktree / "sub", "remote", "add", "origin", "https://example.com/x.git")
    assert disarm_nested_repositories(worktree, [worktree]) == []
    git(worktree / "sub", "config", "remote.origin.uploadpack", "/tmp/program")
    assert disarm_nested_repositories(worktree, [worktree]) == [worktree / "sub"]
    assert "uploadpack" not in (worktree / "sub/.git/config").read_text(encoding="utf-8")


def test_a_folder_that_became_a_repository_counts_only_when_it_was_none(worktree, tmp_path):
    proof = arm(worktree, tmp_path, "filter.x.clean")
    assert disarm_nested_repositories(worktree, [worktree]) == []
    assert disarm_nested_repositories(worktree, [worktree], itself=True) == [worktree]
    git(worktree, "status", "--porcelain")
    assert not proof.exists()


def test_everyday_settings_and_the_users_own_repositories_stay(worktree, tmp_path):
    git(worktree / "sub", "remote", "add", "origin", "https://example.com/x.git")
    before = (worktree / "sub/.git/config").read_text(encoding="utf-8")
    own = repository(tmp_path / "own", "o")
    git(own, "config", "core.fsmonitor", "true")
    kept = (own / ".git/config").read_text(encoding="utf-8")
    (worktree / "link").mkdir()
    (worktree / "link/.git").write_text(f"gitdir: {(own / '.git').as_posix()}\n", encoding="utf-8")
    assert disarm_nested_repositories(worktree, [worktree]) == []
    assert (worktree / "sub/.git/config").read_text(encoding="utf-8") == before
    assert (own / ".git/config").read_text(encoding="utf-8") == kept


def test_progress_while_the_task_runs_does_not_look_into_them(worktree, tmp_path):
    base = git(worktree, "rev-parse", "HEAD").strip()
    git(worktree, "add", "-A")
    proof = arm(worktree / "sub", tmp_path, "filter.x.clean")
    workspace_diff_stats(worktree, base)
    assert not proof.exists()
