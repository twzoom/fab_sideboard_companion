"""Tests for the SessionStart queue hook."""

import importlib.util
import json
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from collections.abc import Callable

SCRIPT = Path(__file__).parents[2] / ".claude" / "hooks" / "session_queue.py"
_spec = importlib.util.spec_from_file_location("session_queue", SCRIPT)
assert _spec is not None
assert _spec.loader is not None
session_queue = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(session_queue)


@pytest.fixture
def queue(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / ".claude").mkdir()
    monkeypatch.setattr(session_queue, "PROJECT_DIR", tmp_path)
    return tmp_path / ".claude" / "queue.json"


_MISSING = object()


@pytest.fixture
def run_hook(
    set_stdin: Callable[[str], None], capsys: pytest.CaptureFixture[str]
) -> Callable[[str, object], str]:
    """Run the hook for a source and agent_type (`_MISSING` omits it); return stdout."""

    def _run(source: str, agent: object) -> str:
        payload: dict[str, object] = {
            "hook_event_name": "SessionStart",
            "source": source,
        }
        if agent is not _MISSING:
            payload["agent_type"] = agent
        set_stdin(json.dumps(payload))
        assert session_queue.main() == 0
        return capsys.readouterr().out

    return _run


@pytest.fixture
def start(run_hook: Callable[[str, object], str]) -> Callable[[str], str]:
    """Run the hook as an orchestrator session for a source; return its stdout."""

    def _start(source: str) -> str:
        return run_hook(source, "orchestrator")

    return _start


def context(out: str) -> str:
    output = json.loads(out)["hookSpecificOutput"]
    assert output["hookEventName"] == "SessionStart"
    return output["additionalContext"]


def test_startup_reports_leftover_queue(
    queue: Path, start: Callable[[str], str]
) -> None:
    queue.write_text('{"issues": [31, 32]}', encoding="utf-8")
    assert context(start("startup")) == (
        "Leftover queue: #31, #32. Ask the owner whether to keep or clear it."
    )
    assert queue.exists()


@pytest.mark.parametrize("content", [None, '{"issues": []}'])
def test_startup_empty_queue_is_silent(
    queue: Path, start: Callable[[str], str], content: str | None
) -> None:
    if content is not None:
        queue.write_text(content, encoding="utf-8")
    assert start("startup") == ""


def test_startup_malformed_queue_is_reported(
    queue: Path, start: Callable[[str], str]
) -> None:
    queue.write_text("not json", encoding="utf-8")
    assert "ask the owner" in context(start("startup"))
    assert queue.exists()


def test_clear_lists_queue(queue: Path, start: Callable[[str], str]) -> None:
    queue.write_text('{"issues": [31, 32]}', encoding="utf-8")
    assert context(start("clear")) == (
        "Queued issues: #31, #32. Ask the owner before starting #31."
    )
    assert queue.exists()


@pytest.mark.parametrize("content", [None, '{"issues": []}'])
def test_clear_empty_queue(
    queue: Path, start: Callable[[str], str], content: str | None
) -> None:
    if content is not None:
        queue.write_text(content, encoding="utf-8")
    assert context(start("clear")) == "No issues queued: wait for the owner."


@pytest.mark.parametrize("source", ["resume", "compact", "other", ""])
def test_resume_leaves_queue(
    queue: Path, start: Callable[[str], str], source: str
) -> None:
    queue.write_text('{"issues": [31]}', encoding="utf-8")
    assert start(source) == ""
    assert queue.exists()


@pytest.mark.parametrize(
    "content", ["not json", '{"issues": "31"}', '{"issues": [31, "x"]}', "[1]"]
)
def test_malformed_queue(
    queue: Path, start: Callable[[str], str], content: str
) -> None:
    queue.write_text(content, encoding="utf-8")
    assert "ask the owner" in context(start("clear"))


@pytest.mark.parametrize("agent", [_MISSING, None, "coder", "", 5])
@pytest.mark.parametrize("source", ["startup", "clear"])
@pytest.mark.parametrize("content", ['{"issues": [31, 32]}', "not json"])
def test_other_agents_are_silent(
    queue: Path,
    run_hook: Callable[[str, object], str],
    agent: object,
    source: str,
    content: str,
) -> None:
    queue.write_text(content, encoding="utf-8")
    assert run_hook(source, agent) == ""
    assert queue.read_text(encoding="utf-8") == content


@pytest.mark.parametrize("payload", ["[]", '"orchestrator"', "null"])
def test_non_dict_payload_is_silent(
    set_stdin: Callable[[str], None],
    capsys: pytest.CaptureFixture[str],
    queue: Path,
    payload: str,
) -> None:
    queue.write_text('{"issues": [31]}', encoding="utf-8")
    set_stdin(payload)
    assert session_queue.main() == 0
    assert capsys.readouterr().out == ""


def test_invalid_payload_is_ignored(
    set_stdin: Callable[[str], None], queue: Path
) -> None:
    queue.write_text('{"issues": [31]}', encoding="utf-8")
    set_stdin("not json")
    assert session_queue.main() == 0
    assert queue.exists()
