"""Operator-only CLI maintenance and credential-free login discovery."""

import asyncio
import subprocess
import threading
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from ma_core.config import BrokerConfig, WorkerConfig, utc_now_iso
from ma_core.serve import create_unified_app
from ma_worker import cli_install, discovery
from ma_worker.daemon import WorkerDaemon


@pytest.fixture
def broker(tmp_path):
    app = create_unified_app(BrokerConfig(data_dir=tmp_path, network_mode="lan"), auto_seed_project=False)
    sched = app.state.scheduler
    sched.register_worker({
        "schema_version": "1.0", "node_id": "node-a", "host_os": "linux", "reported_at": utc_now_iso(),
        "executors": [{
            "agent_id": "busy", "executor_type": "agy", "adapter_mode": "cli_exec", "health": "READY",
            "capabilities": [], "max_concurrency": 2, "current_load": 1,
        }],
    })
    try:
        yield TestClient(app, headers={"Authorization": f"Bearer {app.state.operator_token}"}), sched
    finally:
        app.state.storage.close()


NODE = "/api/live/nodes/node-a"


@pytest.mark.parametrize(("route", "status"), [("agy/update", 409), ("other/install", 400)])
def test_refused_request(broker, route, status):
    client, sched = broker
    assert client.post(f"{NODE}/cli/{route}").status_code == status
    assert not sched.list_node_diagnostics("node-a")


def test_operator_only(broker):
    client, _ = broker
    assert client.post(f"{NODE}/cli/codex/install", headers={"Authorization": "Bearer wrong"}).status_code == 401
    body = {"kind": "install_cli", "payload": {"cli": "codex"}}
    assert client.post(f"{NODE}/diagnostics", json=body).status_code == 400


@pytest.mark.parametrize(("host", "origin", "status"), [
    ("127.0.0.1:8443", "http://127.0.0.1:8443", 400),  # past the gate: this CLI does not exist
    ("localhost:8443", "http://localhost:8443", 400),
    ("127.0.0.1:8443", "https://evil.example", 403),
    ("evil.example", "http://evil.example", 403),  # a site whose name points at this machine
    ("127.0.0.1:8443", None, 401),
])
def test_local_studio_page_needs_no_token(tmp_path, host, origin, status):
    """B143: local mode gives the user no token, so its own page must be enough."""
    app = create_unified_app(BrokerConfig(data_dir=tmp_path), auto_seed_project=False)
    headers = {"Host": host, **({"Origin": origin} if origin else {})}
    try:
        assert TestClient(app).post(f"{NODE}/cli/other/install", headers=headers).status_code == status
    finally:
        app.state.storage.close()


def test_long_install_stays_exclusive(broker):
    client, sched = broker
    assert client.post(f"{NODE}/cli/codex/install").status_code == 200
    diag, = sched.get_worker_runtime_config("node-a")["pending_diagnostics"]
    assert diag["payload"] == {"cli": "codex"}
    with sched.storage.transaction() as conn:
        conn.execute("UPDATE node_diagnostics SET dispatched_at = dispatched_at - 800 WHERE diag_id = ?", (diag["diag_id"],))
    assert not sched.get_worker_runtime_config("node-a")["pending_diagnostics"]
    assert client.post(f"{NODE}/cli/claude_code/update").status_code == 409


def test_a_worker_that_can_installs_several_at_once(broker):
    """B209: each agent still only once at a time."""
    client, sched = broker
    node = sched.storage.loads(sched.storage.query_one("SELECT registration_json FROM worker_nodes")["registration_json"])
    sched.register_worker({**node, "worker_capabilities": ["worker.parallel_install"]})
    assert [client.post(f"{NODE}/cli/{cli}/install").status_code for cli in ("codex", "claude_code", "codex")] == [200, 200, 409]
    assert {d["payload"]["cli"] for d in sched.get_worker_runtime_config("node-a")["pending_diagnostics"]} == {"codex", "claude_code"}


def test_an_installation_that_goes_on_is_not_given_up(broker):
    client, sched = broker
    diag_id = client.post(f"{NODE}/cli/codex/install").json()["diag_id"]
    sched.get_worker_runtime_config("node-a")
    with sched.storage.transaction() as conn:
        conn.execute("UPDATE node_diagnostics SET dispatched_at = dispatched_at - 3600")
    sched.record_diagnostic_progress(diag_id=diag_id, progress={"install": {"step": "install"}})
    sched.get_worker_runtime_config("node-a")
    assert sched.get_diagnostic(diag_id)["status"] == "RUNNING"


def test_an_installation_ends_with_the_worker_that_ran_it(broker):
    """A restart cuts it off: it is said at once, and not begun again by itself. The new process's own ones go on."""
    client, sched = broker
    diag_id = client.post(f"{NODE}/cli/codex/install").json()["diag_id"]
    first, second = uuid4(), uuid4()
    assert [d["diag_id"] for d in sched.get_worker_runtime_config("node-a", startup_env_probe=first)["pending_diagnostics"]
            if d["kind"] == "install_cli"] == [diag_id]
    sched.get_worker_runtime_config("node-a", startup_env_probe=first)  # the same process asks again
    assert sched.get_diagnostic(diag_id)["status"] == "RUNNING"
    given = sched.get_worker_runtime_config("node-a", startup_env_probe=second)["pending_diagnostics"]
    assert "install_cli" not in {d["kind"] for d in given}
    ended, = [a for a in sched.activities.view() if a["id"] == f"diag:{diag_id}"]
    assert (ended["state"], ended["error"]["message"].split(":")[0]) == ("failed", "interrupted")
    assert client.post(f"{NODE}/cli/codex/install").status_code == 200


@pytest.mark.parametrize("system", ["linux", "darwin", "windows"])
def test_official_commands(system):
    table = cli_install.COMMANDS[system]
    for cli in ("claude_code", "codex", "agy"):
        install, update = table["install_cli"][cli], table["update_cli"][cli]
        assert install.docs.startswith("https://") and update.docs.startswith("https://")
        assert install.argv[0] == ("powershell" if system == "windows" else "bash")
        if cli == "codex":  # B146: a new machine has no npm; nobody answers the installer's questions
            assert update == install and "CODEX_NON_INTERACTIVE" in install.argv[-1] and "npm" not in install.argv[-1]
        else:
            assert update.argv == ("agy" if cli == "agy" else "claude", "update")


@pytest.fixture
def installer(monkeypatch):
    monkeypatch.setattr(cli_install.platform, "system", lambda: "Linux")
    monkeypatch.setattr(cli_install, "add_vendor_dirs_to_path", lambda: None)
    fake = SimpleNamespace(paths={"bash": "bash", "curl": "curl"}, version="1", new="2", code=0, calls=[])

    def run(argv, **kwargs):
        if argv == ["codex", "--version"]:
            return subprocess.CompletedProcess(argv, 0, fake.version)
        fake.calls.append(argv)
        if fake.new:
            fake.paths["codex"] = "codex"
            fake.version = fake.new
        return subprocess.CompletedProcess(argv, fake.code, b"\n".join(str(i).encode() for i in range(100)))

    monkeypatch.setattr(discovery.shutil, "which", fake.paths.get)
    monkeypatch.setattr(discovery.subprocess, "run", run)
    monkeypatch.setattr(discovery, "_CLI_VERSION_CACHE", {})
    monkeypatch.setattr(cli_install, "_CLI_VERSION_CACHE", discovery._CLI_VERSION_CACHE)
    return fake


@pytest.fixture
def worker(tmp_path):
    return WorkerDaemon(WorkerConfig(
        node_id="node-a", local_root=tmp_path, broker_url="http://broker",
        worker_token_ref="literal:test", hmac_secret_ref="literal:test",
    ), transport=httpx.MockTransport(lambda request: httpx.Response(200, json={})))


def test_probe_requests_reregistration(worker, monkeypatch):
    monkeypatch.setattr("ma_worker.diagnostics.discover_host_tools", lambda: [])
    assert worker._reregister_due is False
    asyncio.run(worker.run_diagnostic({"diag_id": "diag-probe", "kind": "probe"}))
    assert worker._reregister_due is True


def test_diagnostic_ignores_injected_command(worker, installer):
    result = asyncio.run(worker.run_diagnostic({
        "diag_id": "diag-install", "kind": "install_cli", "payload": {"cli": "codex", "command": ["evil"]},
    }))
    assert installer.calls == [list(cli_install.COMMANDS["linux"]["install_cli"]["codex"].argv)]
    assert result["summary"] == "installed: 2" and worker._reregister_due


@pytest.mark.parametrize("accepts", [["install.waiting"], []])  # []: a Broker that refuses a step it does not know
def test_what_comes_from_npm_waits_for_its_turn_and_nothing_else_does(worker, monkeypatch, accepts):
    """Two agents from npm share its folders and one Node.js; the vendors' own installers share nothing."""
    order, steps, go_on = [], {}, threading.Event()

    def install(kind, cli, report):
        order.append(cli)
        steps[cli] = report.live()["install"]
        if cli == "dsh":  # the first one from npm is done only when the one that needs no npm is, and the other waits
            assert go_on.wait(10)
        if cli == "codex":
            go_on.set()
        return True, "installed: 1", ""

    monkeypatch.setattr("ma_worker.daemon.run_cli_install", install)
    monkeypatch.setattr("ma_worker.daemon.through_npm", lambda kind, cli: cli != "codex")
    worker._broker_accepts = frozenset(accepts)

    async def exercise():
        run = lambda cli: asyncio.create_task(worker.run_diagnostic({"diag_id": cli, "kind": "install_cli", "payload": {"cli": cli}}))  # noqa: E731
        first = run("dsh")
        while not order:
            await asyncio.sleep(0)
        second = run("codebuddy")
        while not worker._npm_free._waiters:
            await asyncio.sleep(0)
        assert order == ["dsh"]
        await asyncio.gather(first, second, run("codex"))

    asyncio.run(asyncio.wait_for(exercise(), 20))
    assert order == ["dsh", "codex", "codebuddy"]
    assert steps["codebuddy"] == ({"step": "waiting"} if accepts else {}) and steps["dsh"] == {}


def test_which_installations_go_through_npm(installer):
    installer.paths["npm"] = "npm"
    assert [cli_install.through_npm("install_cli", cli) for cli in ("codex", "claude_code", "agy", "dsh", "codebuddy", "other")] \
        == [False, False, False, True, True, False]


@pytest.mark.parametrize(("new", "summary"), [("2", "updated: 1 -> 2"), ("1", "already_current: 1")])
def test_update_refreshes_version(installer, new, summary):
    installer.paths["codex"] = "codex"
    installer.new = new
    assert discovery.discover_cli_version("codex") == "1"
    assert cli_install.run_cli_install("update_cli", "codex")[:2] == (True, summary)
    assert discovery.discover_cli_version("codex") == new


def test_codex_is_updated_the_way_it_was_installed(installer, tmp_path):
    installed = tmp_path / "node_modules" / "codex.js"
    installed.parent.mkdir()
    installed.touch()
    link = tmp_path / "codex"
    try:
        link.symlink_to(installed)
    except OSError as exc:
        if getattr(exc, "winerror", None) != 1314:
            raise
        # A directory junction also exercises realpath without the symlink privilege.
        subprocess.check_call(["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(installed.parent)])
        link = link / installed.name
    for path, command in ((str(link), "npm install -g @openai/codex"), ("codex.CMD", "npm install -g @openai/codex"),
                          ("/opt/homebrew/Caskroom/codex/1/codex", "")):
        installer.paths["codex"] = path
        assert cli_install.cli_support("codex")["update_command"] == command
    installer.paths["codex"] = "/home/me/.codex/packages/standalone/current/bin/codex"
    assert "install.sh" in cli_install.cli_support("codex")["update_command"]


def test_a_cli_is_found_where_its_installer_put_it(tmp_path, monkeypatch):
    """B146: the Worker's own PATH does not change when an installer writes one for new terminals."""
    monkeypatch.setattr(cli_install.Path, "home", lambda: tmp_path)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("PATH", "/usr/bin")
    cli_install.add_vendor_dirs_to_path()
    assert cli_install.os.environ["PATH"] == "/usr/bin"  # nothing there yet
    (tmp_path / ".local" / "bin").mkdir(parents=True)
    cli_install.add_vendor_dirs_to_path()
    cli_install.add_vendor_dirs_to_path()
    assert cli_install.os.environ["PATH"].split(cli_install.os.pathsep) == ["/usr/bin", str(tmp_path / ".local" / "bin")]


def test_install_not_on_path(installer):
    installer.new = None
    passed, summary, _ = cli_install.run_cli_install("install_cli", "codex")
    assert not passed and summary.startswith("installed_not_on_path")


def test_missing_prerequisite(installer):
    del installer.paths["curl"]
    passed, summary, _ = cli_install.run_cli_install("install_cli", "codex")
    assert not passed and "missing_prerequisite: curl" in summary and not installer.calls


def test_deepseek_harness_is_installed_with_npm_only_where_its_node_is_new_enough(installer, monkeypatch):
    installer.paths.update(node="node", npm="npm")
    versions = {"node": "v20.20.2"}
    probe = discovery._probe_version
    monkeypatch.setattr(discovery, "_probe_version", lambda path, *a, **k: versions.get(path) or probe(path, *a, **k))
    passed, summary, _ = cli_install.run_cli_install("install_cli", "dsh")
    assert not passed and "needs Node.js 24.22.3" in summary and "nodejs.org" in summary and not installer.calls
    versions["node"] = "v24.24.0"  # updated meanwhile: the answer above is not remembered
    cli_install.run_cli_install("install_cli", "dsh")
    assert installer.calls == [["npm", "install", "-g", "@deepseek-ai/dsh"]]


@pytest.mark.parametrize(("launcher", "found"), [
    ("#!/bin/sh\n# the distributed shell\n", "other_program"), ("#!/usr/bin/env node\nimport '@deepseek-ai/dsh'\n", "already_current"),
])
def test_another_program_of_that_name_is_not_taken_for_it(installer, monkeypatch, tmp_path, launcher, found):
    first = tmp_path / "dsh"
    first.write_text(launcher, encoding="utf-8")
    installer.paths.update(node="node", npm="npm", dsh=str(first))
    versions = {"node": "v24.24.0", str(first): "0.25"}
    monkeypatch.setattr(discovery, "_probe_version", lambda path, *a, **k: versions.get(path, ""))
    passed, summary, _ = cli_install.run_cli_install("install_cli", "dsh")
    assert (passed, summary.split(":")[0]) == (found == "already_current", found)


def test_an_agent_whose_node_is_still_too_old_does_not_count_as_installed(installer, monkeypatch, tmp_path):
    """The list of programs would go on saying that it cannot run."""
    launcher = tmp_path / "dsh"
    launcher.write_text("#!/usr/bin/env node\nimport '@deepseek-ai/dsh'\n", encoding="utf-8")
    installer.paths.update(node="node", npm="npm", dsh=str(launcher))
    versions = {"node": "v24.24.0", str(launcher): "0.25"}
    monkeypatch.setattr(discovery, "_probe_version", lambda path, *a, **k: versions.get(path, ""))
    run = cli_install.subprocess.run

    def changes_node(argv, **kwargs):
        done = run(argv, **kwargs)
        if "install" in argv:
            versions["node"] = "v22.20.0"
            discovery._CLI_VERSION_CACHE.clear()
        return done

    monkeypatch.setattr(cli_install.subprocess, "run", changes_node)
    passed, summary, _ = cli_install.run_cli_install("install_cli", "dsh")
    assert not passed and summary.startswith("missing_prerequisite") and "Node.js" in summary


def test_failure_tail_only(installer):
    installer.code = 1
    passed, summary, tail = cli_install.run_cli_install("install_cli", "codex")
    assert not passed and summary.startswith("failed")
    assert tail.splitlines() == [str(i) for i in range(60, 100)]


@pytest.mark.parametrize(("codex", "claude", "agy", "expected"), [
    ("Logged in using ChatGPT", '{"loggedIn":false}', 2, ("logged_in", "logged_out", "unknown")),
    ("Not logged in", '{"loggedIn":true}', 1, ("logged_out", "logged_in", "logged_out")),
    ("unexpected", "invalid", 0, ("unknown", "unknown", "logged_in")),
])
def test_login_discovery(monkeypatch, codex, claude, agy, expected):
    signals = {
        "codex login status": (0, "", codex),
        "claude auth status": (0, claude, ""),
        "agy login --status": (agy, "", "Not signed in" if agy == 1 else ""),
    }
    monkeypatch.setattr(discovery.shutil, "which", lambda name: name if name in ("codex", "claude", "agy") else None)
    monkeypatch.setattr(discovery, "_tool_version", lambda path: "1")
    monkeypatch.setattr(discovery, "_SIGNED_IN", {})
    monkeypatch.setattr(subprocess, "run", lambda argv, **kw: subprocess.CompletedProcess(argv, *signals[" ".join(argv)]))
    tools = {t["binary"]: t for t in discovery.discover_host_tools(include_mock=False)}
    for binary, command, state in zip(("codex", "claude", "agy"), ("codex login", "claude auth login", "agy login"), expected):
        assert tools[binary]["login_command"] == command
        assert tools[binary]["login_state"] == state


def test_a_sign_in_is_not_asked_for_at_every_registration(monkeypatch, tmp_path):
    asked, now, login = [], [1000.0], ["logged_in"]
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    monkeypatch.setattr(discovery, "_SIGNED_IN", {})
    monkeypatch.setattr(discovery, "monotonic", lambda: now[0])
    monkeypatch.setattr(discovery, "_login_state", lambda cli, path: asked.append(cli) or login[0])

    def state():
        return discovery._reported_login_state("codex", "codex")

    assert [state(), state(), len(asked)] == ["logged_in", "logged_in", 1]
    login[0] = "logged_out"
    (tmp_path / "auth.json").write_text("{}")  # signed out, or in as someone else: asked at once
    assert [state(), state(), len(asked)] == ["logged_out", "logged_out", 3]  # and as long as nobody is signed in
    login[0] = "logged_in"
    assert [state(), state(), len(asked)] == ["logged_in", "logged_in", 4]
    now[0] += 121
    assert (state(), len(asked)) == ("logged_in", 5)


def test_unsupported_command_reports_vendor_docs(monkeypatch):
    monkeypatch.setattr(cli_install.platform, "system", lambda: "FreeBSD")
    passed, summary, tail = cli_install.run_cli_install("install_cli", "agy")
    assert not passed and not tail
    assert summary == "unsupported: https://antigravity.google/docs/cli/getting-started"


def test_discovery_reports_host_support(monkeypatch):
    monkeypatch.setattr(cli_install.platform, "system", lambda: "Linux")
    monkeypatch.setattr(discovery.shutil, "which", lambda name: name if name == "codex" else None)
    monkeypatch.setattr(discovery, "_tool_version", lambda path: "1")
    monkeypatch.setattr(discovery, "_login_state", lambda *args: "unknown")
    table = cli_install.COMMANDS["linux"]
    docs = table["update_cli"]["agy"].docs
    monkeypatch.setitem(table["update_cli"], "agy", cli_install.Command((), docs))
    tools = {t["executor_type"]: t for t in discovery.discover_host_tools(include_mock=False)}
    for cli in ("claude_code", "codex", "agy"):
        assert tools[cli]["install_supported"] is True
        assert tools[cli]["update_supported"] is (cli != "agy")
        assert tools[cli]["docs_url"] == (docs if cli == "agy" else table["install_cli"][cli].docs)
    # What the operator confirms before Studio queues the install (F53): the script itself, not the bash wrapper.
    assert tools["claude_code"]["install_command"] == "curl -fsSL https://claude.ai/install.sh | bash"
    assert tools["codex"]["update_command"] == tools["codex"]["install_command"]
    assert tools["agy"]["update_command"] == ""


def test_agy_error_does_not_imply_logout(monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda argv, **kw: subprocess.CompletedProcess(argv, 1, "", "Network error"))
    assert discovery._login_state("agy", "agy") == "unknown"
