"""Reading one place that code comes from: what is there, and fetching it into a bare repository. The import of a
several-source project and its later syncs share this.

A place is a Git repository or a plain folder on the Broker's machine, or a Git address. It is only read. A
repository gives its committed work; a folder is snapshotted as a one-source import does it (`ma_worker.dir_import`).

Everything here may wait on Git, a slow drive or a Git host: call it off the event loop and outside any transaction.
A refusal is a `PlaceError` with words in both languages; none of them holds a credential.
"""

from __future__ import annotations

import os
import re
import subprocess
import threading
import time
from collections.abc import Callable, Collection
from pathlib import Path
from typing import Any

from ma_core.messages import english, msg, text
from ma_git.compose import ComposeError
from ma_git.transfer import TransferError, Watch, run_transfer
from ma_git.upstream import (
    UpstreamError, fetch_upstream, normalize_upstream_url, probe_upstream, redact,
    valid_branch_name,
)
from ma_git.uncommitted import NotTaken, Uncommitted, look, take, under_way
from ma_worker import dir_import

from ma_broker.scheduling.projects import LOCAL_IMPORTS_DIR, _git_at, is_repository_at


BRANCHES_SHOWN = 200
REPOSITORIES_SHOWN = 50
NAMES_SHOWN = 5
MAX_ASKED = 20
ASKED_AGAIN_SEC = 60  # how long the answer of an address serves searches for a branch
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
Run = Callable[..., subprocess.CompletedProcess[str]]  # git in one repository
# Files that usually hold a secret, beyond the keys no plain folder is taken with (`dir_import.key_file`).
_SECRET_FILE = re.compile(
    r"\.env(?:\.(?!example$|sample$|template$|dist$|defaults?$).+)?|.+\.(?:key|p12|pfx|jks|keystore|kdbx|ppk)|\.npmrc|[._]netrc"
    r"|\.pypirc|\.htpasswd|\.git-credentials|credentials(?:\.json)?|secrets?\.(?:json|ya?ml|toml|env)|service-?account.*\.json",
    re.IGNORECASE,
)
_snapshot_locks: dict[str, threading.Lock] = {}  # one snapshot repository per folder, and one index in it

_ADDRESS_REFUSALS = {
    "invalid_address", "credential_in_address", "auth_required", "auth_failed", "login_no_access", "login_reconnect",
    "not_found", "unreachable", "timeout", "empty_repository", "branch_required", "protocol_rewritten",
}
_HISTORY_REFUSALS = {
    "empty_source": "places.empty", "cut_history": "places.shallow", "partial_clone": "places.partial",
    "object_format": "places.sha256",
}


class PlaceError(ValueError):
    """Why a place cannot be read. `i18n` is the message to store; `words()` is it in the reader's language."""

    def __init__(self, key: str, **params: Any) -> None:
        self.i18n = msg(key, **params)
        super().__init__(english(self.i18n))

    def words(self) -> str:
        return text(self.i18n)


def compose_refusal(exc: ComposeError) -> PlaceError:
    if key := _HISTORY_REFUSALS.get(exc.reason):
        return PlaceError(key)
    return PlaceError("places.git_failed", detail=str(exc)[-300:])


def _address_refusal(exc: UpstreamError, host: str | None, branch: str | None) -> PlaceError:
    if exc.code == "branch_not_found":
        return PlaceError("places.no_branch", branch=branch or "")
    if exc.code in ("stalled", "cancelled"):
        return PlaceError(f"transfer.{exc.code}")
    if exc.code == "invalid_branch":
        return PlaceError("sources.bad_branch", branch=(branch or "")[:100])
    if exc.code in _ADDRESS_REFUSALS:
        return PlaceError(f"places.{exc.code}", host=host or msg("places.this_address"))
    return PlaceError("places.git_failed", detail=exc.detail or exc.message)


def _folder_refusal(exc: dir_import.ImportRefused) -> PlaceError:
    if exc.code == "over_limit":
        return PlaceError("places.too_big", files=exc.details["file_count"], max_files=exc.details["max_files"],
                          megabytes=round(exc.details["total_bytes"] / 1048576),
                          max_megabytes=round(exc.details["max_bytes"] / 1048576))
    if exc.code == "worker_data":
        return PlaceError("places.own_data")
    return PlaceError("places.unreadable", error=exc.reason[:300])


def git_in(bare: Path) -> Run:
    def run(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "--no-replace-objects", "--git-dir", str(bare), *args], capture_output=True, text=True,
            encoding="utf-8", errors="replace", check=False, env=dir_import._git_env(), stdin=subprocess.DEVNULL,
        )
    return run


# ------------------------------------------------------------------ what a place is


def parse_place(place: Any) -> dict[str, Any]:
    """`{"path"}` or `{"url", "host"}`, from what the operator typed; reads nothing."""
    typed = place.strip() if isinstance(place, str) else ""
    if not typed or len(typed) > 4096 or "\0" in typed:
        raise PlaceError("sources.bad_place")
    try:
        path = Path(typed).expanduser()
        if path.is_absolute():
            return {"path": str(path)}
    except (RuntimeError, ValueError):
        raise PlaceError("sources.bad_place") from None
    try:
        url, host = normalize_upstream_url(typed)
    except UpstreamError as exc:
        raise _address_refusal(exc, None, None) from None
    return {"url": url, "host": host}


def place_key(*, path: str | None = None, url: str | None = None) -> str:
    """The same for one place however it was written: to find out whether it is open already."""
    if path:
        return os.path.normcase(os.path.realpath(path))
    head, slashes, rest = (url or "").partition("://")
    host, slash, name = rest.partition("/")
    name = name.rstrip("/").removesuffix(".git")
    if not slashes:
        return url or ""
    return f"{head}://{host.casefold()}{slash}{name.casefold() if host.casefold() == 'github.com' else name}"


def shown_place(place: Any) -> str:
    """What was typed, for an answer: an address that was refused may hold a credential."""
    typed = place.strip()[:4096] if isinstance(place, str) else ""
    try:
        parse_place(typed)
        return typed
    except PlaceError:
        return re.split(r"[?#]", typed.rsplit("@", 1)[-1])[0]


def open_repository(path: str) -> Run | None:
    """Git in the repository at `path`, or None for a plain folder. Refuses a history that is not whole: what is
    lifted from it could not be turned back into the commits its other copies have."""
    if not os.path.isdir(path):
        raise PlaceError("sources.why.missing", path=path)

    def run(*args: str) -> subprocess.CompletedProcess[str]:
        return _git_at(path, *args)

    try:
        if not is_repository_at(path):
            return None
    except ValueError as exc:
        kind = subprocess.run(  # an older Git cannot open a SHA-256 repository at all
            ["git", "config", "--file", os.path.join(path, ".git", "config"), "--get", "extensions.objectformat"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", check=False, stdin=subprocess.DEVNULL,
        ).stdout.strip().lower()
        if kind and kind != "sha1":
            raise PlaceError("places.sha256") from None
        raise PlaceError("places.unreadable", error=str(exc)[-300:]) from None
    settings = run("config", "--local", "--get-regexp", r"^(extensions|remote)\.").stdout.lower()
    if re.search(r"^extensions\.objectformat (?!sha1$)", settings, re.MULTILINE):
        raise PlaceError("places.sha256")
    if re.search(r"^(extensions\.partialclone|remote\..*\.(promisor|partialclonefilter)) ", settings, re.MULTILINE):
        raise PlaceError("places.partial")
    if run("rev-parse", "--is-shallow-repository").stdout.strip() == "true":
        raise PlaceError("places.shallow")
    grafts = Path(path, run("rev-parse", "--git-common-dir").stdout.strip(), "info", "grafts")
    if run("for-each-ref", "--count=1", "refs/replace").stdout.strip() or (grafts.is_file() and grafts.stat().st_size):
        raise PlaceError("places.replaced")
    return run


def tree_warnings(run: Run, commit: str, known: Collection[str] = ()) -> list[dict[str, Any]]:
    """What of this commit will not work, or not be there, once its files lie in a folder of the project. A commit
    without files is refused. `known`: submodules the answer names already, as repositories that can be opened too."""
    if run("rev-parse", f"{commit}^{{tree}}").stdout.strip() == EMPTY_TREE:
        raise PlaceError("places.empty")
    warnings = []
    links = [line.split("\t", 1)[-1] for line in run("ls-tree", "-r", commit).stdout.splitlines() if line.startswith("160000 ")]
    if links := [link for link in links if link not in known]:
        warnings.append(msg("places.submodules", count=len(links), names=", ".join(links[:NAMES_SHOWN])))
    if run("grep", "-l", "-E", "filter=lfs", commit, "--", ":(glob)**/.gitattributes").stdout.strip():
        warnings.append(msg("places.lfs"))
    if run("grep", "-l", "-E", r"^\[attr\]", commit, "--", ".gitattributes").stdout.strip():
        warnings.append(msg("places.macros"))
    return warnings


def _some_branches(listed: list[dict[str, Any]], find: str, first: tuple[str | None, ...]) -> dict[str, Any]:
    """The branches that go into an answer: those whose name contains `find`, at most BRANCHES_SHOWN of them, and in any
    case the ones named in `first`, which come first. `branch_count`: how many there are that match."""
    known = {branch["name"]: branch for branch in listed}
    wanted = [branch for branch in listed if find.casefold() in branch["name"].casefold()]
    named = {name: known[name] for name in first if name in known}
    shown = {**named, **{branch["name"]: branch for branch in wanted[:BRANCHES_SHOWN]}}
    return {"branches": list(shown.values()), "branch_count": len(wanted)}


def _default_branch(run: Run, names: list[str], checked_out: str | None) -> str | None:
    """A local repository has no default branch of its own: the one its origin names, else the usual names."""
    origin = run("symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD").stdout.strip().removeprefix("origin/")
    return next((name for name in (origin, "main", "master") if name in names), checked_out)


def _inspect_repository(path: str, run: Run, branch: str | None, *, find: str, recorded: str | None) -> dict[str, Any]:
    checked_out = run("symbolic-ref", "--quiet", "--short", "HEAD").stdout.strip() or None
    if not branch:
        if run("rev-parse", "--verify", "--quiet", "HEAD^{commit}").returncode:
            raise PlaceError("import.no_commits")
        branch = checked_out
        if not branch:
            raise PlaceError("import.detached")
    if not valid_branch_name(branch):
        raise PlaceError("sources.bad_branch", branch=branch[:100])
    commit = run("rev-parse", "--verify", "--quiet", f"refs/heads/{branch}^{{commit}}").stdout.strip()
    if not commit:
        raise PlaceError("places.no_branch", branch=branch)
    inside = repositories_inside(path, run, commit)
    warnings = tree_warnings(run, commit, {one["name"] for one in inside})
    if recorded and run("merge-base", "--is-ancestor", recorded, commit).returncode:
        holding = branches_with(run, recorded)
        warnings.insert(0, msg("places.not_on_branch", branch=branch, commit=recorded[:8],
                               others=msg("places.is_on", branches=", ".join(holding[:NAMES_SHOWN])) if holding else ""))
    listed = [
        {"name": name.removeprefix("refs/heads/"), "commit": sha, "date": date or None}
        for name, sha, date in (line.split("\t") for line in run(
            "for-each-ref", "--sort=-committerdate", "--format=%(refname)%09%(objectname)%09%(committerdate:iso-strict)", "refs/heads/",
        ).stdout.splitlines())
    ]
    listed = [entry for entry in listed if valid_branch_name(entry["name"])]
    default = _default_branch(run, [entry["name"] for entry in listed], checked_out)
    uncommitted = None
    if run("rev-parse", "--is-bare-repository").stdout.strip() != "true":
        uncommitted = _uncommitted_view(path, branch, checked_out)
    return {"kind": "git_dir", "path": path, "branch": branch, "default_branch": default, "checked_out": checked_out,
            **_some_branches(listed, find, (branch, default, checked_out)), "uncommitted": uncommitted,
            "repositories": inside, "warnings": warnings}


def branches_with(run: Run, commit: str) -> list[str]:
    """The repository's own branches that contain the commit, the newest first."""
    listed = run("for-each-ref", f"--contains={commit}", "--sort=-committerdate", f"--count={BRANCHES_SHOWN}",
                 "--format=%(refname)", "refs/heads/")
    return [line.removeprefix("refs/heads/") for line in listed.stdout.splitlines()] if listed.returncode == 0 else []


def repositories_inside(path: str, run: Run | None = None, commit: str | None = None) -> list[dict[str, Any]]:
    """The Git repositories inside a folder, or inside a repository, which records a commit for each that is a submodule
    (`recorded`). `branch`: the one checked out, or one that has the commit checked out, or None; to open it, it goes
    with `recorded` into a check of its own."""
    links = {}
    if run and commit:
        for line in run("ls-tree", "-r", "-z", commit).stdout.split("\0"):
            if line.startswith("160000 "):
                meta, _, name = line.partition("\t")
                links[name] = meta.split()[2]
    names = dict.fromkeys([*dir_import.repositories_in(path), *(
        name for name in links if os.path.lexists(os.path.join(path, name, ".git")))])
    found = []
    for name in sorted(names)[:REPOSITORIES_SHOWN]:
        inner = os.path.join(path, name)
        head = _git_at(inner, "rev-parse", "--verify", "--quiet", "HEAD^{commit}").stdout.strip()
        branch = _git_at(inner, "symbolic-ref", "--quiet", "--short", "HEAD").stdout.strip()
        if head and not branch:
            branch = next(iter(branches_with(lambda *args, inner=inner: _git_at(inner, *args), head)), "")
        found.append({"name": name, "path": inner, "branch": branch or None, "commit": head or None, "recorded": links.get(name)})
    return found


def left_inside(kind: str, repositories: list[dict[str, Any]], opened: Collection[str]) -> list[dict[str, Any]]:
    """What became of the repositories inside a place that were not opened with it. `opened`: the paths that were. The
    check does not say it: there `repositories` offers them."""
    names = [one["name"] for one in repositories
             if os.path.normcase(one["path"]) not in opened and (kind == "folder" or one["recorded"])]
    key = "places.nested" if kind == "folder" else "places.submodules"
    return [msg(key, count=len(names), names=", ".join(names[:NAMES_SHOWN]))] if names else []


# ------------------------------------------------------------------ what is not committed yet


def left_out_of(found: Uncommitted) -> list[str]:
    """Files that look like keys or secrets: they are named, and stay where they are."""
    return [name for name in [*found.changed, *found.new]
            if dir_import.key_file(name) or _SECRET_FILE.fullmatch(name.rpartition("/")[2])]


def look_uncommitted(path: str) -> tuple[Uncommitted, list[str], dict[str, Any] | None]:
    """(what can be taken, the files left out as keys or secrets, why nothing can be taken: a message)."""
    try:
        found = look(path)
    except subprocess.TimeoutExpired:
        raise PlaceError("import.folder_slow") from None
    except OSError as exc:
        raise PlaceError("places.unreadable", error=str(exc)[-300:]) from None
    keys = left_out_of(found)
    found = found.without(path, keys)
    settings = dir_import.ImportSettings((), dir_import.DEFAULT_MAX_FILES, dir_import.DEFAULT_MAX_BYTES, "")
    if found.unmerged:
        return found, keys, msg("uncommitted.unmerged", names=", ".join(found.unmerged[:NAMES_SHOWN]))
    if operation := under_way(path):
        return found, keys, msg("uncommitted.under_way", operation=msg(operation))
    if found.count > settings.max_files or found.bytes > settings.max_bytes:
        return found, keys, msg("uncommitted.too_big", files=found.count, max_files=settings.max_files,
                                megabytes=round(found.bytes / 1048576), max_megabytes=round(settings.max_bytes / 1048576))
    return found, keys, None


def _uncommitted_view(path: str, branch: str, checked_out: str | None) -> dict[str, Any] | None:
    """What of the folder no commit holds, for the question whether it is to come along; None when there is nothing."""
    found, keys, why = look_uncommitted(path)
    if not (found.count or keys or found.filtered or found.unmerged):
        return None
    if checked_out != branch:
        why = msg("uncommitted.other_branch", branch=checked_out or "HEAD")
    elif not why and not found.count:
        why = msg("uncommitted.only_left_out")
    return {
        "count": found.count, "changed": len(found.changed), "new": len(found.new), "deleted": len(found.deleted),
        "bytes": found.bytes, "names": found.names[:NAMES_SHOWN], "available": why is None, "reason": why,
        "left_out": {"keys": keys[:REPOSITORIES_SHOWN], "key_count": len(keys),
                     "filtered": found.filtered[:REPOSITORIES_SHOWN], "filtered_count": len(found.filtered)},
    }


def _checked_folder(sched: Any, path: str) -> tuple[str, dir_import.ImportSettings]:
    settings = dir_import.load_import_settings(sched.config.data_dir / LOCAL_IMPORTS_DIR)
    return dir_import.check_import_path(
        path, None, str(sched.config.data_dir), settings_file=settings.settings_file,
    ), settings


def _inspect_folder(sched: Any, path: str) -> dict[str, Any]:
    _checked_folder(sched, path)
    with os.scandir(path) as entries:
        if next(entries, None) is None:
            raise PlaceError("places.empty")
    warnings = []
    if keys := dir_import.key_files_in(path):
        warnings.append(msg("places.keys", names=", ".join(keys[:NAMES_SHOWN]) + (" …" if len(keys) > NAMES_SHOWN else "")))
    return {"kind": "folder", "path": path, "branch": None, "repositories": repositories_inside(path), "warnings": warnings}


def _with_credential(sched: Any, host: str | None, branch: str | None, call: Callable[[dict[str, Any] | None], Any]) -> Any:
    credential = sched.upstream_credential(host)
    try:
        return call(credential)
    except UpstreamError as exc:
        raise _address_refusal(sched.explain_upstream_failure(exc, host, credential), host, branch) from None


def _probe(sched: Any, url: str, host: str | None, branch: str | None, *, search: bool) -> dict[str, Any]:
    """What an address has now. A search for a branch reads the answer of a moment ago again, not the host."""
    asked: dict[str, tuple[float, dict[str, Any]]] = sched.__dict__.setdefault("_asked_addresses", {})
    kept = asked.get(url)
    if search and kept and time.monotonic() - kept[0] < ASKED_AGAIN_SEC and (branch is None or branch in kept[1]["branches"]):
        return {**kept[1], **({"branch": branch, "commit": kept[1]["branches"][branch]} if branch else {})}
    probe = _with_credential(sched, host, branch, lambda credential: probe_upstream(url, branch=branch, credential=credential))
    if len(asked) >= MAX_ASKED:
        asked.clear()
    # Kept as the answer for the default branch, whichever one was asked for now.
    default = probe["default_branch"]
    if default:
        asked[url] = (time.monotonic(), {**probe, "branch": default, "commit": probe["branches"][default]})
    return probe


def inspect_place(
    sched: Any, place: Any, branch: str | None = None, *, find: str = "", recorded: str | None = None,
) -> dict[str, Any]:
    """What is there now, without taking anything. Raises PlaceError. `kind` is `git_dir`, `git_url` or `folder`, with:

    - `path` or `url`, `branch` (the one asked for, else the one checked out or the host's default; None for a folder)
      and `warnings` (messages);
    - for Git `default_branch`, `branches` (`name`, `commit`, `date`: None at an address) and `branch_count`, of those that
      contain `find` (`_some_branches`);
    - on this computer `repositories` (`repositories_inside`); for a repository also `checked_out` and `uncommitted`.

    `recorded`: the commit another repository names for this one; a branch without it is warned about."""
    found = parse_place(place)
    branch = branch or None
    if "url" in found:
        probe = _probe(sched, found["url"], found["host"], branch, search=bool(find))
        if len(probe["commit"]) != 40:
            raise PlaceError("places.sha256")
        listed = [{"name": name, "commit": probe["branches"][name], "date": None}
                  for name in sorted(probe["branches"], key=str.casefold) if valid_branch_name(name)]
        return {"kind": "git_url", "url": found["url"], "branch": probe["branch"], "default_branch": probe["default_branch"],
                **_some_branches(listed, find, (probe["branch"], probe["default_branch"])), "warnings": []}
    if not os.path.isdir(found["path"]):
        raise PlaceError("import.no_folder", path=found["path"])
    try:
        path = str(Path(found["path"]).resolve())
        if dir_import.too_wide(path):
            raise PlaceError("import.too_wide")
        run = open_repository(path)
        if run:
            return _inspect_repository(path, run, branch, find=find, recorded=recorded)
        return _inspect_folder(sched, path)
    except dir_import.ImportRefused as exc:
        raise _folder_refusal(exc) from None
    except subprocess.TimeoutExpired:
        raise PlaceError("import.folder_slow") from None
    except OSError as exc:
        raise PlaceError("places.unreadable", error=str(exc)[:300]) from None


# ------------------------------------------------------------------ taking it


def take_uncommitted(path: str, bare: Path, branch: str, commit: str) -> tuple[str | None, list[dict[str, Any]]]:
    """A commit of what the folder has beyond `commit`, which was just fetched into `bare` (None: nothing), and what to say
    about it. Raises PlaceError when it cannot be taken as a whole: nobody is told that work came along when it did not."""
    found, keys, why = look_uncommitted(path)
    checked_out = _git_at(path, "symbolic-ref", "--quiet", "--short", "HEAD").stdout.strip()
    if checked_out != branch and (found.count or why):
        why = msg("uncommitted.other_branch", branch=checked_out or "HEAD")
    if why:
        raise PlaceError("uncommitted.not_taken", reason=why)
    try:
        taken = take(path, bare, branch, commit, found) if found.count else None
    except (NotTaken, OSError, subprocess.TimeoutExpired) as exc:
        raise PlaceError("uncommitted.not_taken", reason=msg("uncommitted.moving", detail=str(exc)[-200:])) from None
    said = [msg("uncommitted.taken", count=found.count)] if taken else []
    if left := [*keys, *found.filtered]:
        said.append(msg("uncommitted.left", names=", ".join(left[:NAMES_SHOWN]) + (" …" if len(left) > NAMES_SHOWN else "")))
    return taken, said


def fetch_commits(
    sched: Any, source: dict[str, Any], bare: Path, dest: str, *, timeout: float | None = None, watch: Watch | None = None,
) -> str:
    """Fetch a Git source's branch into `dest` and return its commit. `watch` hears how far it is and may stop it."""
    branch = source["branch"]
    if source["kind"] == "git_url":
        url, host = normalize_upstream_url(source["url"])
        return _with_credential(sched, host, branch, lambda credential: fetch_upstream(
            bare, url, branch=branch, dest_ref=dest, credential=credential, timeout=timeout, watch=watch,
        ))
    try:
        if open_repository(source["path"]) is None:
            raise PlaceError("places.not_git", path=source["path"])
    except subprocess.TimeoutExpired:
        raise PlaceError("import.folder_slow") from None
    return _fetch_local(bare, source["path"], f"refs/heads/{branch}", dest, timeout, branch=branch, watch=watch)


def _fetch_local(
    bare: Path, path: str, ref: str, dest: str, timeout: float | None, *, branch: str = "", watch: Watch | None = None,
) -> str:
    env = dir_import._git_env()
    try:
        fetched = run_transfer(
            ["git", "--no-replace-objects", "--git-dir", str(bare), "fetch", "--progress", "--no-tags",
             "--recurse-submodules=no", "--", path, f"+{ref}:{dest}"], env=env, timeout=timeout, watch=watch, pauses=(),
        )
    except TransferError as exc:
        if exc.code == "timeout":
            raise PlaceError("import.timeout", minutes=max(1, round((timeout or 0) / 60))) from None
        raise PlaceError(f"transfer.{exc.code}") from None
    except OSError as exc:
        raise PlaceError("places.git_failed", detail=type(exc).__name__) from None
    if fetched.returncode:
        if "couldn't find remote ref" in fetched.stderr.lower():
            raise PlaceError("places.no_branch", branch=branch)
        raise PlaceError("places.git_failed", detail=redact(fetched.stderr)[-300:])
    return dir_import._git(["--git-dir", str(bare), "rev-parse", "--verify", f"{dest}^{{commit}}"]).stdout.decode().strip()


def take_folder(
    sched: Any, path: str, bare: Path, dest: str | None, *, parent: str | None = None, parent_ref: str = "",
    watch: Watch | None = None,
) -> str | None:
    """Snapshot a plain folder into `dest` and return the commit. The first one decides how the folder is read, as at
    any import, and says so in its trailer. With `parent`, the commit the folder last held and which `parent_ref` of
    `bare` contains, the snapshot is its child, or `parent` itself when the files are the same; without `dest` nothing
    is kept and None says that they differ. The same files as in the snapshot `dest` holds give that one again."""
    root = sched.config.data_dir / LOCAL_IMPORTS_DIR
    try:
        if not os.path.isdir(path):
            raise PlaceError("sources.why.missing", path=path)
        if is_repository_at(path):
            raise PlaceError("sources.why.now_git", path=path)
        path, settings = _checked_folder(sched, path)
        repo = dir_import.snapshot_repo(root, path)
        with _snapshot_locks.setdefault(str(repo), threading.Lock()):
            snapshot = dir_import.snapshot_directory(
                path, settings, root, inside_repo=dir_import.repository_top(path), parent=parent,
                parent_source=(str(bare), parent_ref) if parent_ref else None, include_nested=True,
            )
            commit = snapshot["commit"]
            if parent and not snapshot["changed"]:
                return parent
            if not dest:
                return None
            tree = dir_import._git(["--git-dir", str(repo), "rev-parse", f"{commit}^{{tree}}"]).stdout.decode().strip()
            if tree == EMPTY_TREE:
                raise PlaceError("places.empty")
            held = dir_import._git(["--git-dir", str(bare), "show", "-s", "--format=%H %T %P", dest, "--"], check=False)
            if parent and held.returncode == 0 and held.stdout.decode().split()[1:] == [tree, parent]:
                return held.stdout.decode().split()[0]
            return _fetch_local(bare, str(repo), "refs/heads/preview", dest, None, watch=watch)
    except dir_import.ImportRefused as exc:
        raise _folder_refusal(exc) from None
    except subprocess.TimeoutExpired:
        raise PlaceError("import.folder_slow") from None
    except PlaceError:
        raise
    except (OSError, ValueError) as exc:
        raise PlaceError("places.unreadable", error=str(exc)[:300]) from None
