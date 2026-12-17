@AGENTS.md

## Claude Code

- **py-flow hooks:** the plugin routes simple Python commands through uv and blocks pip and complex bare commands.
  Its `ruff_after_edit` hook neither fixes nor reports F401, F821 and F841; `py-check` and prek still fail on them.
  Its `guard_worktree_cd` hook blocks `cd` into a worktree in the main session.
- **Plugin registration** is in the user's settings (`py-flow@claude-mods`), not in `.claude/settings.json`, which
  holds only the permissions the workflow needs.
