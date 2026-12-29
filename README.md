<p align="center">
  <img src="https://brainswat.github.io/brainswat/assets/logo.svg" width="88" height="88" alt="BrainSwat" />
</p>

<h1 align="center">BrainSwat</h1>

<p align="center"><strong>Your AI engineering team, on one canvas.</strong></p>

<p align="center">Give one goal. Claude Code, Codex and your other agents split the work, and your tests decide what passes.</p>

<p align="center">
  <a href="https://github.com/BrainSwat/brainswat/actions/workflows/ci.yml"><img src="https://github.com/BrainSwat/brainswat/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <a href="https://github.com/BrainSwat/brainswat/releases"><img src="https://img.shields.io/github/v/release/BrainSwat/brainswat?include_prereleases&label=release&labelColor=333333&color=FF6B00" alt="Latest release" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-666666?labelColor=333333" alt="Apache-2.0 license" /></a>
  <img src="https://img.shields.io/badge/runs%20on-Linux%20%7C%20WSL%20%7C%20Windows-666666?labelColor=333333" alt="Runs on Linux, WSL and Windows" />
</p>

<p align="center">
  <a href="docs/en/quickstart.md"><strong>Quick start</strong></a> ·
  <a href="docs/en/faq.md">FAQ</a> ·
  <a href="docs/README.md">Docs</a> ·
  <a href="CHANGELOG.md">Changelog</a> ·
  <a href="README.zh.md">中文</a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/quickstart-en/workbench-dark.png" />
    <img src="docs/assets/quickstart-en/workbench.png" width="100%" alt="The BrainSwat workbench: a goal split into four tasks. One is merged, one waits for your approval, one is at work and one waits for the others" />
  </picture>
  <br /><sub>The workbench with a goal split into four tasks. The agents in this picture are scripted examples.</sub>
</p>

BrainSwat is for developers who already use a coding agent and want several to work on one goal. It runs Claude Code, Codex, Antigravity and others with your own accounts, on your own computers. One agent, the orchestrator, splits the goal into tasks, hands them out and reviews the results. Your project's own checks decide what passes, and your branch changes only when you deliver.

> [!NOTE]
> Public beta. It is developed and used every day on WSL. Running directly on Windows is newer, and no person has used it on macOS yet: see [what was tried where](#systems).

## Install

**Windows 10 or 11:** download `BrainSwat-<version>-setup.exe` from the [Releases page](https://github.com/BrainSwat/brainswat/releases) and double-click it. You need no terminal, Python, Git or administrator rights. If your agents and your code are in WSL, it [can run there](docs/en/guides/windows-app.md#run-it-in-wsl). The installer is not signed, so Windows may warn you: [what to do then](docs/en/guides/windows-app.md#install).

**macOS 14 or later:** download `BrainSwat-<version>-macos-arm64.dmg` for Apple silicon or `-macos-x86_64.dmg` for Intel from the same page. This one is early, and no person has used it yet. macOS stops it the first time, because it is not signed with Apple: [how to open it](docs/en/guides/macos-app.md#opening-it-the-first-time).

**Linux**, or WSL without the Windows program, with git 2.25 or later:

```bash
curl -fsSL https://raw.githubusercontent.com/BrainSwat/brainswat/main/install.sh | bash
```

If the terminal does not find `bswat` afterwards, do what the last lines of the script say and open a new terminal. Then start it:

```bash
bswat service install --port 8443 --data-dir ~/ma-data
```

and open <http://127.0.0.1:8443>.

You need an account for one agent. It does not have to be installed yet: BrainSwat helps you with that and with signing in. The [quick start](docs/en/quickstart.md) goes on from here to the first delivery.

## What happens

You can watch it without any account: click "See an example first", or run `bswat demo`. Two example agents work on a small project. What they say and write was prepared; the tasks, the checks and the merges are real. Shortened, it prints:

```console
$ bswat demo
...
[3/5] The planner made 3 tasks: Lose no cent; Add a tip; Use it from the command line.
      Add a tip: passed (... exit code 0), merged as 243fe3fa3d0b.
      Lose no cent: failed the check 1 time, was sent back and then passed (... exit code 0), merged as 27e8fbcdd4cc.
      Use it from the command line: passed (... exit code 0), merged as 036d363adbd7.
[4/5] The batch is COMPLETED: 3 of 3 tasks merged.
```

1. **The goal** was "Split a bill to the cent, with a tip, from the command line". The orchestrator made three tasks of it. Two could start at once; the third had to wait for them.
2. **Each agent had its own copy** of the code. One made a mistake when a bill does not divide evenly. The project's tests found it, and the agent got their output and tried again.
3. **`main` has not moved.** The accepted work waits on a branch of BrainSwat's own until you click "Deliver".

With your own project it is the same: open it, say what you want, look at the changes that wait for you, deliver.

## Is it for you?

| A good fit | Better without it |
| --- | --- |
| Goals that split into several parts | One small change: your agent alone is quicker |
| You use agents of several vendors and carry text between their windows | You want to steer every edit as it happens |
| Tests, a build or a linter can tell whether the work is right | Code you do not trust: this is not a sandbox |
| You have more than one computer, or want to go on from your phone | A shared server for a team: there is one user and no accounts |

The orchestrator's planning and reviewing uses quota as well. More answers are in [Questions people ask](docs/en/faq.md).

## What it does

- **[Plans and reviews.](docs/en/guides/brain-and-autonomy.md)** You choose how much the orchestrator decides: ask you first, ask only when there is a risk, or decide by itself.
- **[Checks by itself.](docs/en/guides/verification.md)** BrainSwat runs your check commands and looks at the exit code. An agent saying "the tests pass" does not count.
- **[Delivers when you say so.](docs/en/quickstart.md#6-deliver)** Into your branch, as a pull request, to a new branch, or back into a plain folder.
- **[Limits each agent.](docs/en/guides/permissions.md)** From read only to no limits. You are told where a limit cannot be guaranteed.
- **[Uses all your computers.](docs/en/guides/add-a-machine.md)** Agents on Windows, WSL and Linux can work on one project.
- **[Watches the quota.](docs/en/guides/computers.md#account-and-quota)** Each agent's card shows what is left, and tasks are handed out with that in mind.

The [feature book](docs/en/reference/features.md) has the full list.

## Agents

| Agent | Can orchestrate | Can carry out tasks |
| --- | --- | --- |
| Claude Code | Yes | Yes |
| Codex | Yes | Yes |
| Antigravity (AGY) | Yes; it reads the changes but runs no commands | Yes |
| DeepSeek Harness | Yes | Yes ([what was tried so far](docs/en/guides/acp-agents.md#deepseek-harness)) |
| OpenCode, WorkBuddy and [others](docs/en/guides/acp-agents.md) | No | Yes |

BrainSwat runs each vendor's official command line with your own account. It stores none of their sign-ins and collects no telemetry. [Privacy and data](docs/en/guides/privacy-and-data.md) says what is sent where.

**Agents and check commands run on your computer with your user's rights,** and the permission levels are not a full sandbox. Read [Security](SECURITY.md) and [Accounts and vendor terms](docs/en/guides/brain-and-autonomy.md#accounts-and-vendor-terms) before you use it on projects that matter.

## Systems

| System | What was tried |
| --- | --- |
| WSL | Everything is developed and used here every day |
| Linux | The same program as on WSL. The tests also pass on GitHub's Ubuntu computers; we have not gone through it by hand on a computer without WSL |
| Windows 10 | The installer, and whole batches with Antigravity and OpenCode |
| Windows 11 | The maintainer's own work since 0.6.0b3: goals done by Codex and Antigravity and delivered as pull requests. Claude Code has not done a task directly on Windows yet |
| macOS | No person has used it yet. The [application](docs/en/guides/macos-app.md) for Intel ran by itself on one of GitHub's Macs and took the example to its delivery; the one for Apple silicon is built from the same code but has never been started |
| Two computers | The maintainer's own work since 0.6.0b3: agents on Windows and in WSL do one project together |
| Phone | Tried in a browser of a phone's size, not on a real phone |

## Documentation

**[All pages, by what you want to do](docs/README.md)**

- [Quick start](docs/en/quickstart.md): from installing to the first delivery
- [Concepts](docs/en/concepts.md): how the parts work together, in five minutes
- [Troubleshooting](docs/en/guides/troubleshooting.md): what you see and what to do
- [Commands and options](docs/en/reference/cli.md)
- [Changelog](CHANGELOG.md) and [roadmap](docs/en/roadmap.md)

## Help and contributing

If something goes wrong or is hard to understand, [tell us](.github/SUPPORT.md): "Settings" → "Report a problem" in BrainSwat, or an [issue](https://github.com/BrainSwat/brainswat/issues/new/choose). Questions and ideas are welcome in [Discussions](https://github.com/BrainSwat/brainswat/discussions). Code, corrections and reports from systems we do not have are welcome: [CONTRIBUTING.md](CONTRIBUTING.md) takes you from a clone to a passing test in five lines, and [Architecture](docs/architecture.md) explains how it works.

## Licence

[Apache-2.0](LICENSE). Studio bundles the [Geist](https://github.com/vercel/geist-font) fonts v1.9.2 (SIL Open Font License 1.1, [text](src/ma_studio/static/fonts/OFL.txt)) and [qrcode-generator](src/ma_studio/static/js/vendor-qrcode.js) by Kazuhiko Arase (MIT). The workbench also bundles [Noto Sans SC](https://github.com/notofonts/noto-cjk) (SIL Open Font License 1.1) and the packages listed with their licences in `assets/licenses.txt` of its build.
