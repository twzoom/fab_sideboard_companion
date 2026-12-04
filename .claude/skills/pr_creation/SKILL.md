---
name: pr-creation
description: Run the full suite, push an issue's branch, open its pull request from the template beside this file and, for merge:auto issues, merge it. Use once the issue's code review has passed.
---

Run from the main checkout. `pr_flow` below is `uv run --no-project .claude/scripts/pr_flow.py`; it prints one line
(`ship`: the full-suite line, then its result), or one line naming the failed step. Run `ship`, `test` and `merge` in
the background: they can take over 10 minutes.

1. Fill in `pr.md` (beside this file) from the issue, the plan and the review files' statuses. Write it to a
   scratchpad file.
2. **Agent check**, `merge:auto` only, when due (below), before `ship`.
3. `pr_flow ship <n> --body <file> [--visible]`: runs the full suite on the clean worktree (unless recorded for the
   head), pushes, opens the PR against `main` (or reuses the open one) with the issue's merge label, then merges a
   `merge:auto` PR or starts the review app for `merge:manual`. It does not wait for CI: `sweep` reports the PR's CI
   at the next session start, and a red run gets its own fix. Run `ship` again to push later fixes. Outcomes:
   - Merged: `ship` squash-merged and cleaned up (worktree, branches, `.claude/plans/<n>*.md`).
   - `merge:manual`: the PR is open; it prints the review link `http://localhost:<port>` (fresh test database). The app
     keeps running until `cleanup` or `pr_flow stop <n>`.
   - `open, not merged: <why>` (exit 1): GitHub's rules refused the merge (reviews, branch protection, merge queue);
     the issue is In review. Don't retry; report it. Run `ship` again once the reason is gone.
   - Exit code 3: the PR is open but not merged, because the check is missing or stale at its head. Check, `checked`,
     `ship` again.
   - Behind `main` (`does not contain origin/main`): `git -C <worktree> merge origin/main` (never rebase), resolve
     conflicts, run `scripts/check.py`, commit. Then `ship` again.
   - Full suite failed: fix it, then `ship` again. A non-trivial fix gets a reviewer verify pass first.
   - A new head after any of these needs a new check, when one is due.
4. Report the PR link, whether it merged and, for a manual PR, the review link as plain `http://localhost:<port>`. If
   the agent check was due: the screenshots or PDFs compared, the mockup boards (or the issue's described behavior),
   the head and result, or "no visible effect". If it was relabeled: why.

## Agent check

Due when the branch changes anything under `src/fab_sideboard_companion/{ui,pdf}/` or `.streamlit/`, or
`src/fab_sideboard_companion/domain/icons.py` or `domain/icon_art/` (`ship` checks these paths itself), or when the
issue's purpose is a visible UI or printed change, whatever the paths: then pass `--visible` to `ship`. It is sticky
for the worktree: every later head needs the check too.

Every due check ends in `pr_flow checked <n> --note <text> --head <sha>`, also when nothing shows (`--note "no visible
effect"`, no screenshots needed). The sha is the one `check` printed, or the worktree HEAD the PDF was rendered at. The
record counts only for that head: after any later commit, check again.

A new or redesigned view without an approved mockup: relabel. Otherwise compare with
`.claude/mockups/<n>-mockups.html` (a small visible fix without a mockup: with the behavior the issue describes).

- App: write a step file (`docs/ui_check.md`) to the scratchpad that fills the database with `import_fixture` (then the
  matchups, rules or tags the screen needs) and screenshots the changed screens. Only the redacted fixtures, never the
  owner's exports or database. Run `pr_flow check <n> --steps <file> --out <scratchpad dir>` (it starts the app on a
  fresh test database, runs the steps and stops the app), then Read the screenshots and compare. A step-file mistake
  (wrong target, missing navigation) is fixed and re-run, not a reason to relabel.
- PDF: `uv --directory <worktree> run --extra pdf python scripts/render_sample_pdfs.py --out <scratchpad dir>`, then
  Read the PDFs. The sample has default settings only: for a change that shows only with other settings (page size,
  columns, field toggles, needs-attention), export from the review app (`pr_flow review <n>`) with them, read that PDF
  and end with `pr_flow stop <n>`.
- Difference: fix it, check again, `checked` and `ship`. One fix round (other re-runs don't count).
- Relabel when the check can't be done (the browser is not installed: report `uv run python scripts/ui_screenshots.py
  install`, don't download it yourself; or the changed state can't be reached even after filling the database, e.g. an
  upload the tool can't do), or a difference remains or can't be fixed without an owner decision: `pr_flow relabel <n>`,
  then `ship` (it starts the review app) and report why.

## Manual PRs

Owner comments: fix them, a reviewer verifies non-trivial fixes once, then `ship` again (re-pushes, restarts the review
app) and give the new link. After the owner merges: `pr_flow cleanup <n>` (or the next session's `sweep`); both stop
the app first. Closed unmerged or app no longer wanted: `pr_flow stop <n>`, `pr_flow status <n> backlog`, and ask before deleting
anything.
`cleanup` skips (and says why) when the PR isn't merged, the worktree is dirty or the branch has unpushed commits.
Before deleting, it kills the processes run from the worktree and test-renames the folder; if something else holds it
(a shell or session sitting there, an editor, an open file), it fails with nothing deleted and names likely holders.
Usually that is this session after the filetree plugin's "Follow work" ran `/cd` into it: ask the owner to `/cd` back
to the main checkout (and suggest "Follow work" off in `/config` under filetree), then re-run `cleanup`. A half-removed
folder (no `.git`) is deleted by `cleanup` or `sweep` if nothing in it differs from the branch; otherwise it lists the
files: show the owner and ask before deleting any.

## Stacked PR

The branch builds on an unmerged PR: always `merge:manual`. Set up the worktree by hand:

```
git fetch origin
git worktree add .claude/worktrees/<n> -b issue/<n>-<slug> origin/<parent branch>
```

then copy the card data (`data/cards/VERSION` and the folder it names) into its `data/cards/` and run
`uv --directory .claude/worktrees/<n> sync --all-extras` and `pr_flow status <n> in-progress`. Open it by hand after `pr_flow test <n>` (`ship` opens
against `main`):

```
git push -u origin issue/<n>-<slug>
gh pr create --base <parent branch> --head issue/<n>-<slug> --title "#<n>: <issue title>" --label merge:manual --body-file <file>
```

Then `pr_flow status <n> in-review` and `pr_flow review <n>` for the review link.

Never push to `main`, never force-push, never merge except through `pr_flow ship` or `merge`. The PR is public: no real
deck links or ids, no personal data. If `gh` is missing or not logged in, stop and report it (`winget install --id
GitHub.cli`, then `! gh auth login`).
