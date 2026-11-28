---
name: pr-creation
description: Run the full suite, push an issue's branch, open its pull request from the template beside this file and, for merge:auto issues, merge it. Use once every plan of the issue has passed review.
---

Run from the main checkout. `pr_flow` below is `uv run --no-project .claude/scripts/pr_flow.py`; it prints one line
(`ship`: the full-suite line, then its result), or one line naming the failed step. Run `ship`, `test` and `merge` in
the background: they can take over 10 minutes.

1. Fill in `pr.md` (beside this file) from the plans, the coder reports and the review files' statuses. Write it to a
   scratchpad file.
2. **Agent check**, `merge:auto` only, when due (below), before `ship`.
3. `pr_flow ship <n> --body <file> [--visible]`: runs the full suite on the clean worktree (unless recorded for the
   head), pushes, opens the PR against `main` (or reuses the open one) with the issue's merge label, then merges a
   `merge:auto` PR or starts the review app for `merge:manual`. Run it again to push later fixes. Outcomes:
   - Merged: `ship` waited for CI, squash-merged and cleaned up.
   - `merge:manual`: the PR is open; it prints the review link `http://localhost:<port>` (fresh test database). The app
     keeps running until `cleanup` or `pr_flow stop <n>`.
   - Exit code 3: the PR is open but not merged, because the check is missing or stale at its head. Check, `checked`,
     `ship` again.
   - Behind `main` (`does not contain origin/main`): `git -C <worktree> merge origin/main` (never rebase). On
     conflicts, `git -C <worktree> merge --abort` and have a coder do the merge, then a reviewer verify. Then `ship`
     again.
   - Full suite or CI failed: a coder fixes it, a reviewer verifies, then `ship` again.
   - A new head after any of these needs a new check, when one is due.
4. Report the PR link, whether it merged and, for a manual PR, the review link. If the agent check was due: the
   screenshots or PDFs compared, the mockup boards (or the issue's described behavior), the head and result, or "no
   visible effect".

## Agent check

Due when the branch changes anything under `src/fab_sideboard_companion/{ui,pdf}/` or `.streamlit/`, or
`src/fab_sideboard_companion/domain/icons.py` (`ship` checks these paths itself), or when the issue's purpose is a
visible UI or printed change, whatever the paths: then pass `--visible` to `ship`. It is sticky for the worktree: every
later head needs the check too.

Every due check ends in `pr_flow checked <n> --note <text> --head <sha>`, also when nothing shows (`--note "no visible
effect"`, no screenshots needed). The sha is the one `check` printed, or the worktree HEAD the PDF was rendered at. The
record counts only for that head: after any later commit, check again.

A new or redesigned view without an approved mockup: relabel. Otherwise compare with
`.claude/plans/<n>-mockups.html` (a small visible fix without a mockup: with the behavior the issue describes).

- App: write a step file (`docs/ui_check.md`) to the scratchpad that fills the database with `import_fixture` (then the
  matchups, rules or tags the screen needs) and screenshots the changed screens. Only the redacted fixtures, never the
  owner's exports or database. Run `pr_flow check <n> --steps <file> --out <scratchpad dir>` (it starts the app on a
  fresh test database, runs the steps and stops the app), then Read the screenshots and compare. A step-file mistake
  (wrong target, missing navigation) is fixed and re-run, not a reason to relabel.
- PDF: `uv --directory <worktree> run --extra pdf python scripts/render_sample_pdfs.py --out <scratchpad dir>`, then
  Read the PDFs. The sample has default settings only: for a change that shows only with other settings (page size,
  columns, field toggles, needs-attention), export from the review app (`pr_flow review <n>`) with them, read that PDF
  and end with `pr_flow stop <n>`.
- Difference: a coder fixes it, a reviewer verifies, then check again, `checked` and `ship`. One fix round (other
  re-runs don't count).
- Relabel when the check can't be done (the browser is not installed: report `uv run python scripts/ui_screenshots.py
  install`, don't download it yourself; or the changed state can't be reached even after filling the database, e.g. an
  upload the tool can't do), or a difference remains or can't be fixed without an owner decision: `pr_flow relabel <n>`,
  then `ship` (it starts the review app) and report why.

## Stacked PR

The branch builds on an unmerged PR: always `merge:manual`, opened by hand from the main checkout after
`pr_flow test <n>` (not `ship`, which opens against `main`):

```
git push -u origin issue/<n>-<slug>
gh pr create --base <parent branch> --head issue/<n>-<slug> --title "#<n>: <issue title>" --label merge:manual --body-file <file>
```

Then `pr_flow review <n>` for the review link.

Never push to `main`, never force-push, never merge except through `pr_flow ship` or `merge`. The PR is public: no real
deck links or ids, no personal data. If `gh` is missing or not logged in, stop and report it (`winget install --id
GitHub.cli`, then `! gh auth login`).
