"""Places on this computer where an agent could run commands (F96): the servers in the SSH configuration, the WSL
distributions and the running containers.

Looking connects to nothing, starts nothing and reads no key:
- names of servers come from the SSH configuration and the files it includes. `ssh -G` says where each one leads; it
  connects to nothing, but it runs the command of a `Match exec`, so where there is one it is not asked;
- `wsl.exe -l -v` starts no distribution;
- `docker ps` is asked only when Docker itself is on this computer: a Docker context may lead to a server.
"""

from __future__ import annotations

import glob
import json
import os
import platform
import re
import shlex
import shutil
import subprocess
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ma_worker.win_job import NO_WINDOW

LOOK_SEC = 8
MOST = 200  # of each kind: a configuration written by a tool can name thousands

# They take code, not commands. Most people have a line for one of them, to say which key it wants.
CODE_HOSTS = frozenset({
    "github.com", "ssh.github.com", "gitlab.com", "altssh.gitlab.com", "bitbucket.org", "altssh.bitbucket.org", "gitee.com",
    "codeup.aliyun.com", "codeberg.org", "git.sr.ht", "ssh.dev.azure.com",
})
_HERE = ("unix://", "npipe://", "tcp://localhost", "tcp://127.0.0.1")

_WINDOWS = Path("/mnt/c")  # from WSL

Run = Callable[[list[str]], subprocess.CompletedProcess[bytes]]


def _run(argv: list[str]) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        argv, stdin=subprocess.DEVNULL, capture_output=True, timeout=LOOK_SEC, check=False, creationflags=NO_WINDOW,
        env={**os.environ, "WSL_UTF8": "1"},
    )


def is_wsl() -> bool:
    return "microsoft" in platform.release().lower()


def ssh_configs() -> list[tuple[str, Path]]:
    """Each ssh program a server may be reached with, and the configuration it reads: that of this system, and in WSL also
    Windows' own, whose keys only Windows' ssh takes."""
    found = [(ssh, Path.home() / ".ssh" / "config")] if (ssh := shutil.which("ssh")) else []
    theirs = _WINDOWS / "Windows" / "System32" / "OpenSSH" / "ssh.exe"
    if is_wsl() and theirs.is_file():
        found += [(str(theirs), config) for config in sorted((_WINDOWS / "Users").glob("*/.ssh/config"))]
    return found


@dataclass
class SshConfig:
    names: list[str] = field(default_factory=list)  # in the order of the files; no patterns
    runs_commands: bool = False  # a `Match exec` is in it, or may be in a file it includes in a way not understood here


def read_ssh_config(config: Path) -> SshConfig:
    """The names a user's SSH configuration has, with those of the files it includes. What a name means is for `ssh` to say."""
    found = SshConfig()
    seen: set[Path] = set()

    def read(path: Path) -> None:
        if path in seen:
            return
        seen.add(path)
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return
        for line in lines:
            if not (parts := re.match(r'\s*(?:"([^"]*)"|([^\s=]+))[ \t]*=?[ \t]*(.*)', line)):
                continue
            key, rest = (parts[1] or parts[2] or "").lower(), parts[3]
            # Not taken apart: `ssh` reads quotes and "#" in its own way, and a command missed here would run.
            found.runs_commands |= key == "match" and "exec" in rest.lower()
            words = shlex.shlex(rest, posix=True, punctuation_chars=False)
            words.whitespace_split, words.escape = True, ""  # as OpenSSH: quotes, but `\` is a part of a Windows path
            try:
                values = list(words)
            except ValueError:  # a quote that never ends
                found.runs_commands |= key == "include"
                continue
            match key:
                case "host":
                    names = (name for name in values if not re.search(r"[*?!]|^-", name))
                    found.names.extend(name for name in names if name not in found.names)
                case "include":
                    for value in values:
                        if value == "~" or value.startswith(("~/", "~\\")):
                            value = str(config.parent.parent) + value[1:]
                        elif value.startswith("~") or "${" in value or "%" in value:  # another user's home, variables
                            found.runs_commands = True
                        for name in sorted(glob.glob(os.path.join(config.parent, value))):
                            read(Path(name))

    read(config)
    return found


def _ssh_where(ssh: str, name: str, run: Run) -> dict[str, Any] | None:
    """The server behind a name; None: it is no place for commands, or `ssh` does not take the name."""
    try:
        done = run([ssh, "-o", "CanonicalizeHostname=no", "-G", name])  # that option would ask the DNS
    except (OSError, subprocess.TimeoutExpired):
        return None
    says: dict[str, str] = {}
    for line in done.stdout.decode("utf-8", "replace").splitlines() if done.returncode == 0 else ():
        key, _, value = line.strip().partition(" ")
        says.setdefault(key.lower(), value.strip())
    host, user = says.get("hostname", ""), says.get("user", "")
    if not host or host.lower() in CODE_HOSTS or user == "git":
        return None
    port = says.get("port", "")
    return {"host": f"{user}@{host}" if user else host, "port": int(port) if port.isdigit() and port != "22" else None}


def find_servers(config: Path, ssh: str, run: Run | None = None) -> list[dict[str, Any]]:
    known = read_ssh_config(config)
    names = [name for name in known.names if name.lower() not in CODE_HOSTS][:MOST]
    if known.runs_commands:
        where: list[dict[str, Any] | None] = [{"host": "", "port": None}] * len(names)
    else:
        with ThreadPoolExecutor(8, thread_name_prefix="find") as pool:
            where = list(pool.map(lambda name: _ssh_where(ssh, name, run or _run), names))
    return [
        {"env_type": "ssh", "name": name, "credential_ref": name, **place}
        for name, place in zip(names, where, strict=True) if place is not None
    ]


def find_distributions(wsl: str | None, run: Run = _run) -> list[dict[str, Any]]:
    """The WSL distributions, without the one this runs in and those Docker Desktop keeps for itself."""
    if not wsl:
        return []
    try:
        said = run([wsl, "-l", "-v"]).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    text = said.decode("utf-16-le" if b"\0" in said else "utf-8", "replace")  # an older one does not know WSL_UTF8
    rows = [re.fullmatch(r"\s*(\*?)\s*([\w.-]+)\s.*\s\d+\s*", line) for line in text.splitlines()]  # its state is translated
    own = os.environ.get("WSL_DISTRO_NAME")
    return [
        {"env_type": "wsl", "name": row[2], "host": row[2], "default": row[1] == "*"}
        for row in rows if row and row[2] != own and not row[2].startswith("docker-desktop")
    ][:MOST]


def find_containers(docker: str | None, run: Run = _run) -> tuple[list[dict[str, Any]], str | None]:
    """The running containers, and why there may be some that are not listed: `docker_off`, `docker_denied`."""
    if not docker:
        return [], None
    try:
        where = run([docker, "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"])
        if where.returncode == 0 and not where.stdout.decode("utf-8", "replace").strip().startswith(_HERE):
            return [], None
        done = run([docker, "ps", "--format", "{{json .}}"])
    except (OSError, subprocess.TimeoutExpired):
        return [], "docker_off"
    if done.returncode != 0:
        return [], "docker_denied" if b"permission denied" in done.stderr.lower() else "docker_off"
    found = []
    for line in done.stdout.decode("utf-8", "replace").splitlines():
        try:
            row = json.loads(line)
            name = str(row["Names"]).split(",")[0]
        except (ValueError, KeyError, TypeError):
            continue
        found.append({"env_type": "docker", "name": name, "host": name, "image": str(row.get("Image") or "")})
    return found[:MOST], None


def find_envs() -> dict[str, Any]:
    """Takes as long as the slowest of them; not for an event loop."""
    with ThreadPoolExecutor(3, thread_name_prefix="find") as pool:
        servers = pool.submit(lambda: [server for ssh, config in ssh_configs() for server in find_servers(config, ssh)])
        distributions = pool.submit(find_distributions, shutil.which("wsl.exe"))
        containers = pool.submit(find_containers, shutil.which("docker"))
        running, docker = containers.result()
        by_name = {server["name"]: server for server in reversed(servers.result())}  # the first one is the one a name reaches
        return {"found": [*reversed(by_name.values()), *distributions.result(), *running], "docker": docker}
