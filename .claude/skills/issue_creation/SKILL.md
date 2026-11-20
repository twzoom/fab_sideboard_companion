---
name: issue-creation
description: Create a GitHub issue for a bug or a feature from the templates beside this file. Use when the owner reports a bug, asks for a feature, or work needs an issue before planning.
---

1. Pick the template beside this file: `feature.md` or `bug.md`.
2. Fill it in from the conversation. Ask the owner only for what's missing or ambiguous (AskUserQuestion). Keep it
   short; drop unused optional sections.
3. Write the body to a scratchpad file and create the issue:
   ```
   gh issue create --title "<FEATURE|BUG>: <title>" --label <enhancement|bug> --assignee twzoom --body-file <file>
   ```
4. Return the issue number.

Issues are public: no real Fabrary deck links or ids, no personal data from PDF exports.
