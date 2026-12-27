"""The environment a person has in a terminal, for a server that no terminal started.

An application opened from the Finder, or a command started by `wsl.exe --exec`, gets a bare PATH: agents in ~/.local/bin, from
nvm or from Homebrew are not on it, and neither are the proxies written into a startup file.
"""

from __future__ import annotations

import json
import os
import shlex
import signal
import subprocess
import sys
import tempfile
import uuid
from collections.abc import Mapping

LIMIT_SEC = 10.0
_SAY = "import json, os; print(json.dumps(dict(os.environ)))"


def login_env(limit: float = LIMIT_SEC, base: Mapping[str, str] | None = None) -> dict[str, str] | None:
    """What the account's own shell exports, started as a login shell somebody types into; `base` is what it starts from. None
    when it did not say in time: a startup file waits for an answer, or starts another program instead. POSIX only."""
    import pwd

    shell = pwd.getpwuid(os.getuid()).pw_shell or "/bin/sh"
    mark = uuid.uuid4().hex  # startup files print things of their own
    with tempfile.TemporaryFile() as out:  # not a pipe: what a startup file leaves running would hold it open
        try:
            process = subprocess.Popen(
                [shell, "-ilc", f"echo {mark}; {shlex.quote(sys.executable)} -I -c '{_SAY}'"],
                stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.DEVNULL,
                env={**(os.environ if base is None else base), "DISABLE_AUTO_UPDATE": "true"},  # oh-my-zsh asks otherwise
                start_new_session=True,  # with a terminal, an interactive shell in the background stops to wait for it
            )
            process.wait(limit)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
        except OSError:
            return None
        out.seek(0)
        said = out.read().decode("utf-8", "replace").partition(f"{mark}\n")[2]
    try:
        found = json.loads(said.splitlines()[0])
    except (IndexError, ValueError):
        return None
    found.pop("DISABLE_AUTO_UPDATE", None)
    return found if found.get("PATH") else None
