"""Tests for the card vault CSV schema (rows, header, grouping by card id)."""

import csv
import io
from pathlib import Path

import pytest

from fab_sideboard_companion.cards.schema import (
    COLUMNS,
    CardDataError,
    load_raw_cards,
    parse_raw_cards,
)

SAMPLE = Path(__file__).parent.parent / "fixtures" / "cards_sample.csv"


def _rows() -> list[dict[str, str]]:
    with SAMPLE.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def _row(card_id: str) -> dict[str, str]:
    return next(row for row in _rows() if row["card_id"] == card_id)


def _csv(rows: list[dict[str, str]], header: tuple[str, ...] = COLUMNS) -> str:
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, header, lineterminator="\n", extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def test_sample_parses() -> None:
    cards = load_raw_cards(SAMPLE)
    assert len(cards) == len({row["card_id"] for row in _rows()}) >= 60
    assert [card.card_id for card in cards] == sorted(card.card_id for card in cards)
    by_id = {card.card_id: card for card in cards}
    sink = by_id["sink-below-1"]
    assert (sink.front.name, sink.front.pitch, sink.back) == ("Sink Below", "1", None)
    assert len(sink.printings) > 1  # every English printing, folded together
    assert {"common", "gold"} <= sink.rarities
    assert sink.product_names


def test_printing_keeps_image_url() -> None:
    row = _row("kano")
    other = row | {"print_id": "X1", "face_1_thumbnail_large": "https://x.test/k.webp"}
    (card,) = parse_raw_cards(_csv([row, other]))
    assert [printing.image_url for printing in card.printings] == [
        row["face_1_thumbnail_large"],
        "https://x.test/k.webp",
    ]


def test_header_is_the_csv_header() -> None:
    header = SAMPLE.read_text(encoding="utf-8").split("\n", 1)[0]
    assert tuple(header.split(",")) == COLUMNS
    assert len(COLUMNS) == 56


def test_double_faced_card_keeps_its_back_face() -> None:
    card = next(
        card
        for card in load_raw_cards(SAMPLE)
        if card.card_id == "singularity-1--teklovossen-the-mechropotent"
    )
    assert card.back is not None
    assert card.back.name == "Teklovossen, the Mechropotent"
    assert card.back.types == ("Demi-Hero", "Equipment")
    assert card.front.typebox == "Mechanologist Action - Construct"


def test_split_card_has_no_back_face() -> None:
    (card,) = parse_raw_cards(_csv([_row("comet-storm--shock-1")]))
    assert card.front.name == "Comet Storm||Shock"
    assert card.back is None


def test_second_face_of_other_card_ids_is_dropped() -> None:
    """Back-to-back printings (young heroes, tokens) are not double-faced."""
    row = _row("kano") | {"face_2_true_name": "Kano", "face_2_true_life": "20"}
    (card,) = parse_raw_cards(_csv([row]))
    assert card.back is None


def test_only_english_rows_are_read() -> None:
    english = _row("kano")
    french = english | {"print_language": "fr", "face_1_true_cost": "9"}
    other = english | {"card_id": "only-german", "print_language": "de"}
    (card,) = parse_raw_cards(_csv([english, french, other]))
    assert card.card_id == "kano"
    assert len(card.printings) == 1


def test_printings_must_agree_on_game_fields() -> None:
    row = _row("sink-below-1")
    other = row | {"print_id": "X1", "face_1_true_defense": "2"}
    with pytest.raises(CardDataError, match=r"'sink-below-1'.*defense"):
        parse_raw_cards(_csv([row, other]))


def test_printing_fields_may_differ() -> None:
    row = _row("sink-below-1")
    other = row | {"print_id": "X1", "rarity": "promo", "face_1_artist": "Someone"}
    (card,) = parse_raw_cards(_csv([row, other]))
    assert card.rarities == {row["rarity"], "promo"}


def test_back_faces_must_agree() -> None:
    row = _row("singularity-1--teklovossen-the-mechropotent")
    other = row | {"print_id": "X1", "face_2_true_typebox": "Generic Action"}
    with pytest.raises(CardDataError, match="back face differs"):
        parse_raw_cards(_csv([row, other]))


@pytest.mark.parametrize(
    "header",
    [
        COLUMNS[:-1],  # a column missing
        (*COLUMNS, "face_3_name"),  # a column added
        (COLUMNS[1], COLUMNS[0], *COLUMNS[2:]),  # columns reordered
    ],
)
def test_header_must_match_exactly(header: tuple[str, ...]) -> None:
    with pytest.raises(CardDataError, match="header"):
        parse_raw_cards(_csv([_row("kano")], header))


def test_empty_file_fails() -> None:
    with pytest.raises(CardDataError, match="header"):
        parse_raw_cards("")


def test_short_row_fails_naming_the_line() -> None:
    text = _csv([_row("kano")]) + "a,b,en\n"
    with pytest.raises(CardDataError, match=r"line 3: 3 fields, expected 56"):
        parse_raw_cards(text)


@pytest.mark.parametrize("pitch", ["5", "0", "red", " 1"])
def test_bad_pitch_fails(pitch: str) -> None:
    row = _row("sink-below-1") | {"face_1_true_pitch": pitch}
    with pytest.raises(CardDataError, match="sink-below-1"):
        parse_raw_cards(_csv([row]))


def test_malformed_csv_fails() -> None:
    text = _csv([_row("kano")]) + '"unclosed,en\n'
    with pytest.raises(CardDataError, match="line"):
        parse_raw_cards(text)


def test_non_utf8_file_fails(tmp_path: Path) -> None:
    path = tmp_path / "cards.csv"
    path.write_bytes(_csv([_row("kano")]).encode("utf-8") + b"\xff\n")
    with pytest.raises(CardDataError, match="not UTF-8"):
        load_raw_cards(path)


def test_a_line_break_in_a_cell_is_the_same_from_file_and_download(
    tmp_path: Path,
) -> None:
    content = SAMPLE.read_bytes()
    assert b"\r\n" in content
    path = tmp_path / "cards.csv"
    path.write_bytes(content)
    assert parse_raw_cards(content.decode()) == load_raw_cards(path)
