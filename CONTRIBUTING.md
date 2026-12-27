# Contributing to BrainSwat

For anyone who wants to change BrainSwat: a person, or a coding agent that a person pointed here. English and Chinese are both fine, in issues, pull requests and comments.

**Welcome without asking:** corrections, better words in the documentation, a test for something that is not covered, and [the good first tasks](docs/good-first-tasks.md), which need no paid account. Just as useful is a report from a computer we do not have: the [roadmap](docs/en/roadmap.md#before-the-first-full-release) lists what nobody has tried yet, macOS first of all.

**Please open an issue first** for a new feature, a new dependency, a change to the messages between the parts (`src/ma_core/schemas/`) or to sign-in and permissions. The roadmap also says [what we do not plan](docs/en/roadmap.md#what-we-do-not-plan).

Everybody here keeps to the [code of conduct](CODE_OF_CONDUCT.md).

## From a clone to a passing test

You need [git](https://git-scm.com/downloads) 2.25 or later and [uv](https://docs.astral.sh/uv/getting-started/installation/), which fetches Python 3.12 if you do not have it. The lines are the same in a Linux or macOS terminal and in PowerShell:

```bash
git clone https://github.com/BrainSwat/brainswat.git
cd brainswat
uv venv --python 3.12
uv pip install -e ".[dev]"
uv run --no-sync python -m pytest -p no:cacheprovider -q tests/test_core_and_network.py
```

The last line ends with about 20 passed tests after a few seconds. Now see BrainSwat work, without an account and without a model: two example agents do three small tasks, and one of them fails its check first.

```bash
uv run --no-sync bswat demo --no-browser --exit-when-done
```

Without the two options it stays open and shows its page, which needs the built workbench (see below).

**Your own Python instead of uv** works too, from version 3.12 on:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
```

On Windows that is `py -3.12 -m venv .venv` and `.venv\Scripts\Activate.ps1`. PowerShell refuses to run such a script by default; `Set-ExecutionPolicy -Scope Process RemoteSigned` allows it for that window.

**Which way was tried.** The lines with uv were run in a fresh clone in December 2026, on Linux (WSL2) and on Windows 10 in PowerShell. Nobody has tried them on macOS yet, nor the lines with your own Python. CI runs the fast tests on Linux and Windows for every pull request, and builds the workbench on Linux.

**Working on the web interface** also needs Node.js 20.19 or later, or 22.12 or later. A clone does not contain the built workbench, so BrainSwat shows the classic view until you build it:

```bash
cd app
npm ci
npm run build
```

`npm run dev` shows your changes at once. It talks to a server that already runs, `http://127.0.0.1:8443` unless you set `BSWAT_URL`. Start one with a data directory outside the clone:

```bash
uv run --no-sync bswat serve --port 8443 --data-dir ~/bswat-dev
```

## The words used here

These are enough to read this page. The rest is in the [glossary](docs/en/reference/glossary.md), and [docs/architecture.md](docs/architecture.md) explains in ten minutes how the parts work together.

- **Broker**: the central server. It schedules tasks, stores all runtime state in SQLite, and hosts the Git gateway and the web interface.
- **Worker**: the daemon on each machine (a *node*) that claims tasks, prepares a git worktree for each one, runs verification and pushes the task branch.
- **Executor**: an agent CLI (Codex, AGY, Claude Code, a custom command, or the built-in mock) in the role of doing a task inside that worktree.
- **Harness**: the part of the Worker that runs a task's verification commands itself and records their real exit codes.
- **Brain**: an agent in the role of planning a run, dispatching its tasks and reviewing the results. It talks to the Broker over MCP. The interface calls it the **orchestrator**, and a run a **batch**.
- **Workbench**: the web interface everyone starts with (`app/`, served at `/app/`). **Studio**, or the classic view, is the older one (`src/ma_studio/static/`, served at `/index.html`). The person using either is the **operator**.

## Running the tests

The commands are written for an activated environment. Without one, put `uv run --no-sync` in front. Set this once in your terminal, so that Python leaves no `__pycache__` folders behind:

```bash
export PYTHONDONTWRITEBYTECODE=1        # PowerShell: $env:PYTHONDONTWRITEBYTECODE = "1"
```

| When | Command |
| --- | --- |
| While you work: the file that concerns your change | `python -m pytest -p no:cacheprovider -q tests/test_docs_links.py` |
| Before you open a pull request: everything but the slow tests, in parallel | `python -m pytest -p no:cacheprovider -q -m "not slow" -n auto` |
| After a change to scheduling, git or the Worker: everything | `python -m pytest -p no:cacheprovider -q -n auto` |
| Any change in `app/`; only the build checks the types | `npm test` and `npm run build`, in `app/` |
| Only documentation | `git diff --check` and `python -m pytest -p no:cacheprovider -q tests/test_docs_links.py tests/test_docs_cli.py` |

Some tests make commits: git has to know a name and an e-mail address (`git config --global user.name` and `user.email`).

- **A test run leaves the clone as it found it.** That is what the variable and `-p no:cacheprovider` are for.
- **`slow`** marks a test that boots a real server or drives a whole batch. It is about time, not importance: all tests must pass. Tests in `tests/test_invariants.py` never carry it.
- **`timing`** marks a test that passes only when a real process answers within a time limit. They are skipped unless `MA_TEST_TIMING=1` is set, as CI does. Prefer a test that does not depend on time.
- **Skipped by default** are also checks for the other operating system, and tests that need Node.js or a real agent.
- **The smoke test**, `tests/test_serve_process_smoke.py`, starts the real server and sends tasks through the whole loop, free of charge. `MA_SMOKE_EXECUTOR=codex` (or `agy`) uses that real agent instead **and spends your quota**; nobody expects that for an ordinary pull request.

## Tests for your change

The rule the project applies to its own agents applies to contributors too:

- Cover each behaviour you changed with **one test that would fail if your change were reverted**. Check that it does: a test that passes with and without your change proves nothing.
- Prefer adding a case to an existing test file over creating a new file.
- Do not stack several tests on the same behaviour. Test an error or edge case only where your change handles one.
- If you change scheduler behaviour (anything under `src/ma_broker/scheduling/`), extend `tests/test_invariants.py` instead of relying on the end-to-end tests. Shared fixtures such as `sample_project_cfg`, `sample_task` and `make_report` are in `tests/helpers.py`.
- Never delete, skip or weaken an existing test, hard-code an expected value, or special-case the test environment to get a pass. If a test is wrong, say so in the pull request and fix it for the stated reason.

## The seven invariants

These come from [docs/01 §4](docs/01-architecture-overview.md) (Chinese). No change may break them, and `tests/test_invariants.py` guards them.

1. **The Broker's SQLite database is the single source of runtime truth.** Task states, retry counts, lease ownership and circuit-breaker counters live there and nowhere else. A repository's `.collab/` directory holds documents for people and agents only.
2. **An executor's own report never counts.** Acceptance depends only on verification commands that the Worker's Harness runs itself as subprocesses in the task's worktree, with their real exit codes recorded. An agent saying "tests pass" has no effect.
3. **Nothing automated writes or force-pushes `main` or `master`.** Automatic merges, rebases and rollbacks touch only the integration branch (`agent/integration` by default) and `agent/*` task branches. The Git gateway enforces this on the server side, so it holds even against a misbehaving client.
4. **Control-plane payloads carry summaries, paths and commit SHAs, never full code or full logs.** Code travels through git and long logs are stored as artifact files. This protects the Brain's context window.
5. **Dispatch and reports are idempotent** on `task_id + attempt_no + idempotency_key`, so that a reconnect, a Worker restart or a repeated wake-up cannot create a second branch, submit a report twice or merge the same commit twice.
6. **Work is leased and heartbeated.** A Worker holds a task only for a limited lease that it must keep renewing. When a machine goes offline or to sleep, or an executor hangs, the lease expires and the Broker reclaims the task.
7. **Every task and every run is bounded** by retry, timeout, consecutive-failure, total-attempt and duration limits. Hitting any bound opens the circuit breaker: the run pauses safely and a person is notified.

## Repository map

| Path | Contents |
| --- | --- |
| `src/ma_core/` | Config, secret resolution, HMAC signing, schema validation, audit log. `serve.py` is the `bswat serve` entry point; its routes are in `serve_routes/` |
| `src/ma_core/schemas/` | The JSON Schemas. These are the wire contracts between Broker, Worker and Brain: change them deliberately and say so in the pull request |
| `src/ma_broker/` | The Broker: SQLite storage, HTTP routes in `routes/`, and the scheduler, composed from one mixin per concern in `scheduling/` |
| `src/ma_brain/` | The MCP server a Brain uses (`ma-broker`) and the policy that keeps its tool results compact |
| `src/ma_worker/` | Worker daemon, `harness.py` (verification), one adapter per executor in `adapters/`. `templates/` holds the role prompts for the agents the product drives; they are not instructions for working on this repository |
| `src/ma_git/` | Git Smart HTTP gateway with the ref-write policy, worktree manager, integration merger, delivery to outside repositories, projects made of several sources |
| `src/ma_network/` | Tailscale split-tunnel checks and ACL generator |
| `src/ma_studio/` | The canvas on the server: models, the compilers that turn it into a policy and into instructions for agents, setting up a team. `static/` is the classic view (Studio) |
| `app/` | The workbench: React, TypeScript, Vite. Its tests are beside the source. The build goes to `src/ma_studio/static/app/`, which is not checked in |
| `desktop/` | The window program of the Windows and macOS applications (Rust, Tauri). Its decisions are made in `src/ma_core/desktop.py` |
| `packaging/` | Builds the Windows installer and the macOS disk image |
| `configs/` | Example configuration files |
| `tests/` | The Python tests; those of the canvas and the classic view are in `tests/studio/` |

The Python packages keep the older `ma_` prefix, the MCP server is still named `ma-broker`, and the old `ma*` commands remain as aliases of `bswat*`.

## Things that will trip you up

- **Git 2.25 is the floor.** Runtime code must work with it: no `git init --initial-branch` (2.28+), no `zdiff3` conflict style (2.35+), no `git switch` or `git restore`. To use something newer when it is available, gate it on `ma_git.git_http_gateway.git_version()`, which returns `(major, minor)`; that module shows the pattern.
- **Windows and POSIX both matter.** Workers run on Windows, and CI runs the tests on Ubuntu and Windows. Keep Windows-only code (`pywin32`, Job Objects, short worktree paths) behind platform checks, and do not assume a POSIX shell in code or tests without a skip condition for the other platform.
- **Runtime code must never read from the source checkout.** Users install a wheel, so there is no checkout. Anything read at runtime ships as package data.
- **A new non-`.py` runtime file must be listed as package data** under `[tool.setuptools.package-data]` in `pyproject.toml`. An editable install hides this mistake because it reads your checkout; CI's install-smoke job, which tests the built wheel, is what catches it.
- **The workbench's build is not checked in but is part of the wheel**, so run `npm ci && npm run build` in `app/` before `uv build --wheel`. While you work on it, `BSWAT_URL=http://127.0.0.1:8443 npm run dev` runs it against a server that is already up. Text is written in both languages where it is used: `T("中文", "English")`.
- **A new script of the classic view must be added to `src/ma_studio/static/index.html`.** That client is plain classic scripts in `static/js/` that share one global scope and load in the order listed there, with `bootstrap.js` last. There is no bundler.
- **Do not add authentication exemptions.** The routes the web interfaces use (`/api/live/*` and others) can dispatch tasks whose verification commands run on Workers, so the `bswat serve` middleware gates them through `ma_core/operator_auth.py`. A new route is covered automatically. The only paths outside that gate are the health check and the Broker's own prefixes (Worker, Brain, dashboard and Git), which authenticate themselves; do not add to them.
- **MCP tool descriptions stay static:** no names, counts or times. They are part of the Brain's cached prompt prefix, and a description that changes between calls defeats the cache. `tests/test_token_efficiency.py` checks this.

## Pull requests

Branch from `main`, and never commit to `main` directly. Keep one pull request to one purpose; an unrelated refactor or reformatting belongs in its own pull request.

The form asks for three things:

- **What changed and why**, in a few sentences.
- **How you checked it**: the commands you ran, on which system, and the last line of each. Say plainly what you could not run.
- **What people who use BrainSwat will notice.** If they see something different, the page that describes it changes in the same pull request; see [Documentation](#documentation).

CI then runs the fast tests on Linux and Windows. The maintainer reads the change and may ask for something different. One person looks after BrainSwat, so it can take a few days.

**Commit messages.** The history uses a short subject line in plain English that says what the change does, often starting with the area or file it concerns and a colon, for example `README: note the push to origin, narrow the network and status claims` or `CI: 30-minute limit for the test jobs, git identity in the install smoke`. Conventional Commits prefixes (`feat:`, `fix:`) are not used. Add a body when the reason is not obvious from the subject.

## For coding agents

Everything above applies to you unchanged. In addition:

- **Report only what you ran.** List the commands you actually executed and their real exit codes. If you could not run a check (no network, no Windows machine, no Node.js), say that instead of describing the expected result.
- **Do not weaken, skip or delete tests to get a green run**, and do not hard-code expected values. A failing test is information for the person reviewing your change.
- **Stay within the task you were given.** Do not refactor, reformat or "clean up" code the task does not concern, and do not switch branches or push unless asked to.
- **When you are blocked, say so.** If the task conflicts with the code, an invariant or this page, stop and describe the conflict with concrete options instead of guessing.
- **Do not spend money without being asked.** The real-CLI smoke test and anything else that calls a paid model is run only when the person you work for asks for it.

This file is the common source of rules for every agent. `CLAUDE.md`, where present, holds one maintainer's machine-specific notes; where it and this file differ on a general rule, follow this file. There is no `AGENTS.md` or `GEMINI.md` in the root on purpose: BrainSwat hands instructions to its own agents through files of those names. If your tool looks for one of them, read this file instead.

## Documentation

[docs/README.md](docs/README.md) is the index. `docs/en/` and `docs/zh/` have the same files and say the same. If you cannot write one of the two languages, say so in the pull request and we add it.

- Write short sentences and plain words, use the names of the [glossary](docs/en/reference/glossary.md), and quote buttons exactly as they are on the page.
- Say only what is true today, and say what has not been tried.
- A guide begins with what the reader gets and needs, and ends with where to go next. A new page goes into both indexes.
- `tests/test_docs_links.py` finds dead links and pages missing from the index. `tests/test_docs_cli.py` compares [Commands and options](docs/en/reference/cli.md) with what `--help` says.
- If your change makes something in [docs/architecture.md](docs/architecture.md) false, correct it there.
- The [feature book](docs/en/reference/features.md) has a fixed ID for every feature. Change it only on purpose.

The numbered files directly under `docs/` are working papers in Chinese. 01 to 07 are the early design, kept as background; [09-concepts.md](docs/09-concepts.md) decides how things are called. Nobody needs Chinese to contribute.

## Questions, security and licence

Where to ask is in [SUPPORT.md](.github/SUPPORT.md). Report a security problem privately, as [SECURITY.md](SECURITY.md) describes.

BrainSwat is licensed under [Apache-2.0](LICENSE). Under section 5 of that licence, a contribution you intentionally submit for inclusion is under the same licence unless you explicitly state otherwise. No separate contributor agreement is asked for today.
