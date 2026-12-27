# 术语表

[English](../../en/reference/glossary.md) · 中文

工作台和这些文档里用的词，以及它们在代码、旧版界面和旧文档里的名字。它们怎么配合，见[概念](../concepts.md)。

## 人和 Agent

| 词 | 意思 | 在代码里或别处的名字 |
| --- | --- | --- |
| 操作员 | 你，用 BrainSwat 的人。只有一个，有全部权限 | `operator` |
| Agent | 用大模型写代码的命令行程序，在一台电脑上，用一个账号 | `agent_id` |
| 规划者 | 负责规划、派活和审查的 Agent | Brain；`brains` |
| 执行者 | 做任务的 Agent | `ExecutorAdapter` |
| 示例 Agent、模拟 Agent | BrainSwat 自带的，装作一个 Agent，不调用模型 | mock |
| 自主程度 | 规划者能自己决定多少：「先问我」「半自动」「全自动」 | `suggest`、`semi`、`full` |
| 技能 | 一个文件夹，告诉 Agent 某一类事怎么做 | `SKILL.md` |
| 记忆 | 规划者每次都会读的短笔记：对所有项目的偏好，和一个项目的笔记 | `memory_notes` |

## 干活

| 词 | 意思 | 在代码里或别处的名字 |
| --- | --- | --- |
| 对话 | 你和规划者谈一件事的地方 | `conversations` |
| 批次（一批任务） | 为一个目标做的那些任务，有时间和失败次数的上限 | run；`runs`、`run_id` |
| 任务 | 交给一个 Agent 的一件事，有自己的验收命令 | `tasks`、`task_id` |
| 第几次（尝试） | 任务的一次执行，有自己的一份代码和一条分支 | `attempts`、`attempt_no` |
| 修复轮 | 验收没通过后，Agent 在同一次尝试里再改 | `send_followup` |
| 探索 | 照常验收和审查、但不合入的任务，用来比较几种做法 | `explore` |
| 验收命令 | 你项目自己的命令，用退出码决定任务通过没有 | verification |
| 完整检查 | 一批任务收尾时和交付前跑的命令 | closing check、`run_checks` |
| 审查 | 验收通过后看改动，然后批准或打回 | `IN_REVIEW` |
| 定时开工 | 到点自动开始的目标 | `timer_rules` |
| 连续出错，已暂停 | 一批任务碰到了上限，停下来等你，什么都不会丢 | circuit breaker（熔断） |

## 代码

| 词 | 意思 | 在代码里或别处的名字 |
| --- | --- | --- |
| 项目 | 来自一个或几个地方的代码，连同它的设置和对话 | `projects`、`project_id` |
| 地方 | 组成项目的其中一个仓库或文件夹 | `project_source_items` |
| 工作副本 | 一次尝试在里面干活的那份代码 | worktree |
| BrainSwat 的分支 | 批准过的改动先放在这里，等你交付 | 集成分支，`agent/integration` |
| 拿最新代码 | 把来源那边的新东西带进 BrainSwat 的分支 | sync |
| 交付 | 把批准过的改动送回代码的来处，只有你能开始 | `delivery` |
| BrainSwat 的仓库 | 服务端自己的那份项目，各台电脑都从它取代码 | 裸仓库，`repos/` |

## 电脑和权限

| 词 | 意思 | 在代码里或别处的名字 |
| --- | --- | --- |
| 工作台 | 你干活的窗口或页面 | `app/` |
| 旧版界面 | 原来的界面，在「设置」里 | Studio；`src/ma_studio/static/` |
| 画布 | 一个项目的全貌：每个 Agent、项目和环境各一张卡片 | `canvases` |
| 连线 | 两张卡片之间的权限：谁能给谁派活，谁能用什么 | `edges` |
| 权限（四档） | 一个任务能做到哪一步：只读、改代码、改代码并联网、完全放开 | `read`、`edit`、`edit_net`、`full` |
| 电脑 | BrainSwat 在上面做任务的一台机器 | 节点；`worker_nodes`、`node_id` |
| 服务端 | 存着项目、给出页面的那个 BrainSwat | Broker，`bswat serve` |
| Worker | 每台电脑上取任务、启动 Agent、运行验收的那部分 | `bswat-worker` |
| 环境 | Agent 可以在里面运行命令的服务器、容器或 WSL 发行版 | Env；`envs` |
| 配对 | 把同一个 Tailscale 账号下的两台电脑连起来 | `tailnet_nodes` |
| 数据目录 | 服务端存放所有数据的文件夹 | `--data-dir` |
