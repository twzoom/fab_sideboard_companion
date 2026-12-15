"""Tests for the ``fab-sideboard`` command: the server and the browser are faked."""

import socket
import sys
from typing import ClassVar

import pytest

from fab_sideboard_companion import cli


class Served:
    """Stands in for ``uvicorn.run``: records the call and returns."""

    def __init__(self) -> None:
        """Start with no call."""
        self.calls: list[tuple[str, int]] = []

    def __call__(self, _app: object, host: str, port: int) -> None:
        """Record where the app would listen."""
        self.calls.append((host, port))


@pytest.fixture
def served(monkeypatch: pytest.MonkeyPatch) -> Served:
    fake = Served()
    monkeypatch.setattr(cli.uvicorn, "run", fake)
    monkeypatch.setattr(cli, "create_app", object)
    return fake


@pytest.fixture
def free_port(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pretend the port is free: the app may be running on this machine."""
    monkeypatch.setattr(cli, "port_is_free", lambda _port: True)


class _Thread:
    """Stands in for ``threading.Thread``: records the port it would watch."""

    ports: ClassVar[list[int]] = []

    def __init__(self, *, target: object, args: tuple[int], daemon: object) -> None:
        """Remember the port, ignore the target."""
        self.port = args[0]
        assert target is cli.open_when_ready
        assert daemon is True

    def start(self) -> None:
        """Record the start."""
        self.ports.append(self.port)


def _opens(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    _Thread.ports = []
    monkeypatch.setattr(cli.threading, "Thread", _Thread)
    return _Thread.ports


@pytest.mark.usefixtures("free_port")
def test_it_serves_on_the_port_and_opens_the_browser(
    served: Served, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened = _opens(monkeypatch)
    assert cli.main(["--port", "8123"]) == 0
    assert served.calls == [("127.0.0.1", 8123)]
    assert opened == [8123]


@pytest.mark.usefixtures("free_port")
def test_no_browser_opens_nothing(
    served: Served, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened = _opens(monkeypatch)
    assert cli.main(["--no-browser"]) == 0
    assert served.calls == [("127.0.0.1", cli.PORT)]
    assert opened == []


def test_a_busy_port_is_said_and_nothing_starts(
    served: Served,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    opened = _opens(monkeypatch)
    with socket.socket() as taken:
        taken.bind((cli.HOST, 0))
        port = taken.getsockname()[1]
        assert cli.main(["--port", str(port)]) == 1
    assert f"port {port} is already in use" in capsys.readouterr().err
    assert served.calls == []
    assert opened == []


def test_open_when_ready_waits_for_the_server() -> None:
    opened: list[str] = []
    with socket.socket() as listening:
        listening.bind((cli.HOST, 0))
        listening.listen()
        port = listening.getsockname()[1]
        assert cli.open_when_ready(port, opened.append, timeout=5)
    assert opened == [f"http://127.0.0.1:{port}"]


def test_open_when_ready_gives_up_when_nothing_answers() -> None:
    with socket.socket() as probe:
        probe.bind((cli.HOST, 0))
        port = probe.getsockname()[1]
    opened: list[str] = []
    assert not cli.open_when_ready(port, opened.append, timeout=0.3)
    assert opened == []


def test_version_prints_the_installed_version(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.main(["version"]) == 0
    assert capsys.readouterr().out.strip() == cli.version()


@pytest.mark.parametrize(
    ("command", "module"), [("fetch-cards", "cards_fetch"), ("setup-pdf", "pango")]
)
def test_tasks_run_their_module_with_the_rest_of_the_line(
    monkeypatch: pytest.MonkeyPatch, command: str, module: str
) -> None:
    seen: list[list[str]] = []

    def run(rest: list[str]) -> int:
        seen.append(rest)
        return 7

    monkeypatch.setattr(getattr(cli, module), "main", run)
    assert cli.main([command, "--no-apply"]) == 7
    assert seen == [["--no-apply"]]


def test_without_arguments_it_reads_the_process_command_line(
    served: Served, monkeypatch: pytest.MonkeyPatch
) -> None:
    _opens(monkeypatch)
    monkeypatch.setattr(sys, "argv", ["fab-sideboard", "--port", "8124"])
    assert cli.main() == 0
    assert served.calls == [("127.0.0.1", 8124)]
