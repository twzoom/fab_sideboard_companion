"""Shared drivers, constants and builders of the ``AppTest`` tests."""

from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from streamlit.testing.v1 import AppTest

from fab_sideboard_companion.changes.sync_target import NEW_DECK
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import Format, Pitch, PlanKind
from fab_sideboard_companion.domain.matchup import PlanKey
from fab_sideboard_companion.engine.suggestions import SharedOpponentTag
from fab_sideboard_companion.importers import InputKind, ParsedExports
from fab_sideboard_companion.importers.fabrary.pdf import (
    FabraryPdfExport,
    PdfCardLine,
    SheetColumn,
)
from fab_sideboard_companion.store import new_cards, plans, repo
from fab_sideboard_companion.store.db import get_engine, get_session
from fab_sideboard_companion.ui import rule_views, services, state
from fab_sideboard_companion.ui.import_box import ImportItem
from fab_sideboard_companion.ui.models import DroppedFile
from fab_sideboard_companion.ui.screens import deck as deck_screen
from tests.factories import FILLERS, SIDE_FILLERS, clean_decklist, sage_decklist

if TYPE_CHECKING:
    from collections.abc import Callable

    import pytest
    from streamlit.testing.v1.element_tree import Button, Selectbox, TextInput

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.importers.fabrary.pdf import FabraryMatchup
    from fab_sideboard_companion.ui import matchup_views


APP = Path(services.__file__).parent.parent / "app.py"


FABRARY = Path(__file__).parents[1] / "fixtures" / "fabrary"


TIMEOUT = 60


SINK_RED = CardKey("Sink Below", Pitch.RED)


STEELBLADE = CardKey("Glistening Steelblade", Pitch.YELLOW)


def pk(hero: str) -> PlanKey:
    """Return the plain matchup's key."""
    return PlanKey(CardKey(hero))


def start() -> AppTest:
    """Run the app once and check it raised nothing."""
    app = AppTest.from_file(str(APP), default_timeout=TIMEOUT).run()
    assert not app.exception, app.exception
    return app


def click(app: AppTest, label: str) -> AppTest:
    """Click the main-area button ``label`` and rerun."""
    button = next(b for b in app.main.button if b.label == label)
    assert not button.disabled, f"{label} is disabled"
    button.click().run()
    assert not app.exception, app.exception
    return app


def pasted(text: str) -> ImportItem:
    """Return the box's item for a pasted card list txt."""
    return ImportItem(InputKind.TEXT, None, len(text.encode()), text)


def dropped_pdf(name: str, data: bytes) -> ImportItem:
    """Return the box's item for a dropped registration pdf."""
    return ImportItem(InputKind.PDF, name, len(data), data)


def fill_box(app: AppTest, *items: ImportItem) -> AppTest:
    """Put items in the Import Deck box (AppTest can't drive the component)."""
    app.session_state[state.IMPORT_ITEMS] = items
    app.run()
    assert not app.exception, app.exception
    return app


def paste_text(app: AppTest, text: str) -> AppTest:
    """Paste a card list txt into the Import Deck box and import it."""
    return click(fill_box(app, pasted(text)), "Import")


# --- Import, sync, delete (pinned card data) ----------------------------------------


def can_save(app: AppTest) -> bool:
    return has_key(app, "deck_edit_save") and not by_key(app, "deck_edit_save").disabled


def answer_loadout(app: AppTest) -> AppTest:
    """Answer the Deck tab's open loadout pick until "Save" is enabled.

    Leaves a pending group empty, else wears an item (one click at a time).
    """
    for _ in range(20):
        if can_save(app):
            break
        buttons = [
            b for b in app.main.button if (b.key or "").startswith("leave_empty")
        ]
        buttons = buttons or [
            b
            for b in app.main.button
            if (b.key or "").startswith("eq__")
            and not b.disabled
            and b.proto.type != "primary"
        ]
        buttons[0].click().run()
        assert not app.exception, app.exception
    return app


def pick_loadout(app: AppTest) -> AppTest:
    """Answer the open deck's loadout pick on the Deck tab and save."""
    return click_key(answer_loadout(app), "deck_edit_save")


# --- Fast app tests on the sample card data ------------------------------------------


def paste(app: AppTest, text: str) -> AppTest:
    """Paste ``text`` into the Import Deck box and import it."""
    return paste_text(app, text)


def saved_deck(text: str) -> int:
    """Create a deck from a sample export through the services; return its id."""
    services.open_library()
    parsed = services.parse_inputs(text, None)
    return services.confirm_sync(services.stage_sync(parsed, NEW_DECK)).deck_id


def open_deck(deck_id: int) -> AppTest:
    """Start the app with ``deck_id`` open."""
    app = AppTest.from_file(str(APP), default_timeout=TIMEOUT)
    app.session_state[state.OPEN_DECK] = deck_id
    app.run()
    assert not app.exception, app.exception
    return app


def click_dialog(app: AppTest, key: str, rerun_spy: list[str]) -> None:
    """Click the dialog button ``key``: it must rerun the whole app."""
    button = next(b for b in app.button if b.key == key)
    rerun_spy.clear()
    button.click().run()
    assert not app.exception, app.exception
    assert "app" in rerun_spy


def import_page() -> AppTest:
    """Start the app on the import page."""
    app = start()
    app.sidebar.button[0].click().run()
    return app


def _share_link(deck_id: int, day: int) -> None:
    """Give the deck the placeholder link and a modified day in February."""
    with get_session(get_engine(services.db_path())) as session:
        deck = repo.get_deck(session, deck_id)
        repo.set_link(session, deck, "01ARZ3NDEKTSV4RRFFQ69G5FAV")
        deck.modified_at = datetime(2026, 2, day, 12, 0, tzinfo=UTC)
        session.commit()


# --- The Default loadout section (#62) ------------------------------------------------

LANTERN = CardKey("Arcane Lantern")


PARRY = CardKey("Parry Blade")


TALISHAR = CardKey("Talishar, the Lost Prince")


FIT_ARENA = "1x Parry Blade\n1x Arcane Lantern"


def by_key(app: AppTest, key: str) -> Button:
    """Return the main-area button with widget ``key``."""
    return next(b for b in app.main.button if b.key == key)


def edits(app: AppTest) -> object:
    """Return the unsaved split moves (``None`` or empty: none)."""
    state_ = app.session_state
    if state.SIDE_EDITS not in state_:
        return None
    return state_[state.SIDE_EDITS]


def has_key(app: AppTest, key: str) -> bool:
    return any(b.key == key for b in app.main.button)


def click_key(app: AppTest, key: str) -> AppTest:
    """Click the main-area button with widget ``key`` and rerun."""
    button = by_key(app, key)
    assert not button.disabled
    button.click().run()
    assert not app.exception, app.exception
    return app


def item(app: AppTest, group: str, name: str, copy: int = 0) -> str:
    """Return the widget key of an item's button in the slot row ``group``."""
    end = f"__{name}__{copy}"
    return next(
        b.key
        for b in app.main.button
        if b.key
        and b.key.startswith("eq__")
        and b.key.split("__")[2] == group
        and b.key.endswith(end)
    )


def _slot(app: AppTest, group: str) -> list[tuple[str, bool]]:
    """Return (item name, highlighted) of the slot row ``group``, as drawn."""
    found: list[tuple[str, bool]] = []
    for button in app.main.button:
        parts = (button.key or "").split("__")
        if parts[0] == "eq" and parts[2] == group:
            found.append((parts[4], button.proto.type == "primary"))
    return found


def worn(app: AppTest, group: str) -> list[str]:
    """Return the highlighted item names of the slot row ``group``."""
    return [name for name, highlighted in _slot(app, group) if highlighted]


def wear(app: AppTest, group: str, name: str) -> AppTest:
    return click_key(app, item(app, group, name))


def edit_new_deck(text: str) -> AppTest:
    """Import ``text`` as a new deck; its Deck tab is the editor."""
    return paste(start(), text)


def sink(app: AppTest, action: str) -> str:
    """Return the widget key of the Sink Below (red) row's ``action`` button."""
    return f"split_{action}_{SINK_RED}"


# --- Review: Deck settings, split mode, Import log (#63) -------------------------------

PDF_SHEET = [
    (1, "Talishar, the Lost Prince", SheetColumn.EQUIPMENT),
    (3, "Sink Below", SheetColumn.WHITE_OR_RED),
    (1, "Hala Goldenhelm", SheetColumn.WHITE_OR_RED),
    (2, "Glistening Steelblade", SheetColumn.YELLOW),
    (2, "Blood on Her Hands", SheetColumn.YELLOW),
]


def pdf_only(
    monkeypatch: pytest.MonkeyPatch,
    sheet: list[tuple[int, str, SheetColumn]] | None = None,
    *,
    hero: str = "Dorinthea Ironsong",
    options: tuple[Format, ...] = (Format.CC, Format.LL),
) -> None:
    """Make the next "Import" read a decklist registration pdf of the sample deck."""
    lines = tuple(
        PdfCardLine(name=name, count=count, column=column, page=1, line=number)
        for number, (count, name, column) in enumerate(sheet or PDF_SHEET, start=1)
    )
    parsed = ParsedExports(
        text=None,
        pdf=FabraryPdfExport(hero=hero, lines=lines, matchups=()),
        hero=hero,
        deck_link=None,
        hero_key=CardKey(hero),
        format=None,
        format_options=options,
    )
    monkeypatch.setattr(services, "parse_items", lambda _items: parsed)


def format_box(app: AppTest) -> Selectbox:
    return next(box for box in app.main.selectbox if box.label == "Format")


def pick_format(app: AppTest, deck_format: Format) -> AppTest:
    format_box(app).set_value(deck_format).run()
    assert not app.exception, app.exception
    return app


def new_deck_as_cc(app: AppTest) -> AppTest:
    """Pick CC on the format step and create the deck."""
    return click(pick_format(app, Format.CC), "Create a new deck")


def subheaders(app: AppTest) -> list[str]:
    return [s.value for s in app.subheader]


# --- The format of a registration-pdf-only new deck (#40) ---------------------------


def button(app: AppTest, text: str) -> Button:
    return next(b for b in app.main.button if b.label == text)


# --- Matchup import (#18) ------------------------------------------------------------

BLOOD_YELLOW = CardKey("Blood on Her Hands", Pitch.YELLOW)


SWAP = ((+1, SINK_RED), (-1, BLOOD_YELLOW))


ANOTHOS = CardKey("Anothos")


BALL_BREAKER = CardKey("Ball Breaker")


GRAVY = CardKey("Gravy Bones, Shipwrecked Looter")


KANO_NAME = "Kano"


SCURV_NAME = "Scurv, Stowaway"


BRAVO = CardKey("Bravo, Star of the Show")


SPARES = [
    (1, "Anothos", SheetColumn.EQUIPMENT),
    (1, "Ball Breaker", SheetColumn.EQUIPMENT),
]


def pdf_with(*matchups: FabraryMatchup, spares: bool = False) -> ParsedExports:
    """Return the parsed registration pdf of the sample deck with ``matchups``."""
    lines = tuple(
        PdfCardLine(name=name, count=count, column=column, page=1, line=number)
        for number, (count, name, column) in enumerate(
            PDF_SHEET + (SPARES if spares else []), start=1
        )
    )
    hero = "Dorinthea Ironsong"
    return ParsedExports(
        text=None,
        pdf=FabraryPdfExport(hero=hero, lines=lines, matchups=matchups),
        hero=hero,
        deck_link=None,
        hero_key=CardKey(hero),
        format=None,
        format_options=(Format.CC, Format.LL),
    )


def read_pdf(monkeypatch: pytest.MonkeyPatch, parsed: ParsedExports) -> None:
    """Make the import read ``parsed`` as the dropped decklist registration pdf."""
    monkeypatch.setattr(services, "parse_items", lambda _items: parsed)
    monkeypatch.setattr(services, "parse_inputs", lambda _text, _file: parsed)


def drop_in_settings(monkeypatch: pytest.MonkeyPatch, parsed: ParsedExports) -> None:
    """Make Deck settings' uploader hand over one PDF, read as ``parsed``."""
    files = [DroppedFile("deck.pdf", 10, b"%PDF-1.4")]
    monkeypatch.setattr(
        deck_screen, "settings_dropped", lambda: files.pop() if files else None
    )
    read_pdf(monkeypatch, parsed)


def sideboard_deck(db: CardDatabase) -> int:
    """Save the sample deck with a sideboard Sink Below, Anothos and Ball Breaker."""
    services.open_library()
    decklist = DeckList(
        CardKey("Dorinthea Ironsong"),
        db,
        main={
            SINK_RED: 2,
            STEELBLADE: 2,
            BLOOD_YELLOW: 2,
            CardKey("Hala Goldenhelm"): 1,
        },
        side_cards={SINK_RED: 1},
        default_loadout={CardKey("Talishar, the Lost Prince"): 1},
        side_equipment={ANOTHOS: 1, BALL_BREAKER: 1},
    )
    with get_session(get_engine(services.db_path())) as session:
        deck = repo.create_deck(
            session,
            name="Dori",
            deck_format=Format.CC,
            decklist=decklist,
            card_db_version="sample-1",
        )
        session.commit()
        assert deck.id is not None
        return deck.id


def import_screen(
    app: AppTest, monkeypatch: pytest.MonkeyPatch, *matchups: FabraryMatchup
) -> AppTest:
    """Drop a PDF with ``matchups`` into Deck settings; the import screen opens."""
    drop_in_settings(monkeypatch, pdf_with(*matchups, spares=True))
    app = app.run()
    assert not app.exception, app.exception
    assert [t.value for t in app.title] == ["Import Fabrary matchups · Dori"], [
        e.value for e in app.error
    ]
    return app


def matchup_names(deck_id: int) -> list[str]:
    """Return the Fabrary names of the deck's stored matchups."""
    with get_session(get_engine(services.db_path())) as session:
        deck = repo.get_deck(session, deck_id)
        return sorted(m.fabrary_name or "" for m in plans.list_matchups(session, deck))


# --- Tags tab (#19) -----------------------------------------------------------------

GRAVY_NAME = "Gravy Bones, Shipwrecked Looter"


BRAVO_NAME = "Bravo, Star of the Show"


DORI_NAME = "Dorinthea Ironsong"


def add_opp_tag(app: AppTest, name: str, heroes: list[str]) -> AppTest:
    """Fill the New opponent tag form and press "Add tag"."""
    app.text_input(key="opp_new_name").set_value(name)
    app.multiselect(key="opp_new_heroes").set_value(heroes)
    return click(app, "Add tag")


# --- Rules tab (#19) ----------------------------------------------------------------


def draft_rule(
    deck_id: int, name: str, tag: str = "aggro", cut: CardKey = SINK_RED
) -> str:
    """Save a general add/cut rule through the services; return its id."""
    draft = rule_views.RuleDraft(
        name=name,
        opponent_tags=(tag,),
        actions=(rule_views.AddCutDraft(1, key=cut, add=False),),
        next_uid=2,
    )
    assert services.save_rule(deck_id, draft, None) == ()
    return services.rules_tab(deck_id)[-1].rule_id


def rule_select(app: AppTest, suffix: str) -> Selectbox:
    """Return the editor's one selectbox whose key ends in ``suffix``."""
    found = [
        w
        for w in app.selectbox
        if w.key and w.key.startswith("redit_") and w.key.endswith(suffix)
    ]
    assert len(found) == 1, (suffix, [w.key for w in app.selectbox])
    return found[0]


def rule_name(app: AppTest) -> TextInput:
    """Return the editor's name box."""
    found = [
        w
        for w in app.text_input
        if w.key and w.key.startswith("redit_") and w.key.endswith("_name")
    ]
    assert len(found) == 1, [w.key for w in app.text_input]
    return found[0]


def press(app: AppTest, label: str) -> AppTest:
    """Click the one main-area button labeled ``label``."""
    found = [b for b in app.main.button if b.label == label]
    assert len(found) == 1, (label, [b.label for b in app.main.button])
    found[0].click().run()
    assert not app.exception, app.exception
    return app


def add_rule_action(app: AppTest, kind: str) -> AppTest:
    """Pick ``kind`` in "Add an action" and press "Add action"."""
    rule_select(app, "_kind").set_value(kind).run()
    return press(app, "Add action")


# --- Matchups tab and matchup page (#20) -----------------------------------------------


def saved_clean_deck(
    clean_db: CardDatabase, name: str = "Gravy", deck_format: Format = Format.CC
) -> int:
    """Save the legal 60-card CC or 40-card SAGE deck; return its id.

    A SAGE deck needs ``sage_db`` as ``clean_db``.
    """
    services.open_library()
    if deck_format is Format.SAGE:
        decklist = sage_decklist(clean_db)
    else:
        decklist = clean_decklist(clean_db)
    with get_session(get_engine(services.db_path())) as session:
        deck = repo.create_deck(
            session,
            name=name,
            deck_format=deck_format,
            decklist=decklist,
            card_db_version=clean_db.version or "sample-1",
        )
        session.commit()
        assert deck.id is not None
        return deck.id


# --- Matchup page: settings, result, flags, delete (#20 plan 5) -----------------------


def swap_draft(outs: list[CardKey], ins: list[CardKey]) -> rule_views.RuleDraft:
    """Return a hero draft with one concrete swap (one copy per card)."""
    action = rule_views.ConcreteSwapDraft(
        1,
        outs=tuple(rule_views.SwapRow(10 + i, k, 1) for i, k in enumerate(outs)),
        ins=tuple(rule_views.SwapRow(20 + i, k, 1) for i, k in enumerate(ins)),
    )
    return rule_views.RuleDraft(actions=(action,), next_uid=2)


def warn(deck_id: int, hero: str) -> None:
    """Give the hero's clean-deck matchup one warning (a hero rule's swap)."""
    draft = swap_draft(*pitch_swap())
    assert services.save_rule(deck_id, draft, None, plan=pk(hero)) == ()


def matchup_with_swap(
    clean_db: CardDatabase, outs: list[CardKey], ins: list[CardKey]
) -> int:
    """Save the clean deck with a matchup against Bravo and one swap in a hero rule."""
    deck_id = saved_clean_deck(clean_db)
    services.create_matchup(deck_id, BRAVO_NAME)
    assert (
        services.save_rule(deck_id, swap_draft(outs, ins), None, plan=pk(BRAVO_NAME))
        == ()
    )
    return deck_id


def open_page(deck_id: int) -> AppTest:
    """Open the deck and then its matchup against Bravo."""
    app = open_deck(deck_id)
    return click_key(app, f"mlist_open_{BRAVO_NAME}")


def page_view(deck_id: int) -> matchup_views.MatchupPageView:
    """Return the stored state of the Bravo page."""
    view = services.matchup_page(deck_id, pk(BRAVO_NAME))
    assert view is not None
    return view


def markdown_values(app: AppTest) -> list[str]:
    """Return the value of every markdown element on the page."""
    return [m.value for m in app.markdown]


def pitch_swap() -> tuple[list[CardKey], list[CardKey]]:
    """Return a swap that shifts the pitch curve (one warning)."""
    return [FILLERS[0]], [SIDE_FILLERS[1]]


# --- PDF export page (#23) -------------------------------------------------------------


def use_cards(monkeypatch: pytest.MonkeyPatch, cards: CardDatabase) -> None:
    """Switch the running app to other card data."""
    monkeypatch.setattr(
        services,
        "library",
        lambda: services.Library(get_engine(services.db_path()), cards),
    )


# --- Forked decks (#35) -------------------------------------------------------------


def fork_source(text_export: Callable[..., str]) -> int:
    """Save a deck with a role tag and a matchup; return its id."""
    deck_id = saved_deck(text_export(name="Source").split("\nSee the full")[0])
    services.set_role_tags(deck_id, SINK_RED, ["slow"])
    services.create_matchup(deck_id, GRAVY_NAME)
    return deck_id


def fork_page(text_export: Callable[..., str]) -> AppTest:
    """Paste an export without a link: the target page lists the saved decks."""
    export = text_export(name="Fork").split("\nSee the full")[0]
    return paste(import_page(), export)


def copy_box(app: AppTest) -> Selectbox:
    return app.main.selectbox(key=state.CHOICE_COPY)


def start_fork(app: AppTest, source: int | None) -> AppTest:
    """Choose "Create a new deck" (with ``source`` to copy) and continue."""
    app.main.radio[0].set_value("Create a new deck").run()
    if source is not None:
        copy_box(app).set_value(source).run()
    return click(app, "Continue")


# --- Rule suggestions (#38) -------------------------------------------------------------


def bring_in(count: int) -> rule_views.RuleDraft:
    """Return a hero draft swapping ``count`` copies of a filler for a side filler."""
    action = rule_views.ConcreteSwapDraft(
        1,
        outs=(rule_views.SwapRow(10, FILLERS[0], count),),
        ins=(rule_views.SwapRow(20, SIDE_FILLERS[1], count),),
    )
    return rule_views.RuleDraft(actions=(action,), next_uid=2)


def suggesting_deck(
    clean_db: CardDatabase, decklist: DeckList | None = None
) -> tuple[int, int]:
    """Save Bravo (one copy swapped) and Dorinthea (two), both tagged "aggro".

    Return the deck id and the list position of the opponent tag suggestion.
    """
    deck_id = saved_clean_deck(clean_db)
    if decklist is not None:
        with get_session(get_engine(services.db_path())) as session:
            deck = repo.create_deck(
                session,
                name="Heads",
                deck_format=Format.CC,
                decklist=decklist,
                card_db_version="sample-1",
            )
            session.commit()
            assert deck.id is not None
            deck_id = deck.id
    for hero, count in ((BRAVO_NAME, 1), (DORI_NAME, 2)):
        services.create_matchup(deck_id, hero)
        assert services.save_rule(deck_id, bring_in(count), None, plan=pk(hero)) == ()
    services.add_opponent_tag(deck_id, "aggro", [BRAVO_NAME, DORI_NAME])
    return deck_id, tag_row(deck_id)


def tag_row(deck_id: int) -> int:
    """Return the list position of the shared opponent tag suggestion."""
    return next(
        index
        for index, row in enumerate(services.suggestions(deck_id))
        if isinstance(row.suggestion, SharedOpponentTag)
    )


# --- New sideboard card suggestions (#130) -------------------------------------------


def new_card_deck(clean_db: CardDatabase) -> int:
    """Save two matchups bringing in the twin of the new card ``SIDE_FILLERS[0]``."""
    deck_id = saved_clean_deck(clean_db)
    new, twin = SIDE_FILLERS[0], SIDE_FILLERS[1]
    services.set_role_tags(deck_id, new, ["wall"])
    services.set_role_tags(deck_id, twin, ["wall"])
    for hero in (BRAVO_NAME, DORI_NAME):
        services.create_matchup(deck_id, hero)
        draft = swap_draft([FILLERS[0]], [twin])
        assert services.save_rule(deck_id, draft, None, plan=pk(hero)) == ()
    with get_session(get_engine(services.db_path())) as session:
        new_cards.add_new_cards(session, repo.get_deck(session, deck_id), [new])
        session.commit()
    return deck_id


def new_card_keys(app: AppTest) -> set[str]:
    keys = (b.key or "" for b in app.main.button)
    return {key for key in keys if key.startswith(("nc_", "mu_nc_"))}


FIRST_BRAVO = PlanKey(CardKey(BRAVO_NAME), PlanKind.FIRST)
