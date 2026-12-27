"""Show Word, Excel and PowerPoint files as PDF with LibreOffice on the Broker's own machine (F64).

A LibreOffice the machine has is used without asking. Otherwise the operator installs one with a click. Everything then
goes into ``<data-dir>/tools/libreoffice``: no administrator rights, nothing outside that folder, no entry in the
system's list of programs, and removing the integration deletes it. The package is the official one, pinned by version
and SHA-256. On Linux, libraries LibreOffice needs and the system lacks come from the system's own apt sources (signed,
as any apt download) and are unpacked beside it, not installed.

"Connected" means a real conversion passed: after installing, a small Chinese document that also names a picture on a
local test address is converted, and the address must not be asked for it. The documents are written by agents, so a
conversion runs with macros and linked content off, without a network where the system allows that, in a new profile,
one at a time, and is killed with its children when it takes too long. The files never leave the machine.
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import io
import json
import os
import platform
import re
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import uuid
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ma_core.messages import msg, text

VERSION = "25.8.7.3"  # the newest official build that runs on glibc 2.28; 26.2 and later need 2.34
MIN_GLIBC = (2, 28)
PAGE = "https://www.libreoffice.org/download/"  # where the operator can get it without us
_ARCHIVE = f"https://downloadarchive.documentfoundation.org/libreoffice/old/{VERSION}/"


@dataclass(frozen=True)
class _Build:
    path: str  # under _ARCHIVE
    size: int
    sha256: str
    needs_gb: int  # free while installing
    takes_mb: int  # stays


def _build_of(folder: str, name: str, size: int, sha256: str, needs_gb: int, takes_mb: int) -> _Build:
    return _Build(f"{folder}/LibreOffice_{VERSION}_{name}", size, sha256, needs_gb, takes_mb)


_BUILDS = {
    ("linux", "x86_64"): _build_of("deb/x86_64", "Linux_x86-64_deb.tar.gz", 212886122, "7f4d7b2e36921eec5122c655249a24cc88935ee357e8261fd3bccd15aa1f7b9f", 2, 750),
    ("linux", "aarch64"): _build_of("deb/aarch64", "Linux_aarch64_deb.tar.gz", 201339344, "67e9b7dcdeae72c7aa1357345307e67376fc2b729a7f9ebfafb372b010e22ffa", 2, 750),
    ("windows", "x86_64"): _build_of("win/x86_64", "Win_x86-64.msi", 366170112, "ecdb65e76f5e91dc198b8c8dce5b5d6e1eb12fea6023553e52b591afd10b619d", 3, 970),
    ("windows", "aarch64"): _build_of("win/aarch64", "Win_aarch64.msi", 355717120, "62ef17831d8cac46076f8cb2cbf3bccc3758d241bbfaa7721ecb2a87e415fabc", 3, 970),
    ("macos", "x86_64"): _build_of("mac/x86_64", "MacOS_x86-64.dmg", 311430855, "110439f207b5e420d7c8e441180c8374431761d549a1c14b584045ac56cd71c5", 2, 900),
    ("macos", "aarch64"): _build_of("mac/aarch64", "MacOS_aarch64.dmg", 299584229, "e7556aa61e282f89578ebaf35afdb09c94dcf9d6ee7c137004377bee81a6e900", 2, 900),
}
_RETRY_AFTER = (1, 3, 10, 30)  # seconds, when the connection breaks; the download goes on where it was
# What the program needs from the system, as apt packages (the first name that exists is taken).
_LIBRARY_PACKAGES = (("libcairo2",), ("libcups2t64", "libcups2"), ("libnss3",), ("libnspr4",), ("libavahi-client3",))
_FONT_PACKAGE = "fonts-wqy-microhei"
_CHECKED_FILES = ("soffice.bin", "libmergedlo.so", "libswlo.so", "libsclo.so", "libsdlo.so", "libpdfiumlo.so")
# Fonts that come with LibreOffice; none has Chinese characters.
_OWN_FONTS = re.compile(r"liberation|dejavu|opens|carlito|caladea|gentium|linux|noto(sans|serif)-|karla|reem|rubik|amiri|alef", re.I)

CONVERT_TIMEOUT = 120
CACHE_LIMIT = 500 * 1024**2
_MAX_OUTPUT_BLOCKS = 1024**3 // 512  # `ulimit -f`: no file over 1 GB


class OfficeError(Exception):
    """``reason`` is a code with words of its own in `messages` (`office.<reason>`); the text is their ``{detail}``."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


class _Cancelled(Exception):
    pass


@dataclass
class _Job:
    """One install under way, or how the last one ended. Lives in memory: a restarted server has none."""

    running: bool = False
    step: str = ""  # download, unpack, libraries, check
    percent: int | None = None
    bytes: int | None = None
    reason: str | None = None
    message: dict[str, Any] | None = None  # a `msg()`
    cancel: threading.Event = field(default_factory=threading.Event)
    watch: Any = None  # hears of every step, and of the end


_jobs: dict[str, _Job] = {}
_jobs_lock = threading.Lock()
_convert_lock = threading.Lock()  # LibreOffice runs once at a time
_unusable: set[tuple[str, int]] = set()  # programs of the system that could not convert the test document, by their age


def _home(config: Any) -> Path:
    return Path(getattr(config, "data_dir", config)).resolve() / "tools" / "libreoffice"


def _installed(home: Path) -> dict[str, Any] | None:
    """What the last successful check wrote, while the program is still there."""
    try:
        data = json.loads((home / "installed.json").read_text(encoding="utf-8"))
        return data if Path(data["soffice"]).is_file() else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def status(config: Any) -> dict[str, Any]:
    """For `integrations`: the common fields, and ``install`` for this integration's own window."""
    home = _home(config)
    with _jobs_lock:
        job = _jobs.get(str(home)) or _Job()
        running, step, percent, amount, reason, message = job.running, job.step, job.percent, job.bytes, job.reason, job.message
    done = _installed(home)
    if running:
        state, reason, message = "connecting", None, None
    elif done:
        state = "connected"
    else:
        state = "error" if reason else "not_connected"
    build = None if done or _found() else _build()
    return {
        "state": state, "account": None, "since": (done or {}).get("since"), "reason": reason, "message": text(message) or None,
        "install": {
            "step": step if running else None, "percent": percent if running else None, "bytes": amount if running else None,
            "version": (done or {}).get("version"), "own_copy": bool(done and done.get("own_copy")),
            "chinese_font": (done or {}).get("chinese_font"), "no_network": (done or {}).get("no_network"),
            "download_bytes": build.size if build else None, "takes_mb": build.takes_mb if build else None, "folder": str(home),
        },
    }


# --------------------------------------------------------------- install

def _build() -> _Build | None:
    system = "windows" if os.name == "nt" else "macos" if sys.platform == "darwin" else "linux" if sys.platform.startswith("linux") else ""
    machine = platform.machine().lower()
    return _BUILDS.get((system, {"amd64": "x86_64", "arm64": "aarch64"}.get(machine, machine)))


def _system_soffice() -> Path | None:
    """A LibreOffice the operator already has."""
    if sys.platform == "darwin":
        found = [root / "Applications/LibreOffice.app/Contents/MacOS/soffice" for root in (Path("/"), Path.home())]
    elif os.name == "nt":
        found = [Path(folder) / "soffice.com" for folder in _windows_folders()]
    else:
        found = [Path(path) for path in (shutil.which("soffice"), shutil.which("libreoffice")) if path]
    return next((path for path in found if path.is_file()), None)


def _windows_folders() -> list[str]:
    import winreg

    folders = []
    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        with contextlib.suppress(OSError):
            folders.append(winreg.QueryValue(root, r"Software\LibreOffice\UNO\InstallPath"))  # its own setup writes it
    return folders


def _found() -> Path | None:
    """The system's LibreOffice, unless it has failed the test since this server started."""
    soffice = _system_soffice()
    return soffice if soffice and _age(soffice) not in _unusable else None


def _age(soffice: Path) -> tuple[str, int]:
    return str(soffice), soffice.stat().st_mtime_ns


def _unwanted(home: Path) -> Path:
    return home.with_name("libreoffice-unwanted")


def use_found(config: Any) -> None:
    """Put a LibreOffice the operator has into use without asking, in the background. Not when they stopped using it."""
    home = _home(config)
    if _installed(home) is None and not _unwanted(home).exists() and _found():
        start_install(config)


def start_install(config: Any, begin: Callable[[], Any] = lambda: None) -> None:
    """Install in a thread of its own; `status` tells how far it is. Does nothing while one runs. A LibreOffice of the
    system is taken when there is one. `begin` makes what is told of the steps (`Activities.begin`)."""
    home = _home(config)
    with _jobs_lock:
        job = _jobs.get(str(home))
        if job and job.running:
            return
        job = _jobs[str(home)] = _Job(running=True, step="check", watch=begin())

    def run() -> None:
        reason = message = None
        try:
            _install(home, job)
        except _Cancelled:
            _drop_download(home)
        except OfficeError as exc:
            reason, message = exc.reason, str(exc)
        except Exception as exc:  # the disk fills up, a file is in use: the operator sees it and can try again
            full = isinstance(exc, OSError) and exc.errno == errno.ENOSPC
            reason, message = ("disk_full", _gigabytes()) if full else ("failed", f"{type(exc).__name__}: {exc}")
        if reason:
            message = msg("office.by_hand", what=msg(f"office.{reason}", detail=message), page=PAGE)
        with _jobs_lock:
            job.running, job.reason, job.message = False, reason, message
        if job.watch:
            job.watch.end(
                "failed" if reason else "cancelled" if job.cancel.is_set() else "done",
                {"code": reason, "message": message} if reason else None,
            )

    threading.Thread(target=run, name="office-install", daemon=True).start()


def cancel_install(config: Any) -> None:
    with _jobs_lock:
        job = _jobs.get(str(_home(config)))
    if job:
        job.cancel.set()


def remove(config: Any) -> None:
    """Delete the copy installed here and every converted file. A LibreOffice of the system is only no longer used."""
    home = _home(config)
    with _jobs_lock:
        job = _jobs.get(str(home))
        if job and job.running:
            raise OfficeError("busy", "An installation is running")
        _jobs.pop(str(home), None)
    with _convert_lock:
        if home.exists():
            shutil.rmtree(home)
        _drop_download(home)
        _unwanted(home).touch()


def _download_file(home: Path) -> Path:
    """Beside the program, so that a download that broke off goes on, also after the server was restarted."""
    build = _build()
    return home.with_name(f".libreoffice-{build.sha256[:8]}{Path(build.path).suffix}" if build else ".libreoffice-none")


def _drop_download(home: Path) -> None:
    _download_file(home).unlink(missing_ok=True)


def _install(home: Path, job: _Job) -> None:
    home.parent.mkdir(parents=True, exist_ok=True)
    _unwanted(home).unlink(missing_ok=True)
    for left in home.parent.glob(".libreoffice-*"):  # of an install the server did not live to finish
        if left.is_dir():
            shutil.rmtree(left, ignore_errors=True)
        elif left != _download_file(home):
            left.unlink()
    stage = home.parent / f".libreoffice-{uuid.uuid4().hex[:8]}"
    stage.mkdir()
    try:
        soffice = _found()
        record = _use_system_copy(stage, soffice) if soffice else _own_copy(stage, _download_file(home), job)
        if job.cancel.is_set():
            raise _Cancelled
        record["since"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        record["soffice"] = record["soffice"].replace(str(stage), str(home))
        with _convert_lock:
            if home.exists():
                shutil.rmtree(home)
            _rename(stage, home)
            _write_fonts_conf(home)  # it names its own folder
            (home / "installed.json").write_text(json.dumps(record, indent=1), encoding="utf-8")
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def _rename(stage: Path, home: Path) -> None:
    for pause in (0.5, 1, 2, 4, None):
        try:
            os.replace(stage, home)
            return
        except PermissionError:  # Windows: a virus scanner still reads what was just written
            if os.name != "nt" or pause is None:
                raise
            time.sleep(pause)


def _use_system_copy(stage: Path, soffice: Path) -> dict[str, Any]:
    try:
        _write_fonts_conf(stage)
        return {"soffice": str(soffice), "own_copy": False, "version": None, **_check(stage, soffice)}
    except OfficeError as exc:  # too old, or a package that may not read our folder: one of our own can be downloaded
        _unusable.add(_age(soffice))
        raise OfficeError("found_unusable", f"{soffice}: {exc}") from exc


def _gigabytes() -> str:
    build = _build()
    return str(build.needs_gb if build else 2)


def _own_copy(stage: Path, archive: Path, job: _Job) -> dict[str, Any]:
    build = _build()
    if build is None:
        raise OfficeError("not_found", "")
    linux = sys.platform.startswith("linux")
    if linux:
        libc, version = platform.libc_ver()
        if libc != "glibc" or tuple(int(part) for part in version.split(".")[:2]) < MIN_GLIBC:
            raise OfficeError("system_too_old", f"LibreOffice {VERSION} needs glibc 2.28 or newer; this system has {libc or 'another C library'} {version}".strip())
    if shutil.disk_usage(stage).free < build.needs_gb * 1024**3:
        raise OfficeError("disk_full", _gigabytes())
    _download(build, archive, job)
    _set(job, "unpack")
    soffice = {".gz": _unpack_debs, ".msi": _unpack_msi, ".dmg": _unpack_dmg}[archive.suffix](archive, stage, job)
    archive.unlink()
    if not soffice.is_file():
        raise OfficeError("failed", "the package does not hold the program")
    if linux:
        _set(job, "libraries")
        libs = stage / "libs"
        if _missing_libraries(soffice.parent, libs):
            _fetch_packages(_LIBRARY_PACKAGES, libs)
            missing = _missing_libraries(soffice.parent, libs)
            if missing:
                raise OfficeError("libraries_missing", ", ".join(missing))
    _set(job, "check")
    _write_fonts_conf(stage)
    checked = _check(stage, soffice)
    if linux and not checked["chinese_font"]:
        with contextlib.suppress(OfficeError):  # Studio says so when there is still none
            _fetch_packages(((_FONT_PACKAGE,),), stage / "fonts")
            checked = _check(stage, soffice)
    return {"soffice": str(soffice), "own_copy": True, "version": VERSION, **checked}


def _set(job: _Job, step: str, percent: int | None = None, **numbers: float) -> None:
    if job.cancel.is_set():
        raise _Cancelled
    with _jobs_lock:
        job.step, job.percent, job.bytes = step, percent, numbers.get("bytes")
    if job.watch:
        job.watch.report(step=step, percent=percent, **numbers)


def _download(build: _Build, target: Path, job: _Job) -> None:
    """The whole file, going on with what an earlier try left. What is wrong or cancelled is deleted."""
    import httpx

    for pause in (*_RETRY_AFTER, None):
        try:
            _receive(build, target, job)
            break
        except httpx.HTTPError as exc:
            refused = isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code < 500
            if refused or pause is None:
                raise OfficeError("download_failed", f"{type(exc).__name__}: {exc}") from exc
            job.cancel.wait(pause)
            _set(job, "download")
    with target.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    if digest != build.sha256:
        target.unlink()
        raise OfficeError("bad_checksum", "")


def _receive(build: _Build, target: Path, job: _Job) -> None:
    import httpx

    done = target.stat().st_size if target.exists() else 0
    if done >= build.size:
        return
    _set(job, "download", done * 100 // build.size, bytes=done, total=build.size)
    ask = {"Accept-Encoding": "identity", **({"Range": f"bytes={done}-"} if done else {})}
    with httpx.stream("GET", _ARCHIVE + build.path, headers=ask, follow_redirects=True, timeout=60) as answer:
        answer.raise_for_status()
        if answer.status_code != 206 or not answer.headers.get("Content-Range", "").startswith(f"bytes {done}-"):
            done = 0  # the server sends all of it
        had, began = done, time.monotonic()
        with target.open("ab" if done else "wb") as out:
            for chunk in answer.iter_bytes(1 << 20):
                out.write(chunk)
                done += len(chunk)
                if done > build.size:
                    return  # its checksum will be wrong
                rate = (done - had) / max(time.monotonic() - began, 0.001)
                _set(job, "download", done * 100 // build.size, bytes=done, total=build.size, rate=rate)
    if done < build.size:
        raise httpx.RemoteProtocolError("the connection ended early")


def _tool(job: _Job, command: str | list[str]) -> int:
    """Run a program of the system without a window; its exit code."""
    hidden = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **hidden)
    while True:
        try:
            return process.wait(0.5)
        except subprocess.TimeoutExpired:
            if job.cancel.is_set():
                process.kill()
                process.wait()
                raise _Cancelled from None


def _unpack_msi(archive: Path, stage: Path, job: _Job) -> Path:
    """An administrative install only lays out the files: no rights are needed, and Windows does not list a program."""
    target = stage / "opt"
    program = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32" / "msiexec.exe"
    code = _tool(job, f'"{program}" /a "{archive}" /qn TARGETDIR="{target}"')  # a line: it reads quotes its own way
    if code:
        raise OfficeError("windows_busy" if code == 1618 else "failed", f"msiexec {code}")
    for library in (target / "System64").glob("*.dll"):  # the C++ runtime, which not every Windows has
        os.replace(library, target / "program" / library.name)
    # Nothing here is needed to convert: more than half of it all are the dictionaries.
    for unused in ("share/extensions", "help", "readmes", "Fonts", "System", "System64"):
        shutil.rmtree(target / unused, ignore_errors=True)
    for package in target.glob("*.msi"):
        package.unlink()
    return target / "program" / "soffice.com"


def _unpack_dmg(archive: Path, stage: Path, job: _Job) -> Path:
    """Copied whole: Apple's signature covers every file of it."""
    mount, app = stage / "image", stage / "LibreOffice.app"
    mount.mkdir()
    code = _tool(job, ["hdiutil", "attach", str(archive), "-nobrowse", "-readonly", "-mountpoint", str(mount)])
    if code:
        raise OfficeError("failed", f"hdiutil {code}")
    try:
        code = _tool(job, ["ditto", str(mount / app.name), str(app)])
    finally:
        subprocess.run(["hdiutil", "detach", str(mount), "-force"], capture_output=True, timeout=60)
    if code:
        raise OfficeError("failed", f"ditto {code}")
    return app / "Contents" / "MacOS" / "soffice"


def _ar_member(deb: bytes, prefix: str) -> bytes:
    at = 8
    while at + 60 <= len(deb):
        name, length = deb[at:at + 16].decode("ascii").strip().rstrip("/"), int(deb[at + 48:at + 58])
        if name.startswith(prefix):
            return deb[at + 60:at + 60 + length]
        at += 60 + length + length % 2
    raise OfficeError("failed", "A package in the archive has no content")


def _unpack_debs(archive: Path, stage: Path, job: _Job) -> Path:
    """The archive's .deb packages, only what they put under /opt. The checksum was verified before this."""
    with tarfile.open(archive) as outer:
        for member in outer:
            if not member.isfile() or not member.name.endswith(".deb"):
                continue
            _set(job, "unpack")
            with tarfile.open(fileobj=io.BytesIO(_ar_member(outer.extractfile(member).read(), "data.tar"))) as inner:
                inner.extractall(stage, members=[item for item in inner if item.name.startswith("./opt/")], filter="data")
    return next(iter(sorted((stage / "opt").glob("*/program/soffice"))), stage / "opt")


def _library_path(libs: Path) -> str:
    folders = {str(path.parent) for path in libs.rglob("*.so*")} if libs.is_dir() else set()
    return os.pathsep.join(sorted(folders))


def _missing_libraries(program: Path, libs: Path) -> list[str]:
    env = {**_environment(program.parent, libs), "LD_LIBRARY_PATH": os.pathsep.join(filter(None, [str(program), _library_path(libs)]))}
    missing: set[str] = set()
    for name in _CHECKED_FILES:
        if not (program / name).is_file():
            continue
        out = subprocess.run(["ldd", str(program / name)], capture_output=True, encoding="utf-8", errors="replace", env=env, timeout=60).stdout
        missing.update(re.findall(r"^\s*(\S+) => not found", out, re.M))
    return sorted(missing)


def _fetch_packages(wanted: tuple[tuple[str, ...], ...], target: Path) -> None:
    """Download the packages (and what they need that the system lacks) with apt, as a normal user, and unpack them."""
    if not all(shutil.which(name) for name in ("apt-get", "apt-cache", "dpkg-deb")):
        raise OfficeError("libraries_missing", ", ".join(names[-1] for names in wanted))
    with tempfile.TemporaryDirectory(prefix="bswat-apt-") as tmp:
        folder = Path(tmp)
        for name in ("lists/partial", "cache/archives/partial", "get"):
            (folder / name).mkdir(parents=True)
        base = ["-o", f"Dir::Cache={folder / 'cache'}", "-o", "Debug::NoLocking=1"]
        own_lists = ["-o", f"Dir::State::Lists={folder / 'lists'}"]
        env = {**os.environ, "LC_ALL": "C", "DEBIAN_FRONTEND": "noninteractive"}

        def apt(*args: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run(args, cwd=folder / "get", env=env, capture_output=True, encoding="utf-8", errors="replace", timeout=600)

        error = ""
        # The system's package lists first; when they are missing or out of date, lists of our own.
        for options in (base, [*base, *own_lists]):
            if options is not base:
                apt("apt-get", *options, "update")
            names = [next((name for name in group if apt("apt-cache", *options, "show", "--no-all-versions", name).returncode == 0), None) for group in wanted]
            if None in names:
                error = "the package lists do not name " + ", ".join(group[-1] for group, name in zip(wanted, names, strict=True) if name is None)
                continue
            plan = apt("apt-get", *options, "-s", "--no-install-recommends", "install", *names)
            packages = re.findall(r"^Inst (\S+)", plan.stdout, re.M)
            if plan.returncode or not packages:
                error = plan.stderr.strip()[-300:] or "nothing to download"
                continue
            got = apt("apt-get", *options, "download", *packages)
            if got.returncode == 0:
                break
            error = got.stderr.strip()[-300:]
        else:
            raise OfficeError("packages_failed", error)
        target.mkdir(parents=True, exist_ok=True)
        for deb in sorted((folder / "get").glob("*.deb")):
            subprocess.run(["dpkg-deb", "-x", str(deb), str(target)], check=True, capture_output=True, timeout=120)


def _write_fonts_conf(home: Path) -> None:
    if not sys.platform.startswith("linux"):
        return
    folders = [home / "fonts", Path("/mnt/c/Windows/Fonts")]  # under WSL, the fonts Windows has
    lines = "".join(f"<dir>{str(path).replace('&', '&amp;').replace('<', '&lt;')}</dir>" for path in folders)
    (home / "fonts").mkdir(exist_ok=True)
    (home / "fonts.conf").write_text(
        '<?xml version="1.0"?><!DOCTYPE fontconfig SYSTEM "fonts.dtd"><fontconfig>'
        f'<include ignore_missing="yes">/etc/fonts/fonts.conf</include>{lines}'
        f"<cachedir>{str(home / 'font-cache').replace('&', '&amp;').replace('<', '&lt;')}</cachedir></fontconfig>", encoding="utf-8")


# --------------------------------------------------------------- convert

# Macros, scripts and anything a document links to (a picture on a server, another file) stay off.
_PROFILE = """<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry" xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
""" + "".join(
    f'<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="{name}" oor:op="fuse"><value>true</value></prop></item>\n'
    for name in ("BlockUntrustedRefererLinks", "DisableMacrosExecution", "DisableActiveContent")) + "</oor:items>\n"


def _environment(home: Path, libs: Path) -> dict[str, str]:
    """Nothing of the Broker's own environment (it may hold tokens) beyond what a program needs to start."""
    keep = ("PATH", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "TMPDIR", "TEMP", "TMP", "USERPROFILE", "APPDATA", "LOCALAPPDATA")
    env = {name: os.environ[name] for name in keep if name in os.environ}
    env["SAL_DISABLE_OPENCL"] = "1"  # else it tries out the graphics card for ten seconds in every new profile
    if sys.platform.startswith("linux"):
        env.update(LC_ALL="C.UTF-8", FONTCONFIG_FILE=str(home / "fonts.conf"))
        if path := _library_path(libs):
            env["LD_LIBRARY_PATH"] = path
    return env


def _can_drop_network() -> bool:
    if not sys.platform.startswith("linux") or not shutil.which("unshare"):
        return False
    try:
        return subprocess.run(["unshare", "-rn", "true"], capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _run(home: Path, soffice: Path, document: bytes, suffix: str, *, no_network: bool) -> bytes:
    """The document as PDF. The caller holds `_convert_lock`, or works on a copy nobody else uses yet."""
    with tempfile.TemporaryDirectory(prefix="bswat-office-", ignore_cleanup_errors=True) as tmp:
        work = Path(tmp).resolve()
        (work / "profile" / "user").mkdir(parents=True)
        (work / "profile" / "user" / "registrymodifications.xcu").write_text(_PROFILE, encoding="utf-8")
        (work / "out").mkdir()
        source = work / f"document.{suffix}"
        source.write_bytes(document)
        argv = [str(soffice), f"-env:UserInstallation={(work / 'profile').as_uri()}", "--headless", "--norestore",
                "--nolockcheck", "--convert-to", "pdf", "--outdir", str(work / "out"), str(source)]
        if no_network:
            argv = ["unshare", "-rn", *argv]
        if os.name != "nt":
            argv = ["/bin/sh", "-c", f'ulimit -f {_MAX_OUTPUT_BLOCKS}; exec "$@"', "sh", *argv]
        env = {**_environment(home, home / "libs"), "HOME": str(work)}
        group: dict[str, Any] = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {"start_new_session": True}
        with (work / "log").open("wb") as log:
            process = subprocess.Popen(argv, cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log, **group)
            try:
                process.wait(CONVERT_TIMEOUT)
            except subprocess.TimeoutExpired as exc:
                raise OfficeError("timeout", f"The conversion took longer than {CONVERT_TIMEOUT} seconds") from exc
            finally:
                _kill_tree(process)
        output = work / "out" / "document.pdf"
        if not output.is_file() or output.stat().st_size == 0:
            said = (work / "log").read_bytes()[-400:].decode("utf-8", errors="replace").strip()
            raise OfficeError("not_converted", said.replace(str(work), "") or f"LibreOffice ended with code {process.returncode}")
        return output.read_bytes()


def _kill_tree(process: subprocess.Popen[bytes]) -> None:
    if os.name == "nt":
        if process.poll() is None:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True, timeout=30)
    else:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)  # soffice starts soffice.bin, which may outlive it
    process.wait()


def _test_document(address: str) -> bytes:
    """A .docx with one Chinese line and a picture linked from ``address``."""
    ns = "http://schemas.openxmlformats.org"
    rels = f'<Relationships xmlns="{ns}/package/2006/relationships">%s</Relationships>'
    parts = {
        "[Content_Types].xml": f'<Types xmlns="{ns}/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                               '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
        "_rels/.rels": rels % f'<Relationship Id="r1" Type="{ns}/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>',
        "word/_rels/document.xml.rels": rels % f'<Relationship Id="r1" Type="{ns}/officeDocument/2006/relationships/image" Target="{address}" TargetMode="External"/>',
        "word/document.xml": f'<w:document xmlns:w="{ns}/wordprocessingml/2006/main" xmlns:r="{ns}/officeDocument/2006/relationships" xmlns:wp="{ns}/drawingml/2006/wordprocessingDrawing" '
                             f'xmlns:a="{ns}/drawingml/2006/main" xmlns:pic="{ns}/drawingml/2006/picture"><w:body><w:p><w:r><w:t>中文预览</w:t></w:r></w:p><w:p><w:r><w:drawing><wp:inline>'
                             f'<wp:extent cx="900000" cy="900000"/><wp:docPr id="1" name="p"/><a:graphic><a:graphicData uri="{ns}/drawingml/2006/picture"><pic:pic><pic:nvPicPr><pic:cNvPr id="1" name="p"/>'
                             '<pic:cNvPicPr/></pic:nvPicPr><pic:blipFill><a:blip r:link="r1"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill><pic:spPr/></pic:pic></a:graphicData></a:graphic>'
                             "</wp:inline></w:drawing></w:r></w:p></w:body></w:document>",
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as package:
        for name, text in parts.items():
            package.writestr(name, '<?xml version="1.0" encoding="UTF-8"?>' + text)
    return out.getvalue()


def _check(home: Path, soffice: Path) -> dict[str, Any]:
    """Convert the test document for real, with the linked address reachable, so a setting that does not work shows."""
    with socket.create_server(("127.0.0.1", 0)) as listener:
        address = f"http://127.0.0.1:{listener.getsockname()[1]}/picture.png"
        pdf = _run(home, soffice, _test_document(address), "docx", no_network=False)
        listener.settimeout(0.2)
        try:
            listener.accept()[0].close()
        except TimeoutError:
            pass
        else:
            raise OfficeError("loads_links", "LibreOffice loaded a picture a document linked to")
    if not pdf.startswith(b"%PDF-"):
        raise OfficeError("not_converted", "The result is not a PDF")
    no_network = _can_drop_network()
    if no_network:
        _run(home, soffice, _test_document(address), "docx", no_network=True)
    fonts = [name.decode("latin-1") for name in re.findall(rb"/FontName\s*/(?:[A-Z]{6}\+)?([^\s/<>\[\]()]+)", pdf)]
    return {"chinese_font": any(not _OWN_FONTS.search(name) for name in fonts), "no_network": no_network}


def convert(config: Any, document: bytes, suffix: str) -> Path:
    """The document as a PDF file in the cache, converting it first when it is not there."""
    home = _home(config)
    cached = home / "cache" / f"{hashlib.sha256(document).hexdigest()}-{suffix}.pdf"
    if not _convert_lock.acquire(timeout=CONVERT_TIMEOUT + 30):
        raise OfficeError("busy", "Other documents are being converted")
    try:
        record = _installed(home)
        if record is None:
            raise OfficeError("not_connected", "LibreOffice is not installed")
        if cached.is_file():
            os.utime(cached)
            return cached
        pdf = _run(home, Path(record["soffice"]), document, suffix, no_network=bool(record.get("no_network")))
        cached.parent.mkdir(exist_ok=True)
        part = cached.with_suffix(".part")
        part.write_bytes(pdf)
        os.replace(part, cached)
        _trim_cache(cached)
        return cached
    finally:
        _convert_lock.release()


def _trim_cache(newest: Path) -> None:
    files = sorted(newest.parent.glob("*.pdf"), key=lambda path: path.stat().st_mtime, reverse=True)
    total = 0
    for path in files:
        total += path.stat().st_size
        if total > CACHE_LIMIT and path != newest:
            path.unlink(missing_ok=True)
