"""One short note for every agent of a kind (all Codex, all Claude Code): the operator writes it on the Computers page and
it is compiled into the instructions of each of them, beside what the agent's own card says.

It is part of the stored topology (`agent_notes`), so the compiled block stays a pure function of it.
"""

from __future__ import annotations

import re
from typing import Any

from ma_core.instruction_files import BEGIN_RE, END_RE

NOTE_LIMIT = 300
KINDS = {
    "claude_code": "Claude Code", "codex": "Codex", "agy": "AGY", "dsh": "DeepSeek Harness", "codebuddy": "WorkBuddy",
    "opencode": "OpenCode",
}
# An ACP agent goes by its name, as in `productOf` of app/src/Agent.tsx. Change both together.
_ACP = (("opencode", r"opencode"), ("codebuddy", r"workbuddy|codebuddy"), ("dsh", r"\bdsh\b|deepseek harness"))


class NoteRefused(ValueError):
    """`reason`: the key of its words in ma_core/messages.py."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def agent_kind(agent: dict[str, Any]) -> str:
    """The kind of an Agent card; "" for one that has no note (an ACP agent BrainSwat does not know, a custom command)."""
    provider = str((agent.get("provider") or {}).get("type") or "")
    if provider == "acp":
        names = " ".join(str(agent.get(key) or "") for key in ("id", "name", "agent_id"))
        return next((kind for kind, pattern in _ACP if re.search(pattern, names, re.IGNORECASE)), "")
    return provider if provider in KINDS else ""


def clean_note(text: str) -> str:
    """The note as it is stored: one paragraph, so that it cannot add a heading or a list to the instructions."""
    note = " ".join(text.split())
    if len(note) > NOTE_LIMIT:
        raise NoteRefused("agent_note.too_long")
    if not note.isprintable() or BEGIN_RE.search(note) or END_RE.search(note):
        raise NoteRefused("agent_note.characters")
    return note


def note_lines(state: dict[str, Any], agent: dict[str, Any]) -> list[str]:
    """What the agent's own section says of its kind; nothing without a note."""
    kind = agent_kind(agent)
    notes = state.get("agent_notes")
    note = str((notes if isinstance(notes, dict) else {}).get(kind) or "").strip() if kind else ""
    return [f"- **Operator's note for every {KINDS[kind]} agent**: {note}"] if note else []
