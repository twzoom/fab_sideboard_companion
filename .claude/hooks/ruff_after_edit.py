"""PostToolUse hook: ruff-fix and format an edited Python file, report leftover errors."""

import json
import os
import subprocess
import sys
from pathlib import Path

# Run uv in the project root: outside it, `uv run ruff` cannot find ruff.
PROJECT_DIR = os.environ.get("CLAUDE_PROJECT_DIR") or str(Path(__file__).parents[2])


def run_ruff(*args: str) -> subprocess.CompletedProcess[str]:
    """Run the project's locked ruff with the given arguments."""
    # Explicit UTF-8: text=True alone uses the locale (cp1252 on Windows), which cannot
    # decode ruff's output for names such as ō or ṣ.
    return subprocess.run(
        ["uv", "run", "ruff", *args],
        check=False,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        cwd=PROJECT_DIR,
    )


def main() -> int:
    """Read the PostToolUse payload from stdin; exit 2 with ruff's leftovers on stderr."""
    data = json.loads(sys.stdin.buffer.read().decode("utf-8", errors="replace"))
    file_path = Path(data.get("tool_input", {}).get("file_path", ""))
    if file_path.suffix != ".py" or not file_path.is_file():
        return 0
    run_ruff("check", "--fix", "--quiet", str(file_path))
    run_ruff("format", "--quiet", str(file_path))
    result = run_ruff("check", "--output-format", "concise", str(file_path))
    # Exit 2 feeds stderr back to Claude so it fixes what --fix could not.
    if result.returncode != 0:
        sys.stderr.buffer.write((result.stdout + result.stderr).encode("utf-8"))
        sys.stderr.buffer.flush()
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
