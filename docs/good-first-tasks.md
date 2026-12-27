# Good first tasks

Small tasks for a first pull request, by a person or a coding agent. Each needs one computer and no paid account, and stands on its own. All of them were still open on 27 December 2026.

How to begin: get [from a clone to a passing test](../CONTRIBUTING.md#from-a-clone-to-a-passing-test), then say in an [issue](https://github.com/BrainSwat/brainswat/issues) which task you take, so that nobody else does the same. [architecture.md](architecture.md) says how the parts fit together. The IDs in brackets are those of the [working list](ROADMAP.md).

| Task | Size | You learn |
| --- | --- | --- |
| [1. Say the right names in `--help`](#1-say-the-right-names-in---help) | Small | Where each command begins |
| [2. Webhook messages in two languages](#2-webhook-messages-in-two-languages-f39) | Small | Texts in two languages, the project schema |
| [3. Prepare the project again when its dependencies change](#3-prepare-the-project-again-when-its-dependencies-change-b113) | Medium | How the Worker runs a task |
| [4. A shared git repository for the tests](#4-a-shared-git-repository-for-the-tests-b117) | Medium | How the tests are built |

---

## 1. Say the right names in `--help`

- **Goal**: `--help` still speaks of older names. `bswat serve --help` begins with `usage: serve.py`, the Worker's, the network tool's and the Broker's with `usage: cli.py`, and the planner's MCP server with `usage: mcp_server.py`; the descriptions say "Studio UI", "Multi-Agent" and "Claude Code Mode A". A reader should see the command as it is typed, and the names of the [glossary](en/reference/glossary.md).
- **Done when**:
  - The usage line of every command in `[project.scripts]` of `pyproject.toml` that takes options begins with the name of that command, for example `usage: bswat-worker`. Pass `prog=` to its `ArgumentParser`; `src/ma_core/service.py` shows how. `bswat --help` and `bswat serve --help` both print the help of the server.
  - No description or option text says "Studio UI", "Multi-Agent" or "Mode A".
  - The text the network tool prints about itself is changed in `--help` only; the name inside the certificates it makes (`src/ma_network/acl_and_routing_gen.py`) stays, because existing ones carry it.
  - A case in `tests/test_docs_cli.py` checks the first line of each `--help` and fails without the change.
  - `python -m pytest -p no:cacheprovider -q tests/test_docs_cli.py` passes.
- **Files**: `src/ma_core/serve.py`, `src/ma_worker/cli.py`, `src/ma_broker/cli.py`, `src/ma_network/cli.py`, `src/ma_brain/mcp_server.py`, `src/ma_worker/callback_mcp.py`, `src/ma_worker/env_mcp.py`, `tests/test_docs_cli.py`

---

## 2. Webhook messages in two languages (F39)

- **Goal**: `WebhookNotifier.format_payload()` in `src/ma_broker/notifier.py` currently formats webhook notification bodies with hardcoded Chinese field labels (`- 摘要:` and `- 时间:`), even though the rest of the server uses the bilingual catalog in `src/ma_core/messages.py` (which defaults to English when no language is specified). Move those two labels into `src/ma_core/messages.py` (with both `zh` and `en` entries), add an optional `lang` field (`"en"` or `"zh"`, defaulting to `"en"`) to each webhook entry in `src/ma_core/schemas/project.schema.json` (which sets `additionalProperties: false`), and have `WebhookNotifier.deliver_event()` pass the webhook's `lang` (defaulting to `"en"`) to `WebhookNotifier.format_payload()`. The `telegram` payload does not include those two labels, and the `generic_json` payload must remain unchanged. Because changing the default webhook language from Chinese to English is user-visible, add an entry under `## Next` in `CHANGELOG.md`.
- **Done when**:
  - `src/ma_broker/notifier.py` contains no hardcoded Chinese labels; default formatted messages for Feishu, DingTalk, and WeCom use English labels (`Summary`, `Time`), and `lang: "zh"` renders the Chinese labels via `src/ma_core/messages.py`. `telegram` (which omits those two labels) and `generic_json` payloads remain unchanged.
  - Every new key in `src/ma_core/messages.py` has both Chinese and English strings with matching placeholders.
  - A project configuration with `lang: "zh"` on a `notifications.webhooks` entry passes schema validation against `src/ma_core/schemas/project.schema.json`.
  - A test in `tests/test_broker_brain_and_e2e.py` (or `tests/test_f39_server_messages.py`) goes through `WebhookNotifier.deliver_event()` (not only `format_payload()`) to verify both English (default) and Chinese (`lang: "zh"`) delivered payloads, and would fail if the change were reverted.
  - `CHANGELOG.md` notes the user-visible default language change for webhook notifications.
  - These checks pass:
    ```bash
    python -m pytest -p no:cacheprovider -q tests/test_f39_server_messages.py
    python -m pytest -p no:cacheprovider -q tests/test_broker_brain_and_e2e.py -k webhook
    python -m pytest -p no:cacheprovider -q -m "not slow"
    ```
- **Files**:
  - `src/ma_broker/notifier.py`
  - `src/ma_core/messages.py`
  - `src/ma_core/schemas/project.schema.json`
  - `CHANGELOG.md`
  - `tests/test_f39_server_messages.py`
  - `tests/test_broker_brain_and_e2e.py`
- **Size**: updates two formatting lines, registers one optional schema property, adds two message-catalog entries and a changelog line, and adds focused tests.

---

## 3. Prepare the project again when its dependencies change (B113)

- **Goal**: When a project configures `prepare_commands` (such as `uv sync --locked` or `npm ci`), the Worker runs them once before the executor starts (`src/ma_worker/daemon.py`) and only re-runs them before verification if the initial run was deferred by a merge conflict (`project.pending`). If the executor adds or updates a dependency by editing a manifest or lockfile during the task (or during a fix round), verification still runs in the stale pre-task environment and fails with missing-package errors. Before running verification in `_verify_task()`, inspect the worktree's changed files against a default set of dependency manifests and lockfiles (covering `pyproject.toml`, `uv.lock`, `requirements*.txt`, `poetry.lock`, `package.json`, `package-lock.json`, `pnpm-lock.yaml`, and `yarn.lock`); if any of them changed since the last prepare run, re-run `prepare_commands` before running the verification commands.
- **Not part of this task**: Concurrent tasks for the same project on one Worker share a single prepared environment—do not try to isolate or serialize conflicting lockfiles across concurrent tasks here. Keep the dependency manifest/lockfile list hardcoded in `src/ma_worker/project_prepare.py`; do not add a per-project configuration setting for it.
- **Done when**:
  - A helper in `src/ma_worker/project_prepare.py` detects whether the worktree's changes since the last prepare run touch any of the default dependency manifest/lockfile patterns.
  - `_verify_task()` in `src/ma_worker/daemon.py` re-runs `_prepare_project()` before `harness.run_checks()` when a dependency file changed, and skips re-running prepare when only ordinary source/test files changed.
  - The sentence in `docs/en/guides/verification.md` and `docs/zh/guides/verification.md` that says the environment is not prepared again during a task is corrected.
  - A failed re-prepare surfaces as a failed `prepare: ...` verification result (matching the existing deferred-prepare path) so the executor can fix it in a fix round.
  - Tests in `tests/test_f59_project_prepare.py` cover both cases (manifest edited -> prepare re-runs; normal file edited -> prepare does not re-run) and would fail if the change were reverted.
  - These checks pass:
    ```bash
    python -m pytest -p no:cacheprovider -q tests/test_f59_project_prepare.py
    python -m pytest -p no:cacheprovider -q -m "not slow"
    ```
- **Files**:
  - `src/ma_worker/project_prepare.py`
  - `src/ma_worker/daemon.py`
  - `tests/test_f59_project_prepare.py`
  - `docs/en/guides/verification.md`, `docs/zh/guides/verification.md`
- **Size**: requires tracking worktree file state across execution and fix rounds and testing the Worker daemon path without breaking existing prepare-lock behavior.

---

## 4. A shared git repository for the tests (B117)

- **Goal**: About 80 places in some 40 files under `tests/` create a throwaway git repository from scratch (`git init`, `git config`, `git add`, `git commit`), most of them once per test. Spawning multiple git subprocesses per test adds significant overhead, especially on Windows CI. Add a session-scoped template git repository helper/fixture in `tests/conftest.py` and `tests/helpers.py` that builds a minimal committed repository once per test session (compatible with git 2.25+: no `git init --initial-branch`), copies it into each test's `tmp_path` via `shutil.copytree()`, and migrates a focused group of git-heavy test files (such as `tests/test_baseline_sync.py`, `tests/test_delivery.py`, and `tests/test_f59_project_prepare.py`) to use it.
- **Done when**:
  - `tests/conftest.py` / `tests/helpers.py` provides a reusable helper that copies a session-scoped template git repository into a test's temporary directory so each test gets an isolated repository with no shared mutable state.
  - The migrated test files pass in both serial and parallel (`-n auto`) runs, and leave no files or caches behind in the repository.
  - Your pull request reports before-and-after timings for the migrated test files on your machine.
  - These checks pass:
    ```bash
    python -m pytest -p no:cacheprovider -q tests/test_baseline_sync.py tests/test_delivery.py tests/test_f59_project_prepare.py
    python -m pytest -p no:cacheprovider -q -m "not slow" -n auto
    ```
- **Files**:
  - `tests/conftest.py`
  - `tests/helpers.py`
  - `tests/test_baseline_sync.py`
  - `tests/test_delivery.py`
  - `tests/test_f59_project_prepare.py`
- **Size**: touches shared test fixtures and multiple test modules, and requires confirming isolation under `pytest-xdist` (`-n auto`) and git 2.25 compatibility.
