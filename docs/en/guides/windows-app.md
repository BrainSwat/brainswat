# BrainSwat for Windows

English · [中文](../../zh/guides/windows-app.md)

The Windows program is BrainSwat with everything it needs, for one computer. It opens in windows of its own and keeps working in the background when you close them.

To work together with another computer of yours, [pair them over Tailscale](add-a-machine.md#pair-them-over-tailscale) under "Connections". To use it on your phone, see [Open it on your phone](remote-access.md#open-it-on-your-phone). A browser on another computer cannot open it: for that, [install BrainSwat from the command line](../quickstart.md#1-install) instead.

**It is new.** Codex, Antigravity and OpenCode have completed tasks with BrainSwat running directly on Windows; Claude Code has not yet. The program was tried on Windows 10. On Windows 11 it is used on one computer for real work, from a goal to a delivery.

## Install

You need Windows 10 or 11, 64-bit. Python, Git and administrator rights are not needed. If you have Git 2.25 or later, BrainSwat uses yours.

1. Download `BrainSwat-<version>-setup.exe` from the [Releases page](https://github.com/BrainSwat/brainswat/releases).
2. Double-click it, leave the folder as it is and go on to the end. "Open BrainSwat" is ticked on the last page.

**Windows warns you.** The program is not signed, so the browser or Windows may say that it is not known or was blocked. This does not mean that something was found in it. Check that the file came from the Releases page; then open the details of the warning ("More info" or similar) and choose to run it anyway. To be sure about the file, compare the output of this command with the line in `SHA256SUMS` on the same page:

```powershell
Get-FileHash .\BrainSwat-<version>-setup.exe
```

**WebView2 is missing.** BrainSwat shows its windows with Microsoft Edge WebView2, which most computers have. If yours does not, the installer says so and offers Microsoft's download page. Install the "Evergreen Bootstrapper" from there and start the installer again.

The first start can take half a minute.

## Run it in WSL

If your agents and your code are in WSL, let BrainSwat run there too. It then uses the agents, Git and files in WSL, and its window stays an ordinary Windows window.

On a computer with WSL 2, the first start asks "Where should BrainSwat run?" and shows which agents it found on each side. **Choose the side your agents and your code are on.** Without WSL it does not ask, and neither if you used BrainSwat in Windows before.

If you choose WSL, BrainSwat installs a copy of itself in that distribution, which takes a few minutes the first time. It needs Git 2.25 or later, `curl`, a connection to the internet and about 1.5 GB of space there. If something is missing, the window says what to do; then click "Try again", or "Run on Windows instead".

**To change it later,** right-click the icon at the bottom right of the screen and choose "Where it runs…". Each side has its own projects, conversations and settings: they do not move along, and are still there when you change back. Tasks at work are cut off; they run again the next time you use that side, which uses up one of their retries.

- While BrainSwat is running, so is that distribution. You need no open terminal.
- You can still open and drop folders of Windows. Their paths then look like `/mnt/c/…`. Folders inside WSL are much faster.
- To pair with other computers, or to use your phone, Tailscale has to be [installed inside WSL](remote-access.md).
- If you installed the command line version in WSL, you can [take over its data](#coming-from-the-command-line-version). The program itself is left alone.

This is new. Installing, changing sides, updating and uninstalling were tried with Ubuntu on one Windows 10 computer. Notifications in Windows and the window for choosing a folder were not tried with the program running in WSL.

## Coming from the command line version

If you used BrainSwat from the command line on this computer (`bswat serve` or `bswat service`), the program starts empty, because it keeps its data in a place of its own. When it finds the data of the command line version, it says so on the page "Projects", with the number of projects:

1. If the command line version is still running, stop it. When it is a background service, click "Stop it and take over"; it then no longer starts by itself. When it runs in a terminal, press Ctrl+C there.
2. Click "Take it over". The data is copied, then BrainSwat starts again by itself, with your projects, conversations, settings and logins.

The old folder is not changed, and the command line version can still use it. Work done on one side never reaches the other, so go on with one of them only.

- This works only while there is no project here and no other computer is connected, because it replaces all data here. After "No, thanks" you find it under "Settings".
- It looks only on the side it runs on: in WSL, only in that distribution.
- The program looks at the folder of each background service, at `%USERPROFILE%\ma-data` from the quick start and at the default `%USERPROFILE%\.ma\broker` (in WSL, `~/ma-data` and `~/.ma/broker`). It does not find another folder that was used with `bswat serve --data-dir`: stop that server and copy the folder to `%USERPROFILE%\ma-data` first.
- What does not come along: pairings with other computers and phones, which you make again; the logs, the old backups and LibreOffice, which you can install again. The orchestrators begin new sessions; the conversations are all there.
- If a newer version wrote the data, update the program first.

## Open a project

Besides "Choose a folder" there are two more ways:

- Drop the folder on the window.
- Right-click the folder in Explorer and choose "Open with BrainSwat". On Windows 11 it is under "Show more options".

BrainSwat shows what it found; nothing is opened until you click "Open the project". Several folders dropped at once become [one project from several places](several-places.md).

Go on with [step 3 of the quick start](../quickstart.md#3-open-a-project).

## Windows and the icon

Each project can have a [window of its own](workbench.md#one-window-for-each-project). When you close the last one, BrainSwat keeps running: its icon stays at the right end of the taskbar, perhaps behind the small arrow there. Click the icon to get the window back.

The window has no title bar: drag it by the empty space at its top, double-click there to maximise or restore it, right-click for the window's menu. The classic view still has the title bar of Windows.

A right-click on the icon has:

| Choice | What it does |
| --- | --- |
| "Open BrainSwat" | Shows the window |
| "Where it runs…" | Changes to WSL or back, see [above](#run-it-in-wsl). Only on a computer with WSL 2 |
| "Start when I sign in" | On at first: BrainSwat starts in the background, with its icon only. Untick it to switch this off |
| "Check for updates" | See [below](#update) |
| "Quit" | Stops BrainSwat |

If work is going on when you quit, you choose:

- **"Quit when done"** finishes the tasks at work and starts no new ones. Until then the menu and the top of the window have "Keep running" and "Stop now".
- **"Stop now"** ends them. They run again next time, which uses up one of their retries.

## Notifications

When something waits for you (a review, an approval, a decision, a task that failed or got stuck), or a batch is done, Windows shows a notification. That happens only while no BrainSwat window is in front: closed to the icon, minimised or behind another window. Each thing is told once, and several at the same time become one notification.

A notification holds only the names of projects, batches, tasks and agents; no code, file contents or error texts. Click it while it is on the screen, and the window of that project opens.

To switch them off, click "Settings" at the lower left and turn off "Windows notifications". Turned on again, it tells you only what is new from then on.

**If it is on and none appear:** notifications may be switched off in Windows itself; the text below the switch says so. In the Windows settings under System → Notifications ("Notifications & actions" on Windows 10), turn them on, and check that BrainSwat is on in the list below. Windows may also hold them back while Focus assist or Do not disturb is on.

## Update

BrainSwat looks for a new version once a day, which [you can switch off](upgrade-and-backup.md#when-a-new-version-is-out). If there is one, "Update to <version>" appears at the bottom of the sidebar, and the menu of the icon says it, too; nothing pops up. Click it to see what is new, then "Update and restart", and confirm in the window that opens. BrainSwat downloads the installer, compares it with the checksum in the same release (which finds a damaged download, but does not prove who made it), backs up its data, installs it and opens again. If tasks are at work, it tells you first.

Your projects stay, and so does your choice about starting at sign-in.

If BrainSwat runs in WSL, the first start after an update also updates the copy there. That needs the internet, and the data there is backed up first too.

## Where the data is

| What | Where |
| --- | --- |
| The program | `%LOCALAPPDATA%\Programs\BrainSwat`, unless you chose another folder |
| Projects, tasks, settings | `%LOCALAPPDATA%\BrainSwat\app\data` |
| Automatic backups | `backups\` in there; to go back, quit BrainSwat, do [steps 2 and 3](upgrade-and-backup.md#go-back-to-the-version-before) and run the older installer |
| Logs | `logs\` in there |

**When it runs in WSL,** the program and its data there are in `~/.local/share/brainswat-app` inside WSL; `data` holds the projects, tasks, settings, backups and logs. From Windows you reach it by typing `\\wsl.localhost\<distribution>\home` into the address bar of Explorer. The logs of installing and starting it stay in the `logs\` of the table: `wsl-install.log` and `service.log`.

**It does not share data with a BrainSwat from the command line.** Both can run on the same computer, each with its own projects, data and address. If you used the command line before, you can [take over its data](#coming-from-the-command-line-version).

## Uninstall

In Windows, under Settings → Apps. You are asked whether to delete your data too; it is kept by default. Deleting it removes all tasks, conversations and work not delivered yet, for good; your own project folders are not touched. The [Node.js](acp-agents.md#nodejs) that BrainSwat downloaded, and the agents installed with it, are always removed. Agents you installed in another way stay.

If BrainSwat ran in WSL, the program there is removed as well. You are asked separately about the data there, which is kept by default too.

Quitting BrainSwat first is not needed.

## When it does not start

The window says why and offers "Try again". If it stays like this, look at the end of `service.log` in `%LOCALAPPDATA%\BrainSwat\app\data\logs`, and [report it](troubleshooting.md#report-a-problem).

## Next

- [Quick start](../quickstart.md#3-open-a-project): open your first project
- [Privacy and data](privacy-and-data.md): what is stored and what is sent
