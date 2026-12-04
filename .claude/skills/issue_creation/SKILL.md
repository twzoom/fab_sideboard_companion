---
name: issue-creation
description: Create a GitHub issue for a bug or a feature from the templates beside this file. Use when the owner reports a bug, asks for a feature, or work needs an issue before planning.
---

1. Pick the template beside this file: `feature.md` or `bug.md`.
2. Fill it in from the conversation. Ask the owner only for what's missing or ambiguous
   (AskUserQuestion), "Decisions needed" included, all in one round; list there only what the owner defers. Keep it
   short; drop unused optional sections.
3. Pick the merge label. Default `merge:auto`: the PR merges once the local full suite passes; this includes
   small UI and printed-layout changes, which the session checks before merging (`/pr-creation`). Use `merge:manual`
   only for larger UI additions (e.g. a new screen), art, live sites, real PDF exports, workflow changes, other
   things tests and an agent can't verify, or when the owner asks for it; say why in the issue. UI mockups are still
   approved by the owner before UI or template code.
4. Write the body to a scratchpad file and create the issue:
   ```
   gh issue create --title "<FEATURE|BUG>: <title>" --label <enhancement|bug> --label <merge:auto|merge:manual> --label status:backlog --assignee twzoom --body-file <file>
   ```
5. Return the issue number.

`status:` labels change only through `pr_flow.py` (`/issue-work`), never by hand with `gh`.

Issues are public: no real Fabrary deck links or ids, no personal data from PDF exports.
