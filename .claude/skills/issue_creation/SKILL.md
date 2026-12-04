---
name: issue-creation
description: Create a GitHub issue for a bug or a feature from the templates beside this file. Use when the owner reports a bug, asks for a feature, or work needs an issue before planning.
---

1. Pick the template beside this file: `feature.md` or `bug.md`.
2. Fill it in from the conversation. Ask the owner only for what's missing or ambiguous
   (AskUserQuestion), "Decisions needed" included, all in one round; list there only what the owner defers. Keep it
   short; drop unused optional sections.
3. Pick the merge label. The default is `merge:<default_merge>` of `.claude/workflow.toml` (`merge:auto` without the
   key); with a `manual` default use `merge:manual` unless the owner asks for `merge:auto` (the criteria below are for an
   `auto` default). `merge:auto`: the PR merges once the local full suite passes; this includes
   small UI and printed-layout changes, which the session checks before merging (`/pr-creation`). Use `merge:manual`
   only for larger UI additions (e.g. a new screen), art, live sites, real PDF exports, workflow changes, other
   things tests and an agent can't verify, or when the owner asks for it; say why in the issue. UI mockups are still
   approved by the owner before UI or template code.
4. Write the body to a scratchpad file and create the issue:
   ```
   gh issue create --title "<FEATURE|BUG>: <title>" --label <enhancement|bug> --label <merge:auto|merge:manual> --assignee twzoom --body-file <file>
   ```
5. `uv run --no-project .claude/scripts/pr_flow.py status <n> backlog`.
6. Return the issue number.

Issues are public: no real Fabrary deck links or ids, no personal data from PDF exports.
