# Privacy and data

English · [中文](../../zh/guides/privacy-and-data.md)

BrainSwat has no account of its own and collects nothing: no usage statistics, no crash reports. Your projects and tasks are stored on the computer it runs on. **Your code does leave that computer through the agents:** each one sends code and prompts to its own vendor.

## What is sent, and to whom

**While agents work**

| To | What | When |
| --- | --- | --- |
| The vendor of each agent (OpenAI, Anthropic, Google and so on) | Your messages, the pictures and files you show the orchestrator, the task and the code the agent reads | Whenever it works, plans or answers. It runs under your account, and [that vendor's terms](brain-and-autonomy.md#accounts-and-vendor-terms) apply |
| The provider of OpenCode's free models | The same | Only if you add OpenCode; you are asked first |
| Another provider set in Claude Code, such as DeepSeek | The same. BrainSwat itself also asks it for its list of models, and DeepSeek for your balance, with the key you set there | When it is set up |

An agent, or a command it runs, can reach other addresses too, unless its [permission level](permissions.md) keeps it off the network. What an agent's program reports to its vendor is up to that program.

**When you connect something**

| To | What | When |
| --- | --- | --- |
| GitHub or another Git host | The results you deliver, and the title and text of the pull request | When you open, sync or deliver a project from there, or add a skill from there. Also by itself, if you set the project to open pull requests or a scheduled run to sync first |
| Your other computers | The code and the tasks they work on, and the skills you ticked for their agents | After you [paired or joined them](add-a-machine.md). Each of them can fetch the code of every project here, so add only your own |
| A phone you added | What the page shows: conversations, tasks, changes and files, over your own Tailscale | When you open the page on it |
| Tailscale | Its program talks to Tailscale's own servers | When you use it |
| The chat service for messages to your phone | Project names, titles of tasks and batches, names of agents. Never code, file contents or error texts | When something waits for you, a batch finishes or the orchestrator stops |

**Updates and downloads**

| To | When |
| --- | --- |
| `api.github.com` | BrainSwat asks for a new version one minute after it starts and then once a day. It only reads the public list of releases. [You can switch this off](upgrade-and-backup.md#when-a-new-version-is-out) |
| `github.com` | You install or update BrainSwat |
| `astral.sh` and Python package sources | You run the install command, or the Windows program installs or updates itself in WSL because you chose to run it there |
| `nodejs.org`, npm and the agents' own sites | You click "Install" or "Update" for an agent |
| `pkgs.tailscale.com`, or LibreOffice's site and your system's package sources | You install these from the page |

These requests carry nothing about your projects. As with any download, the other side sees your internet address.

The workbench loads nothing from other sites. The exception is the [preview of a web page](preview-files.md#web-pages) that you allow to go online.

## Where it is stored

Everything is in the data directory:

- **From the command line:** the folder you gave with `--data-dir`, in the quick start `~/ma-data`.
- **Windows program:** `%LOCALAPPDATA%\BrainSwat\app\data`; when it [runs in WSL](windows-app.md#run-it-in-wsl), `~/.local/share/brainswat-app/data` inside WSL.

| In there | What it holds | How long |
| --- | --- | --- |
| `broker.db`, `studio_state.json` | Projects, conversations, tasks, results and what the orchestrator remembers; the canvases | Until you delete the project |
| `attachments` | Pictures and files you added in conversations | Until you delete the project, also after archiving; what you added and did not send is deleted after a day |
| `repos`, `clones`, `artifacts` | BrainSwat's own copy of each project's code, and what the tasks produced | Until you delete the project |
| `skills` | The skills you added | Until you remove them |
| `removed_skills` | Skills you uninstalled from this computer, as they were | Until you put them back or delete that folder yourself |
| `local_worker` | The agents' work copies | A finished one is removed after about 24 hours; a copy of the repository stays. Pictures and files the orchestrator looked at go after a week without use |
| `local_imports` | Copies of the plain folders you opened | They stay |
| `joined` | Code and tasks of computers this one works for | Until it leaves them |
| `logs` | The server's log, and a record of events by project | They stay |
| `backups` | The database as it was before an update | The last three |
| `secrets` | Tokens, see below | Until you disconnect the service |

The agents also keep their own histories and sign-ins in their own folders. BrainSwat does not manage those.

## Looking for servers and containers

When you open "Connections", or "Environments" under "Add", BrainSwat looks at the computer it runs on: the names and addresses of the servers in the SSH configuration, the WSL distributions there are, and the Docker containers that run. It reads no key and contacts no server, and what it sees is neither stored nor sent anywhere. Only when you click "Connect" are the name and address of that one saved, in the canvas file.

## Commands on servers and containers

When an agent runs commands on a [server or container](environments.md) with BrainSwat's environment tool:

| Stored on | What | How long |
| --- | --- | --- |
| The computer the agent runs on | The command, its exit code, how long it took and its error message; for transfers the paths and counts | 20 MB in all, the oldest go first |
| The computer that runs BrainSwat, in the database | The environment, the task, the agent and the few words it wrote; when it began and ended; how it ended and its exit code; how many files were moved | The last 30 for each environment, at most 30 days. Failures still on the card come on top, at most 100 |

- The command itself is fetched from that computer when you open it on the page. The server does not store it.
- When another computer connects to the environment, the command passes through the server and is removed from the database once it has ended.
- Passwords and tokens are hidden, but only common ways of writing them are recognised.
- What a command printed is not stored. It is given to the agent, though, and so reaches its vendor.
- **BrainSwat sees only commands that go through the environment tool.** It does not know what an agent runs through an `ssh` of its own, or what you run in a terminal.

## Tokens and sign-ins

- Your sign-ins to the agents stay with the agents. BrainSwat does not store them. It only keeps what "[Computers](computers.md#account-and-quota)" shows: the masked address (`r***@example.com`), the plan, the organization's name, how long the sign-in is valid, and the quota.
- The GitHub login, tokens for Git hosts and the address for phone messages are files in `secrets`. They are not in the database, and the page does not show them again.
- Of a phone you added, the database holds its name, its Tailscale ID, when it was added and last used, and a hash of its credential, never the credential.
- The credentials BrainSwat issues to your other computers are in the database, so they are in its backups too.
- **None of this is encrypted.** The files in `secrets` can be read only by your user account. Treat a copy of the data directory like a password.

## The diagnostics file

"Report a problem" → "Download diagnostics" makes a file on your computer. **It is sent only if you send it.** It holds:

- the versions of BrainSwat, the system, Python and the agents, and whether the agents are ready
- the last 30 failed attempts: task ID, status, exit codes and times
- the end of the server's log

It has no task titles, instructions, code, changes, check output or account details. Known tokens and e-mail addresses are masked. The log can still contain paths, computer names and project IDs, so look through it first.

"Open on GitHub" opens a form there, with your text, the version, the system, the agents on each computer and recent errors filled in; you can read and change them before you click. Nothing is sent until you submit the form there, and what you submit is public.

## Delete everything

**One project:** archive it, then [delete it](workbench.md#archive-or-delete-a-project). That page says what stays.

**All of BrainSwat:**

1. Deliver what you want to keep. Work that was not delivered is lost.
2. Disconnect GitHub under "Connections". To take back the authorisation as well, use "Revoke the authorisation on GitHub" there first.
3. Remove the program:
   - **Windows program:** uninstall it under Settings → Apps and choose to delete your data too; if it ran in WSL, you are asked separately about the data there.
   - **From the command line:** run `bswat service uninstall` and delete the data directory. Then remove the program itself: `uv tool uninstall brainswat` on Linux, WSL and macOS; on Windows delete the folder `C:\bswat`.
4. If other computers worked for this one: one that was paired deletes its copies when it leaves or notices that it was removed. On one that joined with a command, delete the Worker's folder yourself: `C:\ma\` on Windows, `~/.ma/` elsewhere.

Your own project folders and remote repositories stay. So does what the agents' vendors have received; ask them about it. Copies you made yourself, such as a [full backup](upgrade-and-backup.md#backups), are yours to delete.

## Next

- [Permission levels](permissions.md): what an agent may do on your computer
- [Security](../../../SECURITY.md): what BrainSwat protects, and how to report a hole
