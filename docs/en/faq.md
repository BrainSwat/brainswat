# Questions people ask

English · [中文](../zh/faq.md)

For a message you see or something that fails, go to [Troubleshooting](guides/troubleshooting.md).

**Before you start:** [What does it add?](#what-does-it-add-to-the-agent-i-already-use) · [When is it the wrong tool?](#when-is-brainswat-the-wrong-tool) · [What do I need?](#what-do-i-need-to-start) · [What does it cost?](#what-does-it-cost) · [May I use my subscription?](#may-i-use-my-subscription-like-this)

**Safety:** [Is my code sent somewhere?](#is-my-code-sent-somewhere) · [Can it break my repository?](#can-it-break-my-repository) · [How far can an agent reach?](#how-far-can-an-agent-reach-on-my-computer)

**Working with it:** [No tests](#my-project-has-no-tests-does-it-work) · [Windows or WSL?](#windows-or-wsl) · [Closing the window](#what-happens-when-i-close-the-window) · [Watching an agent](#can-i-watch-an-agent-or-talk-to-it) · [Other models](#can-i-use-another-model-or-an-api-key) · [Several people](#can-several-people-use-one-brainswat) · [Without a screen](#can-it-run-on-a-server-without-a-screen) · [Not only code](#does-it-work-for-things-that-are-not-code) · [Removing it](#how-do-i-get-rid-of-it)

## What does it add to the agent I already use?

- Agents of different vendors work on one goal, and you do not carry text from one window to the next.
- A program, not a model, decides whether the work passed: the exit code of your own commands.
- Each task has a copy of the code of its own, so several run at the same time.
- One agent looks at the work of another, or you do.
- Your other computers can help.
- Nothing reaches your branch before you deliver.

It does not make a model better at writing code.

## When is BrainSwat the wrong tool?

- **For one small change.** Splitting, handing out and reviewing takes time and quota. Your agent in a terminal is quicker.
- **When you want to steer every edit.** BrainSwat shows you finished tasks, not each keystroke.
- **When the work cannot be split.** If every part waits for the one before, several agents do not help.
- **For code you do not trust.** Agents and checks run on your computer with your rights. BrainSwat is not a sandbox.
- **As a shared server for a team.** It has one operator and no user accounts.
- **As a hosted service.** It runs on your own computers only.
- **Where you need something proven.** It is a beta, and some parts have only been tried with stand-ins. Each guide says which.

## What do I need to start?

A computer with Windows 10 or 11, Linux or WSL, and an account for one agent that can plan: Claude Code, Codex, Antigravity or DeepSeek Harness. One is enough, because it can plan and do the tasks. It does not have to be installed yet.

To look around first, [open the example](quickstart.md#without-an-account): it needs no account.

## What does it cost?

BrainSwat is free and open source (Apache-2.0). The agents use your own accounts, and their quota or bill is yours.

Expect more use than with one agent alone: the orchestrator reads, plans and reviews, and each task reads its part of the code again. An idle orchestrator uses nothing. How to keep it low: [Use less quota](guides/brain-and-autonomy.md#use-less-quota).

## May I use my subscription like this?

BrainSwat starts each vendor's official command-line program with your own sign-in. It does not copy sign-ins, change accounts or get around limits. The vendors' terms differ, above all for long runs without you, and we cannot promise anything for them: [what each one says](guides/brain-and-autonomy.md#accounts-and-vendor-terms).

## Is my code sent somewhere?

To the vendor of each agent you use, as when you use it alone. BrainSwat has no server of its own and collects nothing. If you pair computers or connect GitHub, code goes there too. The full list is in [Privacy and data](guides/privacy-and-data.md).

## Can it break my repository?

Agents work on copies, and approved changes go to a branch of BrainSwat's own. Only "Deliver" writes to your code. In a local repository, it runs your check commands on the merged result first and leaves your branch as it is when they fail; it never forces a push. A plain folder has no such safety net: its files are overwritten, so keep a copy or make it a Git repository.

An approved task can be [undone](guides/verification.md#undo-a-task-you-approved) until it is delivered.

## How far can an agent reach on my computer?

You set a level from "Read only" to "No limits" for each agent. A level limits where an agent writes and whether its commands reach the network, not what it can read. How well it holds depends on the agent and the system: the [table](guides/permissions.md#what-each-agent-can-guarantee) says what was measured. Read [Security](../../SECURITY.md) before you use it for something that matters.

## My project has no tests. Does it work?

Yes, but then only the review stands between a mistake and your code. Any command that fails when something is broken helps, such as a build, a type check or a linter. See [Set the check commands](guides/verification.md#set-the-check-commands).

## Windows or WSL?

Go by where your agents and your code are. The Windows program can run on either side: with WSL 2 on the computer it asks when it first opens, and [you can change it later](guides/windows-app.md#run-it-in-wsl). If you have neither yet, take Windows. With one side running BrainSwat, the other can [join as another computer](guides/add-a-machine.md#1-make-the-server-reachable).

## What happens when I close the window?

The work goes on. The Windows program stays as an icon beside the clock, and the background service on Linux runs without any window. Only `bswat serve` stops with its terminal. When the computer sleeps or is off, nothing runs; afterwards interrupted tasks are taken up again.

## Can I watch an agent, or talk to it?

Its card says which file or command it is at. Open the task in the conversation to read its steps, write to the agent, or see its changes. Sessions of Claude Code, Codex and Antigravity can also be opened in a terminal.

## Can I use another model, or an API key?

Choose the model on the agent's card. What your agent's own program is set up with, such as an API key or another provider for Claude Code, BrainSwat uses as it is. More kinds of agents, OpenCode among them, can do tasks but not plan: [Use other agents](guides/acp-agents.md).

## Can several people use one BrainSwat?

Not in a way we recommend. Everybody who signs in has all rights, including running commands on the computers, and nothing shows who did what. Let everybody run their own and meet in the Git repository.

## Can it run on a server without a screen?

Yes, on Linux: [install it from the command line](quickstart.md#1-install) and open it [from your own computer](guides/remote-access.md#open-it-by-address). Agents that sign in with a browser show a command to run there instead.

## Does it work for things that are not code?

Yes, as far as they are files. A folder of texts can be a project, and [pictures, documents and web pages](guides/preview-files.md) open in the workbench. Without a command that can check them, you or another agent do the reviewing.

## How do I get rid of it?

[Delete everything](guides/privacy-and-data.md#delete-everything) lists the steps. Your own folders and repositories stay.
