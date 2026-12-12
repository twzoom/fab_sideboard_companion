"""Tests for "Install PDF support": the Windows download of the Pango libraries."""

import sys
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion import services
from fab_sideboard_companion.fetch.pango import SetupError
from fab_sideboard_companion.services import core, pdf_export

if TYPE_CHECKING:
    from collections.abc import Callable


def _windows(monkeypatch: pytest.MonkeyPatch, setup: Callable[[], None]) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(core, "run_pango_setup", setup)


def _loads(monkeypatch: pytest.MonkeyPatch, *, ok: bool) -> None:
    def check() -> None:
        if not ok:
            raise core.PdfUnavailableError(core.PDF_UNAVAILABLE_MESSAGE)

    monkeypatch.setattr(pdf_export, "check_pdf_libraries", check)


def test_other_systems_install_nothing_and_name_the_fix(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    assert not services.can_install_pdf_support()
    outcome = services.install_pdf_support()
    assert not outcome.installed
    assert "brew install pango" in outcome.message


def test_installed_and_loading(monkeypatch: pytest.MonkeyPatch) -> None:
    ran: list[bool] = []
    _windows(monkeypatch, lambda: ran.append(True))
    _loads(monkeypatch, ok=True)
    assert services.can_install_pdf_support()
    assert services.install_pdf_support() == core.PdfSupportOutcome(
        installed=True, message=""
    )
    assert ran


def test_installed_but_not_loading_asks_for_a_restart(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _windows(monkeypatch, lambda: None)
    _loads(monkeypatch, ok=False)
    outcome = services.install_pdf_support()
    assert not outcome.installed
    assert "Restart the app" in outcome.message


def test_a_failed_step_says_why_and_where_the_log_is(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail() -> None:
        msg = "step 'Pango install' failed with exit code 1"
        raise SetupError(msg)

    _windows(monkeypatch, fail)
    outcome = services.install_pdf_support()
    assert not outcome.installed
    assert "step 'Pango install' failed" in outcome.message
    assert "pdf-support.log" in outcome.message


def test_one_download_at_a_time(monkeypatch: pytest.MonkeyPatch) -> None:
    _windows(monkeypatch, lambda: None)
    assert core._FETCHING.acquire(blocking=False)
    try:
        with pytest.raises(services.CardUpdateRunningError):
            services.install_pdf_support()
    finally:
        core._FETCHING.release()
