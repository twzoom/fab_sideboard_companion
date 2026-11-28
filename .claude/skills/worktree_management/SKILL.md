---
name: worktree-management
description: Create or remove the git worktree for a GitHub issue. Use "create" before the first coder run of an issue and "remove" after its PR is merged.
---

Run everything from the main checkout (`C:\dev\fab_sideboard_companion`). It may hold the owner's uncommitted work:
never stash, reset, commit or switch branches there. Never `cd` into a worktree.

## create

With `<n>` the issue number and `<slug>` a few words of its title:

If the issue builds on an unmerged PR, ask the owner first: wait for the merge, or branch from that PR's branch
instead of `origin/main` (the PR then targets that branch and is `merge:manual`).

```
uv run --no-project .claude/scripts/pr_flow.py start <n> <slug>
```

It fetches, creates `.claude/worktrees/<n>` on `issue/<n>-<slug>` from `origin/main`, copies the card data (not in git)
from the main checkout and runs `uv sync --all-extras` there. The slug is lowercase words joined by `-`. It fails when
the worktree or an `issue/<n>-*` branch already exists, or the main checkout has no card data.

For a stacked branch, set it up by hand:

```
git fetch origin
git worktree add .claude/worktrees/<n> -b issue/<n>-<slug> origin/<parent branch>
```

Then copy the card data (`data/cards/VERSION` and the folder it names, from the main checkout into the worktree's
`data/cards/`) and run `uv --directory .claude/worktrees/<n> sync --all-extras`.

## remove

`pr_flow ship` and `merge` do this themselves for `merge:auto`. Otherwise, once the PR is merged:

```
uv run --no-project .claude/scripts/pr_flow.py cleanup <n>
```

It first stops the issue's review app (`pr_flow.py review` started it; the app holds the worktree's files), then
removes the worktree, the local and remote branch and `.claude/plans/<n>-*.md`, and pulls `main` when the main
checkout is on a clean `main`. It skips (and says why) when the PR isn't merged, the worktree is dirty or the branch
has commits the PR doesn't. `pr_flow.py sweep` does it for every merged issue. A PR closed without merging: ask
before deleting anything. If removing the worktree fails, a process sits in the folder, usually the Claude session
itself after the filetree plugin's "Follow work" ran `/cd` into it: the owner runs `/cd` back to the main
checkout (and may set "Follow work" off in `/config` under filetree), then re-run `cleanup`.
