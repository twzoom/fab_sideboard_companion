"""The Import Deck page's box (pure)."""

import base64

import pytest

from fab_sideboard_companion.importers import InputKind
from fab_sideboard_companion.services import import_box
from fab_sideboard_companion.services.import_box import MAX_UPLOAD_BYTES, ImportItem

PDF = b"%PDF-1.7 sheet"


def file(name: str, data: bytes) -> dict[str, object]:
    return {"name": name, "size": len(data), "data": base64.b64encode(data).decode()}


def paste(text: str) -> dict[str, object]:
    return {"text": text, "size": len(text.encode())}


def held() -> tuple[ImportItem, ...]:
    return import_box.received((), [paste("Name: old"), file("a.pdf", PDF)]).items


def test_received_detects_the_kind_by_content_text_first() -> None:
    update = import_box.received((), [file("sheet.txt", PDF), paste("Name: x")])
    assert not update.problems
    assert [(i.kind, i.name) for i in update.items] == [
        (InputKind.TEXT, None),
        (InputKind.PDF, "sheet.txt"),
    ]
    assert update.items[1].data == PDF


def test_received_replaces_the_item_of_the_same_kind() -> None:
    update = import_box.received(held(), [file("deck.TXT", b"Name: new")])
    assert [(i.name, i.data) for i in update.items] == [
        ("deck.TXT", b"Name: new"),
        ("a.pdf", PDF),
    ]
    update = import_box.received(update.items, [file("b.pdf", PDF)])
    assert [i.name for i in update.items] == ["deck.TXT", "b.pdf"]


def test_received_without_removes_one_kind() -> None:
    assert [i.name for i in import_box.without(held(), InputKind.TEXT)] == ["a.pdf"]


@pytest.mark.parametrize(
    "payload",
    [None, "text", {"text": "x"}, ["x", 5, {}, {"size": 3}, {"text": "x", "size": -1}]],
)
def test_refused_malformed_payload_is_ignored(payload: object) -> None:
    assert import_box.received(held(), payload) == import_box.BoxUpdate(held(), ())


def test_refused_blank_paste_is_ignored() -> None:
    update = import_box.received(held(), [paste(" \n ")])
    assert update == import_box.BoxUpdate(held(), ())


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        (file("image.png", b"x"), "image.png is not a PDF or txt file."),
        (file("a.txt", b" \n"), "a.txt is empty."),
        (file("sheet.pdf", b"<html>"), "sheet.pdf is not a PDF file."),
        ({"name": "a.txt", "size": 3, "data": None}, "a.txt can't be read."),
        ({"name": "a.txt", "size": 3, "data": "!!"}, "a.txt can't be read."),
        (
            {"name": "big.pdf", "size": 3 * 1024 * 1024, "data": None},
            "big.pdf is 3.0 MB; a file can be at most 2 MB.",
        ),
        (
            # The reported size is not trusted.
            {**file("big.txt", b"x" * (MAX_UPLOAD_BYTES + 1)), "size": 1},
            "big.txt is 2.0 MB; a file can be at most 2 MB.",
        ),
        (paste("x" * (3 * 1024 * 1024)), "The pasted text is 3.0 MB;"),
        ({"text": None, "size": 3 * 1024 * 1024}, "The pasted text is 3.0 MB;"),
        ({"text": None, "size": 3}, "The pasted text can't be read."),
        (paste("%PDF-1.7"), import_box.PDF_PASTED),
    ],
)
def test_refused_inputs_keep_the_box(entry: object, message: str) -> None:
    update = import_box.received(held(), [entry])
    assert update.items == held()
    assert len(update.problems) == 1
    assert update.problems[0].startswith(message)


def test_labels() -> None:
    line = "Name: " + "x" * 80
    update = import_box.received((), [paste(f"\n{line}\n1x A\n"), file("a.pdf", PDF)])
    text, pdf = update.items
    assert import_box.title(text) == "Pasted text"
    assert import_box.detail(text) == "2 lines"
    assert import_box.preview(text) == f"{line[:60]} …"
    assert import_box.title(pdf) == "a.pdf"
    assert import_box.detail(pdf) == "PDF · 1 KB"
    assert import_box.preview(pdf) is None
    big = ImportItem(InputKind.TEXT, "b.txt", 3 * 512 * 1024, b"x")
    assert import_box.detail(big) == "Text · 1.5 MB"
    one = import_box.received((), [paste("Name: x")]).items[0]
    assert import_box.detail(one) == "1 line"
    assert import_box.preview(one) == "Name: x"


def test_refused_lone_surrogates_are_replaced() -> None:
    entries = [
        {"text": "Name: x\ud800", "size": 10},
        {**file("a.pdf", PDF), "name": "a\udfff.pdf"},
    ]
    text, pdf = import_box.received((), entries).items
    assert str(text.data).encode() == b"Name: x?"
    assert pdf.name == "a?.pdf"


def test_every_kind_has_a_place_and_a_label() -> None:
    assert set(import_box._ORDER) == set(InputKind) == set(import_box._KIND_NAMES)


def test_item_data_is_not_printed() -> None:
    assert "sheet" not in repr(held()[1])
