"""SessionStart hook: keep a new session from starting queued work on its own.

The owner's issue queue lives in `.claude/queue.json` (`{"issues": [31, 32]}`, written by the
orchestrator). On `startup` the hook reports a leftover queue and asks the owner; on `clear` it tells
the session what is queued (never to start it unasked); `resume`, `compact` and unknown sources change
nothing. Only `claude --agent orchestrator` sessions (payload `agent_type` == "orchestrator") get any
output: plain sessions and other agents stay silent, even for a malformed queue. The hook never deletes
the queue.
"""

import json
import os
import sys
from pathlib import Path

PROJECT_DIR = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).parents[2])
QUEUE = ".claude/queue.json"


def read_queue(queue: Path) -> tuple[list[int], str | None]:
    """Return the queued issues and, for a bad file, a problem text (never raises)."""
    try:
        data = json.loads(queue.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return [], None
    except (OSError, ValueError) as error:
        return [], f"The issue queue {QUEUE} is unreadable ({error}): ask the owner."
    issues = data.get("issues") if isinstance(data, dict) else None
    if not isinstance(issues, list) or not all(
        isinstance(n, int) and not isinstance(n, bool) for n in issues
    ):
        return [], f"The issue queue {QUEUE} is malformed: ask the owner."
    return issues, None


def context_for(source: str, queue: Path) -> str | None:
    """Return the context to add for a SessionStart source, or None for none."""
    numbers, problem = read_queue(queue)
    if problem:
        return problem
    listed = ", ".join(f"#{n}" for n in numbers)
    if source == "startup":
        if numbers:
            return (
                f"Leftover queue: {listed}. Ask the owner whether to keep or clear it."
            )
        return None
    if source == "clear":
        if numbers:
            return (
                f"Queued issues: {listed}. Ask the owner before starting #{numbers[0]}."
            )
        return "No issues queued: wait for the owner."
    return None


def main() -> int:
    """Read the SessionStart payload from stdin; print the hook output as UTF-8 JSON."""
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8", errors="replace"))
    except ValueError:
        return 0
    if not isinstance(data, dict) or data.get("agent_type") != "orchestrator":
        return 0
    source = data.get("source")
    if source not in {"startup", "clear"}:
        return 0
    text = context_for(source, PROJECT_DIR / QUEUE)
    if text:
        output = {
            "hookSpecificOutput": {
                "hookEventName": "SessionStart",
                "additionalContext": text,
            }
        }
        sys.stdout.buffer.write(json.dumps(output, ensure_ascii=False).encode("utf-8"))
        sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
