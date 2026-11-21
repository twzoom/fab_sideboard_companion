"""SessionStart hook: keep a new session from starting queued work on its own.

The owner's issue queue lives in `.claude/queue.json` (`{"issues": [31, 32]}`, written by the
orchestrator). On `startup` the hook deletes a leftover queue; on `clear` it tells the session what is
queued (never to start it unasked); `resume`, `compact` and unknown sources change nothing.
"""

import json
import os
import sys
from pathlib import Path

PROJECT_DIR = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).parents[2])
QUEUE = ".claude/queue.json"


def queue_context(queue: Path) -> str:
    """Describe the queue for the session; a bad file is reported, never raised."""
    try:
        data = json.loads(queue.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return "No issues queued: wait for the owner."
    except (OSError, ValueError) as error:
        return f"The issue queue {QUEUE} is unreadable ({error}): ask the owner."
    issues = data.get("issues") if isinstance(data, dict) else None
    numbers = (
        [n for n in issues if isinstance(n, int) and not isinstance(n, bool)]
        if isinstance(issues, list)
        else None
    )
    if numbers is None or len(numbers) != len(issues or []):
        return f"The issue queue {QUEUE} is malformed: ask the owner."
    if not numbers:
        return "No issues queued: wait for the owner."
    listed = ", ".join(f"#{n}" for n in numbers)
    return f"Queued issues: {listed}. Ask the owner before starting #{numbers[0]}."


def main() -> int:
    """Read the SessionStart payload from stdin; print the hook output as UTF-8 JSON."""
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8", errors="replace"))
    except ValueError:
        return 0
    source = data.get("source") if isinstance(data, dict) else None
    queue = PROJECT_DIR / QUEUE
    if source == "startup":
        queue.unlink(missing_ok=True)
    elif source == "clear":
        output = {
            "hookSpecificOutput": {
                "hookEventName": "SessionStart",
                "additionalContext": queue_context(queue),
            }
        }
        sys.stdout.buffer.write(json.dumps(output, ensure_ascii=False).encode("utf-8"))
        sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
