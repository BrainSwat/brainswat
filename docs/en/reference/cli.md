# Commands and options

English · [中文](../../zh/reference/cli.md)

The Windows program needs none of this. The commands come with an [installation from the command line](../quickstart.md#1-install). Each one also explains itself with `--help`.

| Command | What it does |
| --- | --- |
| [`bswat serve`](#bswat-serve) | Runs BrainSwat in this terminal |
| [`bswat service`](#bswat-service) | Runs it in the background, and starts it again when you sign in |
| [`bswat login`](#bswat-login) | Prints the link that signs a browser in |
| [`bswat demo`](#bswat-demo) | Shows a small batch from start to end, without an account |
| [`bswat diagnostics`](#bswat-diagnostics) | Writes a file for a problem report |
| [`bswat-worker`](#bswat-worker) | Lets this computer work for a BrainSwat on another one |
| [`bswat-doctor`](#bswat-doctor) | Checks Tailscale's settings, writes access rules and certificates |
| [`bswat-broker`, `bswat-mcp`, `bswat-worker-callback`](#commands-you-rarely-need) | Parts that BrainSwat starts by itself |

`bswat` alone does the same as `bswat serve`. `bswat --version` prints the version.

## bswat serve

```bash
bswat serve --port 8443 --data-dir ~/ma-data
```

Runs the server, the pages and the Worker of this computer until you press Ctrl+C.

| Option | Meaning |
| --- | --- |
| `--data-dir` | Folder for everything BrainSwat stores. Default: `~/.ma/broker`. Give the same folder every time, or you will open an empty BrainSwat |
| `--port` | Default: 8443 |
| `--network-mode` | Who can reach it: `local` (default), only this computer; `lan`, `tailscale` or `public_https`, other devices, with a sign-in. See [Use it from your phone or from elsewhere](../guides/remote-access.md#open-it-by-address) |
| `--host` | Address it listens on. Default: `127.0.0.1` in `local` mode, otherwise all addresses of this computer |
| `--public-url` | Address other devices use, when it differs from the one it listens on |
| `--no-local-worker` | This computer does no tasks itself |
| `--no-mock` | Leaves out the built-in stand-in agent |
| `--demo` | Registers the example project of the package when there is no project |
| `--config` | A [settings file](#settings-files) |
| `--version` | Prints the version |
| `--clean-slate` | No effect; only accepted because older start commands used it |

## bswat service

```bash
bswat service install --port 8443 --data-dir ~/ma-data
```

| Action | What it does |
| --- | --- |
| `install` | Installs the background service and starts it. Takes every option of `bswat serve`; run it again to change them |
| `status` | Shows whether it runs |
| `stop`, `start`, `restart` | Stops it, starts it, or both |
| `uninstall` | Stops and removes it. The data stays |

`--name` chooses the name, `bswat` by default. Use it to run a second BrainSwat with its own port and data directory.

It works on Linux and WSL (as a systemd user service) and on Windows. On macOS, use `bswat serve` in a terminal you keep open. More in [Running in the background](../guides/upgrade-and-backup.md#running-in-the-background).

## bswat login

Prints a link and a token. Open the link in the browser that should be signed in, or paste the token on the sign-in page. In `local` mode no sign-in is needed, and it says so.

It finds a server installed with `bswat service install` by itself; `--name` names another one. For a server started by hand, give the options it was started with: `bswat login --data-dir ~/ma-data --port 8443`.

## bswat demo

Opens the [example project](../quickstart.md#without-an-account) in the workbench, tells each step in the terminal, and removes everything when you press Ctrl+C.

| Option | Meaning |
| --- | --- |
| `--keep` | Keeps the temporary directory |
| `--data-dir` | Uses this directory instead. It is never removed |
| `--port` | Default: a free one |
| `--no-browser` | Does not open the browser |
| `--exit-when-done` | Stops when the batch is done |
| `--verbose` | Prints what the server says too, instead of writing it to `demo-server.log` |

## bswat diagnostics

```bash
bswat diagnostics --data-dir ~/ma-data
```

Writes the [diagnostics file](../guides/troubleshooting.md#report-a-problem) into the current folder; `--out` names another file. `--data-dir` is the server's (default: `~/.ma/broker`). Nothing is sent.

## bswat-worker

Run it on a computer that should [work for a BrainSwat elsewhere](../guides/add-a-machine.md). The workbench gives you the whole command for the first time. After that `bswat-worker` alone is enough: it remembers where it belongs.

| Option | Meaning |
| --- | --- |
| `--join` | The one-time code from "Create the join command" |
| `--broker-url` | Address of that BrainSwat; needed with `--join` |
| `--node-id` | Name of this computer. Default: its own name |
| `--local-root` | Folder for the work copies. Default: `C:\ma` on Windows, `~/.ma` elsewhere |
| `--network-mode` | How it reaches the server, with the same values as above. With `tailscale` it checks Tailscale's settings first |
| `--allow-loopback-dev` | Leaves that check out, for trials on one computer |
| `--no-mock` | Does not offer the built-in stand-in agent |
| `--once` | Does the tasks that wait now, then ends |
| `--config` | A [settings file](#settings-files) |

## bswat-doctor

| Command | What it does |
| --- | --- |
| `bswat-doctor check` | Checks that Tailscale leaves this computer's normal network alone: no exit node, no DNS takeover, no subnet routes. Ends with exit code 2 if it does not. `--peer-ip` also pings that address; `--allow-loopback-dev` accepts a computer without Tailscale |
| `bswat-doctor gen-acl` | Prints access rules for Tailscale and routing rules, for the server's address (`--remote-ip`), the other computer's (`--local-ip`) and the `--port` |
| `bswat-doctor gen-tls --out-dir <folder>` | Writes a certificate authority of your own and a certificate, with `--cn` as its name and one `--san-ip` for each address |

## Commands you rarely need

BrainSwat starts these by itself. They are here so that you can recognise them.

| Command | What it does |
| --- | --- |
| `bswat-broker` | The server without the pages and without a Worker. Options: `--config`, `--host`, `--port`, `--network-mode`, `--public-url`, `--allow-loopback-dev`, and `--register-project` with a project file, which may be repeated |
| `bswat-mcp` | The tools an orchestrator uses to hand out and review work, started by its program. Options: `--broker-url`, `--transport`, and where its token is, as `env:<name>` or `file:<path>`: `--brain-token-ref`, or `--broker-token-ref` for the server's own token |
| `bswat-worker-callback` | Tools with which an agent reports from a session you opened yourself. Options: `--config`, `--artifacts-dir`, `--transport` |

The names from before 0.3.0 (`ma`, `ma-worker`, `ma-broker`, `ma-mcp`, `ma-doctor`, `ma-worker-callback`) still work.

## Settings files

`--config` takes a `.toml` or `.json` file. You need one only for what has no option. The examples show the fields: [`broker.example.toml`](../../../configs/broker.example.toml) for `bswat serve`, [`worker.example.toml`](../../../configs/worker.example.toml) for `bswat-worker`.

- `bswat serve` takes the port and the network mode from the command line only, not from the file.
- Tokens are not written into the file. A field such as `dashboard_token_ref` says where the token is: `env:<name>` or `file:<path>`.

### An ACP agent in the Worker's settings

You normally [add one in the classic view](../guides/acp-agents.md#add-another-acp-agent). In a settings file its entry has the type `acp` and the command that starts it:

```json
{
  "agent_id": "local-opencode-1",
  "executor_type": "acp",
  "command": ["opencode", "acp"],
  "model_hint": "opencode/big-pickle"
}
```

`model_hint` may be left out. It is used when the agent lets its model be chosen; otherwise the agent runs its own default. What an ACP agent cannot do is under [Limits](../guides/acp-agents.md#limits).

## Environment variables

| Variable | Read by | What it does |
| --- | --- | --- |
| `BSWAT_VERSION` | The install scripts | Installs this version instead of the current one |
| `BSWAT_WHEEL` | The install scripts | Installs this file; BrainSwat is not downloaded |
| `BSWAT_NO_UPDATE_CHECK` | The server and the Windows program | `1`: this computer never [looks for a new version](../guides/upgrade-and-backup.md#when-a-new-version-is-out), and the page cannot switch it on |
| `MA_DASHBOARD_TOKEN` | The server | The token for signing in. Without it, one is generated and kept in the data directory |
| `MA_VERIFY_ENV_PASSTHROUGH` | The computer that runs the checks | Names, separated by commas, of variables your check commands may see. [Why this is needed](../guides/verification.md#variables-your-checks-need) |
| `MA_WORKTREE_RETENTION_HOURS` | The computer that does the tasks | How long a finished work copy is kept, 24 by default |
| `MA_ACP_RECORD` | The computer that does the tasks | `1` writes everything said between BrainSwat and an ACP agent into `acp-recordings` in the Worker's folder, to find a fault |

**The background service does not see the variables of your terminal.** On Linux and WSL run `systemctl --user edit bswat`, add them as below, and then `bswat service restart`. On Windows, set them as variables of your user account, sign out and in again.

```ini
[Service]
Environment=MA_WORKTREE_RETENTION_HOURS=72
```
