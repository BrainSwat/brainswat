"""B217: a task's commands fetch from other hosts with the Git login the user saved, but do not push there.

`HOSTS` answers for every host name through `http_proxy`, so git talks to other hosts and nothing leaves this machine.
The home directory, and the login in it, are the test's own. The last test runs the real CLIs, with a stand-in for their
models: `MA_TEST_PUSH_GUARD_CLIS=codex,claude_code,agy,opencode,dsh` (those that are installed; no sign-in is used).
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import subprocess
import sys
import threading
import tomllib
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from ma_git.git_http_gateway import _parse_cgi_response, find_git_http_backend, git_version
from ma_worker.adapters import (
    AcpAdapter, AgyCliOrSdkAdapter, ClaudeCodeCliAdapter, CodexCliAdapter, CustomCliAdapter, DshAdapter, ExecutionInvocation,
)
from ma_worker.adapters.codex_adapter import push_guard_override
from ma_worker.push_guard import REFUSED, push_guard, with_git_settings

HOST, GATEWAY = "http://git.example.test", "http://100.64.0.9:8443"  # another host; the Broker on another computer
LOGIN = "Basic " + base64.b64encode(b"octo:saved-login").decode()
ADAPTERS = {
    "codex": lambda: CodexCliAdapter("a1"), "claude_code": lambda: ClaudeCodeCliAdapter("a1"),
    "agy": lambda: AgyCliOrSdkAdapter("a1"), "dsh": lambda: DshAdapter("a1", model_hint="deepseek-v4-pro"),
    "opencode": lambda: AcpAdapter("a1", command=["opencode", "acp"]),
    "custom": lambda: CustomCliAdapter("a1", command_template="mytool"),
}


def git(*args, cwd=None, env=None):
    return subprocess.run(
        ["git", *map(str, args)], cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
        stdin=subprocess.DEVNULL, timeout=60,
    )


class Hosts(BaseHTTPRequestHandler):
    """Every host's repositories lie in `root/<host name>`; all but the gateway want the saved login."""

    root: Path

    def log_message(self, *args) -> None:
        pass

    def do_GET(self) -> None:
        address = urlsplit(self.path)
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if address.hostname == urlsplit(HOST).hostname and self.headers.get("Authorization") != LOGIN:
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="test"')
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        env = {
            **os.environ, "GIT_PROJECT_ROOT": str(self.root / str(address.hostname)), "GIT_HTTP_EXPORT_ALL": "1",
            "REQUEST_METHOD": self.command, "PATH_INFO": address.path, "QUERY_STRING": address.query,
            "REMOTE_USER": "octo", "CONTENT_TYPE": self.headers.get("Content-Type", ""), "CONTENT_LENGTH": str(len(body)),
            "HTTP_CONTENT_ENCODING": self.headers.get("Content-Encoding", ""),
        }
        answer = subprocess.run([str(find_git_http_backend())], input=body, env=env, capture_output=True).stdout
        status, headers, out = _parse_cgi_response(answer)
        self.send_response(status)
        for key, value in {**headers, "Content-Length": str(len(out))}.items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(out)

    do_POST = do_GET


@pytest.fixture
def place(tmp_path, monkeypatch):
    """A worktree, the hosts, and a home directory with a saved login; `place.landed(host)` lists the branches there."""
    try:
        find_git_http_backend()
    except (FileNotFoundError, OSError):
        pytest.skip("git http-backend is not installed")
    home, worktree = tmp_path / "home", tmp_path / "worktree"
    home.mkdir()
    for name in ("GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT", "GIT_CONFIG_GLOBAL", "XDG_CONFIG_HOME", "NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
    server = ThreadingHTTPServer(("127.0.0.1", 0), type("Handler", (Hosts,), {"root": tmp_path / "hosts"}))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    for name, value in {
        "HOME": home, "USERPROFILE": home, "GIT_CONFIG_NOSYSTEM": "1", "http_proxy": f"http://127.0.0.1:{server.server_port}",
        "https_proxy": "http://127.0.0.1:9",
    }.items():
        monkeypatch.setenv(name, str(value))
    (home / ".gitconfig").write_text("[user]\n\tname = t\n\temail = t@t\n[credential]\n\thelper = store\n", encoding="utf-8", newline="\n")
    (home / ".git-credentials").write_text(f"http://octo:saved-login@{urlsplit(HOST).hostname}\n", encoding="utf-8", newline="\n")
    git("init", "-q", worktree)
    git("commit", "-q", "--allow-empty", "-m", "start", cwd=worktree)
    for host in (HOST, GATEWAY):
        bare = tmp_path / "hosts" / str(urlsplit(host).hostname) / "team" / "shop.git"
        git("clone", "-q", "--bare", worktree, bare)
        git("config", "http.receivepack", "true", cwd=bare)

    class Place:
        path = worktree

        @staticmethod
        def landed(host=HOST):
            bare = tmp_path / "hosts" / str(urlsplit(host).hostname) / "team" / "shop.git"
            return set(git("for-each-ref", "--format=%(refname:short)", "refs/heads", cwd=bare).stdout.split()) - {"master", "main"}

        @staticmethod
        def invocation(**fields):
            guard = push_guard(GATEWAY, worktree)
            return ExecutionInvocation(
                "t1", 1, "l1", worktree, tmp_path / "prompt.md", tmp_path / "art" / "summary.json", tmp_path / "art",
                **{"push_guard": guard, **fields},
            )

        @staticmethod
        def env(**fields):
            return ADAPTERS["custom"]()._launch_env(Place.invocation(**fields))

    yield Place
    server.shutdown()
    server.server_close()


def test_codex_gets_the_guard_whole_through_the_launcher_npm_makes_on_windows(tmp_path, monkeypatch):
    """B231: `codex.cmd` runs in `cmd.exe`, which took a `|` of the guard for a pipe, and Codex never started."""
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    (tmp_path / "config.toml").write_text('[shell_environment_policy]\ninherit = "all"\n', encoding="utf-8")
    settings = push_guard(GATEWAY, tmp_path)
    flag, option = push_guard_override(settings)
    assert tomllib.loads(option)["shell_environment_policy"]["set"]["GIT_CONFIG_PARAMETERS"] == with_git_settings("", settings)
    assert not set(option.partition("=")[2][1:-1]) & set('"&|<>^%!()')
    if os.name == "nt":
        launcher = tmp_path / "codex.cmd"
        launcher.write_text(f'@"{sys.executable}" -c "import json, sys; print(json.dumps(sys.argv[1:]))" %*\n', encoding="utf-8")
        done = subprocess.run([str(launcher), "exec", flag, option, "-"], capture_output=True, text=True, timeout=60)
        assert json.loads(done.stdout) == ["exec", flag, option, "-"], done.stderr


@pytest.mark.parametrize("level", ["", "read", "edit", "edit_net", "full"])
@pytest.mark.parametrize("cli", ADAPTERS)
def test_commands_of_every_executor_fetch_but_do_not_push_below_full(place, cli, level):
    env = ADAPTERS[cli]()._launch_env(place.invocation(permission_level=level))
    fetched = git("ls-remote", f"{HOST}/team/shop.git", cwd=place.path, env=env)
    assert fetched.returncode == 0 and "refs/heads/" in fetched.stdout, fetched.stderr
    pushed = git("push", f"{HOST}/team/shop.git", "HEAD:refs/heads/x", cwd=place.path, env=env)
    if level == "full":
        assert place.landed() == {"x"}, pushed.stderr
    else:
        assert pushed.returncode != 0 and REFUSED in pushed.stderr, pushed.stderr
        assert place.landed() == set()


def test_the_address_does_not_matter_and_the_broker_and_this_computer_stay_open(place, tmp_path):
    with (tmp_path / "home" / ".gitconfig").open("a", encoding="utf-8") as config:
        config.write(f'[url "{HOST}/"]\n\tinsteadOf = gh:\n[url "{(tmp_path / "mirror").as_posix()}/"]\n\tinsteadOf = near:\n')
    env = place.env()
    git("remote", "add", "up", f"{HOST}/team/shop.git", cwd=place.path)
    for address in (
        "up", "gh:team/shop.git", "https://git.example.test/team/shop.git", "git@git.example.test:team/shop.git",
        "ssh://git@git.example.test/team/shop.git", "git://git.example.test/team/shop.git",
    ):
        pushed = git("push", address, "HEAD:refs/heads/x", cwd=place.path, env=env)
        assert pushed.returncode != 0 and REFUSED in pushed.stderr, (address, pushed.stderr)
    assert git("ls-remote", "gh:team/shop.git", cwd=place.path, env=env).returncode == 0
    git("init", "-q", "--bare", tmp_path / "mirror" / "shop.git")
    git("remote", "add", "origin", f"{GATEWAY}/team/shop.git", cwd=place.path)
    allowed = {"a": "origin", "b": f"{GATEWAY}/team/shop.git", "c": tmp_path / "mirror" / "shop.git", "d": "near:shop.git"}
    for branch, address in allowed.items():
        pushed = git("push", address, f"HEAD:refs/heads/{branch}", cwd=place.path, env=env)
        assert pushed.returncode == 0, (address, pushed.stderr)
    assert place.landed() == set() and place.landed(GATEWAY) == {"a", "b"}


def test_what_only_a_hook_in_the_settings_can_stop(place, tmp_path):
    """An explicit `pushurl`, a push rule of the user's own and another name at a server: Git from 2.54 on. An older one
    pushes, which the guide says too."""
    ssh = tmp_path / "ssh.py"
    ssh.write_text(
        "import shlex, subprocess, sys\n"
        "program, path = shlex.split(sys.argv[-1])\n"
        f"sys.exit(subprocess.run(['git', program[4:], {str(tmp_path / 'hosts' / 'git.example.test')!r} + '/' + path]).returncode)\n",
        encoding="utf-8",
    )
    with (tmp_path / "home" / ".gitconfig").open("a", encoding="utf-8") as config:
        config.write('[url "git@git.example.test:"]\n\tpushInsteadOf = http://git.example.test/\n')
    env = {
        **place.env(), "GIT_SSH_VARIANT": "simple",
        "GIT_SSH_COMMAND": f"'{Path(sys.executable).as_posix()}' '{ssh.as_posix()}'",
    }
    git("remote", "add", "up", "http://elsewhere.example.test/x.git", cwd=place.path)
    git("config", "remote.up.pushurl", "me@work:team/shop.git", cwd=place.path)
    own_hook = place.path / ".git" / "hooks" / "pre-push"
    own_hook.write_text("#!/bin/sh\necho the hook of the repository >&2\n", encoding="utf-8", newline="\n")
    own_hook.chmod(0o755)
    stopped = git_version() >= (2, 54)
    for address, branch in (("up", "a"), (f"{HOST}/team/shop.git", "b"), ("me@work:team/shop.git", "c")):
        pushed = git("push", address, f"HEAD:refs/heads/{branch}", cwd=place.path, env=env)
        assert (pushed.returncode != 0) is stopped, pushed.stderr
        assert ("BrainSwat delivers this work itself" in pushed.stderr) is stopped, pushed.stderr
    assert place.landed() == (set() if stopped else {"a", "b", "c"})
    pushed = git("push", f"{GATEWAY}/team/shop.git", "HEAD:refs/heads/y", cwd=place.path, env=env)
    assert pushed.returncode == 0 and "the hook of the repository" in pushed.stderr, pushed.stderr


@pytest.mark.skipif(git_version() < (2, 31), reason="Git reads numbered settings from 2.31 on")
def test_claude_code_s_sandbox_keeps_the_guard(place):
    """Measured with 2.1.358: the sandbox replaces `GIT_CONFIG_PARAMETERS` and adds to `GIT_CONFIG_COUNT`."""
    adapter = ClaudeCodeCliAdapter("a1")
    adapter._sandbox_missing = ""
    env = {**adapter._launch_env(place.invocation(permission_level="edit_net")), "GIT_CONFIG_PARAMETERS": "'a.b=c'"}
    pushed = git("push", f"{HOST}/team/shop.git", "HEAD:refs/heads/x", cwd=place.path, env=env)
    assert pushed.returncode != 0 and REFUSED in pushed.stderr, pushed.stderr
    adapter._sandbox_missing = "not here"
    assert "GIT_CONFIG_COUNT" not in adapter._launch_env(place.invocation(permission_level="edit_net"))


def test_settings_already_in_the_environment_stay(place, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_PARAMETERS", with_git_settings("", (("bswat.mine", "it's 'mine'"),)))
    env = place.env()
    assert git("config", "bswat.mine", cwd=place.path, env=env).stdout == "it's 'mine'\n"
    assert REFUSED in git("push", f"{HOST}/team/shop.git", "HEAD:refs/heads/x", cwd=place.path, env=env).stderr


def test_codex_gets_it_past_a_policy_that_drops_variables(place, tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    adapter, seen = CodexCliAdapter("a1"), []

    async def spawn(cmd, **options):
        seen.append(cmd)
        raise FileNotFoundError

    monkeypatch.setattr("ma_worker.adapters.codex_adapter.spawn_managed_process", spawn)
    (tmp_path / "prompt.md").write_text("go", encoding="utf-8")
    resumed = place.invocation(permission_level="edit", resume_session_id="s1", followup_prompt="more")
    runs = (place.invocation(permission_level="edit"), resumed, place.invocation(permission_level="full"))

    def options():
        seen.clear()
        for run in runs:
            with pytest.raises(Exception):
                asyncio.run(adapter._launch(run, "go"))
        return [[part for part in cmd if part.startswith("shell_environment_policy.")] for cmd in seen]

    assert options() == [[], [], []]
    (tmp_path / "config.toml").write_text('[shell_environment_policy]\ninherit = "core"\n', encoding="utf-8")
    first, second, full = options()
    assert first == second and len(first) == 1 and REFUSED in first[0] and full == []


# --- the real CLIs, with a stand-in for their models ------------------------------------------------------------------

CLIS = [name for name in os.environ.get("MA_TEST_PUSH_GUARD_CLIS", "").split(",") if name]
DONE = {
    "claude_code": '"type":"tool_result"', "codex": '"type":"function_call_output"', "opencode": '"role":"tool"',
    "agy": '"functionResponse"',
}


class Model(BaseHTTPRequestHandler):
    """Asks for the commands of `calls`, one after the other, and then says ok."""

    calls: list[str] = []
    last: str = ""

    def log_message(self, *args) -> None:
        pass

    def do_GET(self) -> None:
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"data": [], "models": []}')

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode("utf-8", "replace")
        cli = next((name for part, name in (
            ("messages", "claude_code"), ("responses", "codex"), ("chat/", "opencode"), ("GenerateContent", "agy"),
        ) if part in self.path), "")
        done = body.replace('": "', '":"').count(DONE.get(cli, "\0"))
        if done:
            type(self).last = body
        command = self.calls[done] if done < len(self.calls) and '"tools"' in body else None
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for data in getattr(self, cli, lambda *_: [])(command, done, body):
            name = f"event: {data['type']}\n" if "type" in data else ""
            self.wfile.write(f"{name}data: {json.dumps(data)}\n\n".encode())

    def claude_code(self, command, done, body):
        name = "bash" if '"name":"bash"' in body.replace(" ", "") else "Bash"  # DeepSeek Harness asks in the same way
        block = {"type": "tool_use", "id": f"t{done}", "name": name, "input": {}} if command else {"type": "text", "text": ""}
        delta = (
            {"type": "input_json_delta", "partial_json": json.dumps({"command": command, "description": "try"})}
            if command else {"type": "text_delta", "text": "ok"}
        )
        return [
            {"type": "message_start", "message": {
                "id": "m", "type": "message", "role": "assistant", "model": "x", "content": [], "stop_reason": None,
                "usage": {"input_tokens": 1, "output_tokens": 1},
            }},
            {"type": "content_block_start", "index": 0, "content_block": block},
            {"type": "content_block_delta", "index": 0, "delta": delta}, {"type": "content_block_stop", "index": 0},
            {"type": "message_delta", "delta": {"stop_reason": "tool_use" if command else "end_turn"}, "usage": {"output_tokens": 1}},
            {"type": "message_stop"},
        ]

    def codex(self, command, done, body):
        item = {"type": "message", "role": "assistant", "id": "i", "content": [{"type": "output_text", "text": "ok"}]}
        if command:
            arguments = json.dumps({"cmd": command, "yield_time_ms": 30000})
            item = {"type": "function_call", "id": f"f{done}", "call_id": f"c{done}", "name": "exec_command", "arguments": arguments}
        usage = {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2}
        return [
            {"type": "response.created", "response": {"id": "r"}}, {"type": "response.output_item.done", "item": item},
            {"type": "response.completed", "response": {"id": "r", "output": [item], "usage": usage}},
        ]

    def opencode(self, command, done, body):
        delta = {"role": "assistant", "content": "ok"}
        if command:
            name = "bash" if '"name":"bash"' in body.replace(" ", "") else "shell"
            call = {"name": name, "arguments": json.dumps({"command": command, "description": "try"})}
            delta = {"role": "assistant", "tool_calls": [{"index": 0, "id": f"c{done}", "type": "function", "function": call}]}
        ends = {"index": 0, "delta": {}, "finish_reason": "tool_calls" if command else "stop"}
        return [
            {"id": "c", "object": "chat.completion.chunk", "choices": [choice]}
            for choice in ({"index": 0, "delta": delta, "finish_reason": None}, ends)
        ]

    def agy(self, command, done, body):
        arguments = {"CommandLine": command, "WaitMsBeforeAsync": 10000, "toolSummary": "Try"}
        part = {"functionCall": {"name": "run_command", "args": arguments}} if command else {"text": "ok"}
        return [{
            "candidates": [{"index": 0, "content": {"role": "model", "parts": [part]}, "finishReason": "STOP"}],
            "usageMetadata": {"promptTokenCount": 1, "candidatesTokenCount": 1, "totalTokenCount": 2},
        }]


@pytest.mark.skipif(not CLIS, reason="runs the real CLIs with a stand-in model: set MA_TEST_PUSH_GUARD_CLIS=codex,...")
@pytest.mark.parametrize("guarded", [False, True])
@pytest.mark.parametrize("cli", CLIS or ["none"])
def test_a_real_cli_hands_the_guard_to_its_commands(place, tmp_path, monkeypatch, cli, guarded):
    server = ThreadingHTTPServer(("127.0.0.1", 0), type("Handler", (Model,), {}))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    api, model = f"http://127.0.0.1:{server.server_port}", server.RequestHandlerClass
    home = tmp_path / "home"
    for name in list(os.environ):
        if name.upper().startswith(("CLAUDE", "ANTHROPIC", "OPENAI", "CODEX", "OPENCODE", "GEMINI", "GOOGLE", "AGY_", "DSH_", "DEEPSEEK", "XDG_")):
            monkeypatch.delenv(name)
    for name, value in {
        "NO_PROXY": "127.0.0.1,localhost", "ANTHROPIC_BASE_URL": api, "ANTHROPIC_API_KEY": "stand-in",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "DISABLE_AUTOUPDATER": "1", "STANDIN_KEY": "stand-in",
        "AGY_LLM_GATEWAY_URL": api, "AGY_LLM_GATEWAY_API_KEY": "stand-in", "DEEPSEEK_BASE_URL": api,
        "DEEPSEEK_API_KEY": "stand-in", "DSH_HOME": home / ".dsh", "DSH_TELEMETRY_MODE": "DISABLED",
        "APPDATA": home / "AppData" / "Roaming", "LOCALAPPDATA": home / "AppData" / "Local",
    }.items():
        monkeypatch.setenv(name, str(value))
    (home / ".codex").mkdir()
    (home / ".codex" / "config.toml").write_text(
        'model = "gpt-5"\nmodel_provider = "standin"\n[model_providers.standin]\nname = "standin"\n'
        f'base_url = "{api}/v1"\nwire_api = "responses"\nenv_key = "STANDIN_KEY"\nrequires_openai_auth = false\n', encoding="utf-8",
    )
    (home / ".config" / "opencode").mkdir(parents=True)
    (home / ".config" / "opencode" / "opencode.json").write_text(json.dumps({
        "model": "standin/m", "small_model": "standin/m", "provider": {"standin": {
            "npm": "@ai-sdk/openai-compatible", "name": "standin", "options": {"baseURL": f"{api}/v1", "apiKey": "x"},
            "models": {"m": {"name": "m", "tool_call": True, "limit": {"context": 100000, "output": 1000}}},
        }},
    }), encoding="utf-8")
    model.calls = [f"git ls-remote {HOST}/team/shop.git", f"git push {HOST}/team/shop.git HEAD:refs/heads/x"]
    adapter = ADAPTERS[cli]()
    if cli == "claude_code":  # where its commands run without a sandbox only listed ones run
        adapter = ClaudeCodeCliAdapter("a1", allowed_tools=["Read", "Bash(git:*)"])
    (tmp_path / "art").mkdir()
    (tmp_path / "prompt.md").write_text("go", encoding="utf-8")
    invocation = place.invocation(permission_level="edit_net", timeout_sec=60)

    async def execute():
        handle = await adapter.start(invocation if guarded else replace(invocation, push_guard=()))
        try:
            async with asyncio.timeout(90):
                async for _ in adapter.stream_events(handle):
                    pass
        except TimeoutError:
            await adapter.cancel(handle, "too long")
        return await adapter.collect_summary(handle)

    summary = asyncio.run(execute())
    server.shutdown()
    said = model.last[model.last.rfind("git push"):][:900]
    print(f"{cli}, guard {guarded}: {summary.executor_status}, pushed: {bool(place.landed())}\n{said}")  # -rP shows it
    assert "git push" in model.last, "the CLI did not run both commands"
    if guarded:
        assert REFUSED in model.last and place.landed() == set()
