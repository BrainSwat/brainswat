"""What the operator is told of one `ma-env` call (F101): a few words, how it ended, and whether it only looked. The command
itself stays on this computer; what must be known of it is found here."""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass
from typing import Any

from ma_core.env_commands import described

# Exit code 1 of these is an answer: nothing found, they differ, no.
_ANSWERING = frozenset((
    "grep", "egrep", "fgrep", "rg", "ag", "findstr", "diff", "cmp", "test", "[", "[[", "which", "type", "pgrep", "command -v",
    "git grep", "git diff",
))
# These read, and change nothing.
_LOOKING = _ANSWERING | {
    "ls", "cat", "head", "tail", "wc", "stat", "file", "du", "df", "ps", "pwd", "cd", "echo", "date", "sort", "uniq", "cut", "sleep",
    "true", "git log", "git show", "git status",
}
_OPERATORS = ";&|()<>\n"


def _program(words: list[str]) -> str:
    while words and re.match(r"\w+=", words[0]):
        words = words[1:]
    name = words[0].rsplit("/", 1)[-1] if words else "true"
    return " ".join([name, *words[1:2]]) if name in ("git", "command") else name


def _pipelines(command: str) -> list[tuple[str, list[str], bool]]:
    """`(what joins it to the one before, its programs, whether it writes a file)` of each; ValueError where telling them
    apart would take a shell."""
    if re.search(r"`|[$<>]\(|<<", command):
        raise ValueError
    lexer = shlex.shlex(command, posix=True, punctuation_chars=_OPERATORS)
    lexer.whitespace, lexer.whitespace_split, lexer.commenters = " \t\r", True, ""
    found: list[tuple[str, list[str], bool]] = []
    words: list[str] = []
    programs: list[str] = []
    joined, writes, into = ";", False, ""
    for token in [*lexer, ";"]:
        operator = (token.strip("\n") or ";") if set(token) <= set(_OPERATORS) else ""
        if into:
            writes = writes or (into != "<" and token not in ("/dev/null", "-") and not token.isdigit())
            into = ""
        elif not operator:
            words.append(token)
        elif operator in ("<", ">", ">>", "&>", ">&"):
            into = operator
        elif operator not in (";", "&", "&&", "||", "|", "|&"):
            raise ValueError
        else:
            if words:
                programs.append(_program(words))
                words = []
            if operator not in ("|", "|&"):
                if programs:
                    found.append((joined, programs, writes))
                joined, programs, writes = operator, [], False
    return found


def read_command(command: str) -> tuple[bool, bool]:
    """`(it only looks, its exit code 1 is an answer and no failure)`. Neither, where that is not plain to see."""
    try:
        pipelines = _pipelines(command)
    except ValueError:
        return False, False
    every = [name for _, programs, _ in pipelines for name in programs if name != "set"]
    only_looks = bool(every) and all(name in _LOOKING for name in every) and not any(writes for _, _, writes in pipelines)
    if any("set" in programs for _, programs, _ in pipelines):
        givers = every  # `set -e`, `set -o pipefail`: the code can be anybody's
    else:
        last = max((i for i, (joined, _, _) in enumerate(pipelines) if joined in (";", "&")), default=0)
        givers = [programs[-1] for _, programs, _ in pipelines[last:]]
    return only_looks, all(name in _LOOKING for name in givers) and any(name in _ANSWERING for name in givers)


@dataclass
class EnvStep:
    op: str  # one of `ma_core.env_commands.OPS`
    description: str = ""
    command: str = ""

    def about(self) -> dict[str, Any]:
        return {"op": self.op, "description": described(self.description)}

    def ended(self, result: dict[str, Any]) -> dict[str, Any]:
        """How the call ended, from its answer to the agent."""
        only_looks, answers = read_command(self.command) if self.op == "exec" else (False, False)
        code = result.get("exit_code")
        if result.get("ok"):
            state = "ok"
        elif result.get("ran") in ("no", "maybe"):  # a relayed command without a result
            state = "not_run" if result["ran"] == "no" else "lost"
        else:
            state = "nothing" if code == 1 and answers else "failed"
        files = result.get("files_sent", result.get("files_received"))
        return {"state": state, "exit_code": code, "only_looks": only_looks, **({} if files is None else {"files": files})}
