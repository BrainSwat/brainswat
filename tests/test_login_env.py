"""The environment of a terminal, asked of the account's own shell (`ma_core/login_env.py`)."""

from __future__ import annotations

import os
import sys
import time
from types import SimpleNamespace

import pytest

if os.name == "nt":
    pytest.skip("POSIX shells", allow_module_level=True)

import pwd

from ma_core.login_env import login_env


@pytest.fixture
def shell(tmp_path, monkeypatch):
    """The account's shell, whose startup files are `startup`."""
    def with_startup(startup: str) -> None:
        file = tmp_path / "a shell"
        file.write_text(f'#!/bin/sh\n[ "$1" = -ilc ] || exit 9\n{startup}\neval "$2"\n')
        file.chmod(0o755)
        monkeypatch.setattr(pwd, "getpwuid", lambda uid: SimpleNamespace(pw_shell=str(file)))
    return with_startup


def test_what_the_startup_files_set_is_found_among_what_they_print(shell):
    shell("echo 'Welcome {\"PATH\": 1}'\nPATH=\"/opt/my agents:$PATH\"; export PATH\nNOTE='two\nlines = 2'; export NOTE")
    found = login_env(base={"PATH": "/usr/bin:/bin", "KEPT": "ü"})
    assert found["PATH"] == "/opt/my agents:/usr/bin:/bin" and found["NOTE"] == "two\nlines = 2" and found["KEPT"] == "ü"
    assert "DISABLE_AUTO_UPDATE" not in found


@pytest.mark.parametrize("startup", ["exec true", "exit 0", "printf 'no newline'; exec /nowhere"])
def test_a_shell_that_does_something_else_says_nothing(shell, startup):
    shell(startup)
    assert login_env() is None


def test_a_startup_file_that_waits_is_ended_with_what_it_started(shell, tmp_path):
    shell(f'sleep 60 & echo $! > "{tmp_path}/pid"\nsleep 60')
    began = time.monotonic()
    assert login_env(limit=1.0) is None
    assert time.monotonic() - began < 30
    pid = int((tmp_path / "pid").read_text())
    for _ in range(100):  # ended, or waiting for init to notice
        try:
            if sys.platform.startswith("linux") and open(f"/proc/{pid}/stat").read().rpartition(")")[2].split()[0] == "Z":
                break
            os.kill(pid, 0)
        except (ProcessLookupError, FileNotFoundError):
            break
        time.sleep(0.05)
    else:
        pytest.fail("still running")


def test_something_left_running_does_not_hold_the_answer_up(shell):
    shell("sleep 5 &")
    began = time.monotonic()
    assert login_env()["PATH"]
    assert time.monotonic() - began < 4.5
