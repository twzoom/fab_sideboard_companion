# Claude hooks and status line: rules and gotchas

Loaded when working in `.claude/hooks/`. Also read it before changing `.claude/statusline.py` or `tests/hooks/`.

- **Claude hooks / status line** (`.claude/hooks/*.py`, `.claude/statusline.py`, tests in `tests/hooks/`): stdlib
  only, run via `uv run --no-project`; no `python3` (Store stub) or `jq`. Set `cwd` to `CLAUDE_PROJECT_DIR` (it may
  be unset for the status line: fall back to `git rev-parse --show-toplevel`). Read and write UTF-8 explicitly
  (`encoding="utf-8"`, `sys.stderr.buffer`): the Windows locale is cp1252. Payload fields may be missing. The hooks
  ruff-fix and format every edited project file (leftover lint errors come back as feedback). `ruff_after_edit.py`
  is a draft-time formatter: it neither auto-fixes nor reports the whole-file rules F401 (unused import), F821
  (undefined name) and F841 (unused variable), since the next planned edit usually resolves them; an import added
  before its use stays (a `# noqa: F401` would show as RUF100 there; noqa is forbidden anyway). `scripts/check.py` and prek still fail on them. No Stop hook:
  pyrefly runs at commit (prek) in the right worktree.
  `guard_worktree_cd.py` blocks `cd` into a worktree in the main session (subagents, payload `agent_id`, exempt).
- `.claude/scripts/` (`pr_flow.py`, `usage.py`) follow the same rules; their tests are in `tests/hooks/` too.
