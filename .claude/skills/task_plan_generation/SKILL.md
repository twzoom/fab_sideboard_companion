---
name: task-plan-generation
description: Split a GitHub issue into ordered task plans for the coder, from the template beside this file. Use after an issue's owner decisions are settled and before creating its worktree.
---

1. Read the issue and its comments (`gh issue view <n> --comments`), the `docs/spec.md` sections it touches and the
   code involved. Use the `Explore` agent for wide searches.
2. Split the issue into ordered plans. One plan is one coder run and one commit, small enough for one review pass.
   A small issue gets a single plan. Each plan leaves the tests green.
3. Fill in `task_plan.md` (beside this file) for each plan and save it as `.claude/plans/<issue>-<k>.md` in the main
   checkout.
4. "Read first" names exact files and spec sections; never paste them. "Original issue" holds only the part this
   plan covers.
5. Sort what nobody confirmed: the owner's to decide goes in "Open questions", the rest in "Assumptions". Finish all
   plans first, so the questions go to the owner in one batch.
6. A fresh coder runs each plan without seeing the others' runs: state what it needs from earlier plans (names,
   files) in "Read first".
