"""Tests for the vault products list (release dates)."""

import datetime as dt
import json

import pytest

from fab_sideboard_companion.cards.products import (
    CHANGED_URL,
    PRODUCTS_URL,
    Product,
    ProductCache,
    ProductsError,
    dump_product_cache,
    merge_products,
    parse_product_cache,
    parse_products_page,
    release_dates,
    unlisted_products,
)

URL = "https://api.cardvault.fabtcg.com/carddb/api/v1/products/"
UPDATED = dt.datetime(2026, 11, 1, 12, 30, tzinfo=dt.UTC)


def _model(
    name: str,
    date: dt.date | None,
    language: str = "en",
    product_id: str = "x",
) -> Product:
    return Product(
        id=product_id,
        updated_at=UPDATED,
        product_name=name,
        printed_language=language,
        release_date=date,
    )


def _product(name: str, language: str = "en", date: str | None = "2024-05-31") -> dict:
    return {
        "id": "x",
        "updated_at": "2026-11-01T12:30:00Z",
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
    assert page.results[1] == _model(
        "Part the Mistveil [DE]", dt.date(2024, 5, 31), "de"
    )


@pytest.mark.parametrize("missing", ["id", "updated_at"])
def test_page_needs_id_and_updated_at(missing: str) -> None:
    product = _product("Outbreak")
    del product[missing]
    content = json.dumps({"count": 1, "next": None, "results": [product]}).encode()
    with pytest.raises(ProductsError, match=missing):
        parse_products_page(content, URL)


def test_naive_updated_at_fails() -> None:
    product = _product("Outbreak") | {"updated_at": "2026-11-01T12:30:00"}
    content = json.dumps({"count": 1, "next": None, "results": [product]}).encode()
    with pytest.raises(ProductsError, match="timezone"):
        parse_products_page(content, URL)


def test_cache_round_trip() -> None:
    cache = ProductCache(
        products=(
            _model("Outbreak", dt.date(2027, 2, 12), product_id="a"),
            _model("Undated", None, product_id="b"),
        )
    )
    assert parse_product_cache(dump_product_cache(cache)) == cache


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"not json",
        b"{}",
        b'{"products": [{"product_name": "X"}]}',
        b'{"products": [], "extra": 1}',
    ],
)
def test_bad_cache_raises(content: bytes) -> None:
    with pytest.raises(ProductsError, match="products cache is not"):
        parse_product_cache(content)


def test_merge_replaces_by_id_and_adds_new() -> None:
    cached = [
        _model("Outbreak", dt.date(2027, 2, 12), product_id="a"),
        _model("Dynasty", dt.date(2022, 11, 11), product_id="b"),
    ]
    renamed = _model("Outbreak II", dt.date(2027, 3, 1), product_id="a")
    new = _model("Arcane", None, product_id="c")
    assert merge_products(cached, [renamed, new]) == (new, cached[1], renamed)
    assert merge_products(reversed(cached), []) == (cached[1], cached[0])


def test_changed_url_orders_by_last_change() -> None:
    assert f"{PRODUCTS_URL}?ordering=-updated_at" == CHANGED_URL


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
        _model("Outbreak", dt.date(2027, 2, 12)),
        _model("Archive Pack [JA]", dt.date(2024, 9, 20), "ja"),
        _model("Outbreak", dt.date(2027, 2, 12)),
        _model("Undated", None),
        _model("Unrelated", dt.date(2027, 1, 1)),
        _model("Unrelated", dt.date(2027, 1, 8), "fr"),
    ]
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
        _model("Outbreak", dt.date(2027, 2, 12)),
        _model("Outbreak", dt.date(2027, 2, 5), "fr"),
    ]
    with pytest.raises(ProductsError, match="'Outbreak' has two release dates"):
        release_dates(products, ["Outbreak"])
