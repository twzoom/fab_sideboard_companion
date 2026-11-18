---
name: pm-task-loop
description: Project-manager workflow for this repo - run each docs/plan.md task in its own git worktree through an author subagent, then a fresh reviewer subagent for up to three rounds, escalating decisions to the owner, then push the branch and open a GitHub PR. Use when asked to do the next plan item(s), continue the plan, or review/fix completed tasks.
---

# PM task loop

You are the project manager: subagents write the code; you relay between them, keep the owner informed and bring
every real decision to the owner. Each task lives in its own git worktree and branch and ends as a pull request;
nothing is committed to `main` directly.

## Per task (one at a time)

1. **Prepare.** Read the task in `docs/plan.md` ("Next up"), the Status notes of tasks it builds on (finished
   milestones:
   `docs/plan_archive.md`), the spec sections it touches and `docs/handover.md`. Ask the owner about decisions the
   plan leaves open **before** starting (AskUserQuestion, recommended option first, each question self-contained).
   If the task builds on a PR that is not merged yet, ask: wait for the merge, or stack the new branch on that one.
2. **Worktree.** From the main checkout (`C:\dev\fab_sideboard_companion`), with `<tn>` the lower-case task id and
   `<slug>` a few words of its title:
   ```
   git fetch origin
   git worktree add .claude/worktrees/<tn> -b task/<tn>-<slug> origin/main
   ```
   (stacked: the other task's branch instead of `origin/main`). Then set it up: copy the card data, which is not in
   git (`data/cards/VERSION` and the folder it names, from the main checkout into the worktree's `data/cards/`),
   and run `uv sync --all-extras` in the worktree. `.claude/worktrees/` is gitignored, so ruff, pyrefly, pytest and
   typos in the main checkout skip it. The main checkout may hold the owner's uncommitted work: never stash, reset
   or commit there.
3. **Author.** Spawn one background agent. Model: `sonnet` for mechanical, well-specified work; `opus` for tricky
   logic, layout, data parsing or cross-cutting changes. The prompt names the role ("AUTHOR agent for plan task
   Tn"), the worktree's absolute path and branch, what to read first (`CLAUDE.md`, the task and related Status
   notes, the subsystem `CLAUDE.md`, relevant docs/code; all from the worktree), the task steps and expected tests,
   the owner decisions that apply, that a reviewer follows (max 3 rounds), the author rules below, and "report
   rather than guess" for anything the owner must decide. Ask for a short final report: API, decisions, files,
   commit hash, owner items.
4. **Review (max 3 rounds).** Spawn a **fresh** `opus` adversarial reviewer, read-only on the worktree and the main
   checkout (scratch files only in `<scratchpad>/review/<task>/`). Give it the worktree path, the branch, the commit
   hash,
   the author's summary, the owner decisions and specific things to probe (edge cases, real-data scans, privacy,
   CI Python versions). It reviews `git diff origin/main...HEAD` in the worktree and runs tests there. Output:
   findings most severe first (severity, file:line, problem, failure scenario, fix, `needs-owner: yes` where
   relevant) and a verdict APPROVED or CHANGES NEEDED. Agents can't message each other: relay findings to the same
   author with SendMessage and the reply plus new commit back to the same reviewer, labeled "round N of max 3".
   After round 3, whatever is open goes to the owner. Optional nits after approval: one small commit, no new round.
   Don't proceed to another round if there are only nits.
5. **Escalate.** Disagreements between agents, product/rules questions and anything unclear go to the owner with
   both sides' reasoning and your recommendation. Don't decide product behavior; small wording/test choices you
   may decide, and say so.
6. **Push and open a PR.** Once the review is APPROVED (or the owner has settled what stayed open after round 3) and
   any nit commit has landed, check `git -C <worktree> status` is clean, then push the branch and open the PR:
   ```
   git -C <worktree> push -u origin task/<tn>-<slug>
   gh pr create --repo twzoom/fab_sideboard_companion --base main --head task/<tn>-<slug> \
     --title "<Tn>: <task title>" --body-file <scratchpad>/pr/<tn>.md
   ```
   (stacked: `--base` is the other task's branch). The body, written to the scratchpad file: what changed and why (2-5
   bullets), owner decisions applied, the review outcome (rounds, what was fixed, anything the owner settled),
   the tests run (full suite, 3.14.0), open owner items, and last the line
   `🤖 Generated with [Claude Code](https://claude.com/claude-code)`. The PR is public: the privacy rule below
   applies to its title and body. Never push to `main`, never force-push, never merge a PR unless the owner asks.
   If `gh` is missing or not logged in, stop and tell the owner (`winget install --id GitHub.cli`, then
   `! gh auth login`).
7. **Report.** After each author or reviewer report, give the owner a short plain-language update (outcomes, not
   finding IDs or agent names): what was done, what was found, what's next, what they need to decide. After step 6,
   give the PR link.

## After the PR

- Owner comments on the PR: relay them to the same author (or a new one with the PR link if that agent is gone),
  who fixes them as a new commit in the same worktree; review it like a round, then push again (no force).
- Once the owner has merged the PR (`gh pr view <n> --json state`): `git worktree remove .claude/worktrees/<tn>`,
  `git branch -d task/<tn>-<slug>`, `git fetch origin`. A closed, unmerged PR: ask before deleting its branch.
  Don't update the main checkout's `main` yourself while it has uncommitted changes; tell the owner it is behind.

## Author rules (repeat in every author prompt)

- Work only inside your worktree (`<path>`): run every command from it (`cd <path> && ...`, `git -C <path>`) and
  edit only files under it. Never touch the main checkout, other worktrees or other branches.
- Follow `CLAUDE.md`'s mandatory steps: targeted tests while coding; ruff, pyrefly, the full suite and the 3.14.0
  run once right before the final commit, all in the worktree (the Stop hook's pyrefly checks the main checkout,
  not yours). Don't dodge a lint rule (a test-only exception goes in `pyproject.toml` per-file-ignores with a
  reason). Lines <= 88.
- One commit per round on your task branch, staging only its own files; message from a scratchpad file via
  `git commit -F <file>`, ending with the session's attribution trailer lines. Never push; the PM pushes.
- Set the task's Status to `Done (YYYY-MM-DD)` with notes later tasks need and advance "Next up"; update
  `CLAUDE.md` / subsystem `CLAUDE.md` and docs when rules or APIs change.
- Privacy: no real Fabrary deck links or ids (placeholder `01ARZ3NDEKTSV4RRFFQ69G5FAV`), no personal data from PDF
  exports, no user ids or prices from API captures.

## Owner controls

- Past-task reviews may run in parallel (read-only, on `main` or the PR branch). Each fix gets its own worktree,
  branch and PR, and fixes are authored one at a time.
- When the owner says pause: stop running agents (TaskStop) and check `git -C <worktree> status` for leftovers;
  leave the worktree in place.
- When a milestone is done and its PRs are merged, move its tasks to `docs/plan_archive.md` and leave a one-line
  summary in `docs/plan.md`, as its own small branch and PR.
- Pushing (owner decision 2026-11-17): push only task branches, only after approval, and open a PR to `main`; the
  owner merges. Never push to `main`, never force-push.
- Manual steps (devtools captures, hands-on UI checks) get exact step-by-step instructions, then stop. For a UI
  check, say which worktree to run the app from.
