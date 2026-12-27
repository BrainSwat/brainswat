# How much an agent may do: four permission levels

English · [中文](../../zh/guides/permissions.md)

Decide for each agent how far it may go on your computer. Every task runs at one level:

| Level | What it allows | Good for |
| --- | --- | --- |
| Read only | Looks at everything and changes no file | Reviews, analysis |
| Change code | Changes files of this project only; commands it runs have no network | Changes that need no network |
| **Change code, with network** (default) | Changes files of this project only; may install dependencies and look things up | Ordinary coding tasks |
| No limits | Any file and any command on that computer | When it is really needed |

"Files of this project" means the agent's own working copy, not your folder.

## Set the limit

Click the permission button on the agent's card, the second one under its name, and slide to the level you want; pointing at a stop says what it allows. It holds for this project, from the agent's next task on. Only you can turn on "No limits", and you are asked once more.

Each project has its own setting: the same agent can have "No limits" in one project and "Read only" in another. In a project it joins it starts at "Change code, with network". At "Read only" it gets no work that changes code, and you are not asked about it; to have it change code, raise the level first.

The orchestrator chooses a level for each task within that limit. When it does not choose, reviews and research are "Read only" and everything else is "Change code, with network". If the limit is lower, the task runs at the limit and you are not asked.

## When you are asked

- **A task needs more than the limit.** Allow it for this one task, have it done within the limit, or drop it.
- **The agent cannot guarantee the level on its computer.** You are told which limit does not hold. In a conversation the send button becomes "Agree and send", and pressing Enter alone sends nothing. Agreeing once holds for that agent in every project, and you are not asked again.

To take it back, click the permission button on its card, open "You agreed to …" and press "Take back". The next task that needs it asks you first; a task at work goes on as it is.

While it waits for you the task is only queued; that is not a failure.

## When a level turns out too low

The agent stops and says what is missing. Within the limit, the orchestrator raises the level; above it, or when the orchestrator is away, you are asked. "Allow and go on" continues from where it stopped, with the code it has written.

## What each agent can guarantee

Measured with the real command-line programs on Linux (WSL). Windows and macOS have not been measured yet.

| Agent | Change code | Change code, with network |
| --- | --- | --- |
| Codex | Holds | Holds |
| Claude Code with `bubblewrap` and `socat` | Holds | Holds |
| Claude Code without them | Its commands may write outside the project and may reach the network | Its commands may write outside the project |
| AGY with its sandbox | Holds | Holds |
| DeepSeek Harness | Its commands can still reach the network | Holds |
| WorkBuddy | Its commands may write outside the project and may reach the network | Its commands may write outside the project |
| OpenCode and other agents, custom commands | Up to the agent; BrainSwat guarantees nothing | The same |

On Ubuntu or WSL, run `sudo apt install bubblewrap socat` and restart BrainSwat; Claude Code's limits then hold. Claude Code has no such sandbox on native Windows.

## Pushing to GitHub and other hosts

Except at "No limits", the commands of a task cannot push code to GitHub or another outside host, even when that computer has a saved Git login. Fetching with that login goes on working, private dependencies included. The agent sees that the push was refused, and why. Handing over the result is yours: use "Deliver" in the workbench.

It is a guard against mistakes, not a wall:

- An agent that is set on pushing can take it off.
- It covers Git only. `GH_TOKEN` and `GITHUB_TOKEN` in the environment are passed to a task's commands (private dependencies may need them), and `gh` uses its own login: both can still open pull requests and publish releases on GitHub. If you do not want that, keep them out of the environment BrainSwat starts in.
- Three rare forms are stopped only by Git 2.54 or later: a separate push address (`pushurl`), a `pushInsteadOf` in your own Git settings, and a short SSH address that does not begin with `git@`.
- For Claude Code with `bubblewrap` and `socat`, Git on that computer must be 2.31 or later; with an older one it has no effect.

If you would rather not rely on it, turn on branch protection on GitHub, or save a login that can only read.

## Good to know

- Temporary directories such as `/tmp` can be written at every level.
- BrainSwat runs the check commands itself; they are not limited by this.
- Permissions for servers, Docker and WSL are separate: see [Servers and containers](environments.md#choose-who-may-use-it).
- If BrainSwat on a computer is too old, tasks run with its own settings, and the task's details say so. "No limits" needs an upgrade of that computer first.

## Next

- [Security](../../../SECURITY.md): what BrainSwat protects and what it does not
- [Servers and containers](environments.md): permissions for other machines
- [Privacy and data](privacy-and-data.md): what leaves your computer
