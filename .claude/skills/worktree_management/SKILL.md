---
name: worktree-management
description: Create or remove the git worktree for a GitHub issue. Use "create" before the first coder run of an issue and "remove" after the owner merges its PR.
---

Run everything from the main checkout (`C:\dev\fab_sideboard_companion`). It may hold the owner's uncommitted work:
never stash, reset, commit or switch branches there.

## create

With `<n>` the issue number and `<slug>` a few words of its title:

```
git fetch origin
git worktree add .claude/worktrees/<n> -b issue/<n>-<slug> origin/main
```

If the issue builds on an unmerged PR, ask the owner: wait for the merge, or branch from that PR's branch instead
of `origin/main` (the PR then targets that branch).

Then set it up: copy the card data, which isn't in git (`data/cards/VERSION` and the folder it names, from the main
checkout into the worktree's `data/cards/`), and run `uv sync --all-extras` in the worktree.

## remove

Only after the owner merges the PR (`gh pr view <pr> --json state` says `MERGED`):

```
git worktree remove .claude/worktrees/<n>
git branch -d issue/<n>-<slug>
git fetch origin
```

Then delete `.claude/plans/<n>-*.md`. If the main checkout is on `main` with a clean `git status`, run
`git pull --ff-only`; otherwise tell the owner it's behind. A PR closed without merging: ask before deleting
anything.
