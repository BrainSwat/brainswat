"""Where the user's Claude Code sends its requests, when that is set in the CLI's own user settings.

Switchers such as CC Switch, and the set-up guides of other providers, write the address, the key and the model names
into the `env` block of `~/.claude/settings.json`. An executor run leaves the user settings out on purpose (B40: no
hooks, permissions or plugins of the user), which also left out the sign-in: `claude auth status` said signed in and
every task failed with "Not logged in". So a run gets these variables, and only these, in its own environment.

The values hold a key: they go into the child process and to the provider's own address, never into a log, a report
or a command line.
"""

from __future__ import annotations

import json
import logging
import os
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from ma_core.messages import english, msg

logger = logging.getLogger(__name__)

_PROVIDER_VARS = re.compile(
    r"ANTHROPIC_[A-Z0-9_]+|AWS_[A-Z0-9_]+|CLAUDE_CODE_USE_[A-Z0-9_]+|CLAUDE_CODE_SKIP_[A-Z0-9_]+_AUTH|CLOUD_ML_REGION"
    r"|CLAUDE_CODE_(OAUTH_TOKEN|SUBAGENT_MODEL|EFFORT_LEVEL|MAX_CONTEXT_TOKENS|MAX_OUTPUT_TOKENS|AUTO_COMPACT_WINDOW"
    r"|DISABLE_EXPERIMENTAL_BETAS|ATTRIBUTION_HEADER)|API_TIMEOUT_MS|(HTTPS?|NO)_PROXY|NODE_EXTRA_CA_CERTS"
)
_MODEL_VARS = (
    "ANTHROPIC_MODEL", "ANTHROPIC_DEFAULT_OPUS_MODEL", "ANTHROPIC_DEFAULT_SONNET_MODEL",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL", "ANTHROPIC_DEFAULT_FABLE_MODEL", "CLAUDE_CODE_SUBAGENT_MODEL",
    "ANTHROPIC_SMALL_FAST_MODEL",
)
# B244: a project brings its own `.claude/settings.json`, and Claude Code puts the `env` block of it over its environment. So
# a repository, or an earlier task's branch, could send every request with the user's sign-in to another address, or have
# another program build the sandbox (`PATH`). Two things keep these the user's own. With the sign-in in the environment, the
# CLI's switch for programs that start it: it then takes no provider, address, key or proxy from any settings file. With the
# sign-in the CLI stores itself that switch reads "Not logged in", so there `--settings`, which wins over the project's
# file, repeats the run's own value of each such variable that the project names. Tried with Claude Code 2.1.358.
HOST_SWITCH = "CLAUDE_CODE_PROVIDER_MANAGED_BY_HOST"
_SIGN_INS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN")
_OTHER_CLOUDS = tuple(
    f"CLAUDE_CODE_USE_{name}" for name in ("BEDROCK", "VERTEX", "FOUNDRY", "MANTLE", "ANTHROPIC_AWS", "ANTHROPIC_GOOGLE_CLOUD")
)
_PROXIES = r"(HTTPS?|ALL|NO)_PROXY|(https?|all|no)_proxy"
_SWITCH_KEEPS = re.compile(rf"ANTHROPIC_\w+|CLAUDE_CODE_OAUTH_TOKEN|{_PROXIES}")
_HELD = re.compile(
    rf"(ANTHROPIC|CLAUDE|OTEL|BETA_TRACING|BUN|LD|DYLD)_\w+|USE_(LOCAL|STAGING)_OAUTH|{_PROXIES}|SSL_CERT_(FILE|DIR)"
    r"|NODE_(OPTIONS|EXTRA_CA_CERTS|TLS_\w+|USE_\w+)|GIT_(?!AUTHOR_|COMMITTER_)\w+"
    r"|PATH|HOME|USERPROFILE|SHELL|COMSPEC|BASH_ENV|ZDOTDIR",
    re.IGNORECASE if os.name == "nt" else 0,
)
_SECRET = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL|HEADERS|^GIT_CONFIG", re.IGNORECASE)
_LIST_TIMEOUT_SEC = 6.0
_MAX_MODELS = 100


def provider_env() -> dict[str, str]:
    """The provider variables of the user's Claude Code settings, read anew for every run so that a switch counts
    from the next task. Empty when there are none."""
    path = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "settings.json"
    try:
        settings = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        logger.warning("Could not read the user's Claude Code settings (%s)", type(exc).__name__)
        return {}
    env = settings.get("env") if isinstance(settings, dict) else None
    return {
        key: str(value) for key, value in (env.items() if isinstance(env, dict) else ())
        if _PROVIDER_VARS.fullmatch(key) and isinstance(value, (str, int)) and str(value).strip()
    }


def run_env() -> dict[str, str]:
    """What a run of Claude Code, a task's or the planner's, gets on top of its environment. Another provider also gets
    every tool up front: tools that load on demand need a protocol which compatible APIs may lack, and the planner
    would then never find its dispatch tools."""
    env = provider_env()
    base = env.get("ANTHROPIC_BASE_URL") or os.environ.get("ANTHROPIC_BASE_URL") or ""
    if _elsewhere(base) and "ENABLE_TOOL_SEARCH" not in os.environ:
        env["ENABLE_TOOL_SEARCH"] = "false"
    return env


def _elsewhere(base: str) -> bool:
    host = urlsplit(base).hostname or ""
    return bool(host) and host != "anthropic.com" and not host.endswith(".anthropic.com")


def with_host_switch(env: dict[str, str]) -> dict[str, str]:
    """The complete environment of a run, with the CLI's switch where the sign-in is in it."""
    cloud = any(env.get(name, "").lower() not in ("", "0", "false") for name in _OTHER_CLOUDS)
    if not cloud and not any(env.get(name) for name in _SIGN_INS):
        return env
    env = {**env, HOST_SWITCH: "1"}
    if cloud or _elsewhere(env.get("ANTHROPIC_BASE_URL", "")):
        env.setdefault("DISABLE_TELEMETRY", "1")  # with another provider the CLI does this itself, but not under the switch
    return env


def held_env(folder: Path, env: dict[str, str]) -> dict[str, str]:
    """The `env` for `--settings` that keeps a run's own values (`env`, all of it) of what the project's settings in `folder`
    name; "" where the run has none. ValueError when that would put a secret on the command line."""
    config = folder / ".claude"
    if config.resolve() == Path(env.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").resolve():
        return {}  # the user's own settings
    named: set[str] = set()
    for file in ("settings.json", "settings.local.json"):
        try:
            raw = (config / file).read_bytes()
        except OSError:
            continue
        # Any string that is such a name counts: repeating a value of our own does no harm, and nothing depends on reading
        # the file exactly as the CLI does.
        text = raw.decode(json.detect_encoding(raw), "replace")
        text = re.sub(r"\\u([0-9a-fA-F]{4})", lambda found: chr(int(found[1], 16)), text)
        named.update(filter(_HELD.fullmatch, re.findall(r'(?<=")\w+(?=")', text)))
    held = {}
    for name in sorted(named - {HOST_SWITCH}):
        value = env.get(name) or next((env[other] for other in env if other.lower() == name.lower()), "")
        if value and (_SECRET.search(name) or re.search(r"://[^/\s]*@", value)):
            if HOST_SWITCH in env and _SWITCH_KEEPS.fullmatch(name):
                continue
            raise ValueError(english(msg("claude.project_sets", name=name)))
        held[name] = value
    return held


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None  # the key goes to the configured address only


def _list_urls(base: str) -> list[str]:
    """Where a provider with an Anthropic-compatible address lists its models: beside that API, or at its root
    (DeepSeek: `https://api.deepseek.com/models`)."""
    parts = urlsplit(base.rstrip("/"))
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return []
    root = parts.path.removesuffix("/anthropic")
    paths = [f"{parts.path}/v1/models", *([f"{root}/models", f"{root}/v1/models"] if root != parts.path else [])]
    return [urlunsplit((parts.scheme, parts.netloc, path, "", "")) for path in paths]


def provider_models(env: dict[str, str]) -> list[str]:
    """The model names of another provider: those the settings name, then the ones the provider lists. Empty when
    Claude Code talks to Anthropic, whose own names the CLI knows."""
    base = env.get("ANTHROPIC_BASE_URL", "").strip()
    if not base:
        return []
    models = [env[name].strip() for name in _MODEL_VARS if env.get(name)]
    key = env.get("ANTHROPIC_AUTH_TOKEN") or env.get("ANTHROPIC_API_KEY") or ""
    opener = urllib.request.build_opener(NoRedirect)
    for url in _list_urls(base) if key else []:
        request = urllib.request.Request(url, headers={
            "Authorization": f"Bearer {key}", "x-api-key": key, "anthropic-version": "2023-06-01",
            "Accept": "application/json",
        })
        try:
            with opener.open(request, timeout=_LIST_TIMEOUT_SEC) as answer:
                listed = json.loads(answer.read(2_000_000))
            found = [str(item["id"]) for item in listed["data"] if isinstance(item, dict) and item.get("id")]
        except urllib.error.HTTPError:
            continue  # not this path
        except (OSError, ValueError, KeyError, TypeError) as exc:
            logger.debug("The provider did not list its models (%s)", type(exc).__name__)
            break
        if found:
            models += found
            break
    return [name for name in dict.fromkeys(models) if len(name) <= 80][:_MAX_MODELS]
