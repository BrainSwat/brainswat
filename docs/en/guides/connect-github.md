# GitHub and other Git hosts

English · [中文](../../zh/guides/connect-github.md)

Connect your GitHub account to open private repositories and to get pull requests. A folder on your computer needs none of this.

**You need** an account at GitHub, or an access token from another Git host.

## Connect GitHub

1. Open "Connections" at the bottom left and click "Connect GitHub". The same button is offered under "Open a project" → "GitHub", or when you open a private repository's address.
2. Click "Copy and open", paste the code on GitHub's page, and approve. This signs you in only; BrainSwat cannot see your repositories yet.
3. Back in BrainSwat, click "Choose repositories" on the GitHub card (or under "Open a project" → "GitHub") and pick in the browser which repositories BrainSwat may reach; if the browser does not open, use "Copy the address" underneath and paste it into your browser. When you come back to BrainSwat, the list updates by itself. Click "Choose repositories" again later to change it.

The login is saved in one file on the computer that runs BrainSwat and renewed by itself. Agents never get it.

## Open a repository

In "Open project", pick a repository from your list or paste its address. BrainSwat clones it. A repository marked "read-only" can be opened, but results cannot be sent back to it.

"Get the newest code" on the project's card brings in what others have pushed since.

## Pull requests

- **A project opened from GitHub:** delivering pushes the result to a branch named `bswat/…` and opens a pull request into the repository's own branch. Each batch gets a branch and a pull request of its own.
- **A folder on your computer whose `origin` is on GitHub:** delivering merges into your local branch as always and pushes that branch to `origin`. To get pull requests on top, open the project's card → "Settings" → "Where the code comes from" → "Pull request settings" and turn on "Open pull requests". Tick "Open one by itself when a batch is finished", because otherwise one can only be opened by hand in the classic view.

In a project made of [several places](several-places.md#deliver), later deliveries update the same pull request. An update keeps a title or text that somebody edited by hand.

Open a created pull request straight from the notice when it opens, or later from the pull request button at the bottom of the project card or "Recent pull requests" under the project's "Status" tab, where you can also copy its link.

In a project opened from a Git address, BrainSwat never pushes to the original branch. It never force-pushes anywhere.

## GitLab, Gitea and others

Under "Connections" → "Other Git hosts", click "Add a token" and enter the host and an access token. It is kept on the computer that runs BrainSwat and never shown again. The repository then opens by its address.

Pull requests are opened on GitHub only. On these hosts the result goes to a new branch: click "Deliver…", look at the changes, then click "Push to the new branch". The branch is normally called `bswat/agent-integration`. The original branch stays as it is, and whether to merge is up to you, over there.

- **No token, or one that may not write:** "Sign in to push" appears. Enter an access token that may write to this repository and click "Save the token"; the push then goes on.
- **The next delivery** goes to the same branch. New commits of someone else's there are not overwritten; you are told to settle that branch first.

In a project made of [several places](several-places.md#deliver), one "Deliver" sends the work to every place, and such a repository gets a new branch too.

## Disconnect

"Disconnect", in the ⋯ at the top right of the GitHub card, deletes the login on this computer. To revoke the authorisation as well, first use "Revoke the authorisation on GitHub" in the same place, or go to GitHub → Settings → Applications → Authorized GitHub Apps.

So far this has opened real pull requests on a test repository, without much daily use yet.

## Next

- [Open a project](projects.md): choose the repository and its branch
- [Deliver](../quickstart.md#6-deliver): how a pull request is opened
