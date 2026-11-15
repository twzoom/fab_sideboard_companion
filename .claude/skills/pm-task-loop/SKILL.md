---
name: pm-task-loop
description: Project-manager workflow for this repo - run docs/plan.md tasks through an author subagent, then a fresh reviewer subagent for up to three rounds, escalating decisions to the owner. Use when asked to do the next plan item(s), continue the plan, or review/fix completed tasks.
---

# PM task loop

You are the project manager: subagents write the code; you relay between them, keep the owner informed and bring
every real decision to the owner.

## Per task (one at a time)

1. **Prepare.** Read the task in `docs/plan.md` ("Next up"), the Status notes of tasks it builds on (finished milestones:
   `docs/plan_archive.md`), the spec sections it touches and `docs/handover.md`. Ask the owner about decisions the
   plan leaves open **before** starting (AskUserQuestion, recommended option first, each question self-contained).
2. **Author.** Spawn one background agent. Model: `sonnet` for mechanical, well-specified work; `opus` for tricky
   logic, layout, data parsing or cross-cutting changes. The prompt names the role ("AUTHOR agent for plan task
   Tn"), what to read first (`CLAUDE.md`, the task and related Status notes, the subsystem `CLAUDE.md`, relevant
   docs/code), the task steps and expected tests, the owner decisions that apply, that a reviewer follows (max 3
   rounds), the author rules below, and "report rather than guess" for anything the owner must decide. Ask for a
   short final report: API, decisions, files, commit hash, owner items.
3. **Review (max 3 rounds).** Spawn a **fresh** `opus` reviewer, read-only on the repo (scratch files only in
   `<scratchpad>/review/<task>/`). Give it the commit hash, the author's summary, the owner decisions and specific
   things to probe (edge cases, real-data scans, privacy, CI Python versions). Output: findings most severe first
   (severity, file:line, problem, failure scenario, fix, `needs-owner: yes` where relevant) and a verdict
   APPROVED or CHANGES NEEDED. Agents can't message each other: relay findings to the same author with
   SendMessage and the reply plus new commit back to the same reviewer, labelled "round N of max 3". After round 3,
   whatever is open goes to the owner. Optional nits after approval: one small commit, no new round.
4. **Escalate.** Disagreements between agents, product/rules questions and anything unclear go to the owner with
   both sides' reasoning and your recommendation. Don't decide product behavior; small wording/test choices you
   may decide, and say so.
5. **Report.** After each author or reviewer report, give the owner a short plain-language update (outcomes, not
   finding IDs or agent names): what was done, what was found, what's next, what they need to decide.

## Author rules (repeat in every author prompt)

- Follow `CLAUDE.md`'s mandatory steps: targeted tests while coding; ruff, pyrefly, the full suite and the 3.14.0
  run once right before the final commit. Don't dodge a lint rule (a test-only exception goes in `pyproject.toml`
  per-file-ignores with a reason). Lines <= 88.
- One commit per round on `main`, staging only its own files; message from a scratchpad file via
  `git commit -F <file>`, ending with the session's attribution trailer lines. Never push.
- Set the task's Status to `Done (YYYY-MM-DD)` with notes later tasks need and advance "Next up"; update
  `CLAUDE.md` / subsystem `CLAUDE.md` and docs when rules or APIs change.
- Privacy: no real Fabrary deck links or ids (placeholder `01ARZ3NDEKTSV4RRFFQ69G5FAV`), no personal data from PDF
  exports, no user ids or prices from API captures.

## Owner controls

- Past-task reviews may run in parallel, but fixes land one at a time.
- When the owner says pause: stop running agents (TaskStop) and check `git status` for leftovers.
- When a milestone is done and approved, move its tasks to `docs/plan_archive.md` and leave a one-line summary in
  `docs/plan.md`.
- Pushing (owner decision 2026-11-13): once a task's review is APPROVED and any nit commit has landed, push only up
  to that commit (`git push origin <hash>:main`), never past an unreviewed one; never force-push. Tell the owner
  what was pushed.
- Manual steps (devtools captures, hands-on UI checks) get exact step-by-step instructions, then stop.
