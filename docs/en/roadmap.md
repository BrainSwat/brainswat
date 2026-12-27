# Roadmap

English · [中文](../zh/roadmap.md)

Where BrainSwat stands and what comes next. There are no dates here, and the order can change. What each version brought is in the [changelog](../../CHANGELOG.md).

## Where it stands

BrainSwat 0.6 is a public beta. The whole way works: open a project, let agents plan and do the work, check it, approve it, deliver it. It is developed on WSL and used there every day.

The measure for the first full release: **three people who have never used it get from the installer to a delivery by themselves.**

## Before the first full release

Most of this is built and has to be tried in the real world:

- **Windows:** installing, updating and removing it on a computer without developer tools; a real task with Codex and with Claude Code; a goal followed to its delivery on Windows 11; starting by itself after a restart; the permission levels, which were measured on Linux only.
- **macOS:** everything, by a person, above all on Apple silicon. The program for Intel has only run by itself on one of GitHub's Macs.
- **Two real computers:** agents on two computers have worked together. Not tried yet: slow and broken connections, and upgrading the other computer.
- **A real phone:** the workbench on an iPhone and on an Android phone.
- **Real services:** delivering to GitLab and Gitea, messages in the chat services, WorkBuddy with a real account, more agents that speak ACP.
- **Real agents for the newer parts:** scheduled work, explorations, questions with choices, other branches, pictures in the conversation, undoing a task.
- **Safety:** a review of sign-in, pairing, the Git gateway and signatures.

If you can try one of these, a [report of what happened](https://github.com/BrainSwat/brainswat/issues/new/choose) helps more than anything else.

## After that

- A signed installer, so that Windows does not warn about it. The signature has to be applied for.
- The few things that still need the classic view move into the workbench, for example handing out an exploration yourself or adding an agent by hand.
- Starting work from a webhook or a GitHub issue. Set times work today.
- The project's environment is prepared again when a task changes its dependencies.
- Work that is not code: documents and media with checks and reviews that suit them.
- Measuring when several agents are really better than one, in time, quota and quality.
- Your phone without Tailscale, over a relay that cannot read what passes through. First it has to be clear who runs the relay.
- BrainSwat as an agent inside other editors, through ACP.

## What we do not plan

- **Writing to your main branch without you.** Delivering stays your click.
- **Reading or sharing agents' sign-ins, changing between accounts, getting around quotas.** BrainSwat uses the official programs only.
- **Usage statistics.**
- **A mode for "coders" and one for "others".** There is one interface, and it shows what fits the project.

The working list with every open point is [ROADMAP.md](../ROADMAP.md), in Chinese. Good places to begin with code are in the [good first tasks](../good-first-tasks.md).
