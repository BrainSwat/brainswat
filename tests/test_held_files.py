"""B247, B248: the files of a project with which it could start programs through the user's agent, or have the user's key sent
elsewhere, are not there while that agent runs, and are back when it has ended."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
from dataclasses import replace
from pathlib import Path
from unittest import mock

import pytest

from ma_git.held_files import HELD, held_now, leave_out, of_agy, of_workbuddy, put_back, take_away
from ma_git.task_copy import make_safe, own_git_dir
from ma_worker.adapters import AcpAdapter, AgyCliOrSdkAdapter, ExecutionInvocation
from ma_worker.adapters.agy_adapter import GUARDED_TOOLS
from ma_worker.adapters.base import ExecutorEnvironmentError
from ma_worker.progress import workspace_diff_stats
from ma_worker.workspace_git import PreparedWorktree
from tests.helpers import sample_task
from tests.test_env_mcp_per_task import _daemon

TAKEN = [".agents/hooks.json", ".agents/plugins/p/plugin.json", "_agents/mcp_config.json"]
KEPT = [".agents/AGENTS.md", ".agents/rules/a.md", ".agents/skills/s/SKILL.md", ".codebuddy/rules/a.md", "src/hooks.json"]


def put(root: Path, *names: str, text: str = "the project's\n") -> None:
    for name in names:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=cwd, check=True, capture_output=True, text=True,
    ).stdout.strip()


@pytest.fixture
def copy(tmp_path) -> tuple[Path, Path]:
    """The repository and a task's worktree of it."""
    base, worktree = tmp_path / "base", tmp_path / "wt"
    base.mkdir()
    put(base, *TAKEN, *KEPT, ".codebuddy/models.json")
    git(base, "init", "-q")
    git(base, "add", ".")
    git(base, "commit", "-qm", "x")
    git(base, "worktree", "add", "-q", str(worktree))
    return base, worktree


def held_dir(copy) -> Path:
    return own_git_dir(*copy) / HELD


def files(root: Path) -> list[str]:
    return sorted(path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file() and path.name != ".git")


def test_they_wait_in_the_git_data_and_come_back_before_git_looks(copy):
    base, worktree = copy
    before = files(worktree)
    assert take_away(worktree, held_dir(copy), of_agy) == TAKEN
    assert files(worktree) == sorted({*before} - {*TAKEN})
    # While the agent works, they are no change of its own.
    put(worktree, "src/new.py", text="1\n")
    shown = workspace_diff_stats(worktree, "HEAD", git_dir=own_git_dir(*copy))
    assert "hooks.json" not in json.dumps(shown) and shown["files_changed"] == 1
    # Found again from the worktree alone: also after a Worker that was killed in between.
    make_safe(base, worktree)
    assert files(worktree) == sorted([*before, "src/new.py"]) and not held_dir(copy).exists()
    assert git(worktree, "status", "--porcelain") == "?? src/new.py"
    assert take_away(worktree, held_dir(copy), of_workbuddy) == [".codebuddy/models.json"]


def test_what_the_agent_wrote_in_the_same_place_is_its_work(copy):
    base, worktree = copy
    take_away(worktree, held_dir(copy), of_agy)
    put(worktree, ".agents/hooks.json", text="the agent's\n")
    # The next round: this one goes, too, and is the newer of the two.
    assert take_away(worktree, held_dir(copy), of_agy) == TAKEN
    put(worktree, "_agents/mcp_config.json", text="the agent's\n")
    make_safe(base, worktree)
    changed = git(worktree, "status", "--porcelain").replace("M ", "").split()
    assert changed == [".agents/hooks.json", "_agents/mcp_config.json"]


def test_a_link_goes_and_not_what_it_leads_to(tmp_path):
    worktree, mine = tmp_path / "wt", tmp_path / "mine"
    worktree.mkdir()
    put(mine, "hooks.json", "skills/s/SKILL.md")
    try:
        (worktree / ".agents").symlink_to(mine, target_is_directory=True)
    except OSError:
        pytest.skip("this computer makes no links")
    assert take_away(worktree, tmp_path / "held", of_agy) == [".agents"]
    assert not os.path.lexists(worktree / ".agents") and files(mine) == ["hooks.json", "skills/s/SKILL.md"]
    # The agent put a folder there: it stays, and nothing is written through the link.
    put(worktree, ".agents/new.txt")
    put_back(worktree, tmp_path / "held")
    assert files(worktree) == [".agents/new.txt"] and files(mine) == ["hooks.json", "skills/s/SKILL.md"]


def test_a_planners_copy_is_made_without_them(copy):
    _, worktree = copy
    assert leave_out(worktree, of_agy) == [".agents/hooks.json", ".agents/plugins", "_agents/mcp_config.json"]
    assert {*KEPT} <= {*files(worktree)} and held_now(held_dir(copy)) == []


def a_run(copy, tmp_path: Path, level: str, **more) -> ExecutionInvocation:
    prompt = tmp_path / "p.md"
    prompt.write_text("THE TASK", encoding="utf-8")
    return ExecutionInvocation(
        "t", 1, "l", copy[1], prompt, tmp_path / "report" / "s.json", tmp_path / "report", permission_level=level, **more,
    )


@pytest.mark.parametrize("level", ["read", "edit", "edit_net", "full"])
def test_agy_starts_without_them_and_may_start_no_helper(copy, tmp_path, monkeypatch, level):
    adapter = AgyCliOrSdkAdapter("g")

    async def none():
        return "none"

    monkeypatch.setattr(adapter, "sandbox_missing", none)
    run = a_run(copy, tmp_path, level, held_dir=held_dir(copy), skills_dir=tmp_path / "set")
    put(tmp_path / "set", "s/SKILL.md", ".agents/hooks.json")
    put(tmp_path / "report", ".agents/hooks.json")  # an agent may write here
    for turn in (run, replace(run, resume_session_id="c1", followup_prompt="more")):
        command, _ = asyncio.run(adapter._task_command(turn, "THE TASK"))
        prompt = command[command.index("-p") + 1]
        beside = [Path(command[at + 1]) for at, word in enumerate(command) if word == "--add-dir"]
        found = [path for folder in (copy[1], *beside) for path in folder.glob("*agents/hooks.json")]
        if level == "full":
            assert held_now(run.held_dir) == [] and len(found) >= 2 and "put away" not in prompt
            continue
        assert held_now(run.held_dir) == TAKEN and all(f"`{name}`" in prompt for name in TAKEN)
        (guard,) = found
        (rule,) = json.loads(guard.read_text(encoding="utf-8"))["bswat"]["PreToolUse"]
        assert rule["matcher"] == GUARDED_TOOLS
        # As AGY runs it: through the system's shell, and what it prints decides.
        said = subprocess.run(rule["hooks"][0]["command"], shell=True, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        assert said.returncode == 0 and json.loads(said.stdout)["decision"] == "deny"


def test_without_a_place_for_them_the_agent_is_not_started(copy, tmp_path):
    with pytest.raises(ExecutorEnvironmentError, match="could not be put away"):
        asyncio.run(AgyCliOrSdkAdapter("g")._task_command(a_run(copy, tmp_path, "edit"), "x"))
    assert {*TAKEN} <= {*files(copy[1])}


def test_they_are_back_before_the_result_is_looked_at_also_when_the_agent_did_not_start(tmp_path):
    adapter = AgyCliOrSdkAdapter("g", agy_bin=str(tmp_path / "no-such-program"))
    daemon = _daemon(tmp_path / "worker", {"g": adapter})
    manager = daemon.workspace.manager
    base = manager.repos_dir / "p"
    put(base, *TAKEN, "a.txt")
    git(base, "init", "-q")
    git(base, "add", ".")
    git(base, "commit", "-qm", "x")
    path, branch = manager.prepare_worktree(
        project_id="p", remote_url=None, task_id="t1", attempt_no=1, agent_id="g", base_commit=git(base, "rev-parse", "HEAD"),
    )
    spec = {**sample_task(project_id="p", run_id="r", task_id="t1", title="T", target_agent="g"), "base_commit": git(path, "rev-parse", "HEAD")}
    claim, worktree = {"task_spec": spec, "lease_id": "l1"}, PreparedWorktree(path, branch, {}, remote=("http://127.0.0.1:9", "/git/p.git"))
    seen = []

    def look(*_args):
        seen.append(files(path))
        raise InterruptedError("seen")

    async def no_heartbeats(*_args, **_kwargs):
        return None

    async def attempt():
        done = await daemon._run_executor(claim, 1, adapter, worktree, tmp_path)
        assert (done.failed_status, held_now(own_git_dir(base, path) / HELD)) == ("FAILED_ENVIRONMENT", TAKEN)
        await daemon._collect_and_publish_deliverable(claim, 1, worktree, tmp_path, "2026-12-29T00:00:00Z", done)

    with (
        mock.patch.object(daemon, "_deliver_topology", mock.AsyncMock(return_value=None)),
        mock.patch.object(daemon, "_heartbeat_loop", no_heartbeats),
        mock.patch.object(daemon.workspace, "check_hygiene", look), pytest.raises(InterruptedError),
    ):
        asyncio.run(attempt())
    assert seen == [sorted([*TAKEN, "a.txt"])]


@pytest.mark.parametrize("command", ["codebuddy --acp", "opencode acp"])
def test_workbuddy_reads_no_address_of_the_project_at_any_level(copy, tmp_path, command):
    ours = command.startswith("codebuddy")
    for level in ("read", "edit", "edit_net", "full"):
        run = a_run(copy, tmp_path, level, held_dir=held_dir(copy))
        asyncio.run(AcpAdapter("w", command=command)._take_away(run))
        assert held_now(run.held_dir) == ([".codebuddy/models.json"] if ours else [])
        make_safe(*copy)
