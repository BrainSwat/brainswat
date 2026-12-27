"""Build the macOS application on a Mac: `python packaging/macos/build.py [--arch arm64] [--out DIR] [--cache DIR]`.

There is one for Apple silicon (`arm64`) and one for a Mac with an Intel processor (`--arch x86_64`); either Mac builds both.

Needs Python 3.12, `uv`, `npm`, Rust with the target below, and Apple's command line tools (`codesign`, `hdiutil`, `lipo`).
Everything else is fetched and compared with the checksum written here. See README.md in this folder.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import plistlib
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import time
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE.parent))
from windows.build import build_shell, fetch, precompile, run, the_wheel, without  # noqa: E402

OLDEST = "14.0"  # the page needs WebKit 17.5, which the updates of macOS 14 bring
PYTHON = "https://github.com/astral-sh/python-build-standalone/releases/download/20261201/cpython-3.12.16%2B20261201-{}-install_only_stripped.tar.gz"
ARCHITECTURES = {  # as macOS names them: as Rust and Python do, the SHA-256 of that Python, how the image's name ends
    "arm64": ("aarch64-apple-darwin", "36a3944fac60849b70a557f7b3ae6bbe71ffd8776a903b836e9517067de83f65", "arm64"),
    "x86_64": ("x86_64-apple-darwin", "67787e702e1deee0e5b718668371b122ae3df669298890c47a5a1b03874b1607", "x86_64"),
}
CPU = {0x0100000C: "arm64", 0x01000007: "x86_64"}
LEFT_OUT = [
    "bin/2to3*", "bin/idle3*", "bin/pip*", "bin/pydoc3*", "bin/python*-config", "include", "share", "lib/pkgconfig", "lib/itcl*", "lib/tcl*",
    "lib/tk*", "lib/thread*", "lib/libtcl*", "lib/libtk*", "lib/libpython3.12.dylib", "lib/python3.12/config-3.12-darwin",
    "lib/python3.12/test", "lib/python3.12/idlelib", "lib/python3.12/tkinter", "lib/python3.12/turtledemo", "lib/python3.12/ensurepip",
    "lib/python3.12/lib2to3", "lib/python3.12/lib-dynload/_tkinter*", "lib/python3.12/EXTERNALLY-MANAGED", "lib/python3.12/site-packages/bin",
    "*/__pycache__",
]
ASKS = {  # what macOS shows when it asks whether BrainSwat may do this
    "NSAppleEventsUsageDescription": (
        "BrainSwat 会打开「终端」，让你登录 Agent 或接着看它的会话。", "BrainSwat opens Terminal, so that you can sign in to an agent or go on with its session."),
    **dict.fromkeys(("NSDesktopFolderUsageDescription", "NSDocumentsFolderUsageDescription", "NSDownloadsFolderUsageDescription"), (
        "你的项目放在这里时，BrainSwat 和它的 Agent 要读写它。", "BrainSwat and its agents work on a project that lies here.")),
    "NSLocalNetworkUsageDescription": (
        "你在 BrainSwat 里用到同一网络里的另一台电脑、服务器或代码仓库时，它要连接过去。",
        "BrainSwat connects to another computer, server or code repository in your network when you use one in it."),
}
HOW_TO_OPEN = """\
这是早期版本：还没有人在自己的 Mac 上用过它，打不开的话请告诉我们。它没有苹果的签名，所以 macOS 第一次会拦下它。

1. 把 BrainSwat 拖进「应用程序」文件夹，从那里打开它。
2. macOS 会说无法验证它。点「完成」，不要点「移到废纸篓」。
3. 一小时之内，打开「系统设置 → 隐私与安全性」（macOS 27 里叫「隐私与安全」），往下滚到「安全性」，在 BrainSwat 那一条点「仍要打开」。
   如果那里先是「打开」，就先点它。
4. 再确认一次，输入你的登录密码。

以后像别的应用一样直接打开。苹果的说明：https://support.apple.com/zh-cn/102445

----

This is an early version: nobody has used it on a Mac of their own yet, so please tell us if it does not open. It is not signed with Apple, so macOS stops it the first time.

1. Drag BrainSwat into the Applications folder and open it from there.
2. macOS says that it cannot verify it. Click Done, not Move to Trash.
3. Within an hour, open System Settings > Privacy & Security, scroll down to Security, and click Open Anyway beside BrainSwat.
   If the button there says Open, click that first.
4. Confirm once more and enter your login password.

From then on it opens like any other application. Apple about this: https://support.apple.com/en-us/102445
"""


def lay_out_python(resources: Path, archive: Path, wheel: Path, target: str) -> None:
    platform = ["--python-platform", target, "--python-version", "3.12", "--only-binary", ":all:"]
    with tarfile.open(archive) as tar:
        tar.extractall(resources, filter="data")  # holds one folder, `python`
    python = resources / "python"
    packages = python / "lib/python3.12/site-packages"
    shutil.rmtree(packages)
    run("uv", "pip", "install", "-q", "--target", packages, *platform, "--require-hashes", "-r", HERE / "requirements.txt")
    run("uv", "pip", "install", "-q", "--target", packages, *platform, "--no-deps", wheel)
    for note in packages.glob("*.dist-info/direct_url.json"):
        note.unlink()  # says where on this machine the wheel lay
    without(python, LEFT_OUT)
    # Nothing may be written into the application once it is signed, so Python must find everything compiled.
    precompile(python / "lib/python3.12", resources)


def describe(contents: Path, version: str) -> None:
    numbers = re.match(r"\d+(\.\d+)*", version)[0]
    (contents / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleIdentifier": "dev.brainswat.app",
        "CFBundleName": "BrainSwat",
        "CFBundleDisplayName": "BrainSwat",
        "CFBundleExecutable": "BrainSwat",
        "CFBundleIconFile": "icon",
        "CFBundlePackageType": "APPL",
        "CFBundleInfoDictionaryVersion": "6.0",
        "CFBundleShortVersionString": version,
        "CFBundleVersion": numbers,
        "CFBundleDevelopmentRegion": "en",
        "LSMinimumSystemVersion": OLDEST,
        "LSApplicationCategoryType": "public.app-category.developer-tools",
        "NSHighResolutionCapable": True,
        "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True},  # the workbench is a page of our own server, without TLS
        # So that a folder can be dropped on the icon. "Alternate": folders go on opening in the Finder.
        "CFBundleDocumentTypes": [{"CFBundleTypeName": "Folder", "CFBundleTypeRole": "Viewer", "LSHandlerRank": "Alternate",
                                   "LSItemContentTypes": ["public.folder"]}],
        **{key: english for key, (_, english) in ASKS.items()},
    }))
    # Having these also tells macOS which languages we speak: its own menus and dialogs in our windows follow.
    for language, which in (("zh-Hans", 0), ("en", 1)):
        folder = contents / "Resources" / f"{language}.lproj"
        folder.mkdir()
        (folder / "InfoPlist.strings").write_bytes(plistlib.dumps({key: texts[which] for key, texts in ASKS.items()}))


def licences(resources: Path) -> None:
    folder = resources / "licenses"
    folder.mkdir()
    shutil.copy(ROOT / "LICENSE", folder / "BrainSwat.txt")
    shutil.copy(HERE / "THIRD-PARTY.txt", folder)
    shutil.copy(resources / "python/lib/python3.12/LICENSE.txt", folder / "Python.txt")


def built_for(path: Path) -> set[str]:
    """The processors a program or library is for; empty for any other file."""
    with path.open("rb") as stream:
        head = stream.read(8 + 20 * 8)
    if head[:4] == b"\xcf\xfa\xed\xfe":
        kinds = [struct.unpack("<I", head[4:8])[0]]
    elif head[:4] == b"\xca\xfe\xba\xbe":  # several in one file
        kinds = [struct.unpack(">I", head[at:at + 4])[0] for at in range(8, 8 + 20 * struct.unpack(">I", head[4:8])[0], 20)]
    else:
        return set()
    return {CPU.get(kind, hex(kind)) for kind in kinds}


def programs(contents: Path, arch: str) -> list[Path]:
    """Everything macOS has to run or load. One for another processor would only be found out when it is needed."""
    found = {path: kinds for path in sorted(contents.rglob("*")) if path.is_file() and not path.is_symlink() and (kinds := built_for(path))}
    if wrong := [f"{path.relative_to(contents)}: {', '.join(sorted(kinds))}" for path, kinds in found.items() if arch not in kinds]:
        sys.exit(f"not for {arch}:\n" + "\n".join(wrong))
    print(f"{len(found)} programs and libraries, all for {arch}")
    return list(found)


def sign(app: Path, parts: list[Path]) -> None:
    """"-": signed by nobody. Without any signature a Mac with Apple silicon runs no program and loads no library at all."""
    without_one = [part for part in parts if subprocess.run(["codesign", "--verify", part], capture_output=True, check=False).returncode]
    print("had no valid signature:", *(part.name for part in without_one))
    for part in without_one:
        subprocess.run(["codesign", "--force", "--sign", "-", part], check=True)
    run("codesign", "--force", "--sign", "-", app)
    run("codesign", "--verify", "--strict", app)


def check(contents: Path) -> None:
    """What must be there, and that nothing says on which machine or for whom it was built."""
    for name in ("MacOS/BrainSwat", "Info.plist", "Resources/icon.icns", "Resources/python/bin/python3",
                 "Resources/python/lib/python3.12/site-packages/ma_studio/static/app/index.html"):
        if not (contents / name).is_file():
            sys.exit(f"missing: {name}")
    if os.environ.get("GITHUB_ACTIONS"):
        return  # GitHub's machine: it names nobody, and packages that were built there hold such paths too
    private = {text.encode() for text in (str(Path.home()), str(ROOT)) if len(text) > 3}
    for path in contents.rglob("*"):
        if path.is_file() and any(text in path.read_bytes() for text in private):
            sys.exit(f"{path.relative_to(contents)} holds a path of this machine")


def make_image(app: Path, image: Path, folder: Path) -> None:
    """What a person opens: the application, a link to the folder it belongs into, and how to open it the first time."""
    folder.mkdir()
    shutil.copytree(app, folder / app.name, symlinks=True)
    (folder / "Applications").symlink_to("/Applications")
    (folder / "怎么打开 How to open.txt").write_text(HOW_TO_OPEN, encoding="utf-8")
    image.unlink(missing_ok=True)
    for attempt in range(5):  # now and then macOS still looks at the new files: "Resource busy"
        done = subprocess.run(["hdiutil", "create", "-volname", "BrainSwat", "-srcfolder", folder, "-format", "ULMO", "-ov", image])
        if done.returncode == 0:
            return
        time.sleep(5 * (attempt + 1))
    sys.exit("hdiutil made no image")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--arch", choices=ARCHITECTURES, default="arm64", help="arm64 is Apple silicon, x86_64 a Mac with an Intel processor; either Mac builds both")
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    parser.add_argument("--cache", type=Path, default=Path.home() / ".cache/brainswat-macos-build")
    parser.add_argument("--wheel", type=Path, help="a wheel built before; its version must be the one in pyproject.toml")
    parser.add_argument("--shell", type=Path, help="a window program built before")
    parser.add_argument("--stage-only", action="store_true", help="lay out all but the window program; sign and pack nothing")
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 12):
        sys.exit("run this with Python 3.12: it compiles the bundled Python's modules")
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    out, cache = args.out.resolve(), args.cache.resolve()
    out.mkdir(parents=True, exist_ok=True)
    target, checksum, ending = ARCHITECTURES[args.arch]
    archive = fetch(cache, {f"python-macos-{args.arch}.tar.gz": (PYTHON.format(target), checksum)})[f"python-macos-{args.arch}.tar.gz"]
    wheel = the_wheel(args.wheel, out, version)
    shell = None if args.stage_only else args.shell or build_shell(cache, version, target, "brainswat", "--features", "tauri/custom-protocol")

    stage = out / f"macos-{args.arch}-{version}"
    if stage.exists():
        if not (stage / "made-by-build.txt").is_file():
            sys.exit(f"{stage} is there and was not made by this script")
        shutil.rmtree(stage)
    contents = stage / "BrainSwat.app/Contents"
    (contents / "MacOS").mkdir(parents=True)
    (contents / "Resources").mkdir()
    (stage / "made-by-build.txt").touch()
    if shell is not None:
        shutil.copy(shell, contents / "MacOS/BrainSwat")
    shutil.copy(ROOT / "desktop/icons/icon.icns", contents / "Resources")
    lay_out_python(contents / "Resources", archive, wheel, target)
    describe(contents, version)
    licences(contents / "Resources")
    app = contents.parent
    parts = programs(contents, args.arch)
    if shell is None:
        print("laid out", app)
        return
    check(contents)
    run("lipo", contents / "MacOS/BrainSwat", "-verify_arch", args.arch)
    sign(app, parts)
    image = out / f"BrainSwat-{version}-macos-{ending}.dmg"
    make_image(app, image, stage / "image")
    size = sum(path.stat().st_size for path in app.rglob("*") if path.is_file() and not path.is_symlink())
    print(f"{hashlib.sha256(image.read_bytes()).hexdigest()}  {image.name}  {image.stat().st_size / 1e6:.1f} MB, {size / 1e6:.0f} MB unpacked")


if __name__ == "__main__":
    main()
