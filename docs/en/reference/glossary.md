# Glossary

English · [中文](../../zh/reference/glossary.md)

The words of the workbench and of these pages, with the name each has in the code, in the classic view and in older texts. How they belong together is in [Concepts](../concepts.md).

## People and agents

| Word | Meaning | In the code, or elsewhere |
| --- | --- | --- |
| Operator | You: the person who uses BrainSwat. There is one, with all rights | `operator` |
| Agent | A command-line program that writes code with a language model, on one computer, under one account | `agent_id` |
| Orchestrator | An agent in the role of planning, handing out and reviewing work | Brain; `brains` |
| Executor | An agent in the role of doing a task | `ExecutorAdapter` |
| Example agent, stand-in agent | A part of BrainSwat that acts like an agent and calls no model | mock |
| Level of autonomy | How much the orchestrator decides: "Ask me first", "Semi-auto", "Full auto" | `suggest`, `semi`, `full` |
| Skill | A folder that tells an agent how one kind of work is done | `SKILL.md` |
| Memory | Short notes the orchestrator reads every time: preferences for every project, notes for one | `memory_notes` |

## Work

| Word | Meaning | In the code, or elsewhere |
| --- | --- | --- |
| Conversation | Where you talk with the orchestrator about one thing | `conversations` |
| Batch | The tasks for one goal, with limits for time and failures | run; `runs`, `run_id` |
| Task | One piece of work for one agent, with its own check commands | `tasks`, `task_id` |
| Attempt | One try at a task. It has a copy of the code and a branch of its own | `attempts`, `attempt_no` |
| Fix round | The agent tries again within the same attempt, after a check failed | `send_followup` |
| Exploration | A task that is checked and reviewed as usual but not merged, to compare approaches | `explore` |
| Check commands | Commands of your project that decide by their exit code whether a task passed | verification |
| Full check | The commands for the end of a batch and before a delivery | closing check, `run_checks` |
| Review | Reading the change after the checks passed, then approving it or sending it back | `IN_REVIEW` |
| Scheduled work | A goal that starts by itself at a set time | `timer_rules` |
| Paused after errors | A batch that reached a limit. It waits for you and loses nothing | circuit breaker |

## Code

| Word | Meaning | In the code, or elsewhere |
| --- | --- | --- |
| Project | Code from one or several places, with its settings and conversations | `projects`, `project_id` |
| Place | One of the repositories or folders a project is made of | `project_source_items` |
| Work copy | The copy of the code in which one attempt works | worktree |
| BrainSwat's branch | Where approved changes are collected until you deliver | integration branch, `agent/integration` |
| Get the newest code | Brings what is new at the source into BrainSwat's branch | sync |
| Deliver | Sends the approved changes to where the code came from. Only you can start it | `delivery` |
| BrainSwat's repository | The server's own copy of a project, which all computers get the code from | bare repository, `repos/` |

## Computers and permissions

| Word | Meaning | In the code, or elsewhere |
| --- | --- | --- |
| Workbench | The window or page you work in | `app/` |
| Classic view | The older interface, under "Settings" | Studio; `src/ma_studio/static/` |
| Canvas | The picture of a project with a card for each agent, for the project and for each environment | `canvases` |
| Line | A permission between two cards: who may give work to whom, and who may use what | `edges` |
| Permission level | How far a task may go: read only, change code, change code with network, no limits | `read`, `edit`, `edit_net`, `full` |
| Computer | A machine on which BrainSwat runs tasks | node; `worker_nodes`, `node_id` |
| Server | The BrainSwat that holds the projects and answers the page | Broker, `bswat serve` |
| Worker | The part of BrainSwat on each computer that fetches tasks, starts agents and runs the checks | `bswat-worker` |
| Environment | A server, container or WSL distribution where agents may run commands | Env; `envs` |
| Pairing | Joining two computers of the same Tailscale account | `tailnet_nodes` |
| Data directory | The folder where the server stores everything | `--data-dir` |
