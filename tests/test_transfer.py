"""F98, B212: a long fetch says how far it is, notices when it broke, starts again by itself, and can be stopped."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import threading
import time

import pytest

from ma_git import transfer
from ma_git.git_http_gateway import GitHttpGateway
from ma_git.transfer import TransferError, progress_of, run_transfer
from ma_git.worktree_manager import WorktreeManager
from slow_git import GitServer, SlowLine, make_repository


class Watch:
    def __init__(self) -> None:
        self.cancelled, self.heard = threading.Event(), []

    def report(self, *, step=None, **numbers) -> None:
        self.heard.append({"step": step, **numbers})

    def steps(self) -> list[str]:
        return [step for n, one in enumerate(self.heard) if (step := one["step"]) != (self.heard[n - 1]["step"] if n else None)]


@pytest.fixture(scope="module")
def served(tmp_path_factory):
    root = tmp_path_factory.mktemp("served")
    commit = make_repository(root / "shop.git", kilobytes=400)
    server = GitServer(root)
    yield server, commit
    server.close()


@pytest.fixture
def line(served):
    line = SlowLine(served[0].port)
    yield line
    line.close()


@pytest.fixture
def fetch(line, tmp_path):
    bare = tmp_path / "bare.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)

    def run(watch=None, port=None, **options):
        return run_transfer(
            ["git", "--git-dir", str(bare), "fetch", "--progress", f"http://127.0.0.1:{port or line.port}/shop.git",
             "+refs/heads/main:refs/heads/main"],
            env=dict(os.environ, GIT_TERMINAL_PROMPT="0", NO_PROXY="127.0.0.1"), watch=watch, **options,
        )

    run.head = lambda: subprocess.run(
        ["git", "--git-dir", str(bare), "rev-parse", "main"], capture_output=True, text=True).stdout.strip()
    return run


@pytest.mark.parametrize("said, step, percent, bytes, rate", [
    ("Receiving objects:  45% (450/1000), 12.50 MiB | 1.50 MiB/s", "receive", 45, 13107200, 1572864),
    ("Receiving objects: 100% (3/3), 210 bytes | 210.00 KiB/s, done.", "receive", 100, 210, 215040),
    ("Unpacking objects:  33% (1/3)", "receive", 33, None, None),
    ("Writing objects:  45% (9/20), 1.50 MiB | 99.00 KiB/s", "receive", 45, 1572864, 101376),
    ("Compressing objects:  45% (9/20)", "prepare", None, None, None),
    ("Resolving deltas:   7% (7/100)", "check", 7, None, None),
    ("remote: Compressing objects:  45% (9/20)        ", "prepare", None, None, None),
    ("remote: Enumerating objects: 31, done.", "prepare", None, None, None),
])
def test_gits_own_numbers_are_read(said, step, percent, bytes, rate):
    now = progress_of(said)
    assert (now["step"], now.get("percent"), now.get("bytes"), now.get("rate")) == (step, percent, bytes, rate)


@pytest.mark.parametrize("said", ["From http://x/shop", " * [new branch] main -> main", "fatal: early EOF", "remote: Total 9 (delta 0)"])
def test_other_lines_are_no_progress(said):
    assert progress_of(said) is None


def test_a_slow_fetch_goes_on_as_long_as_data_comes(fetch, line, served):
    line.rate = 400_000  # about two seconds, twice what may pass in silence
    watch, began = Watch(), time.monotonic()
    ended = fetch(watch, stall_sec=1, pauses=())
    assert ended.returncode == 0 and time.monotonic() - began > 1.5 and fetch.head() == served[1]
    assert watch.steps()[0] == "connect" and "receive" in watch.steps()
    assert [one for one in watch.heard if one["step"] == "receive" and one.get("bytes") and one.get("rate")]


def test_a_connection_that_is_cut_is_made_again(fetch, line, served):
    line.cut_after = 300_000
    watch = Watch()
    assert fetch(watch, pauses=(0,)).returncode == 0 and fetch.head() == served[1]
    assert watch.steps().count("connect") == 2 and "retry" in watch.steps()


def test_after_the_last_try_the_reason_is_gits(fetch, line):
    line.cut_after = 300_000
    ended = fetch(pauses=())
    assert ended.returncode != 0 and transfer._BROKEN.search(ended.stderr) and "Receiving" not in ended.stderr


def test_silence_in_the_middle_is_a_broken_connection(fetch, line, served):
    line.hang_after = 300_000
    watch = Watch()
    with pytest.raises(TransferError) as broke:
        fetch(watch, stall_sec=1, pauses=())
    assert broke.value.code == "stalled"
    line.hang_after = 600_000 + line.sent
    assert fetch(watch, stall_sec=1, pauses=(0,)).returncode == 0 and fetch.head() == served[1]


def test_a_server_that_never_answers_is_a_broken_connection(fetch, line):
    line.hang_after = 0
    began = time.monotonic()
    with pytest.raises(TransferError) as broke:
        fetch(stall_sec=1, pauses=())
    assert broke.value.code == "stalled" and time.monotonic() - began < 10


@pytest.mark.parametrize("when", ["while it receives", "between two tries"])
def test_it_ends_when_it_is_stopped_and_leaves_no_lock(fetch, line, served, when):
    class Stops(Watch):
        def report(self, *, step=None, **numbers) -> None:
            super().report(step=step, **numbers)
            if step == ("receive" if when == "while it receives" else "retry"):
                self.cancelled.set()

    line.rate = 200_000
    if when != "while it receives":
        line.cut_after = 100_000
    with pytest.raises(TransferError) as stopped:
        fetch(Stops(), pauses=(60,))
    assert stopped.value.code == "cancelled"
    line.rate = None
    assert fetch().returncode == 0 and fetch.head() == served[1]


def test_a_refusal_is_not_tried_again(fetch, line):
    watch = Watch()
    ended = run_transfer(
        ["git", "ls-remote", f"http://127.0.0.1:{line.port}/nothing.git"], env=dict(os.environ, NO_PROXY="127.0.0.1"),
        watch=watch, pauses=(60,),
    )
    assert ended.returncode != 0 and "retry" not in watch.steps()


# ------------------------------------------------------------------ our own git server


def _request(commit: str) -> bytes:
    def packet(text: str) -> bytes:
        return f"{len(text) + 4:04x}{text}".encode()

    return packet(f"want {commit} side-band-64k ofs-delta\n") + b"0000" + packet("done\n")


@pytest.mark.anyio
@pytest.mark.parametrize("anyio_backend", ["asyncio"])
@pytest.mark.parametrize("leaves", [False, True])
async def test_what_git_writes_is_passed_on_at_once(tmp_path, leaves, monkeypatch):
    commit = make_repository(tmp_path / "shop.git", kilobytes=400)
    started = []
    real = asyncio.create_subprocess_exec

    async def start(*args, **kwargs):
        started.append(await real(*args, **kwargs))
        return started[-1]

    monkeypatch.setattr(asyncio, "create_subprocess_exec", start)
    status, headers, body = await GitHttpGateway(tmp_path).handle_request(
        project_id="shop", git_subpath="git-upload-pack", method="POST", query_string="", body=_request(commit),
        headers={"content-type": "application/x-git-upload-pack-request"}, actor_role="brain",
    )
    assert status == 200 and headers["Content-Type"] == "application/x-git-upload-pack-result"
    got = b""
    async for part in body:
        if not got:
            assert started[0].returncode is None  # it is still writing: a pack this large does not fit into the pipe
        got += part
        if leaves and len(got) > 100_000:
            break
    await body.aclose()
    assert (b"PACK" in got) and (leaves or len(got) > 800_000)
    await asyncio.wait_for(started[0].wait(), 10)


@pytest.mark.skipif(os.name == "nt", reason="the hook is a shell script")
@pytest.mark.anyio
@pytest.mark.parametrize("anyio_backend", ["asyncio"])
async def test_what_the_server_says_during_a_push_is_passed_on_at_once(tmp_path):
    commit = make_repository(tmp_path / "from.git", kilobytes=8)
    target = tmp_path / "shop.git"
    subprocess.run(["git", "init", "-q", "--bare", str(target)], check=True)
    go = tmp_path / "go"
    hook = target / "hooks" / "pre-receive"
    hook.write_text(f"#!/bin/sh\necho looking\ngit config receive.keepalive\nwhile [ ! -e '{go}' ]; do sleep 0.05; done\n", encoding="utf-8")
    hook.chmod(0o755)
    pack = subprocess.run(
        ["git", "--git-dir", str(tmp_path / "from.git"), "pack-objects", "--revs", "--stdout", "-q"],
        input=f"{commit}\n".encode(), capture_output=True, check=True,
    ).stdout
    command = f"{'0' * 40} {commit} refs/heads/import/main\0report-status side-band-64k"
    status, _, body = await GitHttpGateway(tmp_path).handle_request(
        project_id="shop", git_subpath="git-receive-pack", method="POST", query_string="",
        body=f"{len(command) + 4:04x}{command}0000".encode() + pack,
        headers={"content-type": "application/x-git-receive-pack-request"}, actor_role="operator",
    )
    assert status == 200
    got = b""
    async for part in body:
        got += part
        if b"looking" in got:
            go.touch()  # the push goes on only after its first words have arrived
    assert b"0007\x021\n" in got  # `receive.keepalive`: a sign of life each second
    assert b"unpack ok" in got and b"ok refs/heads/import/main" in got


def test_nothing_is_left_of_a_download_that_failed(tmp_path, monkeypatch):
    root = tmp_path / "host"
    root.mkdir()
    make_repository(root / "shop.git", kilobytes=200)
    host = GitServer(root)
    line = SlowLine(host.port)
    line.cut_after = 100_000
    monkeypatch.setattr(transfer, "RETRY_PAUSES_SEC", ())
    manager = WorktreeManager(tmp_path / "repos", tmp_path / "wt")
    url, env = f"http://127.0.0.1:{line.port}/shop.git", dict(os.environ, NO_PROXY="127.0.0.1")
    try:
        with pytest.raises(TransferError) as failed:
            manager.ensure_base_repo("shop", url, git_env=env)
        assert failed.value.code == "lost" and list(manager.repos_dir.iterdir()) == []
        repo = manager.ensure_base_repo("shop", url, git_env=env)
    finally:
        line.close()
        host.close()
    assert [path.name for path in manager.repos_dir.iterdir()] == ["shop"]
    assert (repo / ".git" / "refs" / "remotes" / "origin").is_dir()


@pytest.mark.skipif(os.name == "nt", reason="signal 0 would end the process there")
def test_git_ends_with_the_program_that_started_it(line, tmp_path):
    line.hang_after = 1000
    subprocess.run(["git", "init", "-q", str(tmp_path / "into")], check=True)
    program = f"""
import os, threading, time
from ma_git import transfer
args = ["git", "-C", {str(tmp_path / "into")!r}, "fetch", "--progress", "http://127.0.0.1:{line.port}/shop.git"]
threading.Thread(target=transfer.run_transfer, args=(args,), kwargs={{"env": os.environ}}, daemon=True).start()
while not transfer._at_work:
    time.sleep(0.01)
print(next(iter(transfer._at_work)).pid)
"""
    done = subprocess.run(
        [sys.executable, "-c", program], capture_output=True, text=True, timeout=30,
        env=dict(os.environ, NO_PROXY="127.0.0.1", PYTHONPATH=os.pathsep.join(filter(None, sys.path))),
    )
    assert done.returncode == 0, done.stderr
    with pytest.raises(ProcessLookupError):
        os.kill(int(done.stdout), 0)


def test_a_server_that_stops_ends_its_downloads_and_says_so(line, fetch):
    line.hang_after = 1000
    ended = []

    def run():
        try:
            fetch(Watch())
        except TransferError as exc:
            ended.append(exc.code)

    working = threading.Thread(target=run)
    working.start()
    while not transfer._at_work:
        time.sleep(0.01)
    transfer.interrupt_all()
    working.join(20)
    assert ended == ["interrupted"] and not transfer._at_work
