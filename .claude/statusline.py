"""Claude Code status line: model, context use, subscription limits, session time and cost.

Claude Code pipes a JSON payload on stdin (see code.claude.com/docs/en/statusline) and shows
the first line printed. Many fields are optional or null (e.g. `rate_limits` only appears
for subscribers after the first API response), so every segment is dropped when its data is
missing instead of failing.
"""

import io
import json
import sys
import time
from datetime import datetime

GREEN = "\033[32m"
YELLOW = "\033[33m"
RED = "\033[31m"
DIM = "\033[2m"
RESET = "\033[0m"

SEP = f" {DIM}│{RESET} "
WARN_AT = 50
CRIT_AT = 80
MINUTE = 60
HOUR = 60 * MINUTE
DAY = 24 * HOUR
THOUSAND = 1_000
MILLION = 1_000_000


def get(data: object, *keys: str) -> object:
    """Return the value at the nested `keys` path, or None if any step is missing."""
    for key in keys:
        if not isinstance(data, dict):
            return None
        data = data.get(key)
    return data


def number(value: object) -> float | None:
    """Return `value` as a float if it is a JSON number (not a bool), else None."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def pct_color(pct: float) -> str:
    """Return the ANSI colour for a usage percentage."""
    if pct >= CRIT_AT:
        return RED
    if pct >= WARN_AT:
        return YELLOW
    return GREEN


def fmt_pct(pct: float) -> str:
    """Format a percentage, coloured by how close it is to the limit."""
    return f"{pct_color(pct)}{pct:.0f}%{RESET}"


def fmt_tokens(n: float) -> str:
    """Format a token count compactly: 950, 84k, 1.0M."""
    if n >= MILLION:
        return f"{n / MILLION:.1f}M"
    if n >= THOUSAND:
        return f"{n / THOUSAND:.0f}k"
    return f"{n:.0f}"


def fmt_duration(seconds: float) -> str:
    """Format a duration: 45s, 4m, 1h12m, 2d03h."""
    seconds = max(0, int(seconds))
    if seconds < MINUTE:
        return f"{seconds}s"
    if seconds < HOUR:
        return f"{seconds // MINUTE}m"
    if seconds < DAY:
        return f"{seconds // HOUR}h{seconds % HOUR // MINUTE:02d}m"
    return f"{seconds // DAY}d{seconds % DAY // HOUR:02d}h"


def fmt_reset(resets_at: float, now: float, *, weekly: bool) -> str:
    """Format a limit reset: time left for the 5-hour window, local day+time for weekly."""
    if weekly:
        return datetime.fromtimestamp(resets_at).astimezone().strftime("%a %H:%M")
    return fmt_duration(resets_at - now)


def model_segment(data: object) -> str | None:
    """Model name, plus effort level when known."""
    name = get(data, "model", "display_name")
    if not isinstance(name, str) or not name:
        return None
    effort = get(data, "effort", "level")
    return f"{name} · {effort}" if isinstance(effort, str) and effort else name


def context_segment(data: object) -> str | None:
    """Context window use as a percentage, with tokens used of the window size."""
    pct = number(get(data, "context_window", "used_percentage"))
    if pct is None:
        return None
    text = f"ctx {fmt_pct(pct)}"
    used = number(get(data, "context_window", "total_input_tokens"))
    size = number(get(data, "context_window", "context_window_size"))
    if used is not None and size:
        text += f" {DIM}{fmt_tokens(used)}/{fmt_tokens(size)}{RESET}"
    return text


def limit_segment(data: object, window: str, label: str, now: float) -> str | None:
    """Usage of one subscription rate-limit window and when it resets."""
    pct = number(get(data, "rate_limits", window, "used_percentage"))
    if pct is None:
        return None
    text = f"{label} {fmt_pct(pct)}"
    resets_at = number(get(data, "rate_limits", window, "resets_at"))
    if resets_at is not None:
        reset = fmt_reset(resets_at, now, weekly=window == "seven_day")
        text += f" {DIM}↻{reset}{RESET}"
    return text


def session_segment(data: object) -> str | None:
    """Session wall-clock time and its estimated cost at API list price."""
    parts = []
    duration_ms = number(get(data, "cost", "total_duration_ms"))
    if duration_ms is not None:
        parts.append(fmt_duration(duration_ms / 1000))
    cost = number(get(data, "cost", "total_cost_usd"))
    if cost is not None:
        parts.append(f"~${cost:.2f}")
    return " · ".join(parts) or None


def render(data: object, now: float) -> str:
    """Build the status line from the Claude Code payload."""
    segments = [
        model_segment(data),
        context_segment(data),
        limit_segment(data, "five_hour", "5h", now),
        limit_segment(data, "seven_day", "7d", now),
        session_segment(data),
    ]
    return SEP.join(s for s in segments if s)


def main() -> None:
    """Read the payload from stdin and print the status line."""
    try:
        data = json.loads(
            sys.stdin.buffer.read().decode("utf-8", errors="replace") or "{}"
        )
    except json.JSONDecodeError:
        data = {}
    # Windows consoles default to cp1252, which cannot encode │ or ↻.
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(render(data, time.time()) + "\n")


if __name__ == "__main__":
    main()
