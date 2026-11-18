"""Tests for the vault products list (release dates)."""

import datetime as dt
import json

import pytest

from fab_sideboard_companion.cards.products import (
    Product,
    ProductsError,
    parse_products_page,
    release_dates,
    unlisted_products,
)

URL = "https://api.cardvault.fabtcg.com/carddb/api/v1/products/"


def _product(name: str, language: str = "en", date: str | None = "2024-05-31") -> dict:
    return {
        "id": "x",
        "product_group": {"group_name": name},
        "printed_language": language,
        "product_name": name,
        "product_type": "booster",
        "release_date": date,
        "slug": "x",
    }


def test_parse_products_page_keeps_name_language_and_date() -> None:
    content = json.dumps(
        {
            "count": 2,
            "next": f"{URL}?page=2",
            "previous": None,
            "results": [
                _product("Part the Mistveil"),
                _product("Part the Mistveil [DE]", "de"),
            ],
        }
    ).encode()
    page = parse_products_page(content, URL)
    assert page.count == 2
    assert page.next == f"{URL}?page=2"
    assert page.results[1] == Product(
        product_name="Part the Mistveil [DE]",
        printed_language="de",
        release_date=dt.date(2024, 5, 31),
    )


@pytest.mark.parametrize(
    "content",
    [
        b"not json",
        b'{"count": 1, "next": null}',
        b'{"count": 1, "next": null, "results": [{"product_name": "X"}]}',
        b'{"count": "1", "next": null, "results": []}',
    ],
)
def test_malformed_products_page_fails(content: bytes) -> None:
    with pytest.raises(ProductsError, match=f"products page {URL} is not"):
        parse_products_page(content, URL)


def test_release_dates_by_name_of_every_language() -> None:
    products = [
        Product(product_name="Outbreak", printed_language="en", release_date=dt.date(2027, 2, 12)),
        Product(product_name="Archive Pack [JA]", printed_language="ja", release_date=dt.date(2024, 9, 20)),
        Product(product_name="Outbreak", printed_language="en", release_date=dt.date(2027, 2, 12)),
        Product(product_name="Undated", printed_language="en", release_date=None),
        Product(product_name="Unrelated", printed_language="en", release_date=dt.date(2027, 1, 1)),
        Product(product_name="Unrelated", printed_language="fr", release_date=dt.date(2027, 1, 8)),
    ]  # fmt: skip
    wanted = ["Outbreak", "Archive Pack [JA]", "Undated", "Unlisted"]
    assert release_dates(products, wanted) == {
        "Archive Pack [JA]": dt.date(2024, 9, 20),
        "Outbreak": dt.date(2027, 2, 12),
        "Undated": None,  # no date: the card counts as unreleased
        "Unlisted": None,  # not in the list at all: the same
    }  # products the card data doesn't name are left out
    assert unlisted_products(products, wanted) == ("Unlisted",)


def test_one_name_with_two_dates_fails() -> None:
    products = [
        Product(product_name="Outbreak", printed_language="en", release_date=dt.date(2027, 2, 12)),
        Product(product_name="Outbreak", printed_language="fr", release_date=dt.date(2027, 2, 5)),
    ]  # fmt: skip
    with pytest.raises(ProductsError, match="'Outbreak' has two release dates"):
        release_dates(products, ["Outbreak"])
