<p align="center">
  <img src="https://brainswat.github.io/brainswat/assets/logo.svg" width="88" height="88" alt="BrainSwat" />
</p>

<h1 align="center">BrainSwat</h1>

<p align="center"><strong>一张画布，组建你的 AI 研发团队。</strong></p>

<p align="center">给一个目标，Claude Code、Codex 等分头干活。做没做好，你的测试说了算。</p>

<p align="center">
  <a href="https://github.com/BrainSwat/brainswat/actions/workflows/ci.yml"><img src="https://github.com/BrainSwat/brainswat/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <a href="https://github.com/BrainSwat/brainswat/releases"><img src="https://img.shields.io/github/v/release/BrainSwat/brainswat?include_prereleases&label=release&labelColor=333333&color=FF6B00" alt="Latest release" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-666666?labelColor=333333" alt="Apache-2.0 license" /></a>
  <img src="https://img.shields.io/badge/runs%20on-Linux%20%7C%20WSL%20%7C%20Windows-666666?labelColor=333333" alt="Runs on Linux, WSL and Windows" />
</p>

<p align="center">
  <a href="docs/zh/quickstart.md"><strong>快速上手</strong></a> ·
  <a href="docs/zh/faq.md">常见问题</a> ·
  <a href="docs/zh/README.md">文档</a> ·
  <a href="CHANGELOG.md">更新记录</a> ·
  <a href="README.md">English</a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/quickstart/workbench-dark.png" />
    <img src="docs/assets/quickstart/workbench.png" width="100%" alt="BrainSwat 工作台：一个目标拆成四个任务，一个已合入，一个等你批准，一个在做，一个在等前面的任务" />
  </picture>
  <br /><sub>工作台：一个目标拆成了四个任务。图里的 Agent 是用脚本演示的。</sub>
</p>

BrainSwat 写给已经在用编程 Agent、想让几个 Agent 一起做一件事的开发者。它用你自己的账号，在你自己的电脑上运行 Claude Code、Codex、Antigravity 等 Agent。其中一个当规划者，把目标拆成任务，分派下去，审查结果。能不能通过，由你项目自己的验收命令决定；你交付之前，你的分支不会动。

> [!NOTE]
> 公开测试版。它在 WSL 上开发，每天在用。直接在 Windows 上运行比较新，macOS 还没有真人用过，见[在哪些系统上试过什么](#系统)。

## 安装

**Windows 10 或 11**：在[发布页](https://github.com/BrainSwat/brainswat/releases)下载 `BrainSwat-<版本>-setup.exe`，双击安装。不需要终端、Python、Git 或管理员权限。Agent 和代码在 WSL 里的话，它[可以在那里运行](docs/zh/guides/windows-app.md#在-wsl-里运行)。安装包没有签名，Windows 可能会提醒你，[这时怎么做](docs/zh/guides/windows-app.md#安装)。

**macOS 14 或更新**：在同一页下载，苹果芯片选 `BrainSwat-<版本>-macos-arm64.dmg`，Intel 选 `-macos-x86_64.dmg`。这是早期版本，还没有真人用过。它没有苹果的签名，macOS 第一次会拦下它，[这样打开](docs/zh/guides/macos-app.md#第一次打开)。

**Linux**，或者在 WSL 里不用 Windows 程序，需要 git 2.25 以上：

```bash
curl -fsSL https://raw.githubusercontent.com/BrainSwat/brainswat/main/install.sh | bash
```

装完终端找不到 `bswat` 时，照脚本最后几行说的做，再重开终端。然后启动：

```bash
bswat service install --port 8443 --data-dir ~/ma-data
```

再打开 <http://127.0.0.1:8443>。

你要有一个 Agent 的账号。还没安装也没关系，BrainSwat 会帮你安装和登录。接着看[快速上手](docs/zh/quickstart.md)，一直走到第一次交付。

## 会发生什么

没有账号也能看：点「先看一个示例」，或者运行 `bswat demo`。两个示例 Agent 做一个小项目。它们说的话和写的代码是事先准备好的，任务、验收和合入都是真的。它会打印（有省略）：

```console
$ bswat demo
...
[3/5] The planner made 3 tasks: Lose no cent; Add a tip; Use it from the command line.
      Add a tip: passed (... exit code 0), merged as 243fe3fa3d0b.
      Lose no cent: failed the check 1 time, was sent back and then passed (... exit code 0), merged as 27e8fbcdd4cc.
      Use it from the command line: passed (... exit code 0), merged as 036d363adbd7.
[4/5] The batch is COMPLETED: 3 of 3 tasks merged.
```

1. **目标**是「分账一分不差，能加小费，能在命令行里算」。规划者把它拆成三个任务：两个可以马上开始，第三个要等它们做完。
2. **每个 Agent 用自己的一份代码。** 其中一个在除不尽时算错了，项目的测试发现了，把输出交回给它，它又改了一次。
3. **`main` 没有动过。** 通过的改动在 BrainSwat 自己的分支上，等你点「交付」。

换成你自己的项目也一样：打开它，说要做什么，看等你决定的改动，交付。

## 适合你吗

| 适合 | 不用它更好 |
| --- | --- |
| 目标能拆成几块 | 只改一小处：直接用你的 Agent 更快 |
| 你在用几家的 Agent，要在几个窗口之间搬文字 | 你想盯着每一处修改 |
| 有测试、构建或代码规范检查，能判断做得对不对 | 信不过的代码：它不是沙箱 |
| 你有几台电脑，或者想在手机上接着看 | 给一个团队共用：它只有一个使用者，没有账号 |

规划者拆任务和审查也要用额度。更多回答见[常见问题](docs/zh/faq.md)。

## 它做什么

- **[规划和审查](docs/zh/guides/brain-and-autonomy.md)**：规划者能自己决定多少由你选：先问你、有风险才问、全程自己决定。
- **[自己验收](docs/zh/guides/verification.md)**：BrainSwat 自己运行你的验收命令，看退出码。Agent 说「测过了」不算数。
- **[你说交付才交付](docs/zh/quickstart.md#6-交付)**：合入你的分支、开 PR、推到新分支，或者写回普通文件夹。
- **[限制每个 Agent](docs/zh/guides/permissions.md)**：从只读到完全放开；哪一条保证不了，会告诉你。
- **[几台电脑一起用](docs/zh/guides/add-a-machine.md)**：Windows、WSL 和 Linux 上的 Agent 可以做同一个项目。
- **[看着额度](docs/zh/guides/computers.md#登录信息和额度)**：每个 Agent 的卡片显示还剩多少，派活时会考虑进去。

完整列表见[功能全书](docs/zh/reference/features.md)。

## Agent

| Agent | 能规划 | 能执行任务 |
| --- | --- | --- |
| Claude Code | 能 | 能 |
| Codex | 能 | 能 |
| Antigravity（AGY） | 能；它看得到改动，但不运行命令 | 能 |
| DeepSeek Harness | 能 | 能（[目前试过什么](docs/zh/guides/acp-agents.md#deepseek-harness)） |
| OpenCode、WorkBuddy 和[其他 Agent](docs/zh/guides/acp-agents.md) | 不能 | 能 |

BrainSwat 用你自己的账号运行各厂商的官方命令行，不保存它们的登录信息，不收集遥测数据。什么会发到哪里，见[隐私和数据](docs/zh/guides/privacy-and-data.md)。

**Agent 和验收命令在你的电脑上用你的用户权限运行，** 四档权限不等于完整的沙箱。用在重要的项目之前，请先读[安全说明](SECURITY.md)（英文）和[账号与厂商条款](docs/zh/guides/brain-and-autonomy.md#账号与厂商条款)。

## 系统

| 系统 | 试过什么 |
| --- | --- |
| WSL | 全部功能都在这里开发，每天在用 |
| Linux | 和 WSL 上是同一个程序，测试在 GitHub 的 Ubuntu 机器上也通过；还没有在不带 WSL 的电脑上亲手从头用过一遍 |
| Windows 10 | 安装包，以及用 Antigravity 和 OpenCode 做完整批任务 |
| Windows 11 | 从 0.6.0b3 起，维护者自己的活在这里做：说目标，Codex 和 Antigravity 做完，开 PR 交付。Claude Code 还没有直接在 Windows 上做过任务 |
| macOS | 还没有真人用过。[应用](docs/zh/guides/macos-app.md)的 Intel 版在 GitHub 的一台 Mac 上自动跑过，能把示例做到交付；苹果芯片版用同一份代码编译，还没有启动过 |
| 两台电脑 | 从 0.6.0b3 起，维护者自己的活这样做：Windows 和 WSL 里的 Agent 一起做同一个项目 |
| 手机 | 用手机大小的浏览器试过，没有在真的手机上试过 |

## 文档

**[所有页面，按你想做的事找](docs/zh/README.md)**

- [快速上手](docs/zh/quickstart.md)：从安装到第一次交付
- [概念](docs/zh/concepts.md)：各部分怎么配合，五分钟看完
- [故障排查](docs/zh/guides/troubleshooting.md)：看到了什么，该怎么办
- [命令和参数](docs/zh/reference/cli.md)
- [更新记录](CHANGELOG.md)（英文）和[路线图](docs/zh/roadmap.md)

## 求助和参与

哪里不对，或者哪里看不懂，请[告诉我们](.github/SUPPORT.md)：在 BrainSwat 里点「设置」→「反馈问题」，或者[发 issue](https://github.com/BrainSwat/brainswat/issues/new/choose)。想提问、提想法，去[讨论区](https://github.com/BrainSwat/brainswat/discussions)，中文英文都可以。欢迎代码、更正，以及我们没有的系统上的结果：照 [CONTRIBUTING.md](CONTRIBUTING.md) 五行命令就能从克隆走到测试通过，[架构说明](docs/architecture.md)讲它怎么工作（都是英文）。

## 许可证

[Apache-2.0](LICENSE)。Studio 内含 [Geist](https://github.com/vercel/geist-font) 字体 v1.9.2（SIL Open Font License 1.1，[全文](src/ma_studio/static/fonts/OFL.txt)）和 Kazuhiko Arase 的 [qrcode-generator](src/ma_studio/static/js/vendor-qrcode.js)（MIT）。工作台还内含 [Noto Sans SC](https://github.com/notofonts/noto-cjk) 字体（SIL Open Font License 1.1），其余用到的软件包和许可证列在构建产物的 `assets/licenses.txt` 里。
