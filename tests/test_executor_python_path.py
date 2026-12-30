from __future__ import annotations

import asyncio
import ntpath
import os
import shlex
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from ma_worker import harness, private_node, user_python
from ma_worker.adapters import agy_adapter, base, claude_code_adapter, codex_adapter, custom_cli_adapter
from ma_worker.adapters.mock_adapter import MockAdapter


@pytest.fixture
def windows_python(tmp_path, monkeypatch):
    interpreter = tmp_path / "Worker venv" / "Scripts" / "python.exe"
    monkeypatch.setattr(harness, "os", SimpleNamespace(name="nt", path=ntpath, pathsep=";"))
    monkeypatch.setattr(harness, "sys", SimpleNamespace(executable=str(interpreter)))
    return str(interpreter.parent)


@pytest.fixture
def invocation(tmp_path):
    prompt = tmp_path / "prompt.md"
    prompt.write_text("Task instructions", encoding="utf-8")
    return base.ExecutionInvocation("task", 1, "lease", tmp_path, prompt, tmp_path / "summary.json", tmp_path)


def fake_process(exit_code=0):
    proc = SimpleNamespace(
        stdin=Mock(drain=AsyncMock()),
        stdout=SimpleNamespace(readline=AsyncMock(return_value=b"")),
        wait=AsyncMock(return_value=exit_code),
    )
    return SimpleNamespace(proc=proc, close_handle=Mock(), reap=AsyncMock())


@pytest.mark.parametrize("module,adapter_type,options", [
    (claude_code_adapter, claude_code_adapter.ClaudeCodeCliAdapter, {}),
    (codex_adapter, codex_adapter.CodexCliAdapter, {}),
    (agy_adapter, agy_adapter.AgyCliOrSdkAdapter, {}),
    (custom_cli_adapter, custom_cli_adapter.CustomCliAdapter, {"command_template": "custom-cli"}),
], ids=["claude", "codex", "agy", "custom"])
@pytest.mark.parametrize("path_key", ["Path", "PATH"])
@pytest.mark.parametrize("placement", ["absent", "first", "later"])
def test_executor_launch_prefers_worker_python(
    module, adapter_type, options, path_key, placement, windows_python, invocation, monkeypatch,
):
    system_dir = r"C:\other-python"
    tools_dir = r"C:\tools"
    bin_dir = windows_python
    existing = bin_dir.swapcase()
    paths = {
        "absent": [system_dir, tools_dir],
        "first": [existing, system_dir, tools_dir],
        "later": [system_dir, existing, tools_dir],
    }
    original = {path_key: ";".join(paths[placement]), "MA_AGENT_ID": "inherited", "TEST_SETTING": "keep"}
    parent_env = original.copy()
    monkeypatch.setattr(base, "os", SimpleNamespace(environ=parent_env))
    launch = AsyncMock(return_value=fake_process())
    monkeypatch.setattr(module, "spawn_managed_process", launch)

    adapter = adapter_type(agent_id="executor", **options)
    asyncio.run(adapter.start(invocation))

    launch.assert_awaited_once()
    expected_first = existing if placement == "first" else bin_dir
    assert launch.await_args.kwargs["env"] == {
        **original, path_key: ";".join([expected_first, system_dir, tools_dir]), "MA_AGENT_ID": adapter.agent_id,
    }
    assert parent_env == original


def test_agy_retry_uses_worker_python_when_path_is_missing(windows_python, invocation, monkeypatch):
    monkeypatch.setattr(base, "os", SimpleNamespace(environ={"TEST_SETTING": "keep"}))
    launch = AsyncMock(side_effect=[fake_process(exit_code=1), fake_process()])
    monkeypatch.setattr(agy_adapter, "spawn_managed_process", launch)
    adapter = agy_adapter.AgyCliOrSdkAdapter(agent_id="executor")

    async def run():
        handle = await adapter.start(replace(invocation, resume_session_id="previous", followup_prompt="Retry"))
        return [event.kind async for event in adapter.stream_events(handle)]

    assert asyncio.run(run())[-1] == "finished"
    resumed, fresh = launch.await_args_list
    assert "--resume" in resumed.args[0]
    assert "--resume" not in fresh.args[0]
    expected = {"PATH": windows_python, "MA_AGENT_ID": "executor", "TEST_SETTING": "keep"}
    assert resumed.kwargs["env"] == fresh.kwargs["env"] == expected


def test_verification_preserves_path_order_when_worker_python_is_listed(windows_python):
    env = {"Path": ";".join([r"C:\other-python", windows_python.swapcase()])}
    assert harness.verification_env(env) == env


@pytest.fixture
def installed_copy(tmp_path, monkeypatch):
    """BrainSwat's own Python has no pytest and comes first on PATH; then a `python` that does not run, as the one that only
    opens the Store; then a tool; then the user's Python, which is only called `python3` and has no pytest either."""
    find_spec = harness.importlib.util.find_spec
    monkeypatch.setattr(harness.importlib.util, "find_spec", lambda name: None if name == "pytest" else find_spec(name))
    private_node.use(tmp_path / "worker")
    folders = {name: tmp_path / name for name in ("store", "tools", "user")}
    for folder, name, script in (
        ("store", "python", "exit 9"), ("tools", "node", "exit 0"),
        ("user", "python3", f'WHOSE=user exec {shlex.quote(sys.executable)} -S "$@"'),
    ):
        folders[folder].mkdir()
        (folders[folder] / name).write_text(f"#!/bin/sh\n{script}\n", encoding="utf-8")
        (folders[folder] / name).chmod(0o755)
    monkeypatch.setenv("PATH", os.pathsep.join(map(str, (Path(sys.executable).parent, *folders.values()))))
    return folders


def check(tmp_path, cmd, **options):
    outcome = asyncio.run(harness.VerificationHarness(tmp_path / "artifacts").run_checks(
        project_id="p1", task_id="t1", attempt_no=1, worktree_path=tmp_path, commands=[{"name": "check", "cmd": cmd, **options}],
    ))
    return outcome.results[0]


@pytest.mark.skipif(os.name == "nt", reason="fake executables are POSIX shell scripts")
def test_an_installed_copy_uses_the_users_python_for_executor_and_checks(installed_copy, tmp_path):
    whose = """python -c "import os; print(os.environ['WHOSE'])" """.strip()
    assert harness.task_python(harness.verification_env()) == str(installed_copy["user"] / "python3")
    assert [check(tmp_path, whose, shell=shell)["output_tail"] for shell in (False, True)] == ["user", "user"]
    env = MockAdapter("executor")._launch_env()
    assert subprocess.run(["/bin/sh", "-c", whose], env=env, capture_output=True, text=True).stdout == "user\n"
    # The user's programs keep their order, and what BrainSwat brings is still found.
    entries = env["PATH"].split(os.pathsep)
    assert entries[1:] == [*map(str, installed_copy.values()), str(Path(sys.executable).parent)]


@pytest.mark.skipif(os.name == "nt", reason="fake executables are POSIX shell scripts")
def test_a_check_without_pytest_names_the_python_and_both_ways_out(installed_copy, tmp_path):
    result = check(tmp_path, "python -m pytest -q")
    assert not result["passed"]
    hint = result["output_tail"].splitlines()[-1]
    assert f'"{sys.executable}" -m pip install pytest' in hint
    assert "Prepare the environment first" in hint


@pytest.mark.skipif(os.name == "nt", reason="fake executables are POSIX shell scripts")
def test_a_python_started_by_a_batch_file_answers(tmp_path):
    """pyenv-win: `python.bat` passes on only the first line of an argument (B239)."""
    shim = tmp_path / "python"
    shim.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} "$1" "$(printf %s "$2" | head -n 1)"\n', encoding="utf-8")
    shim.chmod(0o755)
    answer = user_python.ask(shim, dict(os.environ))
    assert answer and answer.executable == sys.executable and answer.has_pytest and sys.prefix in answer.folders
    assert not set(user_python._ASK) & set('"%\n'), "what a batch file reads for itself"


@pytest.mark.skipif(os.name == "nt", reason="fake executables are POSIX shell scripts")
def test_without_any_python_of_its_own_the_computer_needs_one_first(installed_copy, tmp_path, monkeypatch):
    """B238: nothing can be installed into the Python that comes with BrainSwat, so that is not what the hint says."""
    (installed_copy["user"] / "python3").unlink()
    ours = tmp_path / "ours" / "python"
    ours.parent.mkdir()
    ours.write_text(f'#!/bin/sh\necho "$0: No module named pytest" >&2; exit 1\n', encoding="utf-8")
    ours.chmod(0o755)
    monkeypatch.setattr(harness.sys, "executable", str(ours))
    monkeypatch.setattr(harness.importlib.util, "find_spec", lambda name: None)
    hint = check(tmp_path, "python -m pytest -q")["output_tail"].splitlines()[-1]
    assert "Install Python (python.org), restart BrainSwat" in hint and "pip install" not in hint
