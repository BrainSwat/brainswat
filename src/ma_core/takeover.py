"""Taking over the data of a BrainSwat that was used from the command line (B201 ⑥).

The application keeps its data in a place of its own, so somebody who ran `bswat serve` or `bswat service` on the same
computer, or in the same WSL distribution, before finds it empty. On a click it gets a copy of the old data. The old folder is only read, and only
while nothing has its database open.

Two halves. `prepare` copies into `<data dir>/takeover/new` while this server runs, and writes `ready.json` last. `finish`
runs at the next start, before anything is opened: it puts this application's own files aside, in `before-takeover`, and
the copies in their place. Stopped in the middle, it goes on from where it was at the start after that.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ma_core import desktop, service, updates, windows_service
from ma_core.messages import msg
from ma_core.secret_files import protect_secret_acl
from ma_core.version import package_version

DATABASE, STATE = "broker.db", "studio_state.json"
# What makes up the projects and the settings. The secret ones keep their permissions.
SECRET = ("secrets", "local_worker/brain_tokens")
COPIED = (STATE, "repos", "clones", "artifacts", "attachments", "skills", "removed_skills", "local_imports", "example",
          "local_worker/brains", *SECRET)
# What is made again, is only of use there, or would make two computers out of one: work copies, downloads, logs, backups,
# and what this computer is called in the user's own network.
LEFT = ("local_worker", "logs", "tools", "releases", "backups", "source_imports", "land-main", "scratch", "sign-in",
        "tailnet.json", "updates.json", "joined", "takeover", "takeover.json", "before-takeover")


class TakeoverError(Exception):
    """`words` is a `msg()` for the operator."""

    def __init__(self, key: str, **values: Any) -> None:
        super().__init__(key)
        self.words = msg(f"takeover.{key}", **values)


# ---- what is there


def places(own: Path) -> dict[Path, str | None]:
    """The data folders of BrainSwats that were set up from the command line, each with the name of its background service."""
    found: dict[Path, str | None] = {}
    for file in sorted(windows_service.services_dir().glob("*.json")):  # there on Windows only
        try:
            definition = windows_service.read_definition(file.stem) or {}
        except (OSError, ValueError):
            continue
        args = [str(arg) for arg in definition.get("serve_args", [])]
        if desktop.INSTANCE_ENV not in (definition.get("env") or {}) and "--data-dir" in args[:-1]:
            found[Path(args[args.index("--data-dir") + 1]).resolve()] = file.stem
    for name, args in service.units().items() if os.name != "nt" else ():
        if "--data-dir" in args[:-1]:
            found[Path(args[args.index("--data-dir") + 1]).resolve()] = name
    for usual in ("ma-data", ".ma/broker"):  # what the quick start says, and what `bswat serve` takes by itself
        found.setdefault((Path.home() / usual).resolve(), None)
    return {folder: name for folder, name in found.items() if folder != own.resolve() and (folder / DATABASE).is_file()}


@contextmanager
def _nobody_uses(database: Path) -> Iterator[None]:
    """Nothing has it open, whatever its port or its name; on Windows nothing can open it meanwhile either."""
    if os.name == "nt":
        import pywintypes
        import win32con
        import win32file
        import winerror

        try:
            handle = win32file.CreateFile(
                str(database), win32con.GENERIC_READ, win32con.FILE_SHARE_READ, None, win32con.OPEN_EXISTING, 0, None)
        except pywintypes.error as exc:
            if exc.winerror == winerror.ERROR_SHARING_VIOLATION:
                raise TakeoverError("in_use") from exc
            raise OSError(exc.strerror) from exc
        try:
            yield
        finally:
            handle.Close()
        return
    import fcntl

    with database.open("rb+") as file:
        try:  # the bytes on which SQLite holds a lock for as long as it has a database with a write-ahead log open
            fcntl.lockf(file, fcntl.LOCK_EX | fcntl.LOCK_NB, 510, 0x40000002)
        except OSError as exc:
            raise TakeoverError("in_use") from exc
        yield


def is_running(folder: Path) -> bool:
    try:
        with _nobody_uses(folder / DATABASE):
            return False
    except TakeoverError:
        return True


def _copy_database(source: Path, target: Path) -> None:
    """With what is still in the write-ahead log. Not opened in its place: closing it there would write into the old folder."""
    with tempfile.TemporaryDirectory(dir=target.parent, prefix="raw-") as raw:
        for suffix in ("", "-wal", "-journal"):
            if (file := source.with_name(source.name + suffix)).exists():
                shutil.copyfile(file, Path(raw) / file.name)
        with closing(sqlite3.connect(Path(raw) / source.name)) as old, closing(sqlite3.connect(target)) as new:
            old.backup(new)


_counted: dict[tuple[Any, ...], int] = {}


def _projects(folder: Path, own: Path) -> int:
    database = folder / DATABASE
    key = (folder, *(file.stat().st_mtime_ns for file in folder.glob(DATABASE + "*") if not file.name.endswith("-shm")))
    if key not in _counted:
        with tempfile.TemporaryDirectory(dir=own, prefix=".look-") as look:
            _copy_database(database, copy := Path(look) / DATABASE)
            with closing(sqlite3.connect(copy)) as conn:
                _counted[key] = conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
    return _counted[key]


def newer(folder: Path) -> str | None:
    """The version that wrote it last, when that is a newer one than this: its database may be laid out differently."""
    try:
        there = (folder / "backups" / "last_build").read_text(encoding="utf-8").strip().split("+")[0]
    except OSError:
        return None
    ours = updates.order(package_version() or "")
    return there if ours and updates.order(there) > ours else None


def look(own: Path) -> list[dict[str, Any]]:
    """`projects` is None while it runs: nothing is read there then."""
    found = []
    for folder, service in places(own).items():
        try:
            running = is_running(folder)
            projects = None if running else _projects(folder, own)
        except (OSError, sqlite3.Error) as exc:
            print(f"[ma-serve] Could not look into {folder}: {exc!r}", file=sys.stderr, flush=True)
            continue
        if projects != 0:
            found.append({"folder": str(folder), "service": service, "running": running, "projects": projects, "newer": newer(folder)})
    return found


def stop_service(name: str) -> bool:
    """Also for good: started again at the next sign-in, it would do the same work a second time beside this one."""
    if os.name != "nt":
        return service.disable(name)
    if not windows_service.stop(name):
        return False
    windows_service.disable_at_sign_in(name)
    return True


# ---- the first half: copying


def _files(old: Path) -> Iterator[tuple[str, int]]:
    """Links are left out: what they lead to is not in this folder."""
    for name in COPIED:
        top = old / name
        if top.is_file() and not top.is_symlink():
            yield name, top.stat().st_size
        for folder, inner, files in os.walk(_long(top)) if top.is_dir() else ():
            inner[:] = [item for item in inner if not _is_link(os.path.join(folder, item))]
            for file in files:
                path = os.path.join(folder, file)
                if not _is_link(path):
                    yield os.path.relpath(path, _long(old)).replace(os.sep, "/"), os.stat(path).st_size


def _is_link(path: str) -> bool:
    return os.path.islink(path) or os.path.isjunction(path)


def _long(path: Path) -> str:
    """The new place is deeper than the old one, and Windows ends a path at 260 characters unless it is written like this."""
    text = os.path.abspath(path)
    return f"\\\\?\\{text}" if os.name == "nt" and not text.startswith("\\\\") else text


def prepare(old: Path, own: Path, report: Callable[[int, int], None]) -> None:
    """Copy `old` and make the copy fit for `own`. Nothing takes effect before `ready.json` is there (`confirm`)."""
    if version := newer(old):
        raise TakeoverError("newer", version=version)
    staging, new = own / "takeover", own / "takeover" / "new"
    remove(staging)
    new.mkdir(parents=True)
    staging.chmod(0o700)
    protect_secret_acl(staging, directory=True)
    database = old / DATABASE
    with _nobody_uses(database):
        files = list(_files(old))
        total = sum(size for _, size in files)
        needed, free = total + 3 * database.stat().st_size, shutil.disk_usage(own).free
        if needed + 200 * 1024**2 > free:
            raise TakeoverError("no_room", needed=round(needed / 1024**2) + 200, free=round(free / 1024**2))
        for name in SECRET:
            (new / name).mkdir(parents=True, mode=0o700)
            protect_secret_acl(new / name, directory=True)
        done = 0
        report(done, total)
        for name, size in files:
            target = new / name
            os.makedirs(_long(target.parent), exist_ok=True)
            shutil.copy2(_long(old / name), _long(target))
            if name.startswith(SECRET):
                protect_secret_acl(target)
            report(done := done + size, total)
        _copy_database(database, new / DATABASE)
    if unknown := sorted({item.name for item in old.iterdir()} - {*COPIED, *LEFT} - {item.name for item in old.glob(DATABASE + "*")}):
        print(f"[ma-serve] Not taken over from {old}: {', '.join(unknown)}", file=sys.stderr, flush=True)
    _fit(new, old, own)


def _fit(new: Path, old: Path, own: Path) -> None:
    """Open the copy once as this version does, so that one it cannot read is found now, and lead its paths to `own`."""
    from ma_broker.storage import BrokerStorage

    state_file = new / STATE
    with closing(sqlite3.connect(new / DATABASE)) as conn:
        if (said := conn.execute("PRAGMA quick_check(1)").fetchone()[0]) != "ok":
            raise TakeoverError("broken", reason=said)
    BrokerStorage(new / DATABASE).close()
    moves = _Moves(old, own)
    with closing(sqlite3.connect(new / DATABASE)) as conn, conn:
        moves.in_database(conn)
    if state_file.exists():
        state = moves.value(json.loads(state_file.read_text(encoding="utf-8")))
        state_file.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


class _Moves:
    """Leads what is stored as a path into the old folder to the same file in the new one. Only a value that is such a path
    as a whole: a text that mentions one says what was then."""

    def __init__(self, old: Path, own: Path) -> None:
        self.old, self.own = old, own

    def value(self, value: Any) -> Any:
        if isinstance(value, dict):
            return {key: self.value(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self.value(item) for item in value]
        if not isinstance(value, str) or "\n" in value or len(value) > 1000:
            return value
        try:  # on Windows without regard to capitals and to the kind of slash
            path = Path(value)
            return str(self.own / path.relative_to(self.old)) if path.is_absolute() else value
        except ValueError:
            return value

    def _stored(self, text: str) -> str:
        if text[:1] not in "{[":
            return self.value(text)
        try:
            before = json.loads(text)
        except ValueError:
            return text
        after = self.value(before)
        return text if after == before else json.dumps(after, ensure_ascii=False)

    def in_database(self, conn: sqlite3.Connection) -> None:
        wanted = "".join(char.lower() if char.isascii() else char for char in self.old.as_posix())  # as SQLite's lower() does
        for (table,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'").fetchall():
            if table == "events":  # the log says what was, and is never written again
                continue
            for column in [row[1] for row in conn.execute(f'PRAGMA table_info("{table}")') if row[2].upper() == "TEXT"]:
                slashes = f"""replace(replace(lower("{column}"), '\\\\', '/'), '\\', '/')"""
                for row, text in conn.execute(f'SELECT rowid, "{column}" FROM "{table}" WHERE instr({slashes}, ?)', (wanted,)).fetchall():
                    if (after := self._stored(text)) != text:
                        conn.execute(f'UPDATE "{table}" SET "{column}" = ? WHERE rowid = ?', (after, row))
        # A CLI keeps its sessions by the folder they ran in: planners whose own folder is another one now begin new ones.
        own_folder = f"{self.own / 'local_worker' / 'brains'}{os.sep}"
        moved = "SELECT brain_id FROM brains WHERE substr(managed_workdir, 1, ?) = ?"
        conn.execute(f"UPDATE conversations SET session_id = NULL WHERE brain_id IN ({moved})", (len(own_folder), own_folder))
        conn.execute(f"UPDATE brains SET session_id = NULL WHERE brain_id IN ({moved})", (len(own_folder), own_folder))
        # Without it a planner asks the server its Worker belongs to, which is this one. It would ask the old one otherwise.
        conn.execute(
            "UPDATE node_diagnostics SET payload_json = json_remove(payload_json, '$.broker_url') WHERE kind = 'provision_brain'"
            " AND (json_extract(payload_json, '$.broker_url') LIKE 'http://127.0.0.1:%'"
            " OR json_extract(payload_json, '$.broker_url') LIKE 'http://localhost:%')")


def confirm(old: Path, own: Path) -> None:
    new = own / "takeover" / "new"
    _write(own / "takeover" / "ready.json", {
        "from": str(old), "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "entries": [name for name in (DATABASE, *COPIED) if (new / name).exists()],
    })


# ---- the second half: at the next start


def finish(own: Path) -> None:
    """Put a prepared copy in the place of this application's own data. Called before anything of it is open."""
    staging, aside = own / "takeover", own / "before-takeover"
    try:
        ready = json.loads((staging / "ready.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        remove(staging)  # one that was not finished
        return
    entries, new = ready.pop("entries"), staging / "new"
    # What belongs to the database lies beside it.
    parts = {name: [f"{name}-wal", f"{name}-shm", name] if name == DATABASE else [name] for name in entries}
    try:
        if (new / DATABASE).exists() and has_projects(own):  # begun here since the copy was made
            raise TakeoverError("not_empty")
        for name in entries:
            if (new / name).exists():
                for part in parts[name]:
                    if (own / part).exists():
                        _move(own / part, aside / part)
                _move(new / name, own / name)
    except (OSError, TakeoverError) as exc:
        print(f"[ma-serve] Could not put the data from {ready['from']} in place: {exc!r}", file=sys.stderr, flush=True)
        for name in entries:  # as it was before: half of each would be neither
            if not (new / name).exists():
                _move(own / name, new / name)
            for part in parts[name]:
                if (aside / part).exists():
                    _move(aside / part, own / part)
        remember(own, error=exc.words if isinstance(exc, TakeoverError) else msg("takeover.not_placed", reason=str(exc)[:300]))
        remove(staging)
        return
    remember(own, **ready, error=None)
    remove(staging)
    print(f"[ma-serve] The data from {ready['from']} is in place now", file=sys.stderr, flush=True)


def has_projects(own: Path) -> bool:
    if not (own / DATABASE).exists():
        return False
    with closing(sqlite3.connect(own / DATABASE)) as conn:
        return bool(conn.execute("SELECT 1 FROM projects LIMIT 1").fetchone())


def _move(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    for pause in (0.2, 0.5, 1.0, 2.0, 4.0, None):
        try:
            os.replace(source, target)
            return
        except PermissionError:  # Windows, while a virus scanner still reads the new file
            if pause is None:
                raise
            time.sleep(pause)


def remove(folder: Path) -> None:
    if folder.exists():
        from ma_broker.scheduling.project_deletion import _remove_tree

        if error := _remove_tree(folder):
            print(f"[ma-serve] Could not remove {folder}: {error}", file=sys.stderr, flush=True)


# ---- what is remembered of it


def remembered(own: Path) -> dict[str, Any]:
    """`from` and `at` of what was taken over, `error` of one that failed, `declined`: do not offer it at the start."""
    try:
        return json.loads((own / "takeover.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def remember(own: Path, **values: Any) -> None:
    _write(own / "takeover.json", {**remembered(own), **values})


def _write(file: Path, data: dict[str, Any]) -> None:
    part = file.with_suffix(".part")
    part.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(part, file)
