"""BrainSwat inside WSL (`ma_core/desktop_wsl.py`): the scripts really run, in a home folder of their own; only `wsl.exe` is
replaced."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from ma_core import desktop, desktop_wsl as wsl, windows_service
from tests.test_desktop_app import machine  # noqa: F401 - a fixture

SOURCE = Path(desktop.__file__).resolve().parents[1]
posix = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="what runs in WSL is for Linux")


@pytest.fixture
def ubuntu(tmp_path, monkeypatch):
    """A distribution called Ubuntu with an empty home folder. Its programs are those of this computer."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    for name in ("BSWAT_APP_NAME", "BSWAT_APP_WSL_DIR", *[name for name in os.environ if name.startswith(("UV_", "XDG_"))]):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(wsl, "distributions", lambda: [wsl.Distribution("Ubuntu", 2, True), wsl.Distribution("Old one's", 1)])
    monkeypatch.setattr(wsl, "command", lambda name, *argv: list(argv))
    return home


@pytest.fixture
def package(tmp_path):
    """The program's files for WSL, with an installation script that downloads nothing."""
    folder = tmp_path / "package"
    folder.mkdir()
    (folder / "brainswat-1.0-py3-none-any.whl").write_bytes(b"\0wheel\n")
    (folder / "install.sh").write_text(f"""set -e
[ "$(basename "$BSWAT_WHEEL")" = brainswat-1.0-py3-none-any.whl ] && [ -s "$BSWAT_WHEEL" ]
[ ! -e "$HOME/broken" ] || {{ cat "$HOME/broken"; exit 1; }}
mkdir -p "$UV_TOOL_DIR/brainswat/bin" "$UV_TOOL_BIN_DIR"
printf '#!/bin/sh\\nshift\\nPYTHONPATH="{SOURCE}" exec "{sys.executable}" "$@"\\n' > "$UV_TOOL_DIR/brainswat/bin/python"
echo 'echo bswat 1.0' > "$UV_TOOL_BIN_DIR/bswat"
chmod +x "$UV_TOOL_DIR/brainswat/bin/python" "$UV_TOOL_BIN_DIR/bswat"
""", encoding="utf-8")
    return folder


def put_in(package, log, build="1.0 abc"):
    told = []
    return wsl.ready("Ubuntu", build, package, log, lambda key, **values: told.append(key)), told


@posix
def test_it_is_installed_once_into_a_folder_of_its_own(ubuntu, package, tmp_path):
    place, told = put_in(package, tmp_path / "log")
    assert place == str(ubuntu / ".local/share/brainswat-app") and told == ["wsl_starting", "wsl_installing"]
    assert not (ubuntu / ".local/bin").exists(), "the command line's own copy is there"
    assert sorted(os.listdir(place)) == ["bin", "installed", "tools"]
    assert put_in(package, tmp_path / "log") == (place, ["wsl_starting"])
    assert put_in(package, tmp_path / "log", "1.1 def") == (place, ["wsl_starting", "wsl_updating"])


@posix
def test_uninstalling_leaves_the_data_until_that_is_wanted_too(ubuntu, package, tmp_path):
    place, _ = put_in(package, tmp_path / "log")
    assert wsl.remove("Ubuntu") is False and not Path(place).exists()
    put_in(package, tmp_path / "log")
    (Path(place) / "data/local_worker/tools/node").mkdir(parents=True)
    (Path(place) / "data/broker.db").touch()
    assert wsl.remove("Ubuntu") is True
    assert [str(path.relative_to(place)) for path in sorted(Path(place).rglob("*"))] == ["data", "data/broker.db", "data/local_worker", "data/local_worker/tools"]
    assert wsl.look("Ubuntu", everything=False).data
    assert wsl.remove_data("Ubuntu") is False and not Path(place).exists() and ubuntu.exists()


def test_a_distribution_that_is_gone_or_silent_does_not_hold_the_uninstaller_up(ubuntu, machine, monkeypatch):  # noqa: F811
    desktop._remember(inside=["Gone", "Silent"], build="1")
    monkeypatch.setattr(wsl, "distributions", lambda: [wsl.Distribution("Silent", 2)])

    def answers(argv, timeout, **_):
        if argv[0] == "Silent":
            raise subprocess.TimeoutExpired(argv, timeout)
        return subprocess.CompletedProcess(argv, 0xFFFFFFFF, b"There is no distribution with the supplied name.")

    monkeypatch.setattr(wsl, "command", lambda name, *argv: [name, *argv])
    monkeypatch.setattr(wsl.subprocess, "run", answers)
    assert desktop.main(["uninstall"]) == 0 and windows_service.read_definition("app") is None
    assert not wsl.remove_data("Gone") and wsl.remove_data("Silent"), "nobody is told that it was deleted"
    assert desktop.main(["uninstall-wsl-data"]) == 1


@posix
def test_what_is_in_it_is_found_as_in_a_terminal(ubuntu, monkeypatch):
    tools, windows = ubuntu / "my tools", ubuntu / "windows"
    for folder, name in ((tools, "claude"), (windows, "codex")):
        folder.mkdir()
        (folder / name).write_text("#!/bin/sh\n")
        (folder / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"/usr/bin:/bin:/mnt/c{windows}")  # Windows' own programs are on the path in WSL
    shell = ubuntu / "shell"
    shell.write_text(f'#!/bin/sh\necho Welcome\nexport PATH="{tools}:$PATH" https_proxy="http://proxy:1" OTHER="; exit 1"\neval "$2"\n')
    shell.chmod(0o755)
    monkeypatch.setattr(wsl, "_LOOK", wsl._LOOK.replace('$(getent passwd "$(id -u)" | cut -d: -f7)', str(shell)) + 'echo "proxy=$https_proxy$OTHER"\n')
    found = wsl.look("Ubuntu")
    assert found.agents == ["Claude Code"] and found.git.startswith("git version") and found.free_mb > 0 and not found.installed


@posix
@pytest.mark.parametrize("said, key", [
    ("curl: (6) Could not resolve host: astral.sh", "wsl_no_net"),
    ("error: Failed to fetch: `https://pypi.org/simple/x/`\n  Caused by: operation timed out", "wsl_no_net"),
    ("error: failed to copy: No space left on device (os error 28)", "wsl_no_room"),
    ("something else", "wsl_not_installed"),
])
def test_why_it_was_not_installed(ubuntu, package, tmp_path, said, key):
    (ubuntu / "broken").write_text(said)
    with pytest.raises(wsl.Trouble) as trouble:
        put_in(package, tmp_path / "log")
    assert trouble.value.key == key and trouble.value.detail == said
    (ubuntu / "broken").unlink()
    assert put_in(package, tmp_path / "log")[0], "and once more"


@pytest.mark.parametrize("found, key, command", [
    (wsl.Found("/x", git="", curl=True), "wsl_no_git", "sudo apt install git"),
    (wsl.Found("/x", git="git version 2.17.1", curl=True), "wsl_old_git", ""),
    (wsl.Found("/x", git="git version 2.25.1"), "wsl_no_curl", "sudo apt install curl"),
    (wsl.Found("/x", git="git version 2.43.0", curl=True, free_mb=300), "wsl_no_room", ""),
])
def test_what_is_missing_is_said_before_anything_is_installed(ubuntu, package, tmp_path, monkeypatch, found, key, command):
    monkeypatch.setattr(wsl, "look", lambda name, **_: found)
    monkeypatch.setattr(wsl, "install", lambda *_: pytest.fail("installed"))
    with pytest.raises(wsl.Trouble) as trouble:
        put_in(package, tmp_path / "log")
    assert (trouble.value.key, trouble.value.command) == (key, command)


def test_a_distribution_that_cannot_be_used(ubuntu, package, tmp_path, monkeypatch):
    for name, key, command in (("Old one's", "wsl_old", "wsl --set-version 'Old one''s' 2"), ("Gone", "wsl_gone", "")):
        with pytest.raises(wsl.Trouble) as trouble:
            wsl.ready(name, "1", package, tmp_path / "log", lambda *_, **__: None)
        assert (trouble.value.key, trouble.value.command) == (key, command)

    def answers(code, out):
        monkeypatch.setattr(wsl.subprocess, "run", lambda argv, **_: subprocess.CompletedProcess(argv, code, out))

    answers(0xFFFFFFFF, "出错了。\r\nWsl/Service/E_FAIL\r\n".encode("utf-16-le"))  # an older wsl.exe
    with pytest.raises(wsl.Trouble) as trouble:
        wsl.look("Ubuntu")
    assert trouble.value.key == "wsl_broken" and trouble.value.values["said"] == "出错了。 Wsl/Service/E_FAIL"

    calls = []

    def once(argv, **_):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, *((0xFFFFFFFF, b"Wsl/Service/WSAETIMEDOUT") if len(calls) == 1 else (0, b"place=/x\ninstalled=1\n")))

    monkeypatch.setattr(wsl.subprocess, "run", once)
    assert wsl.ready("Ubuntu", "1", package, tmp_path / "log", lambda *_, **__: None) == "/x" and len(calls) == 2

    def silent(argv, timeout, **_):
        raise subprocess.TimeoutExpired(argv, timeout)

    monkeypatch.setattr(wsl.subprocess, "run", silent)
    with pytest.raises(wsl.Trouble) as trouble:
        wsl.look("Ubuntu")
    assert (trouble.value.key, trouble.value.command) == ("wsl_silent", "wsl --shutdown")


def test_every_text_is_there_in_both_languages_with_the_same_places():
    import string

    for key, (chinese, english) in desktop.WORDS.items():
        places = [sorted(name for _, name, _, _ in string.Formatter().parse(text) if name) for text in (chinese, english)]
        assert places[0] == places[1], key


# ---- the application


def asked(capsys, *argv):
    code = desktop.main(list(argv))
    return code, [json.loads(line) for line in capsys.readouterr().out.splitlines()]


def test_the_first_start_asks_and_prefers_the_side_with_more_agents(machine, monkeypatch, capsys):  # noqa: F811
    monkeypatch.setattr(wsl, "distributions", lambda: [wsl.Distribution("Ubuntu", 2, True), wsl.Distribution("Debian", 2), wsl.Distribution("Old", 1)])

    def look(name, limit):
        if name == "Debian":
            raise wsl.Trouble("wsl_silent", name=name)
        return wsl.Found("/x", agents=["Codex", "OpenCode"])

    monkeypatch.setattr(wsl, "look", look)
    monkeypatch.setattr(desktop.shutil, "which", lambda name: name if name == "claude" else None)
    _, (answer,) = asked(capsys, "open")
    page = answer["page"]
    assert page["chosen"] == "wsl:Ubuntu" and page["buttons"] == [["where", "继续"]] and not machine.starts
    assert [(one["value"], one.get("usable", True)) for one in page["choices"]] == [("windows", True), ("wsl:Ubuntu", True), ("wsl:Debian", True), ("wsl:Old", False)]
    assert page["choices"][0]["note"] == "找到 Claude Code" and page["choices"][1]["note"].startswith("找到 Codex、OpenCode")
    assert asked(capsys, "where", "windows")[0] == 0
    assert desktop.open_app()["ok"] and windows_service.read_definition("app").get("command") is None
    assert desktop.open_app()["ok"] and machine.starts == 1, "asked once"


@pytest.mark.parametrize("before", ["settings", "database"])
def test_whoever_used_it_in_windows_before_is_not_asked(machine, monkeypatch, before):  # noqa: F811
    monkeypatch.setattr(wsl, "distributions", lambda: [wsl.Distribution("Ubuntu", 2, True)])
    monkeypatch.setattr(wsl, "look", lambda *_, **__: pytest.fail("WSL was started"))
    desktop.data_dir().mkdir(parents=True)
    if before == "settings":  # as 0.6.0b2 left them
        (desktop.app_dir() / "app.json").write_text('{"build": "0.6.0b2 abc", "sign_in": true}')
    else:
        (desktop.data_dir() / "broker.db").touch()
    assert desktop.open_app()["ok"]
    assert windows_service.read_definition("app")["serve_args"][-1] == str(desktop.data_dir())


def test_without_a_wsl_nothing_is_asked_or_offered(machine, monkeypatch):  # noqa: F811
    monkeypatch.setattr(wsl, "distributions", lambda: [wsl.Distribution("Old", 1)])
    assert desktop.ACTIONS["words"](None)["where"] is False
    assert desktop.open_app()["ok"]


def test_it_runs_in_wsl_and_changes_back(machine, monkeypatch, capsys):  # noqa: F811
    monkeypatch.setattr(wsl, "distributions", lambda: [wsl.Distribution("Ubuntu", 2, True)])
    monkeypatch.setattr(wsl, "ready", lambda name, build, package, log, progress: progress("wsl_installing", name=name) or "/there/place")
    monkeypatch.setenv("BSWAT_NO_UPDATE_CHECK", "1")
    monkeypatch.setenv("WSLENV", "MINE/p")
    taken = []
    monkeypatch.setattr(wsl, "is_free_there", lambda name, place, port: taken.append(port) or len(taken) > 1)
    with pytest.raises(ValueError):
        desktop.set_where("wsl:Nowhere; rm")
    assert asked(capsys, "where", "wsl:Ubuntu")[0] == 0
    code, (progress, answer) = asked(capsys, "open")
    assert code == 0 and "Ubuntu" in progress["progress"] and answer["origin"].endswith(str(taken[1]))
    definition = windows_service.read_definition("app")
    assert definition["command"][-4:] == ["-I", "-m", "ma_core.desktop_wsl", "serve"] and definition["command"][1:4] == ["-d", "Ubuntu", "--exec"]
    assert definition["serve_args"] == ["--port", str(taken[1]), "--data-dir", "/there/place/data"]
    assert {"BSWAT_APP_INSTANCE", "MA_DISABLE_MOCK", "BSWAT_NO_UPDATE_CHECK", "MINE/p"} <= set(definition["env"]["WSLENV"].split(":")), "wsl.exe hands on only what is named there"

    machine.state.update(busy=True, tasks=1)
    monkeypatch.setattr(wsl, "look", lambda name, limit: wsl.Found("/x", installed="1"))
    page = desktop.where_page(change=True)
    assert page["chosen"] == "wsl:Ubuntu" and page["warn"].startswith("现在有 1 个任务在跑") and page["buttons"][1][0] == "back"
    machine.state.update(busy=False, tasks=0)
    assert desktop.set_where("wsl:Ubuntu")["ok"] and machine.running, "nothing changes"
    assert desktop.set_where("windows")["ok"] and not machine.running
    assert desktop.open_app()["ok"] and "command" not in windows_service.read_definition("app")

    left = {"Ubuntu": True}
    monkeypatch.setattr(wsl, "remove", left.get)
    assert asked(capsys, "uninstall")[0] == desktop.DATA_IN_WSL, "also after changing back"
    monkeypatch.setattr(wsl, "remove_data", lambda name: False)
    assert asked(capsys, "uninstall-wsl-data")[0] == 0


def test_what_is_in_the_way_is_a_page_with_a_way_out(machine, monkeypatch):  # noqa: F811
    monkeypatch.setattr(wsl, "distributions", lambda: [wsl.Distribution("Ubuntu", 2, True)])
    desktop.set_where("wsl:Ubuntu")

    def fails(*_):
        raise wsl.Trouble("wsl_no_git", "sudo apt install git", name="Ubuntu")

    monkeypatch.setattr(wsl, "ready", fails)
    page = desktop.open_app()["page"]
    assert page["text"].startswith("Ubuntu 里没有 Git") and page["command"] == "sudo apt install git"
    assert [action for action, _ in page["buttons"]] == ["retry", "where?side=windows", "quit"]

    # It runs there, but does not answer here: WSL hands no ports on.
    monkeypatch.setattr(wsl, "ready", lambda *_: "/place")
    monkeypatch.setattr(wsl, "is_free_there", lambda *_: True)
    monkeypatch.setattr(windows_service, "start", lambda name: setattr(machine, "running", True))
    monkeypatch.setattr(desktop, "START_TIMEOUT_SEC", 0.3)
    seen = []
    monkeypatch.setattr(wsl, "answers_there", lambda *given: seen.append(given) or True)
    page = desktop.open_app()["page"]
    assert "端口转发" in page["text"] and seen[0][:2] == ("Ubuntu", "/place") and len(seen[0][3]) > 10


@posix
def test_the_copy_there_says_which_port_is_free_and_whether_it_is_ours(machine, ubuntu, package, tmp_path):  # noqa: F811
    place, _ = put_in(package, tmp_path / "log")
    server = machine.serve(0, "ours")
    port = server.server_address[1]
    try:
        assert not wsl.is_free_there("Ubuntu", place, port)
        assert wsl.answers_there("Ubuntu", place, port, "ours") and not wsl.answers_there("Ubuntu", place, port, "another")
    finally:
        server.shutdown()
        server.server_close()
    assert wsl.is_free_there("Ubuntu", place, port)


# ---- the half in WSL


def holding(script):
    code = f"import os, sys; from ma_core.desktop_wsl import hold; sys.exit(hold(['sh', '-c', {script!r}], dict(os.environ)))"
    return subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                            env={**os.environ, "PYTHONPATH": str(SOURCE)})


def gone(pid):
    for _ in range(100):
        try:
            if Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0] == "Z":
                return True
        except OSError:
            return True
        time.sleep(0.05)
    return False


@posix
@pytest.mark.parametrize("how", ["input", "hang-up"])
def test_the_server_ends_in_order_when_nobody_holds_it_any_more(tmp_path, how):
    with holding(f"trap 'echo ended > {tmp_path}/ended; exit 0' TERM; echo $$; while :; do sleep 0.05; done") as it:
        server = int(it.stdout.readline())
        if how == "hang-up":  # what comes when wsl.exe is ended; the input closes as well
            it.send_signal(signal.SIGHUP)
        it.stdin.close()
        assert it.wait(30) == 0
    assert gone(server) and (tmp_path / "ended").exists()


@posix
def test_the_servers_exit_code_comes_through_and_nothing_stays_behind():
    # `setsid` twice: neither its group nor its parent leads to it any more.
    with holding("setsid sh -c 'setsid sleep 60 >/dev/null & echo $!' ; exit 75") as it:
        left = int(it.stdout.readline())
        assert it.wait(30) == 75
    assert gone(left)


@posix
def test_an_adopted_orphan_that_ends_is_reaped_while_the_server_runs():
    # What the server leaves behind is adopted by the subreaper; when it ends, it must be reaped during
    # the run, not only after the server ends. `gone` would accept a zombie, so the whole entry must go.
    with holding("trap 'exit 0' TERM; setsid sh -c 'setsid sh -c \"exit 0\" & echo $!' ; while :; do sleep 0.05; done") as it:
        orphan = int(it.stdout.readline())
        for _ in range(100):
            if not Path(f"/proc/{orphan}").exists():
                break
            time.sleep(0.05)
        else:
            pytest.fail("the adopted orphan stayed as a zombie while the server ran")
        it.stdin.close()
        assert it.wait(30) == 0


@posix
def test_the_servers_children_do_not_ignore_sighup():
    # hold() itself survives a hang-up, but its children must get the ordinary one: exec turns a caught
    # handler back into the default, and only SIG_IGN would be handed on. The test process may itself
    # carry an ignored SIGHUP (the old server passed it down), so the child's own status decides.
    with holding("grep '^SigIgn:' /proc/self/status") as it:
        line = it.stdout.readline()
        assert it.wait(30) == 0
    mask = int(line.split()[1], 16)
    assert not mask & (1 << (signal.SIGHUP - 1))


def test_files_go_in_and_what_is_said_can_be_kept(ubuntu, monkeypatch):
    monkeypatch.setattr(wsl, "command", lambda name, *argv: [sys.executable, "-c", "import sys; print(len(sys.stdin.buffer.read()))"])
    assert wsl.run("Ubuntu", "x", given=b"12345") == (0, "5" + os.linesep)
    (ubuntu / "file").write_bytes(b"\0" * 100_000)
    with (ubuntu / "file").open("rb") as given, (ubuntu / "log").open("w+b") as out:
        assert wsl.run("Ubuntu", "x", given=given, out=out) == (0, "100000" + os.linesep)
