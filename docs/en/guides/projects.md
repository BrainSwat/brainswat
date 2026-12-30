# Open a project

English · [中文](../../zh/guides/projects.md)

A project is code from one place or from [several](several-places.md). A place is a Git repository on this computer, a Git address that starts with `https://`, or a plain folder. Opening only reads.

Click "Open a project" and choose a folder, a repository on GitHub, or type a Git address. Choosing opens nothing yet and runs nothing of the folder: you first see what is there, and can change the branch, add more places and change the project's name. When all of it is right, click "Open the project".

Much code takes a while. You see how much has arrived and can stop it. It goes on when you close the window; the page "Projects" shows it. If the code does not arrive, you are told why, and can try again or take it off the list with ×. Nothing is kept of a project that was not opened.

Private keys, sign-in files and `.env` files (also `.env.local` and the like) in a plain folder stay where they are, and are named; examples such as `.env.example` come along. Later syncs and deliveries do not read, overwrite or delete these files in your folder either. If your project needs a `.env` to run, write a command that makes one under the project's "Settings" → "Check commands" → "Advanced" → "Prepare the environment first".

## The branch

For a repository you choose the branch before you open it. The default branch is marked, and so is the one checked out in a local folder. In a repository with many branches the list shows the newest 200 (at an address: the first 200 by name); type a part of the name to find any other. Branch names with characters other than letters, digits, `.`, `_`, `-` and `/` cannot be used yet.

The result goes back to the branch you chose. If it is not the one checked out in your folder, your files stay as they are.

## Repositories inside

Git repositories that lie inside the folder are found up to three levels down, and submodules at any depth, inside a repository too.

- In a repository, the ones inside do not come along. Click "Open it too", and it stands beside the outer one with its own branch and history.
- In a plain folder, their files come along but not their history. Click "Keep their history" to open those repositories instead; other files beside them stay out.

If the outer repository records a commit that is not on the branch you chose for the inner one, you are told so, with the branches that have it.

## Open already

If a project has the place already, you are told which one. Click "Go to" with its name to change to it; an archived one is put back first. To open the place as another project, click "Open it once more".

## Changes you have not committed

If a folder has them, you see how many there are, and they come along unless you clear the tick. If they do:

- They become a commit of their own that only BrainSwat has. In your folder nothing changes: not the files, not what is staged, not the branches or the stash.
- They go back together with the agents' work, and are listed apart from it. Without any work by an agent there is nothing to deliver.
- When you deliver, your folder usually still has the same changes. That is no conflict. Files that no agent changed stay exactly as they are, even if you went on editing them.
- If you went on editing a file that an agent changed too, nothing is written, and you are told which file it is. Commit your version, get the newest code, then deliver again.

These stay in your folder and are named: files that look like keys or secrets (`.env`, private keys and the like), files that go through a filter such as Git LFS, files your ignore rules name, and everything inside submodules. A merge or rebase must be finished first. Only the branch that is checked out has changes that are not committed; if you choose another branch, they stay out.

If the result goes to a new branch or a pull request, your folder is not written at all. Before you merge that branch into the folder yourself, commit or drop your own copy of those changes: Git refuses to merge over them, although the branch has them already.

## Change an open project

On the page "Projects", "Rename" is under ⋯. The arrow at the right shows the project's code: add a place, remove one, choose another branch, or say where a folder or repository has moved. The settings on the project's card, or "Add" at the top left of the canvas → "Code", can change the places too. The conversations, the memory, the team and the finished work stay; only what is new is fetched. Every batch must have ended first, and nothing may be syncing or being delivered. This works for code from this computer or a Git address, not for a folder on another computer.

- **Another branch, or one place less.** If the agents changed files there that are not delivered yet, you are told how many, and nothing happens. Deliver them first, or say that you give them up. The other places keep their work.
- **One more place.** It gets a folder of its own in the project. If the project had only one place until then, that one gets a folder too: its files move into it, with the work that is not delivered, and your checks and protected paths are adjusted. If the files of the new place name a check, you are asked whether to use it; otherwise add one yourself.
- **A folder or an address that moved.** It is accepted when it is the same code: the branch there must have the commit the project last took, and a plain folder must hold the same files as then. If it does not, add it as a new place and remove the old one.

You can take the last change back until new work is merged or something is synced or delivered. The code from before is kept even then, in BrainSwat's own repository of the project (`repos/<project>.git` in the data folder), under the name you see when the mouse rests on "Last change" (`refs/bswat/kept/…`).

After another branch, one place less, or the step from one place to several, tasks that were finished before cannot be undone one by one, and their explorations cannot be continued: they stand on code the project no longer has. A task that failed before starts again from the present code. A result branch from before stays as it is at the place. With several places the new work gets one of its own, such as `bswat/shop-2`; with one place a push to the old result branch is refused, so give the new one another name or delete the old one. Pull requests have a branch for each batch anyway.

## Use another branch without switching

The project works on one branch. The others are not fetched when you open it, but the orchestrator can get them when you ask, for example:

- "Which branches are there, and what is new in `feature/login`?" It lists them, fetches the one you mean and reads it.
- "Go on from `feature/login` and finish the tests." The task starts from that branch.
- "Merge `feature/login` into the present work." The task merges it, and its agent settles the conflicts.

A branch brings its own commits along. "Details" of the task says which branch it uses and how many commits and files come with it, and names the first files. In "Ask me first" and "Semi-auto" you accept such a task yourself; in "Full auto" only when protected files are among them. The limits for a task (size, paths, scope) count what the agent wrote, not what the branch brought. An exploration may start from another branch too, and merges nothing.

In a project with several places a branch is named with its folder, such as `web:feature/login`, and lands in that folder. Your repository is only read: no branch there is changed. To move the whole project to another branch, do it yourself as described above; the orchestrator can only suggest it.

This works for a repository on this computer and for a Git address. A plain folder has no branches, and the branches of a folder on another computer cannot be fetched yet. AGY as the orchestrator has no terminal: it cannot read another branch itself, and has a task read it instead. All of this was tried with stand-in agents, not yet with real ones.

## All projects

"Projects" in the sidebar lists all of them, also those that are being opened. It shows for each project how many things wait for you, how many tasks are running, and how many files are changed and not delivered. A result that already lies on a branch of its own or in a pull request counts as delivered, even if nobody has merged it yet. Your own changes that came along at the opening do not count. For a project on another computer, BrainSwat compares with what it last took from there or wrote back.

Click a name to open it. The arrow at the right shows where its code comes from; ⋯ holds "Open in a new window", "Rename", "Project settings" and "Archive".

To archive several, tick them and click "Archive". One with an unfinished batch cannot be archived; the others are. Archived projects are at the bottom of the page, where you can put them back or delete them. Deleting removes BrainSwat's copy and its conversations. Your folders and repositories stay.

## Next

- [One project, code from several places](several-places.md)
- [Checks and review](verification.md): set the commands that decide what passes
- [Working in the workbench](workbench.md)
