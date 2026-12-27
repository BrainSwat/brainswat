"""Try the application as a person would, on a Mac nobody works on: `python packaging/macos/try_app.py IMAGE FOLDER`.
With a `BrainSwat.app` in place of the image (`build.py --stage-only`) only its Python part is tried, without any window.

It copies BrainSwat into /Applications, opens and quits it, clicks, takes pictures, forgets who Git's user is, gives the computer
another name and, with `--without-git`, takes its Git away. For a machine that is thrown away afterwards, such as GitHub's; it needs `sudo` there. Every check goes on when one
before it failed; pictures, logs and what it saw end up in FOLDER.
"""

from __future__ import annotations

import argparse
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

APP = Path("/Applications/BrainSwat.app")
STATE = Path.home() / "Library/Application Support/BrainSwat"
LOGS = Path.home() / "Library/Logs/BrainSwat"
HOMEBREW_GIT = ("/opt/homebrew/bin/git", "/usr/local/bin/git")  # on Apple silicon, on Intel
service = "app"
failed: list[str] = []
out = Path()


def sh(*command: object, seconds: float = 60, show: bool = True) -> str:
    try:
        done = subprocess.run([str(part) for part in command], capture_output=True, text=True, errors="replace", timeout=seconds, check=False)
        text, code = (done.stdout + done.stderr).strip(), done.returncode
    except (subprocess.TimeoutExpired, OSError) as error:
        text, code = repr(error), "-"
    if show:
        print("$", *command, f"-> {code}\n{text}" if text else f"-> {code}", flush=True)
    return text


def apple(script: str, **options: Any) -> str:
    return sh("osascript", "-e", script, **options)


def step(name: str, check: Callable[[], Any]) -> Any:
    print(f"\n==== {name}", flush=True)
    began = time.monotonic()
    try:
        found = check()
    except Exception as error:  # noqa: BLE001 - the rest is still worth knowing
        failed.append(name)
        print(f"FAILED {name}: {type(error).__name__}: {error}", flush=True)
        picture(f"failed {name}")
        return None
    print(f"ok {name} ({time.monotonic() - began:.1f} s)", flush=True)
    return found


def picture(name: str) -> None:
    number = len(list(out.glob("*.png"))) + 1
    sh("screencapture", "-x", out / f"{number:02} {name}.png", seconds=20, show=False)


def until(done: Callable[[], Any], seconds: float, what: str) -> Any:
    deadline = time.monotonic() + seconds
    while not (found := done()):
        if time.monotonic() > deadline:
            raise TimeoutError(f"{what}: not within {seconds:.0f} s")
        time.sleep(0.5)
    return found


def ask(path: str, body: Any = None) -> dict[str, Any] | None:
    """Our own server: the one the application noted, with the mark it gave it."""
    try:
        definition = json.loads((STATE / f"services/{service}.json").read_text(encoding="utf-8"))
        port = definition["serve_args"][definition["serve_args"].index("--port") + 1]
        request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=None if body is None else json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json", "X-BSwat-Lang": "en"})
        with urllib.request.urlopen(request, timeout=30) as response:
            answer = json.load(response)
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"{path}: {error.code} {error.read()[:500]!r}") from error
    except (OSError, ValueError):
        return None
    if path == "/api/live/app" and answer.get("instance") != definition["env"]["BSWAT_APP_INSTANCE"]:
        raise RuntimeError(f"another server answers on port {port}")
    return answer


def ours() -> list[str]:
    """Every process that runs from the application."""
    lines = sh("ps", "-axo", "pid=,ppid=,command=", show=False).splitlines()
    return [line for line in lines if "BrainSwat.app/Contents" in line.split()[2]]


def window_program() -> int | None:
    return next((int(line.split()[0]) for line in ours() if line.split(None, 2)[2].startswith(f"{APP}/Contents/MacOS/BrainSwat")), None)


def mouse_click(x: int, y: int) -> None:
    """With the mouse. "click" in AppleScript asks the element itself, which our icon in the menu bar does not answer."""
    sh("osascript", "-l", "JavaScript", "-e", f"""ObjC.import("Cocoa");
        for (const kind of [$.kCGEventMouseMoved, $.kCGEventLeftMouseDown, $.kCGEventLeftMouseUp]) {{
            $.CGEventPost($.kCGHIDEventTap, $.CGEventCreateMouseEvent($(), kind, {{x: {x}, y: {y}}}, $.kCGMouseButtonLeft));
            delay(0.1);
        }}""")


def key(code: int, using: str = "") -> None:
    apple(f'tell application "System Events" to key code {code}{using}')


RETURN, DOWN, ESCAPE = 36, 125, 53
SAYS_NOT_OPENED, ASKS_FOR_LEAVE = "CoreServicesUIAgent", "UserNotificationCenter"


def questions(program: str) -> str:
    """What stands in the windows of macOS that this program of it shows."""
    return apple(f'tell application "System Events" to get value of static texts of windows of process "{program}"')


def answer(program: str, button: str) -> None:
    apple(f'tell application "System Events" to click button "{button}" of window 1 of process "{program}"')
    time.sleep(2)
    sh("pkill", "-x", program)  # its windows go with it, also when the button was not found; macOS starts it again


def network_rules() -> list[dict[str, Any]]:
    """What macOS keeps about BrainSwat, Python and the local network. Standing here does not mean that it was asked about: IDLE, which
    the trial never starts, does too. `MulticastPreferenceSet` seems to say that a person answered. Apple describes none of it, so it is a second witness."""
    kept = subprocess.run(["sudo", "cat", "/Library/Preferences/com.apple.networkextension.plist"], capture_output=True, timeout=30, check=False).stdout
    (out / f"network rules {len(list(out.glob('network rules *'))) + 1}.plist").write_bytes(kept)
    found = []
    try:
        objects = plistlib.loads(kept)["$objects"]
        for item in objects:
            if isinstance(item, dict):
                rule = {name: objects[value.data] if isinstance(value, plistlib.UID) else value for name, value in item.items() if name != "$class"}
                if any(isinstance(value, str) and re.search("brainswat|python", value, re.I) for value in rule.values()):
                    found.append(rule)
    except Exception as error:  # noqa: BLE001 - the file is kept, a person can look
        print(f"cannot be read: {type(error).__name__}: {error}")
    print("what macOS keeps about the local network:", *found, sep="\n  ")
    return found


def answered(rules: list[dict[str, Any]], name: str) -> bool:
    return any(name in str(rule).lower() and any(value for key, value in rule.items() if key.lower() == "multicastpreferenceset") for rule in rules)


def network_questions() -> list[str]:
    """Every question about the local network that macOS put into its log since this computer was taken, with the time and the program."""
    about = " OR ".join(f'eventMessage CONTAINS[c] "{word}"' for word in ("local network", "brainswat"))
    log = sh("sudo", "log", "show", "--last", "100m", "--info", "--style", "compact", "--predicate",
             f'(subsystem == "com.apple.networkextension" OR subsystem == "com.apple.mdns") AND ({about})', seconds=400, show=False)
    (out / "local network.log").write_text(log, encoding="utf-8")
    entry = ""
    for line in log.splitlines():
        entry = line if re.match(r"\d{4}-\d\d-\d\d ", line) else entry  # one entry can have many lines
        if "brainswat" in line.lower():
            print("BrainSwat is named for the first time in:", entry[:300], line.strip()[:300], sep="\n  ")
            break
    asked = [line for line in log.splitlines() if re.search("prompting for|showing local network alert", line, re.I)]
    print("asked about the local network:", *(line[:300] for line in asked or [log[:300]]), sep="\n  ")
    return asked


def windows() -> int:
    said = apple('tell application "System Events" to count windows of process "BrainSwat"', show=False)
    return int(said) if said.isdigit() else -1


def gone(seconds: float = 40) -> None:
    until(lambda: not ours(), seconds, "something is left: " + "; ".join(ours()))


# ---- what is tried


def without_a_window(app: Path) -> None:
    """What the window program asks for, asked by this script, under a name of its own."""
    def python(action: str) -> dict[str, Any]:
        said = sh(app / "Contents/Resources/python/bin/python3", "-P", "-m", "ma_core.desktop", action, seconds=150)
        return json.loads(next(line for line in said.splitlines() if line.startswith("{")))  # warnings stand beside it

    assert python("words")["ok"]
    try:
        opened = python("open")
        assert opened["ok"], opened
        assert ask("/api/live/app")
        step("an agent only the shell knows", finds_the_agent)
        step("the example from its start to its delivery", example)
        assert python("status")["running"]
    finally:
        assert python("stop")["ok"]
    gone()


def private_node(python: Path) -> None:
    """The Node.js BrainSwat gets for agents that need one has to be the one for this processor."""
    code = ("import platform, sys; from pathlib import Path; from ma_worker import private_node as node; node.use(Path(sys.argv[1])); "
            "node.ensure(lambda version: version[0] == node.LINE, lambda *step, **numbers: None); print(platform.machine(), node._build(), node.version())")
    said = sh(python, "-P", "-c", code, out.parent / "private node", seconds=600)
    assert said.startswith(os.uname().machine) and "Error" not in said and "None" not in said


def like_a_new_mac() -> None:
    """The tests before this gave Git a user, and a question for the Python they ran in is still open."""
    sh("git", "config", "--global", "--remove-section", "user")
    sh("hostname")
    sh("sudo", "scutil", "--set", "HostName", "somebodys-mac")  # without a dot Git looks this name up when it knows no user
    picture("what was open before")
    questions(ASKS_FOR_LEAVE)
    network_rules()
    answer(ASKS_FOR_LEAVE, "Allow")
    network_rules()  # what an answer changes


def from_the_image(place: Path) -> None:
    """A person forgets to drag it out of the image: it has to say so."""
    print(*sorted(item.name for item in place.iterdir()), sep="\n")
    sh("open", place)
    time.sleep(4)
    picture("the image")
    sh("open", place / "BrainSwat.app")
    time.sleep(12)
    picture("opened from the image")
    left = ours()
    print(*left, sep="\n")
    sh("pkill", "-f", f"{place}/BrainSwat.app")
    assert left, "it did not start at all"
    assert not STATE.joinpath("services/app.json").exists(), "it should have refused to start a server"
    gone()


def install(place: Path) -> None:
    sh("pkill", "-f", f"{place}/BrainSwat.app")
    shutil.rmtree(APP, ignore_errors=True)
    sh("ditto", place / "BrainSwat.app", APP, seconds=180)
    sh("hdiutil", "detach", place, "-force")
    print(plistlib.loads((APP / "Contents/Info.plist").read_bytes()))


def signature() -> None:
    sh("codesign", "-dvv", APP)
    bad = [path for path in (*APP.rglob("*.so"), *APP.rglob("*.dylib"), APP / "Contents/Resources/python/bin/python3.12")
           if subprocess.run(["codesign", "--verify", path], capture_output=True, check=False).returncode]
    print("not signed at all:", bad)
    sh("spctl", "--status")
    sh("spctl", "-a", "-vv", APP)
    assert subprocess.run(["codesign", "--verify", "--strict", APP], check=False).returncode == 0


def an_agent_only_the_shell_knows() -> None:
    folder = Path.home() / "my own tools"
    folder.mkdir(exist_ok=True)
    (folder / "opencode").write_text("#!/bin/sh\necho 9.8.7\n", encoding="utf-8")
    (folder / "opencode").chmod(0o755)
    for name in (".zshrc", ".bash_profile"):
        with (Path.home() / name).open("a", encoding="utf-8") as startup:
            startup.write(f'\nexport PATH="{folder}:$PATH"\n')


def first_start() -> None:
    sh("open", APP)
    began = time.monotonic()
    time.sleep(1.5)
    picture("starting")
    until(lambda: ask("/api/live/app"), 120, "the server")
    print(f"the server answered after {time.monotonic() - began:.1f} s", ask("/api/live/app"))
    time.sleep(6)
    picture("the workbench")
    print(*ours(), sep="\n")


def finds_the_agent() -> None:
    def tool() -> Any:
        nodes = (ask("/api/live/nodes") or {}).get("nodes") or [{}]
        return next((it for it in nodes[0].get("discovered_tools") or [] if it["binary"] == "opencode"), None)

    found = until(tool, 60, "the list of agents")
    print(found)
    assert found["available"] and "my own tools" in found["binary_path"]


def git_it_uses() -> None:
    sh("xcode-select", "-p")
    for git in ("/usr/bin/git", "/Library/Developer/CommandLineTools/usr/bin/git", *HOMEBREW_GIT):
        if Path(git).exists():
            sh(git, "--version")
            where = Path(sh(git, "--exec-path"))
            print("git-http-backend there:", (where / "git-http-backend").is_file())


def example() -> None:
    made = ask("/api/live/example", {})
    print(made)
    project, conversation = made["project_id"], made["conversation_id"]
    time.sleep(8)
    picture("the example at work")
    until(lambda: (ask(f"/api/live/conversations/{conversation}") or {}).get("state") == "done", 180, "the example")
    cards = ask(f"/api/live/conversations/{conversation}/feed")["cards"]
    print([card["kind"] for card in cards])
    assert [card["counts"]["accepted"] for card in cards if card["kind"] == "run_completed"] == [3]
    delivery = ask(f"/api/live/projects/{project}/delivery")
    print(delivery)
    folder = Path(delivery["details"]["path"])
    assert " " in str(folder) and not (folder / "main.py").exists()
    ask(f"/api/live/projects/{project}/integration/land-main", {})
    until((folder / "main.py").exists, 60, "the delivery")
    sh("/usr/bin/git", "-C", folder, "log", "--oneline", "-5")
    picture("the example delivered")


def menus() -> None:
    apple('tell application "System Events" to get name of every menu bar item of menu bar 1 of process "BrainSwat"')
    apple('tell application "System Events" to get name of every menu item of menu 1 of menu bar items of menu bar 1 of process "BrainSwat"')
    apple('tell application "BrainSwat" to activate')
    apple('tell application "System Events" to keystroke "w" using command down')
    until(lambda: windows() == 0, 10, "the window does not close")
    where = apple('tell application "System Events" to get {position, size} of menu bar item 1 of menu bar 2 of process "BrainSwat"')
    x, y, width, height = map(int, re.findall(r"-?\d+", where))
    mouse_click(x + width // 2, y + height // 2)
    time.sleep(2)
    picture("the menu of the icon")
    apple('tell application "System Events" to get name of every menu item of menu 1 of menu bar item 1 of menu bar 2 of process "BrainSwat"', seconds=20)
    key(DOWN)
    key(RETURN)  # "Open BrainSwat" is the first
    until(lambda: windows() == 1, 10, "the menu did not open the window")


def a_folder_is_dropped_on_the_icon() -> None:
    folder = Path.home() / "Projects/shop 商店"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "main.py").write_text("print('hello')\n", encoding="utf-8")
    sh("open", "-a", APP, folder)
    time.sleep(4)
    picture("a folder dropped on the icon")


def closing_only_hides() -> None:
    before = windows()
    apple('tell application "BrainSwat" to activate')
    apple('tell application "System Events" to keystroke "w" using command down')
    time.sleep(2)
    after = windows()
    picture("closed")
    sh("open", APP)
    time.sleep(3)
    back = windows()
    picture("back")
    print("windows before, closed, back:", before, after, back)
    assert ask("/api/live/app") and window_program()
    assert (before, after, back) == (1, 0, 1)


def folder_window() -> None:
    """The system's own window for choosing a folder, shown by the server. It answers when that is closed."""
    code = "import sys,urllib.request as u;print(u.urlopen(u.Request(sys.argv[1],data=b'{}',headers={'Content-Type':'application/json'}),timeout=150).read())"
    port = json.loads((STATE / "services/app.json").read_text(encoding="utf-8"))["serve_args"][1]
    asking = subprocess.Popen([sys.executable, "-c", code, f"http://127.0.0.1:{port}/api/live/folder-dialog"],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        time.sleep(5)
        picture("choosing a folder")
        dialog = f"(first process whose unix id is {sh('pgrep', '-f', 'choose folder with prompt').split()[0]})"
        apple(f'tell application "System Events" to set frontmost of {dialog} to true')
        for press in (
            lambda: apple(f'tell application "System Events" to click button "Cancel" of window 1 of {dialog}'),
            lambda: apple(f"""tell application "System Events"
                set everything to entire contents of window 1 of {dialog}
                repeat with candidate in everything
                    try
                        if name of candidate is "Cancel" then return click candidate
                    end try
                end repeat
                return everything
            end tell"""),
            lambda: key(ESCAPE),
        ):
            press()
            try:
                said = asking.communicate(timeout=5)[0]
                break
            except subprocess.TimeoutExpired:
                continue
        else:
            raise TimeoutError("nothing closes the window")
    finally:
        asking.kill()  # the server closes the window when nobody waits for it any more
    print(said)
    assert '"path":null' in said.replace(" ", ""), "it should say that nothing was chosen"


def the_server_dies() -> None:
    """The supervisor starts it again and the page goes on by itself."""
    def server() -> int:
        try:
            return json.loads((STATE / "services/app.state").read_text(encoding="utf-8")).get("server_pid") or 0
        except ValueError:  # it is being written
            return 0

    pid, before = server(), ask("/api/live/app")["instance"]
    os.kill(pid, 9)
    until(lambda: server() not in (0, pid) and ask("/api/live/app"), 60, "the server does not come back")
    assert ask("/api/live/app")["instance"] == before
    time.sleep(8)
    picture("after the server died")
    print((LOGS / "service.log").read_text(encoding="utf-8")[-400:])


def asks_for_no_network() -> None:
    """Nobody has connected another computer yet. That macOS notes such questions shows the one for the Python of the tests."""
    on_the_screen, asked, rules = questions(ASKS_FOR_LEAVE), network_questions(), network_rules()
    assert "local network" not in on_the_screen, "the question is on the screen"
    assert not [line for line in asked if "brainswat" in line.lower()], "macOS has asked"
    assert not answered(rules, "brainswat"), "somebody has answered"
    assert any("python" in line.lower() for line in asked) or answered(rules, "python"), "it knows nothing of the question for Python: this says nothing"


def a_repository_in_the_own_network() -> None:
    """Only looked at: here macOS should ask, with our sentence. There is no repository, but the gateway is another device."""
    gateway = re.search(r"gateway: (\d[\d.]+)", sh("route", "-n", "get", "default"))
    if not gateway:
        return
    print(ask("/api/live/source-imports/check", {"places": [{"place": f"https://{gateway[1]}/shop.git"}]}))
    time.sleep(3)
    picture("a repository in the own network")
    print("macOS asks:", "BrainSwat" in questions(ASKS_FOR_LEAVE))
    answer(ASKS_FOR_LEAVE, "Allow")
    network_rules()


def quit_from_the_dock() -> None:
    apple('quit app "BrainSwat"')
    gone()
    print((LOGS / "service.log").read_text(encoding="utf-8")[-600:])
    assert "Stopped on request." in (LOGS / "service.log").read_text(encoding="utf-8")


def second_start_and_command_q() -> None:
    sh("open", APP)
    until(lambda: ask("/api/live/app"), 60, "the server")
    time.sleep(4)
    picture("the second start")
    apple('tell application "BrainSwat" to activate')
    apple('tell application "System Events" to keystroke "q" using command down')
    gone()


def killed() -> None:
    sh("open", APP)
    until(lambda: ask("/api/live/app"), 60, "the server")
    os.kill(window_program(), 9)
    gone()


def the_first_time_with_a_download() -> None:
    """What macOS says to somebody who downloaded it. Only looked at: the way past it is a person's to click."""
    sh("xattr", "-w", "com.apple.quarantine", f"0083;{int(time.time()):x};Safari;", APP)
    sh("spctl", "-a", "-vv", APP)
    sh("open", APP, seconds=20)
    time.sleep(8)
    picture("what macOS says about the download")
    questions(SAYS_NOT_OPENED)
    answer(SAYS_NOT_OPENED, "Done")
    sh("open", "x-apple.systempreferences:com.apple.settings.PrivacySecurity.extension?Security")
    time.sleep(8)
    picture("Privacy and Security")
    sh("pkill", "-f", "BrainSwat.app")
    sh("osascript", "-e", 'quit app "System Settings"')
    sh("xattr", "-d", "com.apple.quarantine", APP)


def without_git() -> None:
    """The computer of somebody who never developed anything. There is no way back: the last thing tried."""
    chosen = sh("xcode-select", "-p")
    for path in {"/Library/Developer/CommandLineTools", *(str(Path(*Path(chosen).parts[:3])) if chosen.startswith("/Applications") else "",), *map(str, Path("/Applications").glob("Xcode*.app"))} - {""}:
        if os.path.lexists(path):
            sh("sudo", "mv", path, f"{path}.away")
    for git in HOMEBREW_GIT:
        if os.path.lexists(git):
            sh("sudo", "mv", git, f"{git}.away")
    sh("sudo", "rm", "-f", "/var/db/xcode_select_link")
    sh("xcode-select", "-p")
    sh("open", APP)
    time.sleep(10)
    picture("without git")
    assert window_program() and not any("ma_core.serve" in line for line in ours())
    print("what a screen reader finds:")
    apple('tell application "System Events" to get entire contents of window 1 of process "BrainSwat"')
    apple('tell application "BrainSwat" to activate')
    key(RETURN)  # "Install" is chosen already
    installer = "Install Command Line Developer Tools"
    try:
        until(lambda: installer in apple('tell application "System Events" to get name of every process', show=False), 30, "Apple's window does not come")
    finally:
        time.sleep(3)
        picture("asked for Apple's tools")
        sh("pkill", "-f", installer)
        apple('tell application "BrainSwat" to activate')
        apple('tell application "System Events" to keystroke "q" using command down')
    gone()


def main() -> None:
    global out, service
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("image", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--without-git", action="store_true")
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    if args.image.suffix == ".app":
        service = os.environ["BSWAT_APP_NAME"] = "trial"
        step("git", git_it_uses)
        an_agent_only_the_shell_knows()
        step("without a window", lambda: without_a_window(args.image.resolve()))
        step("a private Node.js", lambda: private_node(args.image.resolve() / "Contents/Resources/python/bin/python3"))
        sh("pkill", "-f", f"{args.image.resolve()}/Contents/")  # what is left would disturb the trial of the image
        logs = STATE / service / "data/logs"
        if logs.is_dir():
            shutil.copytree(logs, out / "logs without a window", dirs_exist_ok=True)
        print("\nFAILED: " + ", ".join(failed) if failed else "\neverything went as expected")
        sys.exit(1 if failed else 0)
    if not args.image.is_file():
        sys.exit(f"there is no {args.image} to try")
    try:
        step("like a new Mac", like_a_new_mac)
        place = Path("/Volumes/BrainSwat")
        sh("hdiutil", "attach", "-readonly", args.image.resolve(), seconds=180)
        step("from the image", lambda: from_the_image(place))
        step("install", lambda: install(place))
        step("signature", signature)
        step("git", git_it_uses)
        an_agent_only_the_shell_knows()
        step("first start", first_start)
        step("an agent only the shell knows", finds_the_agent)
        step("menus", menus)
        step("the example from its start to its delivery", example)
        step("a folder dropped on the icon", a_folder_is_dropped_on_the_icon)
        step("closing only hides", closing_only_hides)
        step("choosing a folder", folder_window)
        step("the server dies", the_server_dies)
        step("no question about the local network", asks_for_no_network)
        step("a repository in the own network", a_repository_in_the_own_network)
        step("nothing was written into the application", signature)
        step("quit as from the Dock", quit_from_the_dock)
        step("second start, and Command-Q", second_start_and_command_q)
        step("ended by force", killed)
        step("a download", the_first_time_with_a_download)
        if args.without_git:
            step("without git", without_git)
    finally:
        for folder, name in ((LOGS, "logs"), (STATE / "services", "services"), (Path.home() / "Library/Logs/DiagnosticReports", "crashes")):
            if folder.is_dir():
                shutil.copytree(folder, out / name, dirs_exist_ok=True)
    print("\nFAILED: " + ", ".join(failed) if failed else "\neverything went as expected")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
