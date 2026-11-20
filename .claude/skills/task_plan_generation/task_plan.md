# Issue #<n>: plan <k>/<total>: <title>

## Summary
One to three sentences: what this plan changes and why.

## Original issue
Link, plus only the part of the issue this plan covers.

## Owner decisions
The ones that apply here, or "none".

## Assumptions
What the plan assumes but nobody confirmed, or "none".

## Read first
- `path/to/file.py`: why
- `docs/spec.md` "Section"

## Requirements
1. Testable requirement, naming the test to add (`tests/<pkg>/test_<mod>.py::test_name`).

## Out of scope

## Verification
Commands to run and what they should show.

## Definition of done
- Requirements met; the named tests pass; committed in the worktree (commit hook green).
- Docs and `CLAUDE.md` files updated if rules or public APIs changed.
- Last plan only: the full suite with card data, `FAB_REQUIRE_CARD_DATA=1 uv run pytest -m "slow or not slow"`.
