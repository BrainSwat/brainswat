"""F93: taking a skill off this computer that the user installed for the CLIs, and putting it back.

It moves to `<data-dir>/removed_skills/<id>/`, beside a note of where it was. Where a link stands in the skills folder,
the link alone goes: what it points to belongs to something else. What a CLI brings or keeps in step itself, and a skills
folder that is a link as a whole, are not touched.
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import json
import os
import re
import secrets
import shutil
import stat
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from ma_core.config import utc_now_iso
from ma_core.skills import HOME_FOLDERS, SkillRefused, is_link

FOLDER = "removed_skills"
_ABOUT, _CONTENT = "about.json", "content"
_ID = re.compile(r"[0-9a-f]{16}")
# Claude Code keeps the skills of the claude.ai account there: what is taken away comes back with the next start.
_KEPT_BY_ITS_CLI = (".claude/skills/synced/",)


def removable(place: str) -> dict[str, Any]:
    """What taking away the skill found at `place` (relative to the home folder) moves: its `id`, the `path` from the
    home folder, and `link`, where that points when it is one. Or `why` it stays: `cli` or `linked`."""
    base = next(base for base in HOME_FOLDERS if place.startswith(f"{base}/"))
    if place.startswith(_KEPT_BY_ITS_CLI):
        return {"why": "cli"}
    home = Path.home()
    if any(is_link(home / part) for part in _down(base)):
        return {"why": "linked"}
    path = next((part for part in _down(place) if len(part) > len(base) and is_link(home / part)), place)
    link = os.readlink(home / path) if is_link(home / path) else None
    return {"id": hashlib.sha256(path.encode()).hexdigest()[:16], "path": path, "link": link and link.removeprefix("\\\\?\\")}


def _down(place: str) -> list[str]:
    parts = place.split("/")
    return ["/".join(parts[:count]) for count in range(1, len(parts) + 1)]


def lead_there(path: str, places: Iterable[str]) -> list[str]:
    """Those of `places` that a link elsewhere takes from the folder at `path`: they go with it."""
    home = Path.home()
    if is_link(home / path):
        return []
    real = (home / path).resolve()
    return sorted(place for place in places if not f"{place}/".startswith(f"{path}/") and (home / place).resolve().is_relative_to(real))


def take_away(data_dir: Path, path: str, names: list[str]) -> dict[str, Any]:
    """Move what `removable` named. `names`: the skills in it, for the list of what was removed."""
    source, entry = Path.home() / path, data_dir / FOLDER / secrets.token_hex(8)
    about = {"path": path, "names": names, "link": is_link(source), "removed_at": utc_now_iso()}
    entry.mkdir(parents=True)
    (entry / _ABOUT).write_text(json.dumps(about, ensure_ascii=False), encoding="utf-8")
    try:
        _move(source, entry / _CONTENT)
    except OSError as exc:
        if not os.path.lexists(entry / _CONTENT):  # else a whole copy is there and must stay
            shutil.rmtree(entry)
        raise SkillRefused("skills.not_moved", error=str(exc)[:300]) from None
    return {"id": entry.name, **about}


def removed(data_dir: Path) -> list[dict[str, Any]]:
    """What can be put back, the last one first."""
    found = []
    for note in (data_dir / FOLDER).glob(f"*/{_ABOUT}"):
        with contextlib.suppress(OSError, ValueError):
            if os.path.lexists(note.with_name(_CONTENT)):
                found.append({"id": note.parent.name, **json.loads(note.read_text(encoding="utf-8"))})
    return sorted(found, key=lambda item: item["removed_at"], reverse=True)


def put_back(data_dir: Path, entry_id: str) -> dict[str, Any]:
    entry = next((item for item in removed(data_dir) if item["id"] == entry_id), None) if _ID.fullmatch(entry_id) else None
    if entry is None:
        raise SkillRefused("skills.gone")
    target = Path.home() / entry["path"]
    if os.path.lexists(target):
        raise SkillRefused("skills.place_taken", path=f"~/{entry['path']}")
    kept = data_dir / FOLDER / entry_id
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        _move(kept / _CONTENT, target)
    except OSError as exc:
        raise SkillRefused("skills.not_moved", error=str(exc)[:300]) from None
    shutil.rmtree(kept, onexc=_writable)
    return entry


def _move(source: Path, target: Path) -> None:
    """`source` itself, also when it is a link. Between two drives it is copied, and deleted when all of it is there."""
    try:
        os.rename(source, target)
        return
    except OSError as exc:
        if exc.errno != errno.EXDEV or source.is_junction():
            raise
    if source.is_symlink():
        os.symlink(os.readlink(source), target, target_is_directory=True)
        source.unlink()
        return
    try:
        shutil.copytree(source, target, symlinks=True)
    except OSError:
        shutil.rmtree(target, ignore_errors=True)
        raise
    try:
        shutil.rmtree(source, onexc=_writable)
    except OSError:  # one of its files is open in a program: make the original whole again
        shutil.copytree(target, source, symlinks=True, dirs_exist_ok=True)
        shutil.rmtree(target, onexc=_writable)
        raise


def _writable(function: Callable[[str], Any], failed: str, _error: BaseException) -> None:
    os.chmod(failed, stat.S_IWRITE | stat.S_IREAD)  # git keeps its objects read-only, and Windows does not delete those
    function(failed)
