"""Is there a newer BrainSwat, and how does this installation get it (F102)?

The server asks GitHub for the list of releases a minute after its start and then once a day; the page and the window
program ask the server. Nothing is sent but the question itself. What comes back is text from the network: a version is
used only when `order` understands it, the words of a release are shown as plain text, and every address is made here.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import platform
import re
import shlex
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from ma_core.version import REPOSITORY, package_version

RELEASES = f"https://api.github.com/repos/{REPOSITORY}/releases?per_page=10"
DOWNLOADS = f"https://github.com/{REPOSITORY}/releases/download/"
PAGES = f"https://github.com/{REPOSITORY}/releases/tag/"
SCRIPTS = f"https://raw.githubusercontent.com/{REPOSITORY}/main/"
OFF_ENV = "BSWAT_NO_UPDATE_CHECK"  # "1": nothing here ever asks, whatever the settings say
FILES = {  # what a release must bring for each kind of installation
    "windows": "BrainSwat-{version}-setup.exe",
    "mac": f"BrainSwat-{{version}}-macos-{platform.machine()}.dmg",
    "command": "brainswat-{version}-py3-none-any.whl",
}
FIRST_LOOK_SEC = 60.0
DAY_SEC, HOUR_SEC = 86400.0, 3600.0
AGAIN_SEC = 60.0  # a click asks again only after this
LOOK_LIMIT_SEC = 45.0
CLICK_SEC = 10.0  # the window program asks for news all the time; when it does not come for this long, it is not there
MAX_NOTES = 20_000

logger = logging.getLogger(__name__)


class NoList(Exception):
    """The releases could not be read. `answered`: somebody was there, so it counts as the look of this day."""

    def __init__(self, reason: str, *, answered: bool) -> None:
        super().__init__(reason)
        self.answered = answered


def order(version: str) -> tuple[Any, ...]:
    """`0.6.0b3.dev1` (a build to try) < `0.6.0b3` < `0.6.0`; enough for our own version numbers. Empty for anything else."""
    match = re.fullmatch(r"([0-9]+)\.([0-9]+)\.([0-9]+)(?:(a|b|rc)([0-9]+))?(?:\.dev([0-9]+))?", version)
    if not match:
        return ()
    major, minor, patch, stage, number, trial = match.groups()
    return (int(major), int(minor), int(patch), {"a": 0, "b": 1, "rc": 2, None: 3}[stage], int(number or 0),
            float("inf") if trial is None else int(trial))


def _finished(version: str) -> bool:
    return not re.search("[a-z]", version)


def newest(releases: Any, kind: str, now: str) -> dict[str, str] | None:
    """The newest release for this kind of installation, when it is newer than `now`. Somebody on a finished version is
    offered finished ones only, and a build without a version nothing."""
    if not order(now):
        return None
    found = []
    for release in releases:
        tag, files = str(release["tag_name"]), {str(asset.get("name")) for asset in release.get("assets") or []}
        version = tag.removeprefix("v")
        if (not release.get("draft") and tag == f"v{version}" and order(version) > order(now)
                and (_finished(version) or not _finished(now)) and FILES[kind].format(version=version) in files):
            found.append({"version": version, "notes": str(release.get("body") or "")[:MAX_NOTES]})
    return max(found, key=lambda one: order(one["version"]), default=None)


async def fetch(url: str, limit: int) -> bytes:
    """What stands at this address; it follows redirects, as after a repository was renamed."""
    import httpx

    trusted = httpx.create_ssl_context()
    trusted.load_default_certs()  # also what the computer itself trusts, such as a company's proxy
    data = bytearray()
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=30.0, verify=trusted, headers={"User-Agent": "BrainSwat"}) as client:
            async with client.stream("GET", url) as response:
                if response.status_code != 200:
                    raise NoList(f"HTTP {response.status_code}", answered=True)
                async for part in response.aiter_bytes():
                    data += part
                    if len(data) > limit:
                        raise NoList("the answer is too large", answered=True)
    except (httpx.HTTPError, OSError) as exc:
        raise NoList(repr(exc), answered=False) from None
    return bytes(data)


async def find(kind: str, now: str) -> dict[str, str] | None:
    """Ask GitHub. Raises `NoList`."""
    try:
        async with asyncio.timeout(LOOK_LIMIT_SEC):
            return newest(json.loads(await fetch(RELEASES, 4_000_000)), kind, now)
    except TimeoutError:
        raise NoList("no answer in time", answered=False) from None
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise NoList(repr(exc), answered=True) from None


def forbidden() -> bool:
    return os.environ.get(OFF_ENV, "").strip() not in ("", "0")


def what_changes(notes: str, lang: str) -> str:
    """The first lines of a release's text, in the language of the page where it has both, without its Markdown. Of a point
    that begins in bold ("**On your phone.** Switch on ...") only that much."""
    heads = {"zh": "中文", "en": "English"}
    if part := re.search(rf"^#+ *{heads.get(lang, 'English')} *$(.*?)(?=^#+ *(?:{'|'.join(heads.values())}) *$|\Z)", notes, re.M | re.S):
        notes = part[1]
    if news := re.search(r"^\W*(?:新功能|What is new|What's new)\W*$", notes, re.M):  # what stands above it tells how to install
        notes = notes[news.end():]
    lines = []
    for line in notes.splitlines():
        line = "".join(c for c in line if c.isprintable()).strip()
        if lead := re.match(r"[-*] +\*\*(.+?)[.。,，:：]?\*\*", line):
            line = f"- {lead[1]}"
        line = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", line)
        line = re.sub(r"\*\*|`|^#+ +", "", line)
        if line:
            lines.append(re.sub(r"^[-*] +", "• ", line)[:200])
    return "\n".join(lines[:8]) + ("\n…" if len(lines) > 8 else "")


def steps(version: str) -> dict[str, Any]:
    """How an installation from the command line gets this version. `service`: ours runs it in the background."""
    from ma_core.service import running_as

    service = running_as()
    if os.name == "nt":  # the script stops and starts our service itself, and refuses while another server runs
        return {"system": "windows", "service": service is not None, "restart": None,
                "command": f"$env:BSWAT_VERSION = '{version}'; irm {SCRIPTS}install.ps1 | iex"}
    named = "" if service in (None, "bswat") else f" --name {shlex.quote(service)}"
    wsl = "microsoft" in platform.release().lower()
    return {"system": "wsl" if wsl else "unix", "service": service is not None,
            "restart": f"bswat service restart{named}" if service else None,
            "command": f"curl -fsSL {SCRIPTS}install.sh | BSWAT_VERSION={version} bash"}


class Updates:
    """What this server knows, kept in `<data-dir>/updates.json` so that a restart does not ask again."""

    def __init__(self, data_dir: Path, *, app: bool, looks: bool, clock: Callable[[], float] = time.time) -> None:
        """`app`: this server belongs to the desktop application. `looks`: this is a real installation and not a demo or a test."""
        self.kind = "command" if not app else "mac" if sys.platform == "darwin" else "windows"
        self.now = package_version()
        self.looks = looks and self.now is not None and bool(order(self.now))
        self._file, self._clock = data_dir / "updates.json", clock
        self._lock = asyncio.Lock()
        self._loop: asyncio.Task[None] | None = None
        self._click: asyncio.Future[None] | None = None
        self.listeners: set[asyncio.Queue[dict[str, Any]]] = set()  # where the window program waits for news
        try:
            kept = json.loads(self._file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            kept = None
        self._kept: dict[str, Any] = kept if isinstance(kept, dict) else {}

    # ---- looking

    def start(self) -> None:
        if self.looks and not forbidden():
            self._loop = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._loop is not None:
            self._loop.cancel()
            await asyncio.gather(self._loop, return_exceptions=True)

    async def _run(self) -> None:
        await asyncio.sleep(FIRST_LOOK_SEC)
        while True:
            try:
                if self.on and self.due():
                    await self.look()
            except OSError:
                logger.warning("Could not note the look for a new version", exc_info=True)
            await asyncio.sleep(HOUR_SEC)  # not a day: a computer that slept would be late by as much

    def due(self) -> bool:
        """Once a day. What nobody answered, without a network, is asked again after an hour."""
        since = self._clock() - self._kept.get("asked_at", 0)
        return not 0 <= since < (DAY_SEC if self._kept.get("answered") else HOUR_SEC)

    async def look(self) -> None:
        async with self._lock:
            now = self._clock()
            if not self.looks or forbidden() or 0 <= now - self._kept.get("asked_at", 0) < AGAIN_SEC:
                return
            self._keep(asked_at=now, answered=False, failed=True)  # before: a server that keeps restarting does not ask each time
            try:
                self._keep(answered=True, failed=False, release=await find(self.kind, self.now or ""))
            except NoList as exc:
                self._keep(answered=exc.answered)
                logger.info("No list of releases: %s", exc)
            self._wake()

    # ---- what is known

    @property
    def on(self) -> bool:
        return self._kept.get("on", True)

    @property
    def _release(self) -> dict[str, str] | None:
        """The one to offer; the note may be from before an update."""
        kept = self._kept.get("release")
        return kept if self.looks and isinstance(kept, dict) and order(str(kept.get("version"))) > order(self.now or "") else None

    def offered(self) -> str | None:
        return self._release["version"] if self._release else None

    def view(self, lang: str) -> dict[str, Any]:
        release, asked = self._release, self._kept.get("asked_at")
        return {
            "now": self.now, "looks": self.looks, "allowed": not forbidden(), "on": self.on,
            "asked_at": datetime.fromtimestamp(asked, timezone.utc).isoformat() if asked else None,
            "failed": bool(self._kept.get("failed")), "version": None, "kind": self.kind,
            **({"version": release["version"], "hidden": self._kept.get("hidden") == release["version"],
                "notes": what_changes(str(release.get("notes") or ""), lang), "page": f"{PAGES}v{release['version']}",
                "steps": steps(release["version"]) if self.kind == "command" else None} if release else {}),
        }

    def set(self, *, on: bool | None = None, hidden: str | None = None) -> None:
        self._keep(**({} if on is None else {"on": on}), **({} if hidden is None else {"hidden": hidden}))

    def _keep(self, **values: Any) -> None:
        self._kept.update(values)
        self._file.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._file.with_suffix(".tmp")
        temporary.write_text(json.dumps(self._kept), encoding="utf-8")
        temporary.replace(self._file)

    # ---- the operator's click, on its way to the window program

    def _wake(self) -> None:
        for queue in self.listeners:
            if not queue.full():
                queue.put_nowait({"event_type": "update"})

    async def hand_over(self) -> bool:
        """Have the window program begin its update, which asks its own question. False when it is not there."""
        self._click = click = self._click or asyncio.get_running_loop().create_future()
        self._wake()
        try:
            await asyncio.wait_for(asyncio.shield(click), CLICK_SEC)
        except TimeoutError:
            return False
        finally:
            self._click = None if self._click is click else self._click
        return True

    def take_click(self) -> bool:
        """For the window program: whether the operator clicked. Each click is handed over once."""
        if self._click is None or self._click.done():
            return False
        self._click.set_result(None)
        return True
