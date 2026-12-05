"""``AppTest`` tests of the target page: format step and forked decks."""

from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.cards.database import CardDatabase
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import Format
from fab_sideboard_companion.store import plans, repo
from fab_sideboard_companion.store.db import get_engine, get_session, resolve_db_path
from fab_sideboard_companion.ui import services, state, views
from tests.ui.app_helpers import (
    BRAVO,
    FABRARY,
    GRAVY_NAME,
    SINK_RED,
    _share_link,
    button,
    click,
    copy_box,
    dropped_pdf,
    fill_box,
    fork_page,
    fork_source,
    format_box,
    import_page,
    new_deck_as_cc,
    open_deck,
    paste,
    pdf_only,
    pick_format,
    saved_deck,
    start,
    start_fork,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from streamlit.testing.v1 import AppTest


# --- Fast app tests on the sample card data ------------------------------------------


def test_choice_preselects_link_match(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    older = saved_deck(text_export(name="Older"))
    unlinked = text_export(name="Newer").split("\nSee the full")[0]
    newer = saved_deck(unlinked)
    saved_deck(text_export(name="Plain").split("\nSee the full")[0])
    _share_link(older, 1)
    _share_link(newer, 5)
    app = paste(import_page(), text_export(name="Fabrary version"))
    assert [t.value for t in app.title] == ["Where should this export go?"]
    assert "2 saved decks have this export's Fabrary link" in app.info[0].value
    box = app.main.selectbox(key=state.CHOICE_DECK)
    assert box.value == newer
    now = datetime.now(UTC)  # local time zone: the shown time depends on it
    when = [
        views.format_modified(datetime(2026, 2, d, 12, tzinfo=UTC), now=now)
        for d in (5, 1)
    ]
    assert box.options[:2] == [
        f"Newer (Classic Constructed) · same link · modified {when[0]}",
        f"Older (Classic Constructed) · same link · modified {when[1]}",
    ]
    assert box.options[2].startswith("Plain (Classic Constructed) · modified ")
    captions = [c.value for c in app.main.caption]
    assert any(
        c.startswith("Preselected: the most recently modified deck with this link.")
        for c in captions
    )
    app = click(app, "Continue")
    assert next(t.value for t in app.title).startswith("Review the sync into Newer")


# --- Review: Deck settings, split mode, Import log (#63) -------------------------------


def new_pdf_review(monkeypatch: pytest.MonkeyPatch) -> AppTest:
    pdf_only(monkeypatch)
    return new_deck_as_cc(paste(start(), "pdf"))


# --- The format of a registration-pdf-only new deck (#40) ---------------------------

NO_SAVED_DECK = (
    "Nothing is saved yet. No saved deck has the hero {}, so this export becomes a "
    "new deck."
)


FORMAT_CAPTION = (
    "A decklist registration pdf states no format, and {} is legal in Classic "
    "Constructed and Living Legend. Later syncs keep the format you pick."
)


NOWHERE_WARNING = (
    "{} is not legal in any format. Pick the format the deck is for: the deck page "
    "will show the hero's legality error."
)


def format_line(app: AppTest) -> str:
    return next(m.value for m in app.markdown if "**Format:**" in m.value)


@pytest.mark.slow
def test_pdf_only_new_deck_asks_for_the_format(pinned_card_db: CardDatabase) -> None:
    data = (FABRARY / "deck1.pdf").read_bytes()
    app = click(fill_box(import_page(), dropped_pdf("deck1.pdf", data)), "Import")
    assert [t.value for t in app.title] == ["Where should this export go?"]
    assert "**Format:** choose below" in format_line(app)
    assert [i.value for i in app.info] == [NO_SAVED_DECK.format("Zyggy Starlight")]
    box = format_box(app)
    assert box.options == ["Classic Constructed", "Living Legend"]
    assert box.value is None
    assert box.placeholder == "Choose a format"
    assert FORMAT_CAPTION.format("Zyggy Starlight") in [c.value for c in app.caption]
    assert not app.warning
    assert button(app, "Create a new deck").disabled
    app = click(pick_format(app, Format.LL), "Create a new deck")
    assert any("Living Legend" in c.value for c in app.main.caption)
    assert [deck.format for deck in services.list_decks()] == [Format.LL]


def test_pdf_only_format_with_saved_decks(
    sample_app: None, text_export: Callable[..., str], monkeypatch: pytest.MonkeyPatch
) -> None:
    saved_deck(text_export())
    app = import_page()
    pdf_only(monkeypatch)
    app = paste(app, "pdf")
    order = [
        getattr(el, "label", "") for el in app.main if el.type in {"radio", "selectbox"}
    ]
    assert order == [
        "Where should this export go?",
        "Format",
        "Copy plan from",
        "Deck with Dorinthea Ironsong (any format)",
    ]
    captions = list(app.main.radio[0].proto.captions)
    assert captions[0] == "Named after the hero: Dorinthea Ironsong"
    assert FORMAT_CAPTION.format("Dorinthea Ironsong") not in [
        c.value for c in app.main.caption
    ]
    assert format_box(app).disabled
    assert button(app, "Continue").disabled
    app.main.radio[0].set_value("Sync into an existing deck").run()
    assert format_box(app).disabled
    app.main.radio[0].set_value("Create a new deck").run()
    assert not format_box(app).disabled
    assert button(app, "Continue").disabled
    app = click(pick_format(app, Format.LL), "Continue")
    assert Format.LL in [deck.format for deck in services.list_decks()]


def test_pdf_only_format_with_other_hero_decks(
    sample_app: None, text_export: Callable[..., str], monkeypatch: pytest.MonkeyPatch
) -> None:
    saved_deck(text_export())
    app = import_page()
    pdf_only(monkeypatch, hero=BRAVO.name)
    app = paste(app, "pdf")
    assert not app.main.radio
    assert app.info[0].value.endswith(
        f"No saved deck has the hero {BRAVO.name}, so this export becomes a new deck."
    )
    assert format_box(app).value is None
    assert FORMAT_CAPTION.format(BRAVO.name) in [c.value for c in app.main.caption]
    assert [b.label for b in app.main.button] == ["Create a new deck", "Cancel"]
    assert button(app, "Create a new deck").disabled
    app = pick_format(app, Format.CC)
    assert not button(app, "Create a new deck").disabled


@pytest.mark.parametrize("with_saved_deck", [False, True])
def test_pdf_only_hero_legal_nowhere_lists_every_format(
    sample_app: None,
    db: CardDatabase,
    text_export: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
    *,
    with_saved_deck: bool,
) -> None:
    if with_saved_deck:
        saved_deck(text_export())
    cards = {card.key: card for card in db}
    hero = CardKey("Dorinthea Ironsong")
    cards[hero] = cards[hero].model_copy(update={"legality": {}})
    nowhere = CardDatabase(cards, version=db.version)
    monkeypatch.setattr(
        services,
        "library",
        lambda: services.Library(get_engine(services.db_path()), nowhere),
    )
    app = import_page() if with_saved_deck else start()
    pdf_only(monkeypatch, options=tuple(Format))
    app = paste(app, "pdf")
    go = "Create a new deck"
    if with_saved_deck:
        app.main.radio[0].set_value(go).run()
        go = "Continue"
    assert format_box(app).options == [
        "Classic Constructed",
        "Silver Age",
        "Living Legend",
    ]
    assert NOWHERE_WARNING.format(hero.name) in [w.value for w in app.warning]
    assert not any("states no format, and" in c.value for c in app.caption)
    assert button(app, go).disabled
    app = click(pick_format(app, Format.LL), go)
    assert any(f"{hero.name} is not legal in LL" in e.value for e in app.error)


def test_pdf_only_sync_does_not_ask(
    sample_app: None, text_export: Callable[..., str], monkeypatch: pytest.MonkeyPatch
) -> None:
    app = open_deck(saved_deck(text_export()))
    pdf_only(monkeypatch)
    app.sidebar.button[0].click().run()
    app = paste(app, "pdf")
    assert format_box(app).disabled  # the sync is preselected
    app = click(app, "Continue")
    assert [t.value for t in app.title] == ["Review the sync into Test deck"]
    assert not [b for b in app.selectbox if b.label == "Format"]
    staged = app.session_state[state.STAGED]
    assert staged.format is Format.CC


# --- Forked decks (#35) -------------------------------------------------------------


def stored_plan(name: str) -> tuple[frozenset[tuple[CardKey, str]], list[CardKey]]:
    """Return the role tags and matchup heroes stored for the deck ``name``."""
    with get_session(get_engine(resolve_db_path())) as session:
        deck = next(d for d in repo.list_decks(session) if d.name == name)
        tags = plans.load_tags(session, deck)
        heroes = [m.hero for m in plans.list_matchups(session, deck)]
    return tags.role, heroes


def test_fork_picker_lists_same_hero_decks_and_copies(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    source = fork_source(text_export)
    app = fork_page(text_export)
    box = copy_box(app)
    assert box.label == "Copy plan from"
    assert box.disabled  # no radio answer yet
    assert box.value is None
    app.main.radio[0].set_value("Create a new deck").run()
    box = copy_box(app)
    assert not box.disabled
    assert len(box.options) == 1
    assert box.options[0].startswith("Source (Classic Constructed)")
    app = start_fork(app, source)
    assert any(
        "Plan copied from Source" in i.value and "matchups: 1" in i.value
        for i in app.info
    )
    roles, heroes = stored_plan("Fork")
    assert roles == {(SINK_RED, "slow")}
    assert heroes == [CardKey(GRAVY_NAME)]


def test_fork_without_a_pick_copies_nothing(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    fork_source(text_export)
    app = start_fork(fork_page(text_export), None)
    assert not any("Plan copied" in i.value for i in app.info)
    assert stored_plan("Fork") == (frozenset(), [])


def test_picker_is_disabled_and_ignored_for_a_sync(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    source = fork_source(text_export)
    app = fork_page(text_export)
    app.main.radio[0].set_value("Create a new deck").run()
    copy_box(app).set_value(source).run()
    app.main.radio[0].set_value("Sync into an existing deck").run()
    assert copy_box(app).disabled
    app.main.selectbox(key=state.CHOICE_DECK).set_value(source).run()
    app = click(app, "Continue")
    assert app.session_state[state.COPY_CHOICE] is None
    assert not any("Plan copied" in i.value for i in app.info)


def test_no_picker_without_a_same_hero_deck(
    sample_app: None, text_export: Callable[..., str]
) -> None:
    app = paste(import_page(), text_export(name="First"))
    assert state.CHOICE_COPY not in {s.key for s in app.main.selectbox}


def test_fork_from_another_format(
    sample_app: None, text_export: Callable[..., str], monkeypatch: pytest.MonkeyPatch
) -> None:
    ll_text = text_export(name="Source").replace("Classic Constructed", "Living Legend")
    unlinked = ll_text.split("\nSee the full")[0]
    source = saved_deck(unlinked)
    services.create_matchup(source, GRAVY_NAME)
    pdf_only(monkeypatch)
    app = paste(import_page(), "pdf")
    app.main.radio[0].set_value("Create a new deck").run()
    pick_format(app, Format.CC)
    box = copy_box(app)
    assert box.options[0].startswith("Source (Living Legend)")  # any format is listed
    box.set_value(source).run()
    app = click(app, "Continue")
    assert any("Plan copied from Source" in i.value for i in app.info)
    assert stored_plan("Dorinthea Ironsong")[1] == [CardKey(GRAVY_NAME)]
