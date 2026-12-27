# 命令和参数

[English](../../en/reference/cli.md) · 中文

Windows 程序用不到这一页。[用命令行安装](../quickstart.md#1-安装)时才有这些命令，每个命令加 `--help` 也会说明自己。

| 命令 | 作用 |
| --- | --- |
| [`bswat serve`](#bswat-serve) | 在当前终端运行 BrainSwat |
| [`bswat service`](#bswat-service) | 在后台运行，登录系统后自动启动 |
| [`bswat login`](#bswat-login) | 给出浏览器登录用的链接 |
| [`bswat demo`](#bswat-demo) | 不用账号，看一小批任务从头做到尾 |
| [`bswat diagnostics`](#bswat-diagnostics) | 生成反馈问题用的文件 |
| [`bswat-worker`](#bswat-worker) | 让这台电脑给别的电脑上的 BrainSwat 干活 |
| [`bswat-doctor`](#bswat-doctor) | 检查 Tailscale 的设置，生成访问规则和证书 |
| [`bswat-broker`、`bswat-mcp`、`bswat-worker-callback`](#很少用到的命令) | BrainSwat 自己会启动的部分 |

只写 `bswat` 等于 `bswat serve`。`bswat --version` 显示版本。

## bswat serve

```bash
bswat serve --port 8443 --data-dir ~/ma-data
```

运行服务端、页面和这台电脑的 Worker，直到你按 Ctrl+C。

| 参数 | 作用 |
| --- | --- |
| `--data-dir` | 所有数据放在哪个文件夹，默认 `~/.ma/broker`。每次都写同一个，否则打开的是一个空的 BrainSwat |
| `--port` | 端口，默认 8443 |
| `--network-mode` | 谁能打开它：`local`（默认）只有这台电脑；`lan`、`tailscale`、`public_https` 别的设备也能打开，要登录。见[从手机或外面访问](../guides/remote-access.md#用网址打开) |
| `--host` | 监听的地址。`local` 时默认 `127.0.0.1`，其他时候默认这台电脑的所有地址 |
| `--public-url` | 别的设备用的网址，和监听的地址不同时才写 |
| `--no-local-worker` | 这台电脑自己不做任务 |
| `--no-mock` | 不带内置的模拟 Agent |
| `--demo` | 没有项目时，登记安装包自带的示例项目 |
| `--config` | [设置文件](#设置文件) |
| `--version` | 显示版本 |
| `--clean-slate` | 没有作用，只为兼容旧的启动命令 |

## bswat service

```bash
bswat service install --port 8443 --data-dir ~/ma-data
```

| 操作 | 作用 |
| --- | --- |
| `install` | 装成后台服务并启动。`bswat serve` 的参数都能用；要改参数就再运行一次 |
| `status` | 看它有没有在运行 |
| `stop`、`start`、`restart` | 停止、启动、重启 |
| `uninstall` | 停止并移除，数据留着 |

`--name` 指定名字，默认 `bswat`。想再运行一个 BrainSwat 时，给它另一个名字、端口和数据目录。

支持 Linux、WSL（systemd 用户服务）和 Windows。在 macOS 上请用 `bswat serve`，让那个终端一直开着。更多见[后台运行](../guides/upgrade-and-backup.md#后台运行)。

## bswat login

给出一个链接和一个口令。在要登录的浏览器里打开链接，或者在登录页粘贴口令。`local` 模式不用登录，它会告诉你。

用 `bswat service install` 装的服务它自己找得到，`--name` 指定别的名字。手动启动的服务端，要写上启动时的参数：`bswat login --data-dir ~/ma-data --port 8443`。

## bswat demo

在工作台里打开[示例项目](../quickstart.md#没有账号时)，在终端里说明每一步，按 Ctrl+C 后全部删掉。

| 参数 | 作用 |
| --- | --- |
| `--keep` | 保留临时目录 |
| `--data-dir` | 改用这个目录，它不会被删掉 |
| `--port` | 端口，默认找一个空闲的 |
| `--no-browser` | 不打开浏览器 |
| `--exit-when-done` | 做完就停 |
| `--verbose` | 服务端的输出也打印出来，不写进 `demo-server.log` |

## bswat diagnostics

```bash
bswat diagnostics --data-dir ~/ma-data
```

在当前文件夹生成[诊断文件](../guides/troubleshooting.md#反馈问题)，`--out` 指定别的文件。`--data-dir` 写服务端的数据目录（默认 `~/.ma/broker`）。什么都不会发出去。

## bswat-worker

在另一台电脑上运行，让它[给别处的 BrainSwat 干活](../guides/add-a-machine.md)。第一次用工作台给出的整条命令；以后只写 `bswat-worker` 就行，它记得自己属于哪里。

| 参数 | 作用 |
| --- | --- |
| `--join` | 「生成加入命令」给出的一次性代码 |
| `--broker-url` | 那个 BrainSwat 的地址，和 `--join` 一起用 |
| `--node-id` | 这台电脑的名字，默认用它自己的名字 |
| `--local-root` | 工作副本放在哪，Windows 默认 `C:\ma`，其他系统默认 `~/.ma` |
| `--network-mode` | 怎么连到服务端，取值同上。用 `tailscale` 时会先检查 Tailscale 的设置 |
| `--allow-loopback-dev` | 不做这项检查，在一台电脑上试验时用 |
| `--no-mock` | 不提供内置的模拟 Agent |
| `--once` | 做完现在排着的任务就结束 |
| `--config` | [设置文件](#设置文件) |

## bswat-doctor

| 命令 | 作用 |
| --- | --- |
| `bswat-doctor check` | 检查 Tailscale 有没有动这台电脑平时的网络：不用出口节点、不接管 DNS、不接受子网路由。不符合时退出码是 2。`--peer-ip` 顺便 ping 一下那个地址；`--allow-loopback-dev` 允许没有 Tailscale |
| `bswat-doctor gen-acl` | 打印 Tailscale 的访问规则和路由规则，要写服务端的地址（`--remote-ip`）、另一台电脑的地址（`--local-ip`）和 `--port` |
| `bswat-doctor gen-tls --out-dir <文件夹>` | 生成你自己的证书机构和一张证书，`--cn` 是名字，每个地址写一个 `--san-ip` |

## 很少用到的命令

这些由 BrainSwat 自己启动，写在这里是为了让你认得出来。

| 命令 | 作用 |
| --- | --- |
| `bswat-broker` | 只有服务端，不带页面和 Worker。参数：`--config`、`--host`、`--port`、`--network-mode`、`--public-url`、`--allow-loopback-dev`，还有 `--register-project` 加一个项目文件，可以写多次 |
| `bswat-mcp` | 规划者派活和审查用的工具，由它的程序启动。参数：`--broker-url`、`--transport`，以及口令在哪里（写成 `env:<名字>` 或 `file:<路径>`）：`--brain-token-ref`，或者用 `--broker-token-ref` 指定服务端自己的口令 |
| `bswat-worker-callback` | 你自己打开的会话里，Agent 用它上报。参数：`--config`、`--artifacts-dir`、`--transport` |

0.3.0 以前的名字（`ma`、`ma-worker`、`ma-broker`、`ma-mcp`、`ma-doctor`、`ma-worker-callback`）还能用。

## 设置文件

`--config` 接受 `.toml` 或 `.json` 文件，没有对应参数的设置才需要它。有哪些字段看示例：`bswat serve` 用 [`broker.example.toml`](../../../configs/broker.example.toml)，`bswat-worker` 用 [`worker.example.toml`](../../../configs/worker.example.toml)。

- `bswat serve` 的端口和网络模式只看命令行，不看文件。
- 口令不写进文件。`dashboard_token_ref` 这样的字段写的是口令在哪里：`env:<名字>` 或 `file:<路径>`。

### 在 Worker 的设置里写一个 ACP Agent

一般[在旧版界面里添加](../guides/acp-agents.md#添加别的-acp-agent)就行。写在设置文件里时，类型是 `acp`，再写上启动它的命令：

```json
{
  "agent_id": "local-opencode-1",
  "executor_type": "acp",
  "command": ["opencode", "acp"],
  "model_hint": "opencode/big-pickle"
}
```

`model_hint` 可以不写。Agent 允许选模型时才用得上，否则它用自己的默认模型。ACP Agent 做不到什么，见[要知道的限制](../guides/acp-agents.md#要知道的限制)。

## 环境变量

| 变量 | 谁读它 | 作用 |
| --- | --- | --- |
| `BSWAT_VERSION` | 安装脚本 | 安装这个版本，不装当前版本 |
| `BSWAT_WHEEL` | 安装脚本 | 安装这个文件，不再下载 BrainSwat |
| `BSWAT_NO_UPDATE_CHECK` | 服务端和 Windows 应用 | 设为 `1` 时，这台电脑上从不[检查新版本](../guides/upgrade-and-backup.md#有新版本时)，页面上也打不开 |
| `MA_DASHBOARD_TOKEN` | 服务端 | 登录用的口令。不设就自动生成一个，存在数据目录里 |
| `MA_VERIFY_ENV_PASSTHROUGH` | 运行验收的电脑 | 验收命令可以看到哪些变量，写名字，用逗号隔开。[为什么需要它](../guides/verification.md#验收要用到的变量) |
| `MA_WORKTREE_RETENTION_HOURS` | 做任务的电脑 | 做完的工作副本保留多久，默认 24 小时 |
| `MA_ACP_RECORD` | 做任务的电脑 | 设为 `1` 时，BrainSwat 和 ACP Agent 之间说的话都写进 Worker 文件夹里的 `acp-recordings`，用来找毛病 |

**后台服务看不到你终端里的变量。** 在 Linux 和 WSL 上运行 `systemctl --user edit bswat`，照下面写进去，再运行 `bswat service restart`。在 Windows 上，把它们设成你这个用户的环境变量，注销后重新登录。

```ini
[Service]
Environment=MA_WORKTREE_RETENTION_HOURS=72
```
