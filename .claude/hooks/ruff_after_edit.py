"""PostToolUse hook: ruff-fix and format an edited Python file, report leftover errors."""

import json
import os
import subprocess
import sys
from pathlib import Path

# Run uv in the project root: outside it, `uv run ruff` cannot find ruff.
PROJECT_DIR = os.environ.get("CLAUDE_PROJECT_DIR") or str(Path(__file__).parents[2])


def ruff(*args: str) -> subprocess.CompletedProcess[str]:
    """Run the project's locked ruff with the given arguments."""
    return subprocess.run(
        ["uv", "run", "ruff", *args],
        check=False,
        capture_output=True,
        text=True,
        cwd=PROJECT_DIR,
    )


if __name__ == "__main__":
    data = json.load(sys.stdin)
    file_path = Path(data.get("tool_input", {}).get("file_path", ""))
    if file_path.suffix != ".py" or not file_path.is_file():
        sys.exit(0)
    ruff("check", "--fix", "--quiet", str(file_path))
    ruff("format", "--quiet", str(file_path))
    result = ruff("check", "--output-format", "concise", str(file_path))
    # Exit 2 feeds stderr back to Claude so it fixes what --fix could not.
    if result.returncode != 0:
        sys.stderr.write(result.stdout + result.stderr)
        sys.exit(2)
