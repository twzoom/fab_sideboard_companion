"""Stop hook: run pyrefly; keep Claude working while there are type errors (one retry)."""

import json
import os
import subprocess
import sys
from pathlib import Path

# Run in the project root, whatever directory the session is in: outside the project,
# `uv run pyrefly` cannot find pyrefly and would block Claude with a bogus error.
PROJECT_DIR = os.environ.get("CLAUDE_PROJECT_DIR") or str(Path(__file__).parents[2])

if __name__ == "__main__":
    data = json.load(sys.stdin)
    # Already continued once because of this hook: let Claude stop, don't loop forever.
    if data.get("stop_hook_active"):
        sys.exit(0)
    result = subprocess.run(
        ["uv", "run", "pyrefly", "check"],
        check=False,
        capture_output=True,
        text=True,
        cwd=PROJECT_DIR,
    )
    if result.returncode != 0:
        sys.stderr.write(result.stdout + result.stderr)
        sys.exit(2)
