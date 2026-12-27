# Computers and their agents

English · [中文](../../zh/guides/computers.md)

"Computers" at the bottom left lists every computer that works here, the one that runs BrainSwat first. Each installed agent is a card with the icon and colour it has on the canvas. What is not installed yet stands below, small and grey.

The words under an agent's name say how it is:

| It says | Meaning |
| --- | --- |
| On the team | It works for the project of this window |
| Starting | It has joined, and its computer is getting it ready |
| Not on the team | It can work, but this project does not use it. Click "Add it to the team" |
| Ready | It can work. This window has no project open, or the project has no team yet |
| Not signed in | Click "Sign in". For one on another computer, open "How to sign in" and run the command there |

Before OpenCode or WorkBuddy joins, the card says who gets the code; it joins when you click "Agree and add it". Joining here, in the conversation or on the canvas is the same thing: nowhere else asks again.

While code is on its way to a computer, or from it, a line below its name says which project it is, how far it is and how fast.

## Install and update

- **Install:** click the download button on a grey tile. It starts at once. Rest the pointer on the button to see the command it runs.
- **Update:** "⋯" at the top right of the card, then "Update". An agent at work is not updated.
- **Several at the same time:** yes, without waiting. WorkBuddy and DeepSeek Harness come from npm and share its files, so those two go one after the other. A computer with an older BrainSwat installs one at a time.
- **Progress:** a percentage where the total is known, otherwise the time it has taken. Closing the page, reloading or another window changes nothing; it is still there when you come back.
- **Installed:** the tile becomes a card only after a trial run has passed and the computer has found the program.
- **Not installed:** the reason stands in the tile, with "Try again" beside it. "What the installer said" opens the last lines it printed.

A computer [paired over Tailscale](add-a-machine.md) has a BrainSwat of its own: agents are installed and updated there.

If an agent you installed yourself does not appear, click "Check again" in the "⋯" of its computer.

## Account and quota

The card shows the account, the plan and what is left of the quota. Click the account for the organization, how long the sign-in is valid, and which command said so. An agent paid by use shows its balance.

- An address shows only its first letter and domain, such as `r***@example.com`. The whole address does not leave that computer and is not in any log.
- The account and the plan come only from the vendor's own official command. BrainSwat does not take them from sign-in files and touches no token.
- So far only Claude Code and Codex say which account it is. The others only show "Signed in".
- If the numbers are old, "⋯" → "Read the account and quota again". This calls no model and uses no quota. Claude Code reports its quota only while it works on a task.

## A line for every agent of a kind

At the bottom of a card you can write something for **every agent of that kind**, for example "Keep changes small" for every Codex. Click it and write on the card; Ctrl+Enter saves, Esc cancels.

- Up to 300 characters. It becomes one paragraph without line breaks.
- Every agent of that kind follows it, in every project and on every computer, also when it is the orchestrator.
- It counts from the agent's next task or planning turn on. A task under way is not affected.
- What is meant for one agent only goes into its own settings: click its card on the canvas.
- Empty it and save, and it is as if nothing had been written.

## Office previews

LibreOffice stands below this computer's agents. It [previews Word, Excel and PowerPoint files](preview-files.md#office-documents). An installed one is used by itself; otherwise click the download button.

## Other computers

"Add a computer" takes you through [adding one](add-a-machine.md). If its version differs, "[Upgrade to <version>](upgrade-and-backup.md#workers-on-other-machines)" stands beside its name. Its "⋯" checks it again, checks the network or removes it.

## Next

- [The orchestrator](brain-and-autonomy.md): choose who leads
- [Permission levels](permissions.md): what each agent may do
- [Use other agents](acp-agents.md): OpenCode, DeepSeek Harness and more
