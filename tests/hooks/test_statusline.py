"""Tests for the Claude Code status line script."""

import importlib.util
import io
import json
import re
from datetime import datetime
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[2] / ".claude" / "statusline.py"
_spec = importlib.util.spec_from_file_location("statusline", SCRIPT)
assert _spec is not None
assert _spec.loader is not None
statusline = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(statusline)

NOW = 1_800_000_000.0
WEEKLY_RESET = NOW + 3 * 86_400
ANSI = re.compile(r"\033\[[0-9;]*m")

FULL = {
    "model": {"id": "claude-opus-5-5", "display_name": "Opus 5.5"},
    "effort": {"level": "high"},
    "context_window": {
        "total_input_tokens": 84_000,
        "context_window_size": 200_000,
        "used_percentage": 42,
    },
    "cost": {"total_cost_usd": 3.214, "total_duration_ms": 4_320_000},
    "rate_limits": {
        "five_hour": {"used_percentage": 23.5, "resets_at": NOW + 7_500},
        "seven_day": {"used_percentage": 81.2, "resets_at": WEEKLY_RESET},
    },
}


def stdin(text: str) -> io.TextIOWrapper:
    """Return a stdin stand-in with a binary buffer, like the real one."""
    return io.TextIOWrapper(io.BytesIO(text.encode("utf-8")), encoding="cp1252")


def plain(text: str) -> str:
    return ANSI.sub("", text)


def test_full_payload_renders_every_segment() -> None:
    weekly = datetime.fromtimestamp(WEEKLY_RESET).astimezone().strftime("%a %H:%M")
    assert plain(statusline.render(FULL, NOW)) == (
        "Opus 5.5 · high │ ctx 42% 84k/200k │ 5h 24% ↻2h05m │ "
        f"7d 81% ↻{weekly} │ 1h12m · ~$3.21"
    )


def test_empty_payload_renders_nothing() -> None:
    assert statusline.render({}, NOW) == ""


def test_non_dict_payload_renders_nothing() -> None:
    assert statusline.render([1, 2], NOW) == ""


def test_missing_and_null_fields_drop_segments() -> None:
    data = {
        "model": {"display_name": "Sonnet"},
        "context_window": {"used_percentage": None},
        "rate_limits": {"five_hour": {"used_percentage": 10}},
    }
    assert plain(statusline.render(data, NOW)) == "Sonnet │ 5h 10%"


def test_bool_is_not_a_number() -> None:
    assert statusline.number(value=True) is None
    assert statusline.number("5") is None
    assert statusline.number(5) == 5.0


@pytest.mark.parametrize(
    ("pct", "color"),
    [
        (0, statusline.GREEN),
        (49.9, statusline.GREEN),
        (50, statusline.YELLOW),
        (79.9, statusline.YELLOW),
        (80, statusline.RED),
        (100, statusline.RED),
    ],
)
def test_pct_color_thresholds(pct: float, color: str) -> None:
    assert statusline.pct_color(pct) == color


@pytest.mark.parametrize(
    ("n", "expected"),
    [(950, "950"), (1_000, "1k"), (84_400, "84k"), (1_000_000, "1.0M")],
)
def test_fmt_tokens(n: float, expected: str) -> None:
    assert statusline.fmt_tokens(n) == expected


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (-5, "0s"),
        (45, "45s"),
        (240, "4m"),
        (4_320, "1h12m"),
        (183_600, "2d03h"),
    ],
)
def test_fmt_duration(seconds: float, expected: str) -> None:
    assert statusline.fmt_duration(seconds) == expected


def test_main_reads_stdin_and_prints_one_line(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.stdin", stdin(json.dumps(FULL)))
    statusline.main()
    out = capsys.readouterr().out
    assert out.count("\n") == 1
    assert "Opus 5.5" in out


def test_main_tolerates_invalid_json(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.stdin", stdin("not json"))
    statusline.main()
    assert capsys.readouterr().out == "\n"
