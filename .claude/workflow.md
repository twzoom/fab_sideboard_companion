# Project rules of the issue workflow

The skills and the reviewer agent are project-independent; they read this file first and refer to its sections by
name. Settings that scripts read are in `workflow.toml`.

## Spec

`docs/spec.md` is the product spec (read it by section). `docs/README.md` covers APIs, setup and structure.

## Plan review

Needed when the issue changes domain rules, the DB schema, public APIs, importers or card data, or needs more than
one commit.

## Privacy

- Issues and PRs are public: no real Fabrary deck links or ids, no personal data from PDF exports.
- Tests, screenshots and checks use only the redacted fixtures (`tests/fixtures/fabrary/`), never the owner's
  exports or database.

## Issues

- A bug's "Context" names the format, the deck (redacted) and the commit or version.
- Merge label: small printed-layout changes count as small visible changes; real PDF exports need `merge:manual`.

## Worktree

`pr-flow start` copies the card data into the worktree and runs `uv sync --all-extras` (`[worktree]` of
`workflow.toml`).

## Agent check

Due paths (`[visible] paths` of `workflow.toml`): the package's `ui/` and `pdf/`, `.streamlit/`, `domain/icons.py`
and `domain/icon_art/`. A change to what is printed is a visible change.

- App: the step file (format: `docs/ui_check.md`) fills the app's test database with `import_fixture`, then the
  matchups, rules or tags the screen needs. `pr-flow check` starts the app on a fresh test database; the review link
  of a `merge:manual` PR and of `pr-flow review <n>` shows a fresh test database too.
- PDF: `uv --directory <worktree> run --extra pdf python scripts/render_sample_pdfs.py --out <scratchpad dir>`, then
  Read the PDFs. The sample has default settings only: for a change that shows only with other settings (page size,
  columns, field toggles, needs-attention), export from the review app (`pr-flow review <n>`) with them, read that
  PDF and end with `pr-flow stop <n>`. For `checked`, the sha is the worktree HEAD the PDF was rendered at.
- Browser not installed: relabel and report `uv run python scripts/ui_screenshots.py install`; don't download it
  yourself.

## Stacked PR

Here the worktree steps mean: the `setup` command copies the card data (`data/cards/VERSION` and the folder it names)
into the worktree's `data/cards/`, then `uv --directory .claude/worktrees/<n> sync --all-extras`.

## Review checks

- Correctness: pitch 0 is falsy, the counting rules, deterministic resolution (`CLAUDE.md`, domain essentials).
- The comments and docstrings of the changed code and its test folder still hold.
