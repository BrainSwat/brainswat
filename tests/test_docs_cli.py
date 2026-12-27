"""The page "Commands and options" names every command of the package and every option it has."""

from __future__ import annotations

import importlib
import re
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SUBCOMMANDS = {
    "bswat": ["serve", "service", "login", "demo", "diagnostics"],
    "bswat-doctor": ["check", "gen-acl", "gen-tls"],
}


def _commands() -> dict[str, tuple[str, list[str]]]:
    """How to ask each command for its help. The names from before 0.3.0 are the same programs."""
    scripts = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["scripts"]
    return {
        f"{name} {sub}".strip(): (target, [*sub.split(), "--help"])
        for name, target in scripts.items() if name.startswith("bswat")
        for sub in ["", *SUBCOMMANDS.get(name, [])]
    }


@pytest.mark.parametrize("command", sorted(_commands()))
def test_every_option_is_on_the_page(command: str, capsys: pytest.CaptureFixture[str]) -> None:
    target, argv = _commands()[command]
    module, function = target.split(":")
    with pytest.raises(SystemExit) as ended:
        getattr(importlib.import_module(module), function)(argv)
    assert ended.value.code == 0
    options = set(re.findall(r"^  (?:-\w, )?(--[a-z][a-z-]+)", capsys.readouterr().out, re.M)) - {"--help"}
    for language in ("en", "zh"):
        page = (ROOT / "docs" / language / "reference" / "cli.md").read_text(encoding="utf-8")
        assert command in page
        missing = sorted(option for option in options if not re.search(rf"{option}(?![\w-])", page))
        assert not missing, f"docs/{language}/reference/cli.md does not name {missing} of `{command}`"
