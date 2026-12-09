"""``AppTest`` tests of rule suggestions."""

import dataclasses
from typing import TYPE_CHECKING

import pytest

from fab_sideboard_companion.domain.decklist import DeckList
from fab_sideboard_companion.domain.enums import MatchupStatus
from fab_sideboard_companion.domain.pitch_warning import PitchWarningSettings
from fab_sideboard_companion.domain.rules import Side
from fab_sideboard_companion.domain.tags import GO_FIRST
from fab_sideboard_companion.ui import rule_views, services, state
from tests.factories import SAMPLE_HERO, SPARE_HEAD, clean_decklist
from tests.ui.app_helpers import (
    BLOOD_YELLOW,
    BRAVO,
    BRAVO_NAME,
    DORI_NAME,
    GRAVY_NAME,
    SINK_RED,
    SWAP,
    bring_in,
    click_key,
    heroes_of,
    inbox_screen,
    open_deck,
    pk,
    saved_clean_deck,
    sideboard_deck,
    suggesting_deck,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from streamlit.testing.v1 import AppTest

    from fab_sideboard_companion.cards.database import CardDatabase
    from fab_sideboard_companion.engine.suggestions import Suggestion
    from fab_sideboard_companion.importers.fabrary.pdf import FabraryMatchup
    from fab_sideboard_companion.ui import suggestion_views


# --- Rule suggestions -------------------------------------------------------------------


def suggestion_count(app: AppTest) -> str:
    """Return the label of the Rules tab's suggestions list ("" without one)."""
    found = [e.label for e in app.expander if e.label.startswith("Suggestions")]
    return found[0] if found else ""


@pytest.mark.parametrize("choice", ["keep", "accept"])
def test_suggestion_preview_apply(
    clean_app: None, clean_db: CardDatabase, choice: str
) -> None:
    deck_id, row = suggesting_deck(clean_db)
    app = click_key(open_deck(deck_id), f"sg_preview_{row}")
    assert app.session_state[state.PAGE] == state.Page.SUGGESTION
    assert app.subheader[0].value.startswith("New general rule: vs aggro")
    assert "1 moves its swaps into the rule" in app.caption[0].value
    radio = app.radio(key=f"sg_keep_{DORI_NAME}")
    assert radio.value == "keep"  # two copies there, the rule has one
    radio.set_value(choice).run()
    assert services.rules_tab(deck_id) == []  # nothing saved before Apply
    assert any("59" in e.value for e in app.error)  # a new Error, not a warning
    app = click_key(app, "sg_apply")
    assert app.session_state[state.PAGE] == state.Page.HOME
    assert len(services.rules_tab(deck_id)) == 1
    dori = services.matchup_page(deck_id, pk(DORI_NAME))
    assert dori is not None
    assert dori.result is not None
    assert dori.result.match_deck_count == (60 if choice == "keep" else 59)


def test_suggestion_cancel_writes_nothing(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id, row = suggesting_deck(clean_db)
    before = services.matchup_page(deck_id, pk(DORI_NAME))
    app = click_key(open_deck(deck_id), f"sg_preview_{row}")
    app = click_key(app, "sg_cancel")
    assert app.session_state[state.PAGE] == state.Page.HOME
    assert services.rules_tab(deck_id) == []
    assert services.matchup_page(deck_id, pk(DORI_NAME)) == before


def test_suggestion_dismiss_until_pattern_changes(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id, row = suggesting_deck(clean_db)
    total = len(services.suggestions(deck_id))
    app = open_deck(deck_id)
    assert suggestion_count(app) == f"Suggestions ({total})"
    app = click_key(app, f"sg_dismiss_{row}")
    assert suggestion_count(app) == (f"Suggestions ({total - 1})" if total > 1 else "")
    section = services.matchup_rules(deck_id, pk(BRAVO_NAME))
    assert section is not None
    [rule] = [r.rule_id for r in section.hero_rules]
    assert services.save_rule(deck_id, bring_in(2), rule, plan=pk(BRAVO_NAME)) == ()
    app.run()
    assert (
        suggestion_count(app) == f"Suggestions ({len(services.suggestions(deck_id))})"
    )


def test_suggestion_needs_loadout_choice(
    clean_app: None, clean_db: CardDatabase
) -> None:
    base = clean_decklist(clean_db)
    two_heads = DeckList(
        SAMPLE_HERO,
        clean_db,
        main=dict(base.main),
        side_cards=dict(base.side_cards),
        default_loadout={**base.default_loadout, SPARE_HEAD: 1},
    )
    deck_id, row = suggesting_deck(clean_db, two_heads)
    app = click_key(open_deck(deck_id), f"sg_preview_{row}")
    assert any("Pick the default loadout" in i.value for i in app.info)
    assert "sg_apply" not in {b.key for b in app.main.button}


@pytest.mark.parametrize("button", ["sg_offer_review", "sg_offer_dismiss"])
def test_suggestions_offered_after_matchup_import(
    sample_app: None,
    monkeypatch: pytest.MonkeyPatch,
    db: CardDatabase,
    matchup_block: Callable[..., FabraryMatchup],
    button: str,
) -> None:
    deck_id = sideboard_deck(db)
    services.create_matchup(deck_id, DORI_NAME)
    lines = (
        rule_views.LineDraft(10, Side.REMOVE, key=BLOOD_YELLOW),
        rule_views.LineDraft(20, Side.ADD, key=SINK_RED),
    )
    draft = rule_views.RuleDraft(lines=lines, next_uid=30)
    assert services.save_rule(deck_id, draft, None, plan=pk(DORI_NAME)) == ()
    services.add_opponent_tag(deck_id, "aggro", [BRAVO_NAME, DORI_NAME])
    assert services.suggestions(deck_id) == ()  # one matchup is no pattern
    app = inbox_screen(deck_id, matchup_block("Wide", *SWAP))
    heroes_of(app, "Wide").select(BRAVO).run()
    app = click_key(app, "mi_create_Wide")
    assert any("found in your matchups" in m.value for m in app.markdown)
    app = click_key(app, button)
    assert not any("found in your matchups" in m.value for m in app.markdown)
    opened = next(e for e in app.expander if e.label.startswith("Suggestions"))
    assert opened.proto.expanded is (button == "sg_offer_review")


def matchup_flags(app: AppTest) -> list[str]:
    """Return the texts of the matchup page's rule suggestion flags."""
    return [i.value for i in app.info if i.value.startswith("Rule suggestion:")]


def on_matchup(deck_id: int, hero: str) -> AppTest:
    """Open the matchup page against ``hero``."""
    return click_key(open_deck(deck_id), f"mlist_open_{hero}")


def test_matchup_page_flags_only_its_suggestions(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id, _ = suggesting_deck(clean_db)
    services.create_matchup(deck_id, GRAVY_NAME)  # in no pattern
    services.set_pitch_warning(PitchWarningSettings(enabled=False))  # only suggestions
    app = on_matchup(deck_id, BRAVO_NAME)
    assert len(matchup_flags(app)) == len(services.suggestions(deck_id)) > 0
    assert any("heroes tagged **aggro**" in text for text in matchup_flags(app))
    assert any(s.value == "Flags" for s in app.subheader)
    page = services.matchup_page(deck_id, pk(BRAVO_NAME))
    assert page is not None
    assert page.status is MatchupStatus.READY  # info only
    app = click_key(click_key(app, "mu_back"), f"mlist_open_{GRAVY_NAME}")
    assert matchup_flags(app) == []


def test_matchup_flags_hidden_while_editing_a_hero_rule(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id, _ = suggesting_deck(clean_db)
    app = click_key(on_matchup(deck_id, BRAVO_NAME), "mu_rule_new")
    assert matchup_flags(app) == []


def test_matchup_suggestion_dismiss_hides_it_on_the_rules_tab(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id, _ = suggesting_deck(clean_db)
    total = len(services.suggestions(deck_id))
    app = click_key(on_matchup(deck_id, BRAVO_NAME), "mu_sg_dismiss_0")
    assert len(matchup_flags(app)) == total - 1
    app = click_key(app, "mu_back")
    assert suggestion_count(app) == (f"Suggestions ({total - 1})" if total > 1 else "")


@pytest.mark.parametrize("button", ["sg_back", "sg_cancel", "sg_apply"])
def test_matchup_suggestion_preview_returns_to_the_matchup(
    clean_app: None, clean_db: CardDatabase, button: str
) -> None:
    deck_id, _ = suggesting_deck(clean_db)
    app = on_matchup(deck_id, DORI_NAME)
    index = next(
        i for i, text in enumerate(matchup_flags(app)) if "heroes tagged" in text
    )
    app = click_key(app, f"mu_sg_preview_{index}")
    assert app.session_state[state.PAGE] == state.Page.SUGGESTION
    assert app.button(key="sg_back").label == "Back to matchup"
    app = click_key(app, button)
    assert app.session_state[state.PAGE] == state.Page.MATCHUP
    assert app.session_state[state.OPEN_MATCHUP] == pk(DORI_NAME)
    assert len(services.rules_tab(deck_id)) == (1 if button == "sg_apply" else 0)


def untagged_deck(clean_db: CardDatabase) -> int:
    """Save three matchups bringing in the same card, with no shared tag."""
    deck_id = saved_clean_deck(clean_db)
    for hero in (BRAVO_NAME, DORI_NAME, GRAVY_NAME):
        services.create_matchup(deck_id, hero)
        assert services.save_rule(deck_id, bring_in(1), None, plan=pk(hero)) == ()
    return deck_id


def test_missing_tag_preview_applies_the_shown_name(
    clean_app: None, clean_db: CardDatabase
) -> None:
    deck_id = untagged_deck(clean_db)
    app = click_key(open_deck(deck_id), "sg_preview_0")
    assert "sg_apply" not in {b.key for b in app.main.button}
    assert app.subheader[0].value.startswith("Tag 3 heroes together, then:")
    app.text_input(key="sg_tag").set_value(GO_FIRST).run()
    assert any("built-in" in w.value for w in app.warning)
    assert "sg_apply" not in {b.key for b in app.main.button}
    app.text_input(key="sg_tag").set_value("wide").run()
    assert app.subheader[0].value.startswith("Tag 3 heroes together, then:")
    app.text_input(key="sg_tag").set_value("narrow")
    app = click_key(app, "sg_apply")  # the name changed with the click
    assert services.rules_tab(deck_id) == []
    assert any("tag name changed" in w.value for w in app.warning)
    app = click_key(app, "sg_apply")
    assert len(services.rules_tab(deck_id)) == 1
    view = services.tags_view(deck_id)
    assert view is not None
    assert [t.tag for t in view.opponent.tags if not t.builtin] == ["narrow"]


def test_suggestion_choice_follows_a_new_default(
    clean_app: None, clean_db: CardDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    deck_id, row = suggesting_deck(clean_db)
    real = services.preview_suggestion
    surplus = [False]

    def shown(
        deck: int, suggestion: Suggestion, rule: str, name: str | None
    ) -> suggestion_views.PreviewView:
        view = real(deck, suggestion, rule, name)
        assert view is not None
        entries = tuple(
            dataclasses.replace(e, default_keep=surplus[0]) for e in view.entries
        )
        return dataclasses.replace(view, entries=entries)

    monkeypatch.setattr(services, "preview_suggestion", shown)
    app = click_key(open_deck(deck_id), f"sg_preview_{row}")
    assert app.radio(key=f"sg_keep_{DORI_NAME}").value == "accept"
    surplus[0] = True
    app.run()
    assert app.radio(key=f"sg_keep_{DORI_NAME}").value == "keep"
