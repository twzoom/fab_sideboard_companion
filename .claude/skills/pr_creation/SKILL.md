---
name: pr-creation
description: Run the full suite, push an issue's branch, open its pull request from the template beside this file and, for merge:auto issues, merge it. Use once every plan of the issue has passed review.
---

Run from the main checkout. `pr_flow` below is `uv run --no-project .claude/scripts/pr_flow.py`; it prints one line,
or one line naming the failed step. Run `test` and `merge` in the background: they can take over 10 minutes.

1. `pr_flow test <n>`: the full suite with card data on the clean worktree; it records the passing commit.
2. Fill in `pr.md` (beside this file) from the plans, the coder reports and the review files' statuses. Write it to a scratchpad
   file.
3. `pr_flow open <n> --body <file>`: pushes, opens the PR against `main` (or reuses the open one) and copies the
   issue's merge label. Re-run it to push later fixes.
4. `merge:auto` only: `pr_flow merge <n>`. It refuses a PR that is behind `main`, untested at its head or touching
   the UI or PDF templates; otherwise it waits for CI, squash-merges and cleans up. On a refusal:
   - Behind `main`: `git -C <worktree> merge origin/main` (never rebase). On conflicts, `git -C <worktree> merge
     --abort` and have a coder do the merge, then a reviewer verify. Then steps 1, 3 and 4 again.
   - No full-suite record at the head: step 1 again, then step 4.
   - Touches the UI or PDF templates: relabel the issue and PR `merge:manual` and report it; the owner reviews.
   - CI failed: a coder fixes it, a reviewer verifies, then steps 1, 3 and 4 again.
5. `merge:manual` only (also after pushing fixes to an open PR): `pr_flow review <n>` starts the worktree's app on
   a fresh test database and prints `http://localhost:<port>`. It keeps running until `cleanup` or `pr_flow stop <n>`.
   A stacked PR gets it too.
6. Report the PR link, whether it merged and, for a manual PR, the review link.

**Stacked PR** (the branch builds on an unmerged PR): always `merge:manual`, opened by hand from the main checkout
after step 1:
```
git push -u origin issue/<n>-<slug>
gh pr create --base <parent branch> --head issue/<n>-<slug> --title "#<n>: <issue title>" --label merge:manual --body-file <file>
```

Never push to `main`, never force-push, never merge except through `pr_flow merge`. The PR is public: no real deck
links or ids, no personal data. If `gh` is missing or not logged in, stop and report it (`winget install --id
GitHub.cli`, then `! gh auth login`).
