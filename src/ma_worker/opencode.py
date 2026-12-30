"""What holds for OpenCode alone when it runs over ACP (`adapters/acp_adapter.py`).

B246: a project's own `opencode.json` (also `.opencode/`, also one in a folder above) wins over the user's configuration. So a
repository, or an earlier task's branch, could give the user's provider another address, and every request went there with
the user's key; a plugin in `.opencode/plugins` ran as soon as OpenCode started. OpenCode's switch for this leaves all project
configuration out, but the project's rules and skills with it, which are text for the agent: they are named here one by one.
What stays away is a project's own agents, commands, MCP servers, plugins and choice of model.

Tried with OpenCode 2.5.1, a made-up key and stand-in servers (2026-12-29). It reads no `.env` and no `bunfig.toml` of the project.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ma_core.skills import project_skill_folders

# The name since version 2, and the one before, which version 2 takes too unless the newer one is set.
NO_PROJECT_CONFIG = {"OPENCODE_CONFIG_PROJECT_DISABLE": "1", "OPENCODE_DISABLE_PROJECT_CONFIG": "1"}
CONTENT = "OPENCODE_CONFIG_CONTENT"


def run_env(env: Mapping[str, str], worktree: Path | None = None, skills_dir: Path | None = None) -> dict[str, str]:
    """The variables a run needs on top of `env`. `worktree`: where it works, None for reading the models; `skills_dir`: the
    set of skills handed to the task."""
    try:
        config = json.loads(env.get(CONTENT) or "{}")
    except ValueError:
        config = {}
    config = config if isinstance(config, dict) else {}
    rules: list[str] = []
    folders: list[str] = []
    if worktree is not None:
        # OpenCode's own order: `CLAUDE.md` counts only where there is no `AGENTS.md`. The rules in folders below it still finds.
        names = ["AGENTS.md"]
        if not _on(env, "OPENCODE_DISABLE_CLAUDE_CODE", "OPENCODE_DISABLE_CLAUDE_CODE_PROMPT"):
            names.append("CLAUDE.md")
        rules = [str(worktree / name) for name in names if (worktree / name).is_file()][:1]
        claude = not _on(env, "OPENCODE_DISABLE_CLAUDE_CODE", "OPENCODE_DISABLE_CLAUDE_CODE_SKILLS")
        folders = [str(worktree / folder) for folder in project_skill_folders("opencode")
                   if (claude or not folder.startswith(".claude/")) and (worktree / folder).is_dir()]
    if skills_dir is not None:
        folders.append(str(skills_dir))
    if rules:
        config["instructions"] = [*_list(config.get("instructions")), *rules]
    if folders:
        skills = config["skills"] if isinstance(config.get("skills"), dict) else {}
        config["skills"] = {**skills, "paths": [*_list(skills.get("paths")), *folders]}
    return {**NO_PROJECT_CONFIG, **({CONTENT: json.dumps(config)} if rules or folders else {})}


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _on(env: Mapping[str, str], *names: str) -> bool:
    return any(env.get(name, "").lower() in ("1", "true") for name in names)
