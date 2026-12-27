# Concepts

English · [中文](../zh/concepts.md)

What the words mean and how the parts work together, in five minutes. You do not need this page to begin: the [quick start](quickstart.md) comes first.

```mermaid
flowchart LR
    plan["<b>1. Plan</b><br/>the orchestrator<br/>splits your goal<br/>into tasks"] --> work["<b>2. Work</b><br/>executors, several<br/>at once, each in<br/>its own copy"]
    work --> check["<b>3. Check</b><br/>BrainSwat runs<br/>your commands"]
    check -- "failed" --> work
    check -- "passed" --> review["<b>4. Review</b><br/>approved work goes<br/>to BrainSwat's branch"]
    review --> deliver["<b>5. Deliver</b><br/>into your code,<br/>when you click"]
```

## Who does what

**An agent** is a command-line program that writes code with a language model, such as Claude Code or Codex, under your own account. BrainSwat runs it; it brings no model of its own.

An agent can have two roles, and one agent may have both:

- **The orchestrator** leads. It reads the code, splits your goal into tasks, chooses who does each one, and looks at the real changes afterwards. It is started when there is something to decide and uses nothing in between. More in [The orchestrator](guides/brain-and-autonomy.md).
- **An executor** does one task: it changes code in a copy made for that task, so several can work at the same time without getting into each other's way.

**You** say what you want, answer questions, approve what is left to you, and deliver. How much is left to you is a setting, from every plan and every result to almost nothing: the [three levels](guides/brain-and-autonomy.md#the-three-levels).

**BrainSwat** is the part that is not a model. It keeps the order of the tasks, runs the checks, merges, counts failures, and refuses what is not allowed. An agent cannot talk it out of that.

## From a goal to your branch

**A project** is code from one place or [several](guides/several-places.md): a repository, a Git address or a plain folder. BrainSwat works on a copy of its own.

**A conversation** is where you talk with the orchestrator about one thing. A question gets an answer and changes nothing. A goal becomes a **batch**: a group of **tasks**, some of which wait for others.

**The checks** are commands of your project, such as its tests. When a task is done, BrainSwat runs them itself and looks at the exit code. If one fails, its output goes back to the agent, which tries again. What an agent says about its own work does not count. More in [Checks and review](guides/verification.md).

**The review** comes after the checks: the orchestrator or you read the change and approve it or send it back. A command cannot see that the wrong thing was built.

**BrainSwat's branch** collects what was approved. It is called `agent/integration` and is not yours: until you deliver, your branch and your files stay as they are. When all tasks of a batch are done, the checks run once more on everything together.

**Delivering** is the only step that reaches your code, and it takes your click. Depending on where the code came from, it merges into your branch, opens a pull request, pushes a new branch or writes the files back. More in the [quick start](quickstart.md#6-deliver).

## Where it runs

**The canvas** shows who works on a project: a card for each agent, for the project and for each server they use. The lines between the cards are permissions. An agent without a line to the project does not get work there.

**The permission level** says how far a task may go, from read only to no limits. You set the highest one for each agent. Not every agent can be held to it on every computer; you are told when that is so. More in [Permission levels](guides/permissions.md).

**Your computers:** BrainSwat runs on one of them and keeps the projects and conversations there. Others can [join](guides/add-a-machine.md) and do tasks with their own agents. **An environment** is a server, a container or a WSL distribution in which agents may run commands without being installed there: [Servers and containers](guides/environments.md).

## Who decides

| | Decided by |
| --- | --- |
| What is built, and when it goes into your branch | You |
| How the work is split and who does it | The orchestrator, or you when you hand a task to an agent yourself |
| How a task is solved | Its executor |
| Whether the checks passed | The exit code of your commands |
| Whether the result is good | The orchestrator or you, depending on the level |
| What an agent may do | You, by its permission and the lines on the canvas |
| When to stop trying | Limits that you can change, for each task and for each batch |

## Next

- [Quick start](quickstart.md), if you have not tried it yet
- [Glossary](reference/glossary.md): every word on one page, with its name in the code
- [Architecture](../architecture.md): the same from the inside, for people who want to change BrainSwat
