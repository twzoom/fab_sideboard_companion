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
4. **Agent check**, `merge:auto` only, before `merge`. Needed when `gh pr diff <pr> --name-only` lists anything
   under `src/fab_sideboard_companion/{ui,pdf}/` or `.streamlit/`, or `src/fab_sideboard_companion/domain/icons.py`,
   or the issue's purpose is a visible UI or printed change, whatever the paths. No visible effect: no check, say so
   in the report. A new or redesigned view without an approved mockup: relabel. Otherwise compare with
   `.claude/plans/<n>-mockups.html` (a small visible fix without a mockup: with the behavior the issue describes).
   - App: `pr_flow review <n>` (fresh test database). Write a step file (`docs/ui_check.md`) to the scratchpad that
     fills the database with `import_fixture` (then the matchups, rules or tags the screen needs) and screenshots the
     changed screens. Only the redacted fixtures, never the owner's exports or database. Run
     `uv --directory <worktree> run python scripts/ui_screenshots.py run --issue <n> --steps <file> --out <scratchpad dir>`
     (the worktree's script, fixtures and labels match the app; for a branch older than the script, the same command
     from the main checkout), then Read the screenshots and compare. A step-file mistake (wrong target, missing navigation)
     is fixed and re-run, not a reason to relabel. Then always `pr_flow stop <n>`, also when the check fails or is
     abandoned.
   - PDF: `uv --directory <worktree> run --extra pdf python scripts/render_sample_pdfs.py --out <scratchpad dir>`,
     then Read the PDFs. The sample has default settings only: for a change that shows only with other settings (page
     size, columns, field toggles, needs-attention), export from the review app with them and read that PDF.
   - The check counts only for the head it ran on: after any later commit touching those paths or the files that make
     the visible change (difference or CI fix, conflict resolution, `origin/main` merge), check again before `merge`.
   - Difference: a coder fixes it, a reviewer verifies, then steps 1, 3 and 4. One fix round (other re-runs don't count).
   - Relabel when it can't be done (the browser is not installed (report `uv run python scripts/ui_screenshots.py
     install`; don't download it yourself), or the changed state can't be reached even after filling the database, e.g.
     an upload the tool can't do), or a difference remains or can't be fixed without an owner decision:
     `gh issue edit <n> --remove-label merge:auto --add-label merge:manual`, the same with `gh pr edit <pr>`, then
     step 6 and report why.
5. `merge:auto` only: `pr_flow merge <n>`. It refuses a PR that is behind `main` or untested at its head; otherwise
   it waits for CI, squash-merges and cleans up. On a refusal:
   - Behind `main`: `git -C <worktree> merge origin/main` (never rebase). On conflicts, `git -C <worktree> merge
     --abort` and have a coder do the merge, then a reviewer verify. Then steps 1, 3, 4 (if due) and 5 again.
   - No full-suite record at the head: step 1 again, then steps 4 (if due) and 5.
   - CI failed: a coder fixes it, a reviewer verifies, then steps 1, 3, 4 (if due) and 5 again.
6. `merge:manual` only (also after pushing fixes to an open PR): `pr_flow review <n>` starts the worktree's app on
   a fresh test database and prints `http://localhost:<port>`. It keeps running until `cleanup` or `pr_flow stop <n>`.
   A stacked PR gets it too.
7. Report the PR link, whether it merged and, for a manual PR, the review link. If step 4 applied: the screenshots or
   PDFs compared, the mockup boards (or the issue's described behavior), the head and result, or "no visible effect".

**Stacked PR** (the branch builds on an unmerged PR): always `merge:manual`, opened by hand from the main checkout
after step 1:
```
git push -u origin issue/<n>-<slug>
gh pr create --base <parent branch> --head issue/<n>-<slug> --title "#<n>: <issue title>" --label merge:manual --body-file <file>
```

Never push to `main`, never force-push, never merge except through `pr_flow merge`. The PR is public: no real deck
links or ids, no personal data. If `gh` is missing or not logged in, stop and report it (`winget install --id
GitHub.cli`, then `! gh auth login`).
