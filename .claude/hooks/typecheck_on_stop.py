"""Stop hook: run pyrefly; keep Claude working while there are type errors (one retry)."""

import json
import os
import subprocess
import sys
from pathlib import Path

# Run in the project root, whatever directory the session is in: outside the project,
# `uv run pyrefly` cannot find pyrefly and would block Claude with a bogus error.
PROJECT_DIR = os.environ.get("CLAUDE_PROJECT_DIR") or str(Path(__file__).parents[2])


def main() -> int:
    """Read the Stop payload from stdin; exit 2 with pyrefly's errors on stderr."""
    data = json.loads(sys.stdin.buffer.read().decode("utf-8", errors="replace"))
    # Already continued once because of this hook: let Claude stop, don't loop forever.
    if data.get("stop_hook_active"):
        return 0
    # Explicit UTF-8: text=True alone uses the locale (cp1252 on Windows).
    result = subprocess.run(
        ["uv", "run", "pyrefly", "check"],
        check=False,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        cwd=PROJECT_DIR,
    )
    if result.returncode != 0:
        sys.stderr.buffer.write((result.stdout + result.stderr).encode("utf-8"))
        sys.stderr.buffer.flush()
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
