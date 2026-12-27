"""What somebody has not committed yet in a repository of their own: looking at it, taking it along, and bringing a
result back into the folder that still has it.

`look` and `take` write nothing there: the status is taken without the refresh of the index, and none of the
repository's hooks, file watchers or filter commands (`git lfs`, `git-crypt`) is started, some of which write into `.git`
themselves. Files that go through such a filter are therefore named, never taken. What is taken becomes a commit of its
own (`UNCOMMITTED_TRAILER`) on top of the checked-out one, in BrainSwat's repository only.

`Folder.fit` tells which files a result would overwrite with something else than what was taken, and writes nothing in the
folder either; `Folder.bring_in` writes the result there, as `git merge --ff-only` does in a clean folder. Files that stay
the same are not touched.

Blocks on Git and on the disk: call it off the event loop. Git 2.25 is enough.
"""

from __future__ import annotations

import contextlib
import os
import stat
import subprocess
import uuid
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from ma_git.commit_text import AUTHOR, UNCOMMITTED_TRAILER

# For Git in a folder somebody only looks at: its own settings may name programs, and nobody has agreed to run those. No
# protocol has this name, so Git fetches nothing by itself that a "partial" repository lacks (it would run the repository's
# `uploadpack` for that; `GIT_NO_LAZY_FETCH` says the same to Git 2.45 and later). See also `quiet`.
LOOK_ENV = {"GIT_ALLOW_PROTOCOL": "none", "GIT_NO_LAZY_FETCH": "1"}
STATUS_TIMEOUT_SEC = 60
TAKE_TIMEOUT_SEC = 600
SUBJECT = "Changes that were not committed when BrainSwat opened the project"
IDENTITY = {"GIT_AUTHOR_NAME": AUTHOR, "GIT_AUTHOR_EMAIL": "brain@multi-agent.local",
            "GIT_COMMITTER_NAME": AUTHOR, "GIT_COMMITTER_EMAIL": "brain@multi-agent.local"}
IN_PROGRESS_MARKERS = {
    "MERGE_HEAD": "land.marker.merge",
    "CHERRY_PICK_HEAD": "land.marker.cherry_pick",
    "REVERT_HEAD": "land.marker.revert",
    "rebase-merge": "land.marker.rebase",
    "rebase-apply": "land.marker.rebase_am",
    "BISECT_LOG": "land.marker.bisect",
}
_UNMERGED = {b"DD", b"AU", b"UD", b"UA", b"DU", b"AA", b"UU"}
_LOCATION = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
             "GIT_COMMON_DIR", "GIT_NAMESPACE", "GIT_PREFIX")


def git_at(
    path: str | Path, *args: str, env: dict[str, str] | None = None, stdin: bytes = b"", timeout: float | None = None,
) -> subprocess.CompletedProcess[bytes]:
    """Git in the folder, whose exit code the caller reads. It never refreshes an index by the way."""
    base = {key: value for key, value in os.environ.items() if key not in _LOCATION}
    return subprocess.run(
        ["git", "--no-replace-objects", "--no-optional-locks", "-C", str(path), *args], capture_output=True, input=stdin,
        env={**base, "LC_ALL": "C", "GIT_TERMINAL_PROMPT": "0", **LOOK_ENV, **(env or {})}, timeout=timeout, check=False,
    )


def quiet(path: str | Path) -> list[str]:
    """Options that keep the repository's own commands from running. Raises OSError when one cannot be kept from it."""
    options = ["-c", "core.fsmonitor=false", "-c", f"core.hooksPath={os.devnull}", "-c", "core.safecrlf=false"]
    # Git 2.54 and later knows hooks that stand in the settings, beside those of `core.hooksPath`.
    listed = git_at(path, "config", "-z", "--name-only", "--get-regexp", r"^(filter\..*\.(clean|smudge|process|required)|hook\..*\.event)$")
    for name in sorted({key.rpartition(".")[0] for key in os.fsdecode(listed.stdout).split("\0") if key}):
        if "=" in name:  # `-c` ends the name there, so this one would run
            raise OSError(f"the repository's settings name a command that cannot be switched off: {name}")
        values = ("enabled=false",) if name.startswith("hook.") else ("clean=", "smudge=", "process=", "required=false")
        options += [part for value in values for part in ("-c", f"{name}.{value}")]
    return options


def under_way(path: str | Path) -> str | None:
    """The message key of a merge, rebase or the like that is not finished there."""
    for marker, label in IN_PROGRESS_MARKERS.items():
        found = os.fsdecode(git_at(path, "rev-parse", "--git-path", marker).stdout).strip()
        if found and Path(path, found).exists():
            return label
    return None


@dataclass
class Uncommitted:
    """Paths relative to the top of the work tree, with "/". A repository inside this one, a submodule and what the ignore
    rules name are in none of the lists."""

    changed: list[str] = field(default_factory=list)
    new: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    filtered: list[str] = field(default_factory=list)  # taken out of the lists above
    unmerged: list[str] = field(default_factory=list)
    bytes: int = 0

    @property
    def count(self) -> int:
        return len(self.changed) + len(self.new) + len(self.deleted)

    @property
    def names(self) -> list[str]:
        return [*self.changed, *self.new, *self.deleted]

    def without(self, path: str | Path, left_out: Iterable[str]) -> Uncommitted:
        gone = set(left_out)
        kept = Uncommitted(*([name for name in names if name not in gone] for names in (self.changed, self.new, self.deleted)),
                           self.filtered, self.unmerged)
        kept.bytes = _size(path, [*kept.changed, *kept.new])
        return kept


def _size(path: str | Path, names: Iterable[str]) -> int:
    total = 0
    for name in names:
        try:
            total += os.lstat(os.path.join(path, name)).st_size
        except OSError:
            continue
    return total


def _is_file(path: str | Path, name: str) -> bool:
    try:
        mode = os.lstat(os.path.join(path, name)).st_mode
    except (OSError, ValueError):
        return False
    return stat.S_ISREG(mode) or stat.S_ISLNK(mode)


def look(path: str | Path) -> Uncommitted:
    """What differs between the checked-out commit and the files, as `git status` tells it: a file that was told to be
    left alone (`assume-unchanged`, a sparse checkout) is left alone. Raises OSError when Git cannot say."""
    options = quiet(path)
    status = git_at(path, *options, "status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all",
                    "--ignore-submodules=all", timeout=STATUS_TIMEOUT_SEC)
    if status.returncode:
        raise OSError(os.fsdecode(status.stderr).strip()[-300:])
    found = Uncommitted()
    seen: set[str] = set()
    for entry in status.stdout.split(b"\0"):
        code, name = entry[:2], os.fsdecode(entry[3:])
        if not name or name.endswith("/") or name in seen:  # "/": a repository inside this one
            continue
        seen.add(name)  # removed from the index only: once as deleted, once as new
        committed, there = code != b"??" and b"A" not in code, _is_file(path, name)
        if code in _UNMERGED:
            found.unmerged.append(name)
        elif there:
            (found.changed if committed else found.new).append(name)
        elif committed:
            found.deleted.append(name)
    names = [*found.changed, *found.new]
    if names:
        told = git_at(path, *options, "check-attr", "-z", "--stdin", "filter", timeout=STATUS_TIMEOUT_SEC,
                      stdin=b"".join(os.fsencode(name) + b"\0" for name in names)).stdout.split(b"\0")
        found.filtered = [os.fsdecode(told[at]) for at in range(0, len(told) - 2, 3)
                          if told[at + 2] not in (b"unspecified", b"unset", b"set", b"")]
    return found.without(path, found.filtered)


def uncommitted_at(path: str | Path) -> int:
    """How many changed or new files of a repository no commit holds, also those that could not be taken along: a project
    never sees them. 0 when Git cannot tell."""
    try:
        found = look(path)
    except (OSError, subprocess.TimeoutExpired):
        return 0
    return found.count + len(found.filtered) + len(found.unmerged)


class NotTaken(Exception):
    """The folder changed while it was read, or Git refused."""


def _must(done: subprocess.CompletedProcess[bytes]) -> str:
    if done.returncode:
        raise NotTaken(os.fsdecode(done.stderr).strip()[-300:])
    return os.fsdecode(done.stdout).strip()


def _lines(names: Iterable[str]) -> bytes:
    return b"".join(os.fsencode(name) + b"\0" for name in names)


@contextlib.contextmanager
def _index_file(folder: Path) -> Iterator[dict[str, str]]:
    """The environment for an index of our own."""
    path = folder / f"bswat-index-{uuid.uuid4().hex}"
    try:
        yield {"GIT_INDEX_FILE": str(path)}
    finally:
        for left in (path, Path(f"{path}.lock")):
            left.unlink(missing_ok=True)


def take(path: str | Path, bare: Path, branch: str, commit: str, found: Uncommitted) -> str | None:
    """Make one commit of what `found` lists, on top of `commit`, in the repository `bare`, which has that commit already.
    None: the files are those of the commit. Raises NotTaken when `branch` is not checked out at that commit any more."""
    options = quiet(path)
    head = git_at(path, "rev-parse", "--verify", "--quiet", "HEAD^{commit}").stdout.strip().decode()
    if head != commit or git_at(path, "symbolic-ref", "--quiet", "HEAD").stdout.strip().decode() != f"refs/heads/{branch}":
        raise NotTaken(f"{branch} moved")
    with _index_file(bare) as env:
        env["GIT_OBJECT_DIRECTORY"] = str(bare / "objects")

        def git(*args: str, stdin: bytes = b"") -> str:
            return _must(git_at(path, *options, *args, env=env, stdin=stdin, timeout=TAKE_TIMEOUT_SEC))

        git("read-tree", commit)
        git("update-index", "--force-remove", "-z", "--stdin", stdin=_lines(found.deleted))
        git("update-index", "--add", "--replace", "-z", "--stdin", stdin=_lines([*found.changed, *found.new]))
        tree = git("write-tree")
        if tree == git("rev-parse", f"{commit}^{{tree}}"):
            return None
    who = dict(IDENTITY)
    for key, name in (("GIT_AUTHOR_NAME", "user.name"), ("GIT_AUTHOR_EMAIL", "user.email")):
        if value := git_at(path, "config", "--get", name).stdout.decode("utf-8", "replace").strip():
            who[key] = value
    return commit_tree(bare, tree, commit, who)


def commit_tree(bare: Path, tree: str, parent: str, who: dict[str, str] = IDENTITY) -> str:
    return _must(git_at(bare, "commit-tree", tree, "-p", parent, "-m", f"{SUBJECT}\n\n{UNCOMMITTED_TRAILER}: yes", env=who))


def lay_into(bare: Path, integration: str, folder: str, taken: str) -> str:
    """The commit `take` made, as one on top of `integration`, in whose folder `folder` the source lies."""
    entry = f"040000 tree {_must(git_at(bare, 'rev-parse', f'{taken}^{{tree}}'))}\t{folder}"
    rest = [line for line in _must(git_at(bare, "ls-tree", "-z", integration)).split("\0") if line and line.partition("\t")[2] != folder]
    name, email = _must(git_at(bare, "show", "-s", "--format=%an%x00%ae", taken)).split("\0")
    return commit_tree(bare, _must(git_at(bare, "mktree", "-z", stdin=_lines([*rest, entry]))), integration,
                       {**IDENTITY, "GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email})


def taken_commits(repo: Path, base: str, head: str, env: dict[str, str] | None = None) -> list[str]:
    """The commits `take` made that `head` has and `base` lacks, the newest first."""
    listed = git_at(repo, "log", "--format=%H", f"--grep=^{UNCOMMITTED_TRAILER}: yes$", f"{base}..{head}", "--", env=env)
    return listed.stdout.decode().split() if listed.returncode == 0 else []


def undelivered_files(repo: Path, held: str, result: str) -> set[str] | None:
    """The files of `result` that a place which holds `held` does not have yet, without those that are still just as the
    user had changed them. None when git cannot tell."""
    def names(*args: str) -> set[str]:
        read = git_at(repo, *args)
        if read.returncode:
            raise ValueError
        return {os.fsdecode(name) for name in read.stdout.split(b"\0") if name}

    try:
        parted = git_at(repo, "merge-base", held, result).stdout.decode().strip()
        trees = git_at(repo, "rev-parse", f"{held}^{{tree}}", f"{result}^{{tree}}").stdout.split()
        if len(trees) == 2 and trees[0] == trees[1]:  # squashed into the place's branch, for one
            return set()
        diff = ("diff", "--name-only", "--no-renames", "--no-ext-diff", "-z")
        files = names(*diff, parted, result)
        for own in taken_commits(repo, parted, result) if files else ():
            files -= names(*diff, f"{own}^", own) - names(*diff, own, result)
        return files
    except ValueError:
        return None


# ------------------------------------------------------------------ and back


Entry = tuple[str, str]  # mode and object ID; a file that is not there has none
GITLINK = "160000"


@dataclass
class Fit:
    before: dict[str, Entry | None]  # what the folder has of the files that the result changes
    after: dict[str, Entry | None]
    in_the_way: list[str]  # files that hold something else, which would be lost


def _index_lines(files: dict[str, Entry | None]) -> bytes:
    gone = [f"0 {'0' * 40}\t{name}" for name, entry in files.items() if entry is None]
    there = [f"{entry[0]} {entry[1]}\t{name}" for name, entry in files.items() if entry]
    return _lines([*gone, *there])


class Folder:
    """A checked-out work tree and `bare`, our repository with the result. Trees and indexes made on the way go into
    `bare`; the folder's own repository is written by `bring_in` alone."""

    def __init__(self, checkout: Path, bare: Path) -> None:
        self.path, self.bare = checkout, bare
        objects = Path(checkout, _must(git_at(checkout, "rev-parse", "--git-path", "objects"))).resolve()
        self.both = {"GIT_OBJECT_DIRECTORY": str(bare / "objects"), "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(objects)}
        self.options = ["-c", "core.fsmonitor=false", "-c", f"core.hooksPath={os.devnull}", "-c", "core.safecrlf=false"]

    def _git(self, *args: str, env: dict[str, str] | None = None, stdin: bytes = b"") -> str:
        return _must(git_at(self.path, *self.options, *args, env={**self.both, **(env or {})}, stdin=stdin))

    def _theirs(self, *args: str, env: dict[str, str] | None = None, stdin: bytes = b"") -> str:
        """In the folder's own repository, with its own index."""
        return _must(git_at(self.path, *self.options, *args, env=env, stdin=stdin))

    def taken(self, head: str, result: str) -> list[str]:
        return taken_commits(self.path, head, result, self.both)

    def changed_by(self, head: str, result: str) -> set[str]:
        """The files that the result has changed since it and `head` parted."""
        return set(self._difference(self._git("merge-base", head, result), result))

    def _difference(self, old: str, new: str) -> dict[str, tuple[Entry | None, Entry | None]]:
        listed = self._git("diff-tree", "-r", "-z", "--raw", "--no-renames", "--no-abbrev", old, new).split("\0")
        found = {}
        for meta, name in zip(listed[::2], listed[1::2], strict=False):
            mode, new_mode, sha, new_sha, _status = meta.removeprefix(":").split()
            if GITLINK not in (mode, new_mode):  # a submodule's folder is nobody's file
                found[name] = (None if mode == "000000" else (mode, sha), None if new_mode == "000000" else (new_mode, new_sha))
        return found

    def _fill(self, env: dict[str, str], files: dict[str, Entry | None]) -> str:
        self._git("read-tree", "--empty", env=env)
        self._git("update-index", "-z", "--index-info", env=env, stdin=_index_lines(files))
        with contextlib.suppress(NotTaken):  # it says so when a file differs
            self._git("update-index", "-q", "--refresh", env=env)
        return self._git("write-tree", "--missing-ok", env=env)

    def _holds(self, files: dict[str, Entry | None]) -> set[str]:
        """The names whose file on the disk is what `files` says."""
        with _index_file(self.bare) as env:
            self._fill(env, files)
            other = set(self._git("diff-files", "-z", "--name-only", "--no-renames", env=env).split("\0"))
        return {name for name, entry in files.items() if (name not in other if entry else not _is_file(self.path, name))}

    def _move(self, before: dict[str, Entry | None], after: dict[str, Entry | None], *, dry: bool = False) -> None:
        """Write `after` where `before` lies. Git refuses all of it when a file on the disk is neither."""
        with _index_file(self.bare) as env:
            new = self._fill(env, after)
            old = self._fill(env, before)
            self._git("read-tree", "-m", "-u", *(["-n"] if dry else []), old, new, env=env)

    def fit(self, head: str, taken: Iterable[str], result: str, *, only: set[str] | None = None) -> Fit:
        """Whether the folder, with `head` checked out, can take `result` without losing anything: each file the result
        changes is as in `head`, as in one of the `taken` commits, or as in the result already. A file somebody went on
        editing stays as it is when the result has it as it was taken: it is then an uncommitted change on top.
        `only`: look at these files alone."""
        changes = {name: sides for name, sides in self._difference(head, result).items() if only is None or name in only}
        committed = {name: old for name, (old, _new) in changes.items()}
        after = {name: new for name, (_old, new) in changes.items()}
        versions = [committed, after]
        as_taken: set[str] = set()
        for commit in taken:
            theirs = self._difference(head, commit)
            version = {name: theirs[name][1] if name in theirs else committed[name] for name in changes}
            versions.append(version)
            as_taken |= {name for name in changes if name in theirs and version[name] == after[name]}
        before: dict[str, Entry | None] = {}
        for version in versions:
            left = {name: entry for name, entry in version.items() if name not in before}
            before.update({name: left[name] for name in self._holds(left)} if left else {})
        before.update({name: after[name] for name in as_taken - before.keys()})
        return Fit(before, after, sorted(changes.keys() - before.keys()))

    def bring_in(self, head: str, fitted: Fit, result: str, message: str, *, keep_ref: str) -> str | None:
        """Move the checked-out branch from `head` to `result`, with the files and the index; the folder's repository has
        `result` already. What was staged in a third version is kept as a commit under `keep_ref`, whose name is returned
        then. Raises NotTaken, with nothing changed."""
        self._move(fitted.before, fitted.after, dry=True)
        listed = (entry.partition("\t") for entry in self._theirs("ls-files", "-s", "-z").split("\0"))
        index = {name: tuple(meta.split()[:2]) for meta, _, name in listed if name in fitted.after}
        known = self._difference(head, result)
        kept = None
        if any(entry not in (known[name][0], fitted.after[name], fitted.before[name]) for name, entry in index.items()):
            staged = self._theirs("commit-tree", self._theirs("write-tree"), "-p", head, "-m",
                                  "What was staged before BrainSwat delivered", env=IDENTITY)
            self._theirs("update-ref", keep_ref, staged)
            kept = keep_ref
        self._move(fitted.before, fitted.after)
        try:
            self._theirs("update-index", "-z", "--index-info", stdin=_index_lines(fitted.after))
            self._theirs("update-ref", "-m", message, "HEAD", result, head)
        except NotTaken:
            self._move(fitted.after, fitted.before)
            back = {name: index.get(name) for name in fitted.after}
            git_at(self.path, *self.options, "update-index", "-z", "--index-info", stdin=_index_lines(back))
            raise
        git_at(self.path, *self.options, "update-index", "-q", "--refresh")
        return kept
