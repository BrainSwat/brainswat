# Checks and review

English · [中文](../../zh/guides/verification.md)

An agent saying "I tested it" counts for nothing. When a task is done, BrainSwat runs your check commands itself, and only exit code 0 from all of them is a pass. If one fails, its output goes back to the agent for another round, until it passes or the attempts run out.

**You need** a command that fails when something in your project is broken, such as its tests, a build or a linter. Without one only the review is left.

## Set the check commands

Click the project's card, then "Settings" → "Check commands". When a project is opened, BrainSwat fills in a command if the project's own files name one. The commands hold for every new task.

What is recognised: `test` in `package.json`, settings of pytest or test files written for pytest (in the root, `tests` or `test`), Rust, Go, and `test` in a Makefile. Nothing is filled in when the program it needs is not installed on this computer; you are told which command that is.

- One command per line, the fast ones first: when one fails, the rest do not run.
- Each line is one program with its arguments. `&&`, pipes and `>` are refused; put such steps into a script of the project and name the script here.
- Write plain `python`, not a full path. Which one that is: see [Which Python is used](#which-python-is-used).
- Run a command yourself before you rely on it: a wrong one wastes a whole round of quota.
- The commands run on the agent's computer with your permissions, not in a sandbox.
- Each may run for 5 minutes. To change that, open "Advanced" → "Longest each check command may run".

One conversation can have checks of its own: "More" (⋯) at the top of the conversation → "Settings of this conversation". They apply from the next batch.

A project without check commands works too. You are asked before you hand work to an agent, and delivering a Git repository on this computer offers to add a command or to put the result on a new branch, unchecked. A plain folder is written back unchecked; a project from several places needs a check command first.

## Check them together

Two tasks can each pass and still break together. So when all tasks of a batch are done, BrainSwat runs the check commands once more on the code of all of them together; there is nothing to set. Commands that have just passed on the very same code are not run again.

To find out earlier, tick "Settings" → "Advanced" → "Check at every merge". Each task is then tried together with the others first and merged only when the checks pass; every merge takes that much longer. A task that fails there says "Fails once merged", with what the check printed, and is done again from the latest code.

## Run everything once at the end

Enter your whole test suite under "Settings" → "Advanced" → "Full check before delivery". It runs when all tasks of a batch are done, and again before anything is merged into your main branch. Each task then only needs the tests for what it changes.

If it fails at the end of a batch, the orchestrator has it fixed in the same batch. If the failure does not matter, click "Count it as finished" in the conversation and give a reason.

With several computers, "Computer for the full check" says where it runs. If that computer is offline, another one takes over.

If the field is empty, the check commands are used.

## When the project has its own dependencies

Enter the commands that install them under "Advanced" → "Prepare the environment first", for example `uv sync --locked` for Python or `npm ci` for Node. They run in each task's own copy before it starts, and the agent and the checks use that environment.

- Use commands that leave the lock file alone, such as `--locked` and `npm ci`. If they leave files that git does not ignore, the task does not start and the files are listed.
- To add a dependency, commit that change first and hand out the work that needs it afterwards: the environment is not prepared again during a task.
- When preparing fails, that is not a failed attempt.
- Install runtimes such as Node on the computer yourself.

## Which Python is used

`python` is the same one for the agent and for the check commands, chosen in this order:

1. The one that "Prepare the environment first" has set up.
2. Your own: the one that `python` starts in your terminal. If you only have `python3`, that is used, and you still write `python`.
3. If there is neither, the one that comes with BrainSwat, which has none of your project's dependencies.

If you run BrainSwat from its source and its own environment has pytest, step 2 uses that environment.

When a check says that pytest is missing, its output names the Python that was used. Install pytest there, or set "Prepare the environment first". A `.venv` in the project's folder is not used by itself. If you have just installed Python and BrainSwat does not use it, restart BrainSwat.

## Variables your checks need

The commands do not see the environment you started BrainSwat in, so that keys lying around there do not reach them. They get what finds programs, your home folder, the language, the temporary folder and the proxy, nothing else. If your tests need more, such as `DATABASE_URL`:

- **Write it into the command.** On Linux, WSL and macOS: `env DATABASE_URL=sqlite:///test.db python -m pytest`. On Windows, put it into a script of the project.
- **Or let it through.** Set `MA_VERIFY_ENV_PASSTHROUGH=DATABASE_URL` and the variable itself for BrainSwat on the computer that runs the checks: see [Environment variables](../reference/cli.md#environment-variables).

## Have another agent review

Some files are costly to get wrong, such as sign-in code or database migrations. List them under "Advanced" → "Files another agent must review", for example `src/auth/**`. A change that touches them needs a review of its current state by another agent, with no serious findings, before it is merged. The orchestrator arranges the review itself.

## Look at the result

A finished task waits for the orchestrator's review or for yours. "See changes" opens them in a tab. "Approve" merges them into BrainSwat's own branch; your files do not change until you deliver.

Two things are pointed out before you approve:

- **"… changed files are outside its scope":** the agent changed files its task did not name. Approving takes them too.
- **"Careful: it changed no file":** the checks passed, but there is nothing to merge.

## Send it back

Click "Send back" and write what should change. The agent goes on where it stopped, and the checks run again. AGY starts a new session that gets the code so far, its last summary and your comment.

This uses up an attempt. When none are left, the task fails, and you or the orchestrator decide what comes next. Settling a merge conflict does not count, the first two times.

## Do it again, or start over

When a task has failed or was cancelled, open it and click "Do it again…". You can say what to do differently, choose another agent and change the checks for this task. "Start from" decides what it builds on:

- **The last attempt's code** (default): what was written so far comes along, also if it failed its checks.
- **The code of attempt …:** an earlier one.
- **From scratch, without the earlier code:** for when it went the wrong way. The old attempts can still be looked at.

Another agent gets the saved code, the last summary and the checks that failed. It does not get the earlier agent's conversation, or changes that were not saved. If no code was saved, it starts from scratch. The page says so before and after.

## Undo a task you approved

An approved task can be undone until it is delivered: its change is taken out of BrainSwat's branch, the changes of the other tasks stay, and your own branches and files are not touched. There are three places for it:

- in the conversation, point at the task's line and click the undo arrow on its right;
- when "Deliver" shows you all changes, beside each task's name on the left;
- in the task's "Details", click "Undo".

If other tasks build on it, you are told which ones first. In a project with check commands, they run on the code without the change, and it is undone only if they pass. Afterwards you can "Put it back", or "Do it again…" from the present code. The orchestrator learns of it the next time it works and does not do the task again by itself.

When it cannot be undone, nothing changes and the task says why:

- **Later work changed the same places, or the checks fail without it:** choose an agent and click "Have it taken out". That is an ordinary task, checked and reviewed as usual; the first one counts as undone once you approve it. After failed checks you can also "Undo it unchecked".
- **It is delivered:** once it was merged into your branch, written back to your folder, pushed, or proposed in a pull request (also one that is not merged), it cannot be undone here. Hand over a new task to take it out. In a project from several places, it counts as delivered as soon as one of the places it changed has it. Putting the result on the branch `agent/integration` of your repository does not count; do that again and the branch is updated.

Tasks that only look, and explorations, merged nothing, so there is nothing to undo.

## Only in the classic view

Merge a change without the review by another agent: open "Settings" at the bottom left → "Classic view" and do it in the task. You are asked first, and it is recorded.

## Next

- [Deliver](../quickstart.md#6-deliver): bring approved work into your code
- [The orchestrator](brain-and-autonomy.md#the-three-levels): decide who approves
- [Try several approaches](explorations.md)
