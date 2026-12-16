"""The browser tests: the way from a Fabrary pdf to a PDF, and a layout that holds."""

import io
from pathlib import Path

import pdfplumber
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Locator, expect, sync_playwright

from tests.browser.browser_helpers import skip_or_fail

SAGE_PDF = Path(__file__).parents[1] / "fixtures" / "fabrary" / "sage.pdf"
"""The Silver Age deck of Fai: four matchups; "Wax On" cuts one Compounding Anger."""


def test_import_edit_and_print(app_url: str, browser_folder: None) -> None:
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(headless=True)
        except PlaywrightError as error:
            skip_or_fail(
                f"no browser ({error.message.splitlines()[0]}); just install-browser"
            )
        page = browser.new_page()
        page.goto(app_url)

        page.locator("[data-testid=file-input]").set_input_files(SAGE_PDF)
        page.get_by_role("button", name="Import", exact=True).click()
        expect(page.get_by_text("Imported 4 matchups")).to_be_visible()

        page.get_by_role("complementary", name="Matchups").get_by_text("Wax On").click()
        page.get_by_role("button", name="Add one Compounding Anger").click()

        page.wait_for_load_state("networkidle")  # the edit is saved
        page.get_by_role("link", name="Print", exact=True).click()
        with page.expect_download() as download:
            page.get_by_role("button", name="Download PDF").first.click()
        data = Path(download.value.path()).read_bytes()
        browser.close()

    assert data.startswith(b"%PDF")
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        text = "\n".join(page.extract_text() or "" for page in pdf.pages)
    assert "Enflame the Firebrand" in text
    assert "Compounding Anger" not in text


def _click_in_place(
    button: Locator, still: list[Locator], shown: Locator, *, comes: bool
) -> None:
    """Click ``button`` and check that neither it nor any of ``still`` moved.

    ``shown`` is what the edit brings (``comes``) or takes away: the boxes are read
    once it has. A network-idle wait would return at once after the first load.
    """
    watched = [button, *still]
    before = [locator.bounding_box() for locator in watched]
    button.click()
    expect(shown).to_be_visible(visible=comes)
    assert [locator.bounding_box() for locator in watched] == before


def test_an_edit_moves_no_control(app_url: str, browser_folder: None) -> None:
    """A second click at the same spot must hit the same button."""
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(headless=True)
        except PlaywrightError as error:
            skip_or_fail(
                f"no browser ({error.message.splitlines()[0]}); just install-browser"
            )
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.goto(app_url)
        page.locator("[data-testid=file-input]").set_input_files(SAGE_PDF)
        page.get_by_role("button", name="Import", exact=True).click()
        expect(page.get_by_text("Imported 4 matchups")).to_be_visible()

        # The matchup: the edit brings a match-deck size flag.
        page.get_by_role("complementary", name="Matchups").get_by_text("Wax On").click()
        # Until then the first matchup of the list is still shown.
        expect(page.get_by_role("heading", name="Wax On")).to_be_visible()
        add = page.get_by_role("button", name="Add one Compounding Anger")
        remove = page.get_by_role("button", name="Remove one Compounding Anger")
        flags = page.get_by_role("region", name="Flags")
        expect(flags).to_be_hidden()
        add.scroll_into_view_if_needed()
        _click_in_place(add, [remove], flags, comes=True)
        _click_in_place(remove, [add], flags, comes=False)

        # The Deck tab: the edit brings the Reset button and wakes the Save bar.
        page.get_by_role("link", name="Deck", exact=True).click()
        cards = page.get_by_role("list", name="Cards")
        out = cards.get_by_role("button", name="Move Compounding Anger to sideboard")
        back = cards.get_by_role("button", name="Move Compounding Anger to main deck")
        reset = cards.get_by_role("button", name="Reset Compounding Anger")
        # The tags are fetched on their own and fill the rows.
        expect(
            cards.get_by_role("button", name="Add tag to Compounding Anger").first
        ).to_be_visible()
        out.first.scroll_into_view_if_needed()
        _click_in_place(out.first, [back.first], reset.first, comes=True)
        expect(page.get_by_role("button", name="Save")).to_be_enabled()
        _click_in_place(back.first, [out.first], reset.first, comes=False)
        browser.close()
