"""The browser tests of the looks: alignment and colors that only a real layout shows."""

from pathlib import Path

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Locator, Page, expect, sync_playwright

from tests.browser.browser_helpers import skip_or_fail

SAGE_PDF = Path(__file__).parents[1] / "fixtures" / "fabrary" / "sage.pdf"

CONTRAST = """element => {
  const channels = color => color.match(/[\\d.]+/g).map(Number);
  const light = color => {
    const [r, g, b] = channels(color).map(c => {
      const s = c / 255;
      return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  let node = element;
  let back = "rgb(255, 255, 255)";
  while (node) {
    const color = getComputedStyle(node).backgroundColor;
    if ((channels(color)[3] ?? 1) > 0) { back = color; break; }
    node = node.parentElement;
  }
  const [low, high] = [light(getComputedStyle(element).color), light(back)].sort();
  return (high + 0.05) / (low + 0.05);
}"""


def _import(page: Page, app_url: str) -> None:
    page.goto(app_url)
    page.locator("[data-testid=file-input]").set_input_files(SAGE_PDF)
    page.get_by_role("button", name="Import", exact=True).click()
    expect(page.get_by_text("Imported 4 matchups")).to_be_visible()
    page.get_by_role("complementary", name="Matchups").get_by_text("Wax On").click()
    expect(page.get_by_role("heading", name="Wax On")).to_be_visible()


def _add_fai(page: Page) -> None:
    """Start a matchup against Fai, one card short of the deck's target.

    The grid shows only heroes of the mini card set, and Fai is its one hero.
    """
    page.locator("button[aria-expanded=false]", has_text="Not started").click()
    page.locator('button[title="Create its matchup"]').first.click()
    expect(page.get_by_role("heading", name="Fai", exact=True)).to_be_visible()
    page.get_by_role("button", name="Remove one Compounding Anger").click()
    expect(page.get_by_text("39 of 40 cards")).to_be_visible()
    page.wait_for_load_state("networkidle")  # the edit is saved


def _box(locator: Locator) -> tuple[float, float, float]:
    """Return the left edge, top and width."""
    box = locator.bounding_box()
    assert box is not None
    return box["x"], box["y"], box["width"]


def _middle(locator: Locator) -> float:
    x, _, width = _box(locator)
    return x + width / 2


def test_layout_holds(app_url: str, browser_folder: None) -> None:
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(headless=True)
        except PlaywrightError as error:
            skip_or_fail(
                f"no browser ({error.message.splitlines()[0]}); just install-browser"
            )
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        _import(page, app_url)

        # Equipment: one left edge, the label on the first line of the buttons.
        slots = page.get_by_role("region", name="Equipment").locator("h3 ~ div")
        expect(slots.first).to_be_visible()
        edges = set()
        for slot in slots.all():
            _, label_top, _ = _box(slot.locator("p").first)
            left, button_top, _ = _box(slot.get_by_role("button").first)
            edges.add(left)
            assert label_top == button_top
        assert len(edges) == 1

        _add_fai(page)

        # The view switch stays where it is.
        switch = page.get_by_role("radiogroup", name="Matchups view")
        places = [_box(switch)]
        page.get_by_text("Shared rules", exact=True).click()
        expect(page.get_by_role("region", name="Shared rules")).to_be_visible()
        places.append(_box(switch))
        page.get_by_text("All matchups", exact=True).click()
        grid = page.get_by_role("table", name="All matchups")
        expect(grid).to_be_visible()
        places.append(_box(switch))
        assert places[0] == places[1] == places[2]

        head = grid.locator("thead th").nth(1)
        assert abs(_middle(head.locator("span[aria-hidden]")) - _middle(head)) <= 1
        browser.close()


def test_colors_are_readable(app_url: str, browser_folder: None) -> None:
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(headless=True)
        except PlaywrightError as error:
            skip_or_fail(
                f"no browser ({error.message.splitlines()[0]}); just install-browser"
            )
        page = browser.new_page(color_scheme="light")
        _import(page, app_url)

        # Warning texts: the card count, its status line in the list, the grid's size.
        _add_fai(page)
        assert page.get_by_text("39 of 40 cards").evaluate(CONTRAST) >= 4.5
        status = page.locator("small[data-warn=true]").first
        assert status.evaluate(CONTRAST) >= 4.5
        page.get_by_text("All matchups", exact=True).click()
        short = page.locator("thead [data-short]").first
        assert short.evaluate(CONTRAST) >= 4.5

        # Dark mode: a destructive button reads as red.
        page.emulate_media(color_scheme="dark")
        page.get_by_role("link", name="Decks", exact=True).click()
        delete = page.get_by_role("button", name="Delete", exact=True)
        color = delete.evaluate("element => getComputedStyle(element).color")
        red, green, blue = (int(c) for c in color[4:-1].split(","))
        assert red - max(green, blue) > 60
        browser.close()
