"""`bswat demo`: the example project (`ma_core/example.py`) on a server of its own, told step by step in the terminal.

It boots the same unified server as `bswat serve` (Broker + Studio + embedded Worker) on a free loopback port with a
fresh data directory, makes the example as a click in the workbench would, and opens the workbench on it. Every line it
prints is built from what the Broker recorded or from the bare repository; nothing here claims a result it did not read.

The server and its embedded Worker print to this process's stdout and stderr. Unless `--verbose` is given,
those two streams point at a log file in the data directory while the server runs, and the demo's own lines
go to the real terminal; a failure prints the end of that log.
"""

from __future__ import annotations

import argparse
import json
import locale
import os
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ma_broker.scheduling.lifecycle import OPEN_RUN_STATUSES

LOG_NAME = "demo-server.log"
LOG_TAIL_LINES = 15
WORKER_THREAD_NAME = "ma-embedded-worker"  # set in ma_core.serve.create_unified_app
STARTUP_TIMEOUT_SEC = 60
BATCH_TIMEOUT_SEC = 180
STEPS = 5


class DemoError(Exception):
    """A failure with a message fit to print as one line."""


_terminal: Any = None  # the real stdout while sys.stdout points at the log file


def _say(text: str = "") -> None:
    print(text, file=_terminal or sys.stdout, flush=True)


def _step(number: int, text: str) -> None:
    _say(f"[{number}/{STEPS}] {text}")


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _one_line(value: Any, limit: int = 300) -> str:
    text = " ".join(str(value).split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _ref_sha(git_dir: Path, ref: str) -> str | None:
    """The commit a ref points at, read with git itself."""
    proc = subprocess.run(
        ["git", "--git-dir", str(git_dir), "rev-parse", "--verify", "--quiet", ref],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    return proc.stdout.strip() or None


def _language() -> str:
    """The language of the example's texts: the system's, as far as we have it."""
    known = os.environ.get("LC_ALL") or os.environ.get("LANG") or locale.getlocale()[0] or ""
    return "zh" if known.lower().startswith(("zh", "chinese")) else "en"


def _drive(app: Any, base_url: str, data_dir: Path, stopping: threading.Event, watch: Callable[[str], None]) -> None:
    import httpx

    def wait(what: str, seconds: float, look: Callable[[], Any]) -> Any:
        deadline = time.monotonic() + seconds
        while not (found := look()):
            if stopping.is_set() or time.monotonic() > deadline:
                raise DemoError(f"{what} within {seconds}s")
            time.sleep(0.3)
        return found

    sched = app.state.scheduler
    wait("this computer did not register", STARTUP_TIMEOUT_SEC, sched.list_workers)
    _step(1, f"Server is up at {base_url}.")
    with httpx.Client(base_url=base_url, timeout=STARTUP_TIMEOUT_SEC, trust_env=False) as client:
        made = client.post("/api/live/example", headers={"X-BSwat-Lang": _language()})
    if made.status_code != 200:
        raise DemoError(f"the example could not be made: {_one_line(made.text)}")
    project_id = made.json()["project_id"]
    page = f"{base_url}/app/?project={project_id}"
    _step(2, f"The example project is open in the workbench: {page}")
    _say("      Its two agents only say and write what was prepared: no sign-in, no model, no quota. The rest is real.")
    watch(page)

    def query(sql: str) -> list[dict[str, Any]]:
        return sched.storage.query_all(sql, (project_id,))

    tasks = wait("the planner made no tasks", STARTUP_TIMEOUT_SEC,
                 lambda: query("SELECT task_id, title, status FROM tasks WHERE project_id = ? ORDER BY rowid"))
    _step(3, f"The planner made {len(tasks)} tasks: {'; '.join(task['title'] for task in tasks)}.")
    told: set[str] = set()

    def run_ended() -> dict[str, Any] | None:
        for row in query("SELECT t.task_id, t.title, t.merge_commit, a.report_json FROM tasks t JOIN attempts a ON a.task_id = t.task_id "
                         "WHERE t.project_id = ? AND t.status = 'ACCEPTED' ORDER BY t.updated_at, a.attempt_no DESC"):
            if row["task_id"] not in told:
                told.add(row["task_id"])
                _say(f"      {row['title']}: {_checks(json.loads(row['report_json']))}, merged as {str(row['merge_commit'])[:12]}.")
        return next((run for run in query("SELECT run_id, status FROM runs WHERE project_id = ?") if run["status"] not in OPEN_RUN_STATUSES), None)

    run = wait("the batch did not end", BATCH_TIMEOUT_SEC, run_ended)
    _step(4, f"The batch is {run['status']}: {len(told)} of {len(tasks)} tasks merged.")
    if run["status"] != "COMPLETED" or len(told) != len(tasks):
        raise DemoError(f"the batch ended as {run['status']}")
    work = _ref_sha(data_dir / "repos" / f"{project_id}.git", "refs/heads/agent/integration")
    source = sched.project_source(project_id)
    theirs = _ref_sha(Path(source["path"]) / ".git", "refs/heads/main")
    if not work or theirs != source["commit"]:
        raise DemoError(f"agent/integration is at {work}, and main of the example at {theirs}, not at {source['commit']}")
    _step(5, f"The result is at {work[:12]}. main of the example's own repository is still at {theirs[:12]}: "
             "it changes only when you click \"Deliver to main\".")


def _checks(report: dict[str, Any]) -> str:
    """What the Worker's own runs of the check said; the executor's word does not count."""
    fixes = report.get("local_fix_rounds_used") or 0
    again = f"failed the check {fixes} time{'s'[:fixes > 1]}, was sent back and then " if fixes else ""
    codes = ", ".join(f"'{v.get('cmd')}' exit code {v.get('exit_code')}" for v in report.get("verification_results") or [])
    return f"{again}passed ({codes})" if codes else "no check was run"


def _log_tail(log_path: Path) -> list[str]:
    try:
        lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    return [line for line in lines if line.strip()][-LOG_TAIL_LINES:]


def _remove_tree(path: Path) -> bool:
    """Delete the demo's own temporary directory. False when something still holds a file in it."""

    def make_writable(func: Any, target: str, _exc: BaseException) -> None:
        os.chmod(target, stat.S_IWRITE)  # git writes its objects read-only; Windows refuses to delete those
        func(target)

    for pause in (0.0, 0.2, 0.5, 1.0, 2.0):  # Windows releases a closed file's handle a moment late
        time.sleep(pause)
        try:
            shutil.rmtree(path, onexc=make_writable)
        except OSError:
            continue
        return True
    return not path.exists()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="bswat demo",
        description="Watch a small batch from the first word to the delivery: opens the workbench on an example project "
        "whose agents only say and write what was prepared. Free: no agent and no sign-in needed.",
    )
    parser.add_argument("--port", type=int, default=None, help="HTTP port (default: a free one)")
    parser.add_argument(
        "--data-dir", type=Path, default=None,
        help="Data directory (default: a new temporary one, removed when the demo ends without a failure). "
        "A directory given here is never removed",
    )
    parser.add_argument("--keep", action="store_true", help="Keep the temporary data directory when the demo ends")
    parser.add_argument(
        "--verbose", action="store_true",
        help=f"Show the server's and the Worker's own output between the steps instead of writing it to {LOG_NAME} "
        "in the data directory",
    )
    parser.add_argument("--no-browser", action="store_true", help="Do not open the workbench in a browser")
    parser.add_argument("--exit-when-done", action="store_true", help="Stop the server once the batch is done")
    args = parser.parse_args(list(sys.argv[1:] if argv is None else argv))

    temporary = args.data_dir is None
    data_dir = Path(tempfile.mkdtemp(prefix="bswat-demo-")) if temporary else args.data_dir.resolve()
    remove_at_end = temporary and not args.keep
    log_path = None if args.verbose else data_dir / LOG_NAME

    _say("BrainSwat demo: a small batch from start to end, on this computer only.")
    _say(f"Data directory: {data_dir}" + (" (temporary; removed when the demo ends)" if remove_at_end else ""))

    global _terminal
    log_file = None
    streams = (sys.stdout, sys.stderr)
    if log_path is not None:
        try:
            data_dir.mkdir(parents=True, exist_ok=True)
            log_file = open(log_path, "a", encoding="utf-8", errors="replace", buffering=1)
        except OSError as exc:
            _say(f"Demo failed: could not write {log_path}: {exc}")
            return 1
        # Before the server is built: uvicorn binds its log handler to sys.stderr when its Config is created.
        _terminal = sys.stdout
        sys.stdout = sys.stderr = log_file
    state: dict[str, Any] = {}
    try:
        code = _serve(args, data_dir, state)
    finally:
        if log_file is not None:
            sys.stdout, sys.stderr = streams
            _terminal = None
            log_file.close()

    # The server has stopped. Before deleting anything, wait for the Worker thread too: `bswat serve` gives its
    # shutdown 15 seconds and then moves on, and on Windows a file that is still open cannot be deleted.
    worker_stopped = True
    for thread in threading.enumerate():
        if thread.name == WORKER_THREAD_NAME:
            thread.join(30)
            worker_stopped = worker_stopped and not thread.is_alive()

    if code != 0:
        _say(f"Data directory kept: {data_dir}")
        if log_path is not None:
            _say(f"Server and Worker log: {log_path}")
            tail = _log_tail(log_path)
            if tail:
                _say(f"Last {len(tail)} line(s) of that log:")
                for line in tail:
                    _say(f"  {line}")
        return code
    if remove_at_end:
        storage = getattr(getattr(getattr(state.get("app"), "state", None), "scheduler", None), "storage", None)
        try:
            if storage is not None:
                storage.close()  # the Broker's SQLite file
        except Exception:
            pass
        if worker_stopped and _remove_tree(data_dir):
            _say("Temporary data directory removed.")
        else:
            _say(f"Could not remove the temporary data directory; delete it yourself: {data_dir}")
    elif temporary:
        _say(f"Data directory kept (--keep): {data_dir}")
    return code


def _serve(args: argparse.Namespace, data_dir: Path, state: dict[str, Any]) -> int:
    """Run the server and the driver until the server stops. Returns the demo's exit code."""
    import uvicorn

    from ma_core.config import BrokerConfig
    from ma_core.serve import create_unified_app

    port = args.port or _free_port()
    base_url = f"http://127.0.0.1:{port}"

    def fail(reason: Any) -> int:
        _say(f"Demo failed: {_one_line(reason)}")
        return 1

    try:
        cfg = BrokerConfig()
        cfg.network_mode = "local"
        cfg.host = "127.0.0.1"
        cfg.port = port
        cfg.data_dir = data_dir
        cfg.allow_loopback_dev = True
        app = state["app"] = create_unified_app(cfg, auto_seed_project=False, start_local_worker=True)
    except Exception as exc:
        return fail(f"could not start the server: {exc}")

    server = uvicorn.Server(uvicorn.Config(app, host=cfg.host, port=port, log_level="warning"))
    stopping = threading.Event()  # set once the server has stopped, so a late driver stays quiet
    outcome: dict[str, Any] = {}

    def watch(page: str) -> None:
        if not args.no_browser:
            try:
                webbrowser.open(page)
            except Exception:
                pass

    def driver() -> None:
        try:
            _drive(app, base_url, data_dir, stopping, watch)
        except BaseException as exc:  # one readable line, never a traceback from this thread
            if not stopping.is_set() and not server.should_exit:  # not a Ctrl-C in the middle of the run
                reason = exc if isinstance(exc, DemoError) else f"{type(exc).__name__}: {exc}"
                outcome["code"] = fail(reason)
            server.should_exit = True
            return
        outcome["code"] = 0
        if args.exit_when_done:
            _say("Done. Stopping the server (--exit-when-done).")
            server.should_exit = True
            return
        _say()
        _say("Look around in the workbench: the tasks, the changes, and \"Deliver to main\" for the result.")
        _say("For a project of your own: stop this one and run `bswat serve`.")
        removes = args.data_dir is None and not args.keep
        _say("The server keeps running; press Ctrl-C to stop it" + (" and remove the data directory." if removes else "."))

    driver_thread = threading.Thread(target=driver, name="bswat-demo-driver", daemon=True)
    driver_thread.start()
    try:
        server.run()
    except KeyboardInterrupt:
        pass
    except SystemExit:  # uvicorn exits this way when it cannot bind the port; it has logged the reason
        stopping.set()
        return fail(f"the server could not start on port {port}")
    stopping.set()
    driver_thread.join(10)  # it ends on its own once the server is gone; its lines must not trail the summary
    if "code" not in outcome:
        return fail("the server stopped before the demo finished")
    return outcome["code"]


if __name__ == "__main__":
    sys.exit(main())
