---
name: issue-work
description: Work one GitHub issue from its owner decisions to a merged or open PR in this session, with reviewer subagents for the plan and the code. Use when the owner says to start, do or resume an issue.
---

One session per issue: plan, code, fix review findings and ship it here; `/clear` after it is merged or open for
review. Run every command from the main checkout (the repo root) and never `cd` into the
worktree (Windows then can't delete it): use `git -C <wt>`, `uv --directory <wt>`, and absolute paths under `<wt>`
for Read, Edit and Write. `pr_flow` is `uv run --no-project .claude/scripts/pr_flow.py`; `<wt>` is
`.claude/worktrees/<n>`. Session start: `pr_flow sweep` (cleans up merged issues, reports the CI of PRs merged since the last sweep) and report it.

## Steps

1. **Issue.** `gh issue view <n> --comments`. New work: `/issue-creation` first. It needs exactly one merge label.
   Read the `docs/spec.md` sections and the code it touches. Ask every open decision in one round (AskUserQuestion,
   recommended option first, each question self-contained) and post the answers as one issue comment headed
   "Owner decisions". UI work: draw the mockups (`.claude/mockups/<n>-mockups.html`) and get them approved before
   any UI or template code.
2. **Plan review**, only when the issue changes domain rules, the DB schema, public APIs, importers or card data,
   or needs more than one commit: write `.claude/plans/<n>.md` from `plan.md` (beside this file), then a fresh
   `reviewer` checks it and writes `.claude/plans/<n>-plan-review.md`. Fix BLOCKING and MINOR findings in the plan;
   a `needs-owner` finding goes to the owner. No verify pass for plan findings.
3. **Worktree.** `pr_flow start <n> <slug>` (slug: a few lowercase words of the title, joined by `-`). It creates
   `<wt>` on `issue/<n>-<slug>` from `origin/main`, copies the card data and runs `uv sync --all-extras`. If the
   issue builds on an unmerged PR, ask the owner first (see Stacked PR in `/pr-creation`). A worktree that exists:
   continue from its commits.
4. **Code.** Follow `CLAUDE.md`'s mandatory steps and the subsystem `CLAUDE.md`s. Test while coding with
   `uv --directory <wt> run python scripts/check.py` (foreground, `timeout` 600000). Commit in logical steps (message in
   a scratchpad file, `git -C <wt> commit -F <file>`, the attribution trailer); never `--no-verify`,
   never push by hand.
5. **Code review.** A fresh `reviewer` with the issue number, `<wt>`, the plan path (if any) and the base
   `origin/main`; it writes `.claude/plans/<n>-review.md`. Fix BLOCKING and MINOR findings (NITs optional) in one
   commit. Only after a BLOCKING finding: SendMessage the same reviewer to verify the fix commit once. Still
   BLOCKING, or a finding you disagree with: ask the owner with both sides.
6. **Ship.** `/pr-creation`.

## Rules

- Status labels follow the work by themselves: `start` sets `status:in-progress`, opening a `merge:manual` PR sets
  `status:in-review`, cleanup after the merge removes the label. Anything else (work dropped or paused):
  `pr_flow status <n> backlog|in-progress|in-review|done`.
- Product and rules questions go to the owner; small wording and test choices you may decide, and say so.
- Give the reviewer paths and the issue number, never pasted content. One reviewer per review; it starts fresh (cheaper
  than resuming one with an old context).
- Keep the context small: batch independent reads, read files and `docs/spec.md` by section, run tests with
  `-q --tb=short`, save long output to a scratchpad file. If the context grows long mid-issue, write a short
  `.claude/plans/<n>-handoff.md` (done, next, open points) and tell the owner to `/clear`.
- Manual steps (captures, the owner's UI checks): exact step-by-step instructions.
- Issues and PRs are public: no real deck links or ids, no personal data from PDF exports. Never push to `main`,
  never force-push, merge only through `pr_flow ship` or `merge`, only for `merge:auto`.
- `gh --jq` filters with inner double quotes break in PowerShell: use the Bash tool for those.
- Work outside an issue goes on a branch, except a small change the owner asks to commit on `main` (no push).
