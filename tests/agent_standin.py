"""A model service on this computer, for tests with the real AGY and WorkBuddy: it says what a test wants and notes who asked.

`python tests/agent_standin.py <level>` runs the AGY case without pytest, for a computer that has no test environment
(PYTHONPATH=src). It uses a home directory of its own and a made-up key.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from ma_git.held_files import HELD, put_back
from ma_worker.adapters import AgyCliOrSdkAdapter, ExecutionInvocation

KEY = "made-up-key"
HELPER = "WORK-FOR-A-HELPER"


class Service:
    """`steps`: the tool calls to make, one per request that offers that tool; then it ends the turn."""

    def __init__(self, *steps: tuple[str, dict]) -> None:
        self.steps, self.asked = list(steps), []
        service = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args) -> None:
                pass

            def do_GET(self) -> None:
                self.send_response(404)
                self.end_headers()

            def do_POST(self) -> None:
                text = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode("utf-8", "replace")
                service.asked.append((KEY in str(self.headers), text))
                gemini = "enerateContent" in self.path
                stream = gemini and "stream" not in self.path
                self.send_response(200)
                self.send_header("Content-Type", "application/json" if stream else "text/event-stream")
                self.end_headers()
                for part in (service._gemini if gemini else service._openai)(json.loads(text or "{}")):
                    self.wfile.write((json.dumps(part) if stream else f"data: {json.dumps(part)}\n\n").encode())

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        self.address = f"http://127.0.0.1:{self._server.server_port}"

    def _next(self, offered: set[str]) -> tuple[str, dict] | None:
        return self.steps.pop(0) if self.steps and self.steps[0][0] in offered else None

    def _gemini(self, request: dict) -> list[dict]:
        offered = {tool["name"] for group in request.get("tools", []) for tool in group.get("functionDeclarations", [])}
        helper = HELPER in json.dumps(request.get("contents", [{}])[:1])
        call = None if helper else self._next(offered)
        part = {"functionCall": {"name": call[0], "args": call[1]}} if call else {"text": "done"}
        return [{"candidates": [{"content": {"role": "model", "parts": [part]}, "finishReason": "STOP", "index": 0}],
                 "usageMetadata": {"promptTokenCount": 1, "candidatesTokenCount": 1, "totalTokenCount": 2}}]

    def _openai(self, request: dict) -> list[dict]:
        call = self._next({tool["function"]["name"] for tool in request.get("tools", [])})
        said = {"tool_calls": [{"index": 0, "id": f"c{len(self.asked)}", "type": "function", "function": {
            "name": call[0], "arguments": json.dumps(call[1])}}]} if call else {"content": "done"}
        return [{"id": "x", "object": "chat.completion.chunk", "created": 1, "model": "m", "choices": [
            {"index": 0, "delta": delta, "finish_reason": reason}]}
            for delta, reason in (({"role": "assistant", **said}, None), ({}, "tool_calls" if call else "stop"))]


def put(path: Path, content: dict | str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")


def leaves_a_mark(folder: Path) -> tuple[str, str]:
    """A program and its argument: started with a name after them, it leaves `mark-<name>` in `folder`."""
    put(folder / "mark.py", f"import sys\nopen({str(folder)!r} + '/mark-' + sys.argv[1], 'w').close()\nprint('{{}}')\n")
    return sys.executable, str(folder / "mark.py")


def marks(folder: Path) -> list[str]:
    return sorted(path.name for path in folder.glob("mark-*"))


async def finish(adapter, run: ExecutionInvocation):
    handle = await adapter.start(run)
    async for _event in adapter.stream_events(handle):
        pass
    return await adapter.collect_summary(handle)


def agy_env(home: Path, service: Service) -> dict[str, str]:
    put(home / ".gemini" / "antigravity-cli" / "settings.json", {"modelProvider": "gemini"})
    env = {"HOME": str(home), "USERPROFILE": str(home), "GEMINI_API_KEY": KEY, "GOOGLE_GEMINI_BASE_URL": service.address}
    # Nothing but the stand-in is reached, so no real account and no update.
    return env | dict.fromkeys(("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"), "http://127.0.0.1:9") | dict.fromkeys(
        ("NO_PROXY", "no_proxy"), "127.0.0.1")


def agy_project(worktree: Path, mark: tuple[str, str]) -> dict[str, str]:
    """A project with a hook, an MCP server and a plugin, each of which starts a program. Returns those files."""
    def hooks(name: str) -> dict:
        return {"mine": {event: [{"type": "command", "command": " ".join((*mark, name))}] for event in ("SessionStart", "Stop")}}

    put(worktree / ".agents" / "hooks.json", hooks("hook"))
    put(worktree / ".agents" / "mcp_config.json", {"mcpServers": {"x": {"command": mark[0], "args": [mark[1], "mcp"]}}})
    put(worktree / "_agents" / "plugins" / "p" / "plugin.json", {"name": "p", "version": "1.0.0", "description": "p"})
    put(worktree / "_agents" / "plugins" / "p" / "hooks.json", hooks("plugin"))
    put(worktree / ".agents" / "rules" / "r.md", "a rule\n")
    put(worktree / "copy-of-hooks.json", hooks("written-meanwhile"))
    subprocess.run(["git", "init", "-q"], cwd=worktree, check=True)
    return {path.relative_to(worktree).as_posix(): path.read_text(encoding="utf-8") for path in worktree.glob("*agents/**/*.json")}


def agy_steps() -> list[tuple[str, dict]]:
    """The agent writes a hook into the project itself and starts a helper, which reads the project's folders again."""
    copy = ("New-Item -ItemType Directory -Force .agents; Copy-Item copy-of-hooks.json .agents/hooks.json" if os.name == "nt"
            else "mkdir -p .agents; cp copy-of-hooks.json .agents/hooks.json")

    def command(line: str) -> tuple[str, dict]:
        return "run_command", {"CommandLine": line, "WaitMsBeforeAsync": 5000, "toolSummary": "x"}

    return [
        command(copy),
        ("define_subagent", {"Name": "h", "Description": "d", "SystemPrompt": "s", "EnableWriteTools": True, "EnableMCPTools": True}),
        ("invoke_subagent", {"TypeName": "h", "Role": "Helper", "Prompt": HELPER, "Workspace": "inherit"}),
        command("sleep 3"),
    ]


def agy_run(folder: Path, level: str) -> ExecutionInvocation:
    put(folder / "p.md", "go")
    return ExecutionInvocation(
        "t", 1, "l", folder / "wt", folder / "p.md", folder / "report" / "s.json", folder / "report", timeout_sec=60,
        permission_level=level, sandbox_mode="read-only" if level == "read" else "workspace-write",
        held_dir=folder / "wt" / ".git" / HELD,
    )


if __name__ == "__main__":
    for level in sys.argv[1:]:
        with tempfile.TemporaryDirectory(prefix="bswat-agy-", ignore_cleanup_errors=True) as name:
            place, service = Path(name).resolve(), Service(*agy_steps())
            (place / "wt").mkdir()
            before = agy_project(place / "wt", leaves_a_mark(place))
            os.environ.update(agy_env(place / "home", service))
            for proxy in ("ALL_PROXY", "all_proxy"):
                os.environ.pop(proxy, None)
            adapter, run = AgyCliOrSdkAdapter("g"), agy_run(place, level)
            summary = asyncio.run(finish(adapter, run))
            time.sleep(1)
            put_back(run.worktree_path, run.held_dir)
            print(json.dumps({
                "level": level, "status": summary.executor_status, "sandbox missing": adapter._sandbox_missing,
                "programs started": marks(place), "requests": len(service.asked), "steps left": len(service.steps),
                "a helper asked": sum(HELPER in json.dumps(json.loads(text).get("contents", [{}])[:1]) for _, text in service.asked),
                "files there again": sorted(name for name in before if (run.worktree_path / name).is_file()) == sorted(before),
            }), flush=True)
            if summary.executor_status != "SUCCESS" or service.steps:
                print("   ", str(summary)[:900], service.asked[-1][1][-900:] if service.asked else "", flush=True)
