# Security

## Report a problem privately

Use [a private security report](https://github.com/BrainSwat/brainswat/security/advisories/new) on GitHub, not a public issue. Say which version you run (`bswat --version`; the Windows program shows it under "Report a problem"), what an attacker needs, and what they gain. Only the latest release gets fixes during the beta.

**Update from 0.5.** In 0.5.0b5 and earlier, on a server without a sign-in (local mode, the default), another web page open in the same browser could read from BrainSwat and set things off in it. 0.6.0 refuses such requests.

## What BrainSwat does and does not protect

BrainSwat runs coding agents and your project's check commands **on your computers, with your user's permissions**.

| It does | It does not |
| --- | --- |
| Keep automated work off `main`: the server refuses those writes. Only you deliver to it | Make an untrusted repository safe: its checks and install commands run as you, outside every permission level. Choosing a folder runs nothing of it, but delivering into one runs the programs its own Git settings name, such as hooks |
| Pass a task's checks only on exit codes it observed itself, never on an agent's word | Check anything in a project without check commands |
| Limit each agent to one of [four permission levels](docs/en/guides/permissions.md). You set the ceiling, and are told which limits an agent cannot hold on its computer | Isolate an agent completely. The levels limit where it writes and whether its commands reach the network, not what it reads: assume that it can read your files. They were measured on Linux (WSL) only. "No limits" has no sandbox |
| Start the built-in agents without the hooks, plugins and addresses a project brings along, [with a few exceptions](docs/en/guides/permissions.md#settings-and-programs-a-project-brings-along) | Do that for agents you add as a command of your own, or at "No limits" |
| Answer only this computer by default, and need a token in the other network modes | Protect you from other programs or users on this computer in local mode, which has no sign-in |
| Keep the GitHub login, Git host tokens and the address for phone messages in files that only your account can read, out of the database, tasks and logs | Encrypt what it stores. The credentials it issues to your other computers are in its database, and so in its backups |
| Show project files as text or in a closed frame: a web page an agent wrote cannot use your sign-in or BrainSwat, and has no network unless you allow it | Check files you download or open in another program |
| Mask known tokens in the diagnostics file, which is sent only if you send it | Control what an agent sends to its vendor. See [Privacy and data](docs/en/guides/privacy-and-data.md) |

## Phones and other computers

| Connection | Encrypted | Who gets in |
| --- | --- | --- |
| Paired over Tailscale | Yes, by Tailscale | Only a computer of the same Tailscale account, after you approve it. Both screens show the same six-digit number: compare before you press "Approve" |
| A phone you added | Yes, by Tailscale | Only a phone of the same Tailscale account that scanned a code. The code works once, for 5 minutes |
| `tailscale` network mode | Yes, by Tailscale | Whoever has the token, or a computer that joined with a one-time command |
| `lan` network mode | **No.** The token and your code cross that network readable | The same |
| Behind your own HTTPS proxy | Yes, up to the proxy | The same |

- **The computer that joins trusts the one it joins.** That one can run commands on it and uses the quota of its agents. Join only your own computers.
- **The one it joins trusts it with the code.** A computer that joined can fetch the code of every project on that server, not only of its own tasks.
- Pairing opens a second entrance, on the computer's Tailscale address only (port 47610 to 47613). It never serves the workbench or its settings, and each computer has a credential of its own, which ends when you remove the computer.
- **A phone cannot change settings**, but it can send work to your agents, approve and deliver. It comes in on the Tailscale address only (port 47620 to 47623), with a credential of its own that you can remove on the computer.
- Whoever has the server's token can run commands on all of its computers.
- BrainSwat itself speaks plain HTTP. Never open its port to the internet.
- Pairing was tried with two servers on one computer, and the phone's entrance with a stand-in for Tailscale. Two real computers and a real phone have not been tried yet.

## Good to know

- **"May look at its state" on a server or container is best effort.** It blocks commands that look like writes and can be bypassed. Where it matters, give BrainSwat an account that is read-only there.
- **In local mode every program on this computer can use BrainSwat without a token.** On WSL that includes programs on the Windows side, and everywhere the commands that an agent runs: one that is set on it could raise [its own permission level](docs/en/guides/permissions.md#good-to-know). If other people use the computer, run another network mode.
- **Keys in a plain folder** (`.ssh`, `.aws`, `.gnupg`, `.pem` files, SSH keys) are left out when you open it as a project. Other secrets in a project, and everything committed to a Git repository, are visible to the agents.
- **An update is as safe as our page of releases.** The Windows program is not signed. It compares a new installer with the checksum in the same release: that finds a damaged download, not a release that somebody else put there.
- **Use a test repository first**, and keep a copy of anything you cannot lose.
