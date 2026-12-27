"""The Markdown pages: no dead link or anchor, the same pages in both languages, every page named in its index, bold
text that GitHub draws as bold.

Offline and fast. A link to another website is not followed.
"""

from __future__ import annotations

import importlib.util
import re
import subprocess
import sys
import unicodedata
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote

import pytest

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = re.compile(r"https://github\.com/BrainSwat/[\w.-]+/(?:blob|tree|raw)/main/")

_FENCE = re.compile(r"^(?P<mark>`{3,}|~{3,})[^\n]*\n.*?^(?P=mark)`*[ \t]*$", re.M | re.S)
_CODE = re.compile(r"(`+)(?!`).+?(?<!`)\1(?!`)", re.S)
_COMMENT = re.compile(r"<!--.*?-->", re.S)
_LINK = re.compile(r"\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
_REFERENCE = re.compile(r"^ {0,3}\[[^\]]+\]:\s*<?([^\s>]+)", re.M)
_HTML = re.compile(r"\b(?:href|src|srcset)=\"([^\"]+)\"")
_HEADING = re.compile(r"^ {0,3}#{1,6}[ \t]+(.+?)[ \t]*#*[ \t]*$", re.M)
_ANCHOR = re.compile(r"<\w+[^>]*\b(?:id|name)=\"([^\"]+)\"")


def _is_public():
    """What the public repository will not have is not checked, and a link to it is dead there. That list is in a tool
    which is itself not public: without it everything here is."""
    tool = ROOT / "tools" / "export_public.py"
    if not tool.is_file():
        return lambda path: True
    spec = importlib.util.spec_from_file_location("export_public_for_links", tool)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return lambda path: module.classify(path)[0] == "include"


@lru_cache(maxsize=None)
def _files() -> frozenset[str]:
    """Every file git knows or would add, as paths from the root."""
    listed = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "-z", "--cached", "--others", "--exclude-standard"], capture_output=True
    )
    if listed.returncode != 0:
        pytest.skip("not a git checkout")
    public = _is_public()
    names = (name for name in listed.stdout.decode("utf-8").split("\0") if name)
    return frozenset(name for name in names if (ROOT / name).is_file() and public(name))


@lru_cache(maxsize=None)
def _folders() -> frozenset[str]:
    return frozenset(str(parent) for name in _files() for parent in Path(name).parents if str(parent) != ".")


def _pages() -> list[str]:
    # Templates are text for agents in other people's projects; their links do not lead into this repository.
    return sorted(name for name in _files() if name.endswith(".md") and "/templates/" not in name)


def _slug(heading: str) -> str:
    """The anchor GitHub gives a heading: letters and digits of any script, `-` and `_`; a space becomes `-`."""
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", heading)
    text = re.sub(r"<[^>]+>", "", text).replace("`", "").replace("*", "").strip().lower()
    kept = (c for c in text if c in " -_" or unicodedata.category(c)[0] in "LNM")
    return "".join(kept).replace(" ", "-")


@lru_cache(maxsize=None)
def _text(page: str) -> str:
    text = (ROOT / page).read_text(encoding="utf-8")
    return _COMMENT.sub("", _FENCE.sub("", text))


@lru_cache(maxsize=None)
def _anchors(page: str) -> frozenset[str]:
    found: set[str] = set()
    for heading in _HEADING.findall(_text(page)):
        slug, n = _slug(heading), 0
        while (name := f"{slug}-{n}" if n else slug) in found:
            n += 1
        found.add(name)
    return frozenset(found | set(_ANCHOR.findall(_text(page))))


def _links(page: str) -> list[str]:
    text = _CODE.sub("", _text(page))
    targets = _LINK.findall(text) + _REFERENCE.findall(text)
    for value in _HTML.findall(text):
        targets += [part.split()[0] for part in value.split(",") if part.strip()]
    return targets


def _resolve(page: str, target: str) -> tuple[str, str] | None:
    """(path from the root, anchor), or None for a link to another website."""
    target, ours = REPOSITORY.subn("/", target)
    if not ours and re.match(r"[a-z][a-z0-9+.-]*:", target, re.I):
        return None
    path, _, anchor = unquote(target).partition("#")
    if not path:
        return page, anchor
    base = ROOT if path.startswith("/") else (ROOT / page).parent
    resolved = Path(base, path.lstrip("/")).resolve()
    return (resolved.relative_to(ROOT).as_posix() if resolved.is_relative_to(ROOT) else path), anchor


def _problem(page: str, target: str) -> str | None:
    where = _resolve(page, target)
    if where is None:
        return None
    path, anchor = where
    if path in _folders() and not anchor:
        return None
    if path not in _files():
        return "no such public file"
    if anchor and path.endswith(".md") and anchor not in _anchors(path):
        return "no such heading"
    return None


def test_links_and_anchors_lead_somewhere() -> None:
    dead = [f"{page}: {target} ({why})" for page in _pages() for target in _links(page) if (why := _problem(page, target))]
    assert not dead, "dead links:\n" + "\n".join(dead)


INDEX = {"docs/en/": "docs/README.md", "docs/zh/": "docs/zh/README.md"}


def test_both_languages_have_the_same_pages() -> None:
    chinese, english = ({n[len(top):] for n in _pages() if n.startswith(top)} for top in ("docs/zh/", "docs/en/"))
    assert chinese - {"README.md"} == english  # the English index is docs/README.md, which GitHub shows with the folder


@pytest.mark.parametrize("top", INDEX)
def test_the_index_names_every_page(top: str) -> None:
    named = {where[0] for target in _links(INDEX[top]) if (where := _resolve(INDEX[top], target))}
    assert {page for page in _pages() if page.startswith(top)} - {INDEX[top]} <= named


@pytest.mark.parametrize(
    ("heading", "anchor"),
    [
        ("1. Install", "1-install"),
        ("Node.js", "nodejs"),
        ("1. 安装", "1-安装"),
        ("第一次用：先看这里（必读）", "第一次用先看这里必读"),
        ("What `slow` means, and *why*", "what-slow-means-and-why"),
        ("[Servers](x.md) & containers", "servers--containers"),
    ],
)
def test_anchors_are_made_as_github_makes_them(heading: str, anchor: str) -> None:
    assert _slug(heading) == anchor


def _dead_bold(line: str) -> list[str]:
    """Where `**` stays on the page as two asterisks. By the CommonMark rules it does between a letter and a quotation
    mark or bracket, and Chinese has no space there: `点**「交付」**后` has to be written `点 **「交付」** 后`."""
    punctuation = lambda c: unicodedata.category(c)[0] in "PS"  # noqa: E731
    found, opened = [], False
    for mark in re.finditer(r"(?<![*\\])\*\*(?!\*)", line):
        before, after = line[: mark.start()][-1:] or " ", line[mark.end():][:1] or " "
        opens = not after.isspace() and (not punctuation(after) or before.isspace() or punctuation(before))
        closes = not before.isspace() and (not punctuation(before) or after.isspace() or punctuation(after))
        if not (closes if opened else opens):
            found.append(line[max(0, mark.start() - 12): mark.end() + 12])
        opened = not opened
    return found


def test_bold_text_is_bold_on_github() -> None:
    dead = [
        f"{page}: …{piece}…"
        for page in _pages()
        for line in _CODE.sub("x", _FENCE.sub("", (ROOT / page).read_text(encoding="utf-8"))).split("\n")
        for piece in _dead_bold(line)
    ]
    assert not dead, "write a space outside the asterisks:\n" + "\n".join(dead)


@pytest.mark.parametrize(
    ("line", "dead"),
    [("点**「交付」**后", 2), ("点 **「交付」** 后", 0), ("**交付**后，**再**看", 0), ("**注意：**先看", 1), ("| **a** (b) |", 0)],
)
def test_where_bold_fails(line: str, dead: int) -> None:
    assert len(_dead_bold(line)) == dead
