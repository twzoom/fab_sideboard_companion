"""The PDF export page (#23): version, layout, statistics, generate, download.

Widget keys start with ``pdf_`` (``state.PDF_PAGE_PREFIX``). Every setting saves
at once through an ``on_change`` callback; each run rewrites the widgets' state
from the saved settings of the shown version (never ``value=``), so a refused
value resets by itself. The made PDF lives in session state only, and
``state.drop_pdf_page()`` pops it with the page. The match deck statistics list
(#72) belongs to the deck, not to a version; its changes save at once too.
"""

from typing import TYPE_CHECKING

import streamlit as st

from fab_sideboard_companion.pdf.settings import (
    MAX_COLUMNS,
    MAX_FONT_PT,
    MAX_MARGIN_MM,
    MIN_FONT_PT,
    PageSize,
    PdfSettings,
    PdfVersion,
    SheetField,
)
from fab_sideboard_companion.store.repo import DeckNotFoundError
from fab_sideboard_companion.ui import export_views, services, state
from fab_sideboard_companion.ui.screens.common import label, plain

if TYPE_CHECKING:
    from collections.abc import Callable

VERSION_KEY = "pdf_version"
LAYOUT_KEY = "pdf_layout"
STAT_ADD_KEY = "pdf_stat_add"
_STAT_WIDTHS = (1, 12, 4)
_STATS_CAPTION = (
    "Printed in every matchup, right above its note: how many match-deck cards "
    "have the tag, and their share of that match deck. Arcane barrier and "
    "spellvoid print the total of the matchup's equipped loadout instead. Saved "
    "for this deck, both versions."
)
_SETTING_KEYS = {
    "page_size": "pdf_page_size",
    "footer": "pdf_footer",
    "base_font_pt": "pdf_base_font",
    "min_font_pt": "pdf_min_font",
    "columns": "pdf_columns",
    "margin_mm": "pdf_margin",
}
"""The widget key of each ``PdfSettings`` field (the checkboxes: ``_field_key``)."""


def _field_key(field: SheetField) -> str:
    return f"pdf_field_{field.value}"


def _back() -> None:
    state.drop_pdf_page()
    state.go(state.Page.HOME)


# --- Callbacks -----------------------------------------------------------------------


def _change(version: PdfVersion, name: str, value: object) -> None:
    """Save one changed setting; a refused one shows a one-time error."""
    try:
        changed = export_views.change_setting(
            services.pdf_settings(version), name, value
        )
    except ValueError as error:
        state.put(state.PDF_ERROR, str(error))
        return
    services.save_pdf_settings(changed)


def _save(version: PdfVersion, name: str) -> None:
    _change(version, name, st.session_state[_SETTING_KEYS[name]])


def _save_fields(version: PdfVersion) -> None:
    fields = frozenset(f for f in SheetField if st.session_state[_field_key(f)])
    _change(version, "fields", fields)


def _reset(version: PdfVersion) -> None:
    services.reset_pdf_settings(version)


# --- Form ----------------------------------------------------------------------------


def _load(settings: PdfSettings) -> None:
    """Write every setting widget's state from the saved settings."""
    values: dict[str, object] = {
        "page_size": settings.page_size,
        "footer": settings.footer,
        "base_font_pt": float(settings.base_font_pt),
        "min_font_pt": float(settings.min_font_pt),
        "columns": settings.columns,
        "margin_mm": float(settings.margin_mm),
    }
    for name, value in values.items():
        st.session_state[_SETTING_KEYS[name]] = value
    for field in SheetField:
        st.session_state[_field_key(field)] = field in settings.fields


def _font_input(version: PdfVersion, name: str, title: str) -> None:
    st.number_input(
        title,
        min_value=float(MIN_FONT_PT),
        max_value=float(MAX_FONT_PT),
        step=0.5,
        format="%.1f",
        key=_SETTING_KEYS[name],
        on_change=_save,
        args=(version, name),
    )


def _layout(version: PdfVersion) -> None:
    error = st.session_state.pop(state.PDF_ERROR, None)
    if error is not None:
        st.session_state[LAYOUT_KEY] = True
    # The open state is tracked, so a later change doesn't collapse the section.
    with st.expander("Layout", key=LAYOUT_KEY, on_change="rerun"):
        base, minimum, columns, margin = st.columns(4)
        with base:
            _font_input(version, "base_font_pt", "Base font size (pt)")
        with minimum:
            _font_input(version, "min_font_pt", "Minimum font size (pt)")
        columns.number_input(
            "Columns",
            min_value=1,
            max_value=MAX_COLUMNS,
            step=1,
            key=_SETTING_KEYS["columns"],
            on_change=_save,
            args=(version, "columns"),
        )
        margin.number_input(
            "Margins (mm)",
            min_value=0.0,
            max_value=float(MAX_MARGIN_MM),
            step=1.0,
            format="%g",
            key=_SETTING_KEYS["margin_mm"],
            on_change=_save,
            args=(version, "margin_mm"),
        )
        st.markdown("Print")
        with st.container(horizontal=True):
            for field in SheetField:
                st.checkbox(
                    export_views.FIELD_LABELS[field],
                    key=_field_key(field),
                    on_change=_save_fields,
                    args=(version,),
                )
        if error is not None:
            st.error(plain(str(error)))


def _form() -> PdfSettings:
    """Draw the settings form; return the shown version's saved settings."""
    version = st.radio(
        "Version",
        list(PdfVersion),
        format_func=export_views.VERSION_LABELS.__getitem__,
        captions=[export_views.VERSION_CAPTIONS[v] for v in PdfVersion],
        horizontal=True,
        key=VERSION_KEY,
    )
    settings = services.pdf_settings(version)
    _load(settings)
    st.radio(
        "Page size",
        list(PageSize),
        format_func=export_views.PAGE_SIZE_LABELS.__getitem__,
        horizontal=True,
        key=_SETTING_KEYS["page_size"],
        on_change=_save,
        args=(version, "page_size"),
    )
    st.toggle(
        "Footer: deck name, hero, print date and page numbers",
        key=_SETTING_KEYS["footer"],
        on_change=_save,
        args=(version, "footer"),
    )
    _layout(version)
    st.caption(export_views.app_settings_text(settings))
    return settings


# --- Match deck statistics -----------------------------------------------------------


def _attempt(call: Callable[[], object]) -> None:
    """Run a statistic list write; a refused one shows a one-time error."""
    try:
        call()
    except (ValueError, IndexError, TypeError) as error:
        state.put(state.PDF_STATS_ERROR, str(error))
    except DeckNotFoundError:
        return  # the page notices the deleted deck on its next draw


def _add_stat(deck_id: int) -> None:
    tag = st.session_state.get(STAT_ADD_KEY)
    st.session_state[STAT_ADD_KEY] = None
    if isinstance(tag, str):
        _attempt(lambda: services.add_stat_tag(deck_id, tag))


def _move_stat(deck_id: int, tag: str, index: int) -> None:
    _attempt(lambda: services.move_stat_tag(deck_id, tag, index))


def _remove_stat(deck_id: int, tag: str) -> None:
    _attempt(lambda: services.remove_stat_tag(deck_id, tag))


def _stat_row(deck_id: int, index: int, last: int, row: export_views.StatRow) -> None:
    number, name, buttons = st.columns(_STAT_WIDTHS, vertical_alignment="center")
    number.caption(str(index + 1))
    name.markdown(f"{label(row.label)} `{row.chip}`")
    for text in row.captions:
        name.caption(text)
    with buttons.container(horizontal=True):
        st.button(
            "",
            icon=":material/arrow_upward:",
            key=f"pdf_stat_up_{row.tag}",
            help="Move up",
            disabled=index == 0,
            on_click=_move_stat,
            args=(deck_id, row.tag, index - 1),
        )
        st.button(
            "",
            icon=":material/arrow_downward:",
            key=f"pdf_stat_down_{row.tag}",
            help="Move down",
            disabled=index == last,
            on_click=_move_stat,
            args=(deck_id, row.tag, index + 1),
        )
        st.button(
            "",
            icon=":material/close:",
            key=f"pdf_stat_del_{row.tag}",
            help="Remove",
            on_click=_remove_stat,
            args=(deck_id, row.tag),
        )


def _statistics(deck_id: int, view: export_views.StatsView) -> None:
    st.subheader("Match deck statistics")
    st.caption(_STATS_CAPTION)
    error = st.session_state.pop(state.PDF_STATS_ERROR, None)
    if error is not None:
        st.error(plain(str(error)))
    last = len(view.rows) - 1
    for index, row in enumerate(view.rows):
        _stat_row(deck_id, index, last, row)
    texts = {option.tag: option.text for option in view.options}
    st.selectbox(
        "Add a statistic",
        list(texts),
        index=None,
        format_func=lambda tag: texts.get(tag, tag),
        placeholder="Pick a tag…",
        key=STAT_ADD_KEY,
        on_change=_add_stat,
        args=(deck_id,),
    )


# --- Generate and download -----------------------------------------------------------


def _generate(deck_id: int, settings: PdfSettings) -> None:
    """Make the PDF and keep it; an error is shown and nothing is kept."""
    st.session_state.pop(state.PDF_RESULT, None)
    with st.spinner("Laying out the PDF…"):
        try:
            result = services.export_pdf(deck_id, settings)
        except services.PdfUnavailableError as error:
            # The app's own constant text: its command stays Markdown code.
            st.error(str(error))
            return
        except ValueError as error:
            st.error(plain(str(error)))
            return
    state.put(state.PDF_RESULT, state.GeneratedPdf(result, deck_id, settings))


def _download(deck_id: int, settings: PdfSettings, stat_tags: tuple[str, ...]) -> None:
    """Offer the made PDF while it fits the deck, settings and statistic list."""
    made = state.generated_pdf()
    if made is None:
        return
    if (
        made.deck_id != deck_id
        or made.settings != settings
        or made.result.stat_tags != stat_tags
    ):
        st.info(export_views.STALE_MESSAGE)
        return
    st.success(plain(made.result.summary))
    st.download_button(
        "Download PDF",
        data=made.result.pdf,
        file_name=made.result.file_name,
        mime="application/pdf",
        type="primary",
        key="pdf_download",
    )
    st.caption(label(made.result.file_name))


# --- Page ----------------------------------------------------------------------------


def _left_out(view: export_views.ExportView) -> None:
    """Draw the matchups left off the PDF; nothing when there are none."""
    if not view.left_out:
        return
    st.markdown(f"**{label(export_views.left_out_heading(view))}**")
    lines = export_views.left_out_lines(view)
    st.markdown("\n".join(f"- {label(line)}" for line in lines))
    st.caption(label(export_views.left_out_caption(view)))


def draw(deck_id: int) -> None:
    """Draw the export page; a deck that is gone goes back to the home page."""
    try:
        view = services.export_view(deck_id)
    except DeckNotFoundError:
        _back()
        st.rerun()
    st.button("Back to deck", key="pdf_back", on_click=_back)
    if view is None:
        st.info(export_views.UNREADABLE_MESSAGE)
        return
    if view.message is not None:
        st.info(plain(view.message))
        return
    st.title(f"{label(view.deck_name)} · Export PDF")
    nothing = view.matchups == 0
    if nothing:
        st.info(export_views.count_text(view))
    else:
        st.caption(export_views.count_text(view))
    _left_out(view)
    settings = _form()
    stats = services.stats_view(deck_id)
    if stats is not None:
        _statistics(deck_id, stats)
    with st.container(horizontal=True):
        generate = st.button(
            "Generate PDF", type="primary", key="pdf_generate", disabled=nothing
        )
        st.button(
            "Reset to defaults",
            key="pdf_reset",
            on_click=_reset,
            args=(settings.version,),
        )
    if generate:
        _generate(deck_id, settings)
    picked = () if stats is None else tuple(row.tag for row in stats.rows)
    _download(deck_id, settings, picked)
