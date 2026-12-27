"""Looking at a folder runs none of the programs that its own Git settings name.

A repository that came in an archive brings its `.git/config` along. Dropping it on the window, or checking it before it is
opened, is no consent to run what stands there."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from ma_broker.scheduling import source_places
from ma_core.serve_routes.live_open_folder import _look
from ma_git.uncommitted import look, quiet, take
from ma_worker import dir_import

pytestmark = pytest.mark.skipif(os.name == "nt", reason="the named program is a shell script")


def git(path: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True, text=True).stdout.strip()


def repository(path: Path) -> Path:
    path.mkdir(parents=True)
    git(path, "init", "-q")
    (path / "a.txt").write_text("one\n", encoding="utf-8")
    git(path, "add", "a.txt")
    git(path, "-c", "user.name=a", "-c", "user.email=a@b", "commit", "-qm", "one")
    return path


def watcher(path: Path, program: Path) -> None:
    git(path, "config", "core.fsmonitor", str(program))


def filtered(path: Path, program: Path, name: str = "x") -> None:
    (path / ".gitattributes").write_text(f"* filter={name}\n", encoding="utf-8")
    git(path, "config", f"filter.{name}.clean", str(program))
    os.utime(path / "a.txt", (1, 1))


def filtered_odd_name(path: Path, program: Path) -> None:
    filtered(path, program, "x=y")


def lacking(path: Path, settings: dict[str, str]) -> None:
    """A repository that lacks its commit, which Git would fetch by itself."""
    for name, value in settings.items():
        git(path, "config", name, value)
    commit = git(path, "rev-parse", "HEAD")
    (path / ".git" / "objects" / commit[:2] / commit[2:]).unlink()


def hooks(path: Path, program: Path) -> None:
    for event in ("post-index-change", "reference-transaction"):
        shutil.copy(program, path / ".git" / "hooks" / event)
        git(path, "config", "--add", "hook.x.event", event)  # Git 2.54 and later
    git(path, "config", "hook.x.command", str(program))


def partial(path: Path, program: Path) -> None:
    lacking(path, {"core.repositoryformatversion": "1", "extensions.partialClone": "origin", "remote.origin.url": str(path),
                   "remote.origin.promisor": "true", "remote.origin.uploadpack": str(program)})


def partial_over_ssh(path: Path, program: Path) -> None:
    lacking(path, {"core.repositoryformatversion": "1", "extensions.partialClone": "origin", "core.sshCommand": str(program),
                   "remote.origin.url": "ssh://nowhere.invalid/x", "remote.origin.promisor": "true"})


def partial_in_another_file(path: Path, program: Path) -> None:
    (path / ".git" / "more").write_text(f"[remote \"origin\"]\n\turl = {path}\n\tpromisor = true\n\tuploadpack = {program}\n", encoding="utf-8")
    lacking(path, {"include.path": "more"})


def submodule(path: Path, program: Path) -> None:
    inner = repository(path / "inner")
    git(path, "add", "inner")
    git(path, "-c", "user.name=a", "-c", "user.email=a@b", "commit", "-qm", "two")
    watcher(inner, program)


def folder_with_repository(path: Path, program: Path) -> None:
    """Not a repository itself."""
    for name, trick in (("one", watcher), ("two", partial)):
        trick(repository(path / name), program)
    shutil.rmtree(path / ".git")


def taken_along(path: Path, root: Path) -> None:
    """Opened with what is not committed yet."""
    bare, commit = root / "p.git", git(path, "rev-parse", "HEAD")
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    git(bare, "fetch", "-q", str(path), "+HEAD:refs/heads/x")
    (path / "new.txt").write_text("new\n", encoding="utf-8")
    found = look(path)  # nothing, where a filter is meant for every file
    assert bool(take(path, bare, git(path, "symbolic-ref", "--short", "HEAD"), commit, found)) == bool(found.count)


LOOKS = {
    "dropped on the window": lambda path, root: _look(str(path)),
    "checked before it is opened": lambda path, root: source_places.inspect_place(
        SimpleNamespace(config=SimpleNamespace(data_dir=root)), str(path)),
    "what is not committed": lambda path, root: look(path),
    "opened with what is not committed": taken_along,
    "opened from another computer": lambda path, root: dir_import.preview_import(str(path), root),
}


@pytest.mark.parametrize("trick", [
    watcher, filtered, filtered_odd_name, hooks, partial, partial_over_ssh, partial_in_another_file, submodule, folder_with_repository,
], ids=lambda trick: trick.__name__)
@pytest.mark.parametrize("way", LOOKS)
def test_nothing_of_the_folder_runs(tmp_path: Path, monkeypatch, way: str, trick) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    ran, program = tmp_path / "ran", tmp_path / "program.sh"
    program.write_text(f"#!/bin/sh\ntouch '{ran}'\nexit 1\n", encoding="utf-8")
    program.chmod(0o755)
    path = repository(tmp_path / "home" / "work" / "folder")
    trick(path, program)
    try:
        LOOKS[way](path, tmp_path / "worker")
    except (OSError, ValueError, dir_import.ImportRefused, subprocess.CalledProcessError):
        pass  # it may say that it cannot read it
    assert not ran.exists()


def test_a_hook_in_the_settings_is_switched_off_by_its_name(tmp_path: Path) -> None:
    path, program = repository(tmp_path / "folder"), tmp_path / "program.sh"
    program.touch()
    hooks(path, program)
    assert "hook.x.enabled=false" in quiet(path)
    git(path, "config", "hook.a=b.event", "post-index-change")
    with pytest.raises(OSError):
        quiet(path)


def test_a_repository_with_a_filter_is_still_read(tmp_path: Path) -> None:
    path = repository(tmp_path / "folder")
    filtered(path, Path("/nowhere/program"))
    (path / "a.txt").write_text("two\n", encoding="utf-8")
    (path / "new").mkdir()
    (path / "new" / "b.txt").write_text("b\n", encoding="utf-8")
    found = _look(str(path))
    assert (found["uncommitted"], found["error"]) == (3, None)  # a.txt, new/b.txt and .gitattributes
