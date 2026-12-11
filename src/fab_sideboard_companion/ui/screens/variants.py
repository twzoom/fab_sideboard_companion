"""The "new plan" dialog: Matchups tab "Variant…" and the matchup page.

Keys start with ``var_`` (``state.VARIANT_WIDGET_PREFIX``): ``var_kind``,
``var_name``, ``var_rule_<id>``, ``var_create``, ``var_cancel``. Closing the
dialog (``state.close_variant``) forgets them.
"""

import streamlit as st

from fab_sideboard_companion import services
from fab_sideboard_companion.domain.cards import CardKey
from fab_sideboard_companion.domain.enums import PlanKind
from fab_sideboard_companion.domain.matchup import MAX_VARIANT_NAME_LENGTH, PlanKey
from fab_sideboard_companion.domain.targets import parse_target
from fab_sideboard_companion.services.views import matchup_views as mv
from fab_sideboard_companion.store.repo import DeckNotFoundError
from fab_sideboard_companion.ui import state
from fab_sideboard_companion.ui.screens.common import dialog_button, label, plain

_ERROR = "var_error"
_KIND = "var_kind"
_NAME = "var_name"


def _title(kind: PlanKind) -> str:
    return "Matchup (plain)" if kind is PlanKind.PLAIN else mv.KIND_TITLES[kind]


def _create(deck_id: int, hero: str, options: mv.VariantOptions) -> None:
    kind = PlanKind(st.session_state[_KIND])
    custom = ""
    if kind is PlanKind.CUSTOM:
        custom = str(st.session_state.get(_NAME, "")).strip()
    use = [i for i, _ in options.rules if st.session_state.get(f"var_rule_{i}")]
    try:
        plan = PlanKey(CardKey(hero), kind, custom)
        services.create_variant(deck_id, plan, use)
    except ValueError as error:
        state.put(_ERROR, str(error))
        return
    except DeckNotFoundError:
        state.close_variant()
        return
    state.open_matchup(plan)


def draw_dialog(deck_id: int) -> None:
    """Draw the dialog while one is open.

    A page calls this before any early return of its own.
    """
    opened = state.variant_hero()
    if opened is None:
        return
    hero: str = opened
    try:
        options = services.variant_options(deck_id, hero)
    except DeckNotFoundError:
        state.close_variant()
        return

    def body() -> None:
        if _KIND not in st.session_state:
            st.session_state[_KIND] = options.kinds[0]
        kind = st.radio("Plan", options.kinds, format_func=_title, key=_KIND)
        if kind is PlanKind.CUSTOM:
            st.text_input(
                "Variant name",
                key=_NAME,
                max_chars=MAX_VARIANT_NAME_LENGTH,
                placeholder="e.g. Fatigue build, a player's name",
            )
        if options.rules:
            noun = "rules" if parse_target(hero) else "hero rules"
            st.markdown(f"**Use these {noun}?**")
            for rule_id, title in options.rules:
                key = f"var_rule_{rule_id}"
                if key not in st.session_state:
                    st.session_state[key] = True
                st.checkbox(label(title), key=key)
            st.caption(
                "Ticked rules are shared, not copied. You can change this later "
                "on the plan's page. General rules apply as usual."
            )
        error = st.session_state.pop(_ERROR, None)
        if error is not None:
            st.error(plain(str(error)))
        create_col, cancel_col, _ = st.columns([1, 1, 1])
        dialog_button(
            create_col,
            "Create",
            lambda: _create(deck_id, hero, options),
            key="var_create",
            primary=True,
        )
        dialog_button(cancel_col, "Cancel", state.close_variant, key="var_cancel")

    title = f"New plan against {label(options.label)}"
    st.dialog(title, on_dismiss=state.close_variant)(body)()
