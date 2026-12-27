# BrainSwat for macOS

English · [中文](../../zh/guides/macos-app.md)

**This is an early version, and no person has used it yet.** The one for Intel ran by itself on one of GitHub's Macs (macOS 15): it opened, took the example project to its delivery, and quit. The one for Apple silicon is built from the same code and its signature is checked, but nobody has started it. If it does not open or something is wrong, please [tell us](https://github.com/BrainSwat/brainswat/issues/new/choose); a line that it works helps too. Try it on a project that does not matter first.

It is the same program as [BrainSwat for Windows](windows-app.md): it brings its own Python, has windows of its own, and keeps working in the background when you close them.

## What you need

- macOS 14 or later, with its updates installed.
- The file for your Mac. Open the Apple menu > About This Mac: with "Chip: Apple M…" take `BrainSwat-<version>-macos-arm64.dmg`, with "Processor: … Intel …" take `BrainSwat-<version>-macos-x86_64.dmg`.
- Git. If it is missing, the first start says so: click "Install", agree in Apple's window, and click "Try again" when that is done. Git is part of Apple's command line developer tools.

## Opening it the first time

We have no Apple developer account, so the application is not signed with Apple, and macOS stops it the first time. That does not mean that something was found in it, but it does mean that Apple has not checked it: make sure that the file came from the [Releases page](https://github.com/BrainSwat/brainswat/releases).

1. Open the downloaded `.dmg` and drag BrainSwat into the Applications folder.
2. Open it from Applications. macOS says that it cannot verify it. Click "Done", not "Move to Trash".
3. Within an hour, open System Settings > Privacy & Security, scroll down to Security and click "Open Anyway". If it shows "Open" there, click that first.
4. Confirm once more and enter your login password.

From then on it opens like any other application. The steps are Apple's: [Open a Mac app from an unknown developer](https://support.apple.com/guide/mac-help/mh40616/mac) and [Safely open apps on your Mac](https://support.apple.com/en-us/102445). A new version needs them again.

When you open it inside the disk image, BrainSwat asks you to drag it into Applications first and does not start.

## Windows, the icon and quitting

- After you close the last window, BrainSwat keeps running. Click its icon in the Dock and the window comes back; there is also an icon in the menu bar at the top right.
- Drop a folder on the icon in the Dock or on a window to open it.
- **To quit,** use "Quit BrainSwat" in the menu, or Command-Q. While work is going on it asks whether to finish that first or to stop now.
- **When you quit from the Dock's menu, log out or shut down, it cannot ask.** Running tasks stop, run again the next time and use up one retry.

## What differs from the Windows program

- It shows no notifications.
- The workbench tells you when there is a new version but does not install it: click "Download it", quit BrainSwat, and drag the new one into Applications in place of the old one.
- It does not start when you log in. If you want that, add it in System Settings > General > Login Items.
- When a project lies in Documents, on the Desktop or in Downloads, macOS asks whether BrainSwat may read there. It may ask again after an update.
- When you use another computer, a server or a repository in your own network, macOS may ask whether BrainSwat may find devices on local networks. If you say no, it cannot reach them. You can change the answer in System Settings > Privacy & Security > Local Network.

## When it does not find your agent

Each time its server starts, BrainSwat looks for agents where your terminal would. If you installed one after that, quit BrainSwat and open it again.

## Where the data is

| What | Where |
| --- | --- |
| Projects, tasks, settings | `~/Library/Application Support/BrainSwat` |
| Logs | `~/Library/Logs/BrainSwat` |

To remove BrainSwat, quit it and move it from Applications to the Trash. The two folders above stay; delete them yourself if you no longer want them. Tasks, conversations and results that were not delivered are then gone for good. Your own project folders are not touched.
