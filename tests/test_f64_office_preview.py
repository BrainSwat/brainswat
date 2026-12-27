"""F64: Office documents as PDF. LibreOffice itself is replaced by a small program; the real one is checked by hand."""

from __future__ import annotations

import hashlib
import io
import os
import sys
import tarfile
import time
from pathlib import Path

import httpx
import pytest

from ma_core import integrations, office_preview
from ma_core.messages import use_lang
from ma_core.office_preview import OfficeError

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the one-click install is for Linux")

# Writes a PDF naming the font it "used", plus what it was given; asks for a linked picture when told to.
FAKE = """#!{python}
import os, re, sys, urllib.request, zipfile
out, source = sys.argv[sys.argv.index("--outdir") + 1], sys.argv[-1]
data = open(source, "rb").read()
if data == b"broken": sys.exit(1)
if {loads_links}:
    link = re.search(rb'http://127[^"]+', zipfile.ZipFile(source).read("word/_rels/document.xml.rels")).group().decode()
    try: urllib.request.urlopen(link, timeout=0.2)
    except OSError: pass
profile = next(a for a in sys.argv if a.startswith("-env:UserInstallation=file://"))[len("-env:UserInstallation=file://"):]
safe = "BlockUntrustedRefererLinks" in open(profile + "/user/registrymodifications.xcu").read()
open(out + "/document.pdf", "wb").write(b"%%PDF-1.4 /FontName/ABCDEF+{font} safe=%d secret=%d" % (safe, "MA_WORKER_TOKEN" in os.environ))
"""


def answer_with(monkeypatch, handler) -> None:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(httpx, "stream", client.stream)
    monkeypatch.setattr(office_preview, "_RETRY_AFTER", (0, 0))


def install(root):
    office_preview.start_install(root)
    return settled(root)


def settled(root):
    deadline = time.monotonic() + 30
    while office_preview.status(root)["state"] == "connecting":
        assert time.monotonic() < deadline
        time.sleep(0.02)
    return office_preview.status(root)


@pytest.fixture
def office(tmp_path, monkeypatch):
    monkeypatch.setenv("MA_WORKER_TOKEN", "t")
    monkeypatch.setattr(office_preview, "_system_soffice", lambda: None)
    monkeypatch.setattr(office_preview, "_missing_libraries", lambda program, libs: [])
    monkeypatch.setattr(office_preview, "_can_drop_network", lambda: False)
    monkeypatch.setattr(office_preview.platform, "libc_ver", lambda: ("glibc", "2.31"))
    fetched = []
    monkeypatch.setattr(office_preview, "_fetch_packages", lambda wanted, target: fetched.append(wanted))

    def serve(*, font="NSimSun", loads_links=False, digest=None):
        """Make the pinned download an archive that holds the small program."""
        program = FAKE.format(python=sys.executable, font=font, loads_links=loads_links).encode()

        def tar(files, mode):
            out = io.BytesIO()
            with tarfile.open(fileobj=out, mode=mode) as archive:
                for name, data, bits in files:
                    info = tarfile.TarInfo(name)
                    info.size, info.mode = len(data), bits
                    archive.addfile(info, io.BytesIO(data))
            return out.getvalue()

        inner = tar([("./opt/libreoffice9/program/soffice", program, 0o755), ("./usr/bin/elsewhere", b"x", 0o755)], "w:xz")
        deb = b"!<arch>\n" + b"".join(
            f"{name:<16}{0:<12}{0:<6}{0:<6}{100644:<8}{len(data):<10}`\n".encode() + data + b"\n" * (len(data) % 2)
            for name, data in (("debian-binary", b"2.0\n"), ("data.tar.xz", inner)))
        archive = tar([("LO/DEBS/a.deb", deb, 0o644)], "w:gz")
        build = office_preview._Build("lo.gz", len(archive), digest or hashlib.sha256(archive).hexdigest(), 0, 1)
        monkeypatch.setattr(office_preview, "_build", lambda: build)
        answer_with(monkeypatch, lambda request: httpx.Response(200, content=archive))

    serve.install, serve.fetched, serve.root = lambda: install(tmp_path), fetched, tmp_path
    return serve


def test_install_converts_caches_and_removes(office):
    office()
    status = office.install()
    assert status["state"] == "connected", status
    assert status["install"]["chinese_font"] is True and office.fetched == []
    home = office.root / "tools" / "libreoffice"
    assert not (home / "usr").exists() and [path.name for path in home.parent.iterdir()] == ["libreoffice"]

    made = integrations.document_preview(office.root, b"one", "docx")
    assert made.read_bytes().endswith(b"safe=1 secret=0")  # links and macros off; the Broker's secrets not passed on
    stamp = made.stat().st_ino
    assert integrations.document_preview(office.root, b"one", "docx").stat().st_ino == stamp
    with pytest.raises(OfficeError) as failed:
        integrations.document_preview(office.root, b"broken", "docx")
    assert failed.value.reason == "not_converted"

    integrations.set_enabled(office.root, "libreoffice", False)
    assert integrations.document_preview(office.root, b"one", "docx") is None
    office_preview.remove(office.root)
    assert not home.exists() and office_preview.status(office.root)["state"] == "not_connected"
    assert [path.name for path in home.parent.iterdir()] == ["libreoffice-unwanted"]


@pytest.mark.parametrize(("options", "reason"), [({"digest": "0" * 64}, "bad_checksum"), ({"loads_links": True}, "loads_links")])
def test_a_wrong_download_or_a_program_that_loads_links_is_not_put_into_use(office, options, reason):
    office(**options)
    status = office.install()
    assert (status["state"], status["reason"]) == ("error", reason)
    assert list((office.root / "tools").iterdir()) == []


def test_without_a_chinese_font_one_is_fetched_and_the_window_is_told_when_none_came(office):
    office(font="LiberationSerif")
    status = office.install()
    assert status["state"] == "connected" and status["install"]["chinese_font"] is False
    assert office.fetched == [((office_preview._FONT_PACKAGE,),)]


def test_a_conversion_that_hangs_is_killed_with_its_children(tmp_path, monkeypatch):
    monkeypatch.setattr(office_preview, "CONVERT_TIMEOUT", 0.5)
    program = tmp_path / "soffice"
    program.write_text(f"#!/bin/sh\nsleep 300 & echo $! > {tmp_path}/child\nwait\n")
    program.chmod(0o755)
    with pytest.raises(OfficeError) as failed:
        office_preview._run(tmp_path, program, b"x", "docx", no_network=False)
    assert failed.value.reason == "timeout"
    child = int(Path(tmp_path / "child").read_text())
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            os.kill(child, 0)
            state = Path(f"/proc/{child}/stat").read_text().rsplit(")", 1)[1].split()[0]
        except (ProcessLookupError, FileNotFoundError):
            return
        if state == "Z":
            return
        time.sleep(0.02)
    pytest.fail("the child is still running")


PACKAGE = b"0123456789" * 300_000


@pytest.mark.parametrize("ranges", [True, False])
def test_a_broken_download_goes_on_where_it_was(tmp_path, monkeypatch, ranges):
    build = office_preview._Build("x.msi", len(PACKAGE), hashlib.sha256(PACKAGE).hexdigest(), 0, 1)
    asked, seen = [], []

    def answer(request):
        asked.append(request.headers.get("Range"))
        start = int(asked[-1][len("bytes="):-1]) if asked[-1] and ranges else 0

        def body():
            if len(asked) == 1:
                yield PACKAGE[:2 << 20]
                raise httpx.ReadError("connection lost")
            yield PACKAGE[start:]

        return httpx.Response(206 if start else 200, content=body(), headers={"Content-Range": f"bytes {start}-9/10"} if start else {})

    answer_with(monkeypatch, answer)
    job = office_preview._Job()
    monkeypatch.setattr(office_preview, "_set", lambda job, step, percent=None, **numbers: seen.append((percent, numbers.get("bytes"))))
    office_preview._download(build, tmp_path / "x.msi", job)
    assert (tmp_path / "x.msi").read_bytes() == PACKAGE and asked == [None, f"bytes={2 << 20}-"]
    assert seen[-1] == (100, len(PACKAGE))


def test_a_failure_says_why_in_the_readers_language_and_where_to_get_it(office, monkeypatch):
    office()
    answer_with(monkeypatch, lambda request: httpx.Response(503))
    assert office.install()["reason"] == "download_failed"
    with use_lang("zh"):
        message = office_preview.status(office.root)["message"]
    assert "下载没有完成" in message and office_preview.PAGE in message


def test_the_computers_own_libreoffice_is_used_without_asking(office, tmp_path, monkeypatch):
    program = tmp_path / "soffice"
    monkeypatch.setattr(office_preview, "_system_soffice", lambda: program if program.exists() else None)
    office_preview.use_found(office.root)
    assert not (office.root / "tools").exists(), "nothing is downloaded without a click"

    def put(loads_links, age):
        program.write_text(FAKE.format(python=sys.executable, font="NSimSun", loads_links=loads_links), encoding="utf-8")
        program.chmod(0o755)
        os.utime(program, (age, age))

    put(True, 1000)
    office_preview.use_found(office.root)
    status = settled(office.root)
    assert status["reason"] == "found_unusable" and status["install"]["download_bytes"], "then one can be downloaded"
    office_preview.use_found(office.root)
    assert office_preview.status(office.root) == status, "it is not tried again and again"

    put(False, 2000)
    office_preview.use_found(office.root)
    status = settled(office.root)
    assert status["state"] == "connected" and status["install"]["own_copy"] is False
    office_preview.remove(office.root)
    office_preview.use_found(office.root)
    assert office_preview.status(office.root)["state"] == "not_connected", "not after the user stopped using it"
    assert program.exists() and install(office.root)["state"] == "connected"


def test_on_windows_only_the_files_are_laid_out(tmp_path, monkeypatch):
    """What `msiexec /a` makes of the real package, as tried on Windows."""
    lines = []

    def msiexec(job, line):
        lines.append(line)
        for name in ("program/soffice.com", "System64/msvcp140.dll", "share/extensions/dict-en/en.dic", "share/config/a", "help/x", "x.msi"):
            (tmp_path / "opt" / name).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / "opt" / name).write_bytes(b"x")
        return 0

    monkeypatch.setattr(office_preview, "_tool", msiexec)
    program = office_preview._unpack_msi(tmp_path / "a b.msi", tmp_path, office_preview._Job())
    left = {path.relative_to(tmp_path / "opt").as_posix() for path in (tmp_path / "opt").rglob("*") if path.is_file()}
    assert program.is_file() and left == {"program/soffice.com", "program/msvcp140.dll", "share/config/a"}
    assert lines[0].endswith(f'/a "{tmp_path / "a b.msi"}" /qn TARGETDIR="{tmp_path / "opt"}"')
    monkeypatch.setattr(office_preview, "_tool", lambda job, line: 1618)
    with pytest.raises(OfficeError) as failed:
        office_preview._unpack_msi(tmp_path / "a.msi", tmp_path, office_preview._Job())
    assert failed.value.reason == "windows_busy"


def test_on_macos_the_image_is_let_go_again(tmp_path, monkeypatch):
    """`hdiutil` and `ditto` are small scripts here; the real ones have not been tried."""
    for name, script in {
        "hdiutil": f'echo "$1" >> "{tmp_path}/did"\nif [ "$1" = attach ]; then mkdir -p "$6/LibreOffice.app/Contents/MacOS"; echo x > "$6/LibreOffice.app/Contents/MacOS/soffice"; fi',
        "ditto": 'cp -R "$1" "$2"',
    }.items():
        (tmp_path / name).write_text(f"#!/bin/sh\n{script}\n", encoding="utf-8")
        (tmp_path / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    stage = tmp_path / "stage"
    stage.mkdir()
    assert office_preview._unpack_dmg(tmp_path / "x.dmg", stage, office_preview._Job()).is_file()
    assert (tmp_path / "did").read_text(encoding="utf-8").split() == ["attach", "detach"]


def test_a_program_of_the_system_that_takes_long_can_be_cancelled(tmp_path):
    job = office_preview._Job()
    job.cancel.set()
    with pytest.raises(office_preview._Cancelled):
        office_preview._tool(job, [sys.executable, "-c", "import time; time.sleep(60)"])
