"""The one browser test: import a Fabrary pdf, edit a matchup, print the PDF."""

import io
from pathlib import Path

import pdfplumber
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import expect, sync_playwright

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
        paper = page.get_by_role("complementary", name="How it prints")
        expect(paper).to_contain_text("Compounding Anger")
        page.get_by_role("button", name="Add one Compounding Anger").click()
        expect(paper).not_to_contain_text("Compounding Anger")
        expect(paper).to_contain_text("Enflame the Firebrand")

        page.get_by_role("link", name="Print").click()
        with page.expect_download() as download:
            page.get_by_role("button", name="Download PDF").first.click()
        data = Path(download.value.path()).read_bytes()
        browser.close()

    assert data.startswith(b"%PDF")
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        text = "\n".join(page.extract_text() or "" for page in pdf.pages)
    assert "Enflame the Firebrand" in text
    assert "Compounding Anger" not in text
