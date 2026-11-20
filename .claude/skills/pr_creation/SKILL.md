---
name: pr-creation
description: Push an issue's branch and open its pull request from the template beside this file. Use once every plan of the issue has passed review.
---

1. Check `git -C <worktree> status` is clean and the last plan's full-suite run passed.
2. Fill in `pr.md` (beside this file) from the plans, the coder reports and the reviews. Write it to a scratchpad
   file.
3. Push and open the PR, from the main checkout (worktrees share its branches):
   ```
   git push -u origin issue/<n>-<slug>
   gh pr create --base main --head issue/<n>-<slug> --title "#<n>: <issue title>" --body-file <file>
   ```
   For a stacked branch, `--base` is the branch it builds on.
4. Give the owner the PR link.

Never push to `main`, never force-push, never merge. The PR is public: no real deck links or ids, no personal data.
If `gh` is missing or not logged in, stop and tell the owner (`winget install --id GitHub.cli`, then
`! gh auth login`).
