# The macOS application

**Given away as an early version.** On 27 December 2026 one of GitHub's Macs with an Intel processor (macOS 15) built the application twice from the same code: for Apple silicon, which that Mac cannot open, and for Intel, which it tried from the first start to the delivery of the example. No Mac with Apple silicon has started the one for it, and no person has used either. The release notes and the guide say so.

`build.py` lays out `BrainSwat.app` and packs it into `BrainSwat-<version>-macos-arm64.dmg`, or with `--arch x86_64` into `BrainSwat-<version>-macos-x86_64.dmg`, for macOS 14 or newer. The workbench offers a new version by exactly these names, for the processor it runs on.

**The one for Intel has an older `cryptography`** (48.0.1), because that package no longer brings a build for such Macs. Known faults of it concern decrypting PKCS#7 data and checking certificate chains with its verifier. BrainSwat does neither with it, but new versions do not reach these Macs. When one of its faults concerns what we use, build it from source or stop offering the package.

| Part of `BrainSwat.app/Contents` | From |
| --- | --- |
| `MacOS/BrainSwat` | `desktop/`, the same window program as on Windows; what only macOS has is in `desktop/src/mac.rs` |
| `Resources/python` | python-build-standalone 3.12 with the packages of `requirements.txt` and the wheel of this checkout, already compiled to bytecode |
| `Resources/icon.icns`, `Info.plist`, `*.lproj` | the icon, what macOS has to know, and the words it asks with, in both languages |

## Build

On a Mac, with Python 3.12, `uv`, `npm`, Rust and Apple's command line tools:

```bash
rustup target add aarch64-apple-darwin x86_64-apple-darwin
python packaging/macos/build.py                  # dist/BrainSwat-<version>-macos-arm64.dmg
python packaging/macos/build.py --arch x86_64    # dist/BrainSwat-<version>-macos-x86_64.dmg
```

`.github/workflows/mac-app.yml` does it on GitHub's Macs, on the branches `trial/mac-*` or by hand. `try_app.py` then opens the application as a person would, runs the example project to its delivery, quits it and takes pictures. It changes the computer it runs on (at the end it takes Git away), so it is only for a machine that is thrown away afterwards. With `build.py --stage-only` it tries the Python part alone, without a window.

### What a trial on an Intel Mac says

GitHub often has no Mac with Apple silicon free, but one with an Intel processor. That one builds both and tries the one for Intel.

| | |
| --- | --- |
| Holds for Apple silicon too | Everything in our own code, Rust and Python, that does not depend on the processor: window, menus, Dock, closing and quitting, the server and its supervisor, the login shell, how Git and agents are found, folders, the example, the texts. The build script, the layout of the application and the image. |
| Checked for Apple silicon without running it | Every program and library in it is for `arm64` and has a valid ad hoc signature, and so has the application inside the finished image. |
| Not shown | That the one for Apple silicon starts at all. macOS runs no unsigned code on Apple silicon and is less strict on Intel, and what it says about a downloaded application may differ. The bundled Python, every compiled package and WebKit are other builds there; `cryptography` is an older version on Intel (see `requirements.txt`). Private Node.js and the agents a person installs are other downloads. Nothing about speed. |

So the first report from somebody with Apple silicon is worth a lot.

Seen in the trials: it refuses to run from the image, finds an agent only the shell knows, takes the example to its delivery, takes a folder dropped on its icon, stays when its window is closed and comes back from the menu of its icon in the menu bar, starts its server again when that is killed, quits as from the Dock and with Command-Q, leaves nothing behind when it is killed itself, and where there is no Git says so and opens Apple's installer for it. Not seen: a folder chosen in macOS' own window (it opens; the trial only cancels it), Git being installed to the end, and quitting while work is going on.

### Elsewhere

`cargo check --target aarch64-apple-darwin` in `desktop/` finds most mistakes. One of the packages compiles a few lines of Objective-C; a stand-in for the C compiler that writes empty files will do for a check.

`requirements.txt` holds the versions of the Windows application, chosen for macOS:

```bash
grep -oE '^[a-z][a-z0-9-]*==[^ ]+' packaging/windows/requirements.txt | grep -v pywin32 > /tmp/tested.txt
uv pip compile pyproject.toml -c /tmp/tested.txt --python-platform aarch64-apple-darwin --python-version 3.12 \
  --generate-hashes --only-binary :all: --no-header --no-annotate --upgrade -o packaging/macos/requirements.txt
```

Afterwards mark `cryptography` with `; platform_machine == "arm64"` and put the entry for `x86_64` back, the last version with a build for Intel. `uv pip compile` finds it for `--python-platform x86_64-apple-darwin` when `/tmp/tested.txt` does not name `cryptography`.

## What differs from Windows, and why

- **No signature.** We have no Apple developer account. The application is signed "ad hoc" (`codesign --sign -`), without which a Mac with Apple silicon starts nothing, and it is not notarised. macOS stops it the first time; the guide and a text file in the image say what to click. macOS remembers what BrainSwat may do (which folders it may read) by the exact build, so it asks again after an update.
- **The server** is run by a supervisor as on Windows (`ma_core/desktop_mac.py`), not by launchd: it is started by the application, so macOS asks "may *BrainSwat* read this folder" and not "may python3.12". It notes the process of the window program and ends with it, however that ends: quit in the menu, in the Dock, at the end of the session, or by force. Only "Quit" in our own menus (and Command-Q) can ask first when work is going on; the Dock's ends the program without asking us, and what was running runs again the next time.
- **Files.** Data in `~/Library/Application Support/BrainSwat`, logs in `~/Library/Logs/BrainSwat` (`app/data/logs` is a link to it). Nothing is written into the application: that would break its signature.
- **Git** is not brought along. `/usr/bin/git` is a stand-in that offers to install Apple's tools whatever it is asked, so before it is run `xcode-select -p` says whether they are there. If not, the first start says so and offers to install them.
- **PATH.** An application opened from the Finder gets almost none. The account's login shell is asked once when the server starts, for 10 seconds at most (`ma_core/login_env.py`), and the usual folders of Homebrew, npm and others are added.
- **The local network.** macOS asks before a program reaches another device in the same network. BrainSwat should not cause that question by itself: its server listens on 127.0.0.1 only and, traced on Linux from its first start to the delivery of the example (without the daily look for a new version, which goes to GitHub), sent nothing to another device. Where Git knows no user it also looks up the computer's own name for its log; in the trial on Intel no question was on the screen after an example made like that. (That BrainSwat stands in `/Library/Preferences/com.apple.networkextension.plist` does not mean that macOS asked: it stood there before its first start, and so did IDLE and Python Launcher, which the trial never opens. `try_app.py` reads macOS' log instead.) In the last trial that log named Python, whose tests cause the question, and never BrainSwat. The question should come, with the sentence in `Info.plist`, when somebody uses a computer, a server or a repository in their own network. On the Intel Mac it did not even come when BrainSwat was given a repository address in that network, so what a person sees there is open; whoever says no can change it in System Settings > Privacy & Security > Local Network.
- **The icon in the menu bar.** The library behind it (`tray-icon`) opens the menu for a click of the mouse only, not for the press of a screen reader; the menu at the top of the screen has "Quit" too, and the Dock brings the window back.
- **The title bar** is that of macOS. The page draws the buttons only where the program says it is Windows.
- **Not there yet:** notifications, and starting at sign-in (System Settings > General > Login Items does it). The workbench says when a release brings a newer `BrainSwat-<version>-macos-arm64.dmg` and links to it; it does not install it.
- **It refuses to run from the image**, or from the read-only place macOS runs a download from that nobody moved: updates and the agents' tool servers need an address that stays.
