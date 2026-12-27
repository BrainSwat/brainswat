"""What is found on this computer to run commands in (F96). Every program is a stand-in, but for the test
that no command of the SSH configuration runs."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from ma_worker import env_finder
from ma_worker.env_finder import find_containers, find_distributions, find_servers, read_ssh_config
from ma_worker.env_mcp import _resolve_ssh_runner_and_target


def _write(home: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (home / name).parent.mkdir(parents=True, exist_ok=True)
        (home / name).write_text(text, encoding="utf-8")
    return home / ".ssh" / "config"


class Program:
    def __init__(self, answers: dict[str, tuple[int, bytes, bytes]]) -> None:
        self.answers, self.asked = answers, []

    def __call__(self, argv: list[str]) -> subprocess.CompletedProcess[bytes]:
        self.asked.append(argv)
        code, out, err = next((a for words, a in self.answers.items() if words in " ".join(argv)), (1, b"", b""))
        return subprocess.CompletedProcess(argv, code, out, err)


def test_names_come_from_the_config_and_every_file_it_includes(tmp_path: Path) -> None:
    config = _write(tmp_path, {
        ".ssh/config": (
            "# Host commented\n"
            "Include conf.d/*  ~/work/ssh.conf missing/*\n"
            "Host web web-2 !web-3 *.example.com   # the shop\n  HostName 192.0.2.1\n"
            "host=\"with space\"\n"
            "Match host lab\n  HostName 192.0.2.9\n"
            "Host web -oProxyCommand=boom\n"
        ),
        ".ssh/conf.d/10-lab": "HOST lab\n\tHostName = 192.0.2.2\n  Include more/deep\n",
        ".ssh/more/deep": "Host deep\nInclude config\n",  # a circle ends
        ".ssh/conf.d/.hidden": "Host hidden\n",
        "work/ssh.conf": "Host work\n  HostName work.invalid\n",
    })
    found = read_ssh_config(config)
    assert found.names == ["lab", "deep", "work", "web", "web-2", "with space"]
    assert not found.runs_commands
    assert read_ssh_config(tmp_path / "nowhere").names == []


def test_a_windows_path_in_an_include_stays_whole(tmp_path: Path, monkeypatch) -> None:
    asked: list[str] = []
    monkeypatch.setattr("ma_worker.env_finder.glob.glob", lambda pattern: asked.append(pattern) or [])
    read_ssh_config(_write(tmp_path, {".ssh/config": 'Include "C:\\Users\\me\\my hosts"\n'}))
    assert asked[0].endswith("C:\\Users\\me\\my hosts")


def test_ssh_says_where_a_name_leads_and_code_hosts_are_left_out(tmp_path: Path) -> None:
    config = _write(tmp_path, {".ssh/config": "Host lab web github.com forge broken\n"})
    ssh = Program({
        "-G lab": (0, b"user me\nhostname 192.0.2.10\nport 2222\nport 1\n", b""),
        "-G web": (0, b"hostname web.invalid\nuser deploy\nport 22\n", b""),
        "-G forge": (0, b"hostname forge.invalid\nuser git\nport 22\n", b""),
    })
    assert find_servers(config, "ssh", ssh) == [
        {"env_type": "ssh", "name": "lab", "credential_ref": "lab", "host": "me@192.0.2.10", "port": 2222},
        {"env_type": "ssh", "name": "web", "credential_ref": "web", "host": "deploy@web.invalid", "port": None},
    ]
    assert all("-G" in argv for argv in ssh.asked) and len(ssh.asked) == 4  # only asked where it leads; never connected


def test_a_config_that_runs_commands_is_not_evaluated(tmp_path: Path) -> None:
    config = _write(tmp_path, {".ssh/config": "Include more\nHost lab\n", ".ssh/more": 'Match host lab exec "nc -z 192.0.2.1 22"\n'})
    ssh = Program({})
    assert find_servers(config, "ssh", ssh) == [
        {"env_type": "ssh", "name": "lab", "credential_ref": "lab", "host": "", "port": None},
    ]
    assert ssh.asked == []


@pytest.mark.skipif(os.name == "nt" or not shutil.which("ssh"), reason="asks this computer's own ssh, with a shell command")
@pytest.mark.parametrize("line", [
    'Match exec "{run}"', 'Match !exec "{run}"', 'Match=exec "{run}"', '"Match" exec "{run}"', '"Match"exec "{run}"',
    "Match originalhost !it's exec \"{run}\"", 'Match originalhost !a#b exec "{run}"', '"Include" {more}', '"Include"{more}',
    'Match host * "exec" "{run}"', "ProxyCommand {run}", "PermitLocalCommand yes\n LocalCommand {run}",
])
def test_looking_runs_no_command_of_the_configuration(tmp_path: Path, line: str) -> None:
    ran, more = tmp_path / "ran", tmp_path / ".ssh" / "more"
    config = _write(tmp_path, {
        ".ssh/config": "Host lab\n HostName 192.0.2.1\n" + line.format(run=f"touch {ran}", more=more) + "\n",
        ".ssh/more": f'Match exec "touch {ran}"\n',
    })
    config.chmod(0o600)
    more.chmod(0o600)

    def ssh(argv: list[str]) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run([argv[0], "-F", str(config), *argv[1:]], capture_output=True, timeout=20, check=False)

    assert [server["name"] for server in find_servers(config, shutil.which("ssh"), ssh)] == ["lab"]
    assert not ran.exists()


@pytest.mark.parametrize("line", ["Include ~somebody/ssh.conf", "Include ${HOME}/more", "Include %d/more", 'Include "more'])
def test_a_file_that_cannot_be_followed_may_run_commands(tmp_path: Path, line: str) -> None:
    assert read_ssh_config(_write(tmp_path, {".ssh/config": f"Host lab\n{line}\n"})).runs_commands


def test_distributions_in_either_encoding_without_dockers_own(monkeypatch) -> None:
    monkeypatch.setenv("WSL_DISTRO_NAME", "Mine")
    said = "  名称              状态           版本\r\n* Ubuntu-24.04      正在运行       2\r\n  Debian            Stopped         1\r\n" \
           "  docker-desktop    Running         2\r\n  Mine              Running         2\r\n"
    for encoding in ("utf-16-le", "utf-8"):
        assert find_distributions("wsl.exe", Program({"-l -v": (0, said.encode(encoding), b"")})) == [
            {"env_type": "wsl", "name": "Ubuntu-24.04", "host": "Ubuntu-24.04", "default": True},
            {"env_type": "wsl", "name": "Debian", "host": "Debian", "default": False},
        ]
    assert find_distributions("wsl.exe", Program({"-l -v": (1, "没有已安装的分发版。\r\n".encode("utf-16-le"), b"")})) == []
    assert find_distributions(None) == []


def test_containers_and_why_there_are_none() -> None:
    here = (0, b"unix:///var/run/docker.sock\n", b"")
    rows = b"".join(json.dumps(row).encode() + b"\n" for row in (
        {"Names": "shop-db", "Image": "postgres:18", "Status": "Up 3 hours"}, {"Names": "web,alias", "Image": "nginx"}, {"ID": "1"},
    ))
    assert find_containers("docker", Program({"context": here, "ps": (0, rows + b"no json\n", b"")})) == ([
        {"env_type": "docker", "name": "shop-db", "host": "shop-db", "image": "postgres:18"},
        {"env_type": "docker", "name": "web", "host": "web", "image": "nginx"},
    ], None)
    assert find_containers("docker", Program({"context": here, "ps": (1, b"", b"Cannot connect to the Docker daemon")})) == ([], "docker_off")
    assert find_containers("docker", Program({"context": here, "ps": (1, b"", b"Permission denied while trying")})) == ([], "docker_denied")
    assert find_containers(None) == ([], None)


def test_a_docker_that_is_a_server_is_not_asked() -> None:
    far = Program({"context": (0, b"ssh://me@192.0.2.1\n", b"")})
    assert find_containers("docker", far) == ([], None)
    assert len(far.asked) == 1


def test_a_command_uses_the_name_of_the_configuration_also_from_an_included_file(tmp_path: Path, monkeypatch) -> None:
    config = _write(tmp_path / "home", {".ssh/config": "Include more\n", ".ssh/more": "Host lab\n  ProxyJump gate\n"})
    windows = _write(tmp_path / "c" / "Users" / "me", {".ssh/config": "Host desk lab\n"})
    theirs = tmp_path / "c" / "Windows" / "System32" / "OpenSSH" / "ssh.exe"
    theirs.parent.mkdir(parents=True), theirs.write_bytes(b"")
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(tmp_path / "home"))
    monkeypatch.setattr(env_finder, "_WINDOWS", tmp_path / "c")
    monkeypatch.setattr(env_finder.shutil, "which", lambda name: f"/bin/{name}")
    says = Program({"/bin/ssh -o CanonicalizeHostname=no -G lab": (0, b"hostname 192.0.2.1\nuser me\n", b""),
                    "-G desk": (0, b"hostname 192.0.2.2\nuser me\n", b"")})
    monkeypatch.setattr(env_finder, "_run", says)

    monkeypatch.setattr(env_finder, "is_wsl", lambda: False)
    assert env_finder.ssh_configs() == [("/bin/ssh", config)]
    assert _resolve_ssh_runner_and_target({"name": "x", "credential_ref": "lab"}) == ("/bin/ssh", "lab", None)
    assert says.asked == []  # a name needs no asking
    assert _resolve_ssh_runner_and_target({"name": "x", "host": "me@192.0.2.1", "port": 22}) == ("/bin/ssh", "lab", None)
    assert _resolve_ssh_runner_and_target({"name": "x", "host": "me@192.0.2.2", "port": 22}) == ("/bin/ssh", "me@192.0.2.2", 22)

    monkeypatch.setattr(env_finder, "is_wsl", lambda: True)
    assert env_finder.ssh_configs() == [("/bin/ssh", config), (str(theirs), windows)]
    assert _resolve_ssh_runner_and_target({"name": "x", "host": "me@192.0.2.2", "port": 22}) == (str(theirs), "desk", None)
