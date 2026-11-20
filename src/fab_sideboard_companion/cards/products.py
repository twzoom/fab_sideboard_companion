"""Product release dates from the official card vault's products list.

``PRODUCTS_URL`` lists every product (all print languages) ten per page;
each page names the ``next`` one. ``scripts/fetch_cards.py`` downloads the
pages; ``parse_products_page`` validates one (untrusted JSON, parsed as data
only) and ``release_dates`` keeps the release dates of the products the card
data CSV's ``product_name`` names (``cards/legality.py`` joins them). See
``docs/card_data.md``.
"""

import datetime as dt
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, ValidationError

if TYPE_CHECKING:
    from collections.abc import Iterable

PRODUCTS_URL = "https://api.cardvault.fabtcg.com/carddb/api/v1/products/"
"""The vault's products list (first page)."""


class ProductsError(ValueError):
    """A products page is not in the expected format, or products disagree."""


class Product(BaseModel):
    """One product: its name, print language and release date.

    Other fields of the API (ids, groups, banner and text styling) are ignored.
    """

    model_config = ConfigDict(extra="ignore", strict=True, frozen=True)

    product_name: str
    printed_language: str
    release_date: dt.date | None


class ProductsPage(BaseModel):
    """One page of the products list."""

    model_config = ConfigDict(extra="ignore", strict=True, frozen=True)

    count: int
    next: str | None
    results: tuple[Product, ...]


def parse_products_page(content: bytes, url: str) -> ProductsPage:
    """Validate one products page (JSON).

    Raises:
        ProductsError: if it is not the expected JSON.

    """
    try:
        return ProductsPage.model_validate_json(content)
    except ValidationError as error:
        msg = f"products page {url} is not in the expected format: {error}"
        raise ProductsError(msg) from error


def release_dates(
    products: Iterable[Product], wanted: Iterable[str]
) -> dict[str, dt.date | None]:
    """Return product name -> release date for the ``wanted`` names, sorted.

    ``wanted`` is the products the card data's English printings name: only
    those are kept, so a new unrelated product in the vault's list doesn't
    change ``legality.json`` (nor the card data version). Products of every
    language count: English printings name a few non-English products
    (``... Archive Pack [JA]``). A wanted name the list gives no date for, or
    doesn't list, maps to ``None`` (owner decision 2026-11-17: never a fetch
    failure; such cards count as unreleased).

    Raises:
        ProductsError: if a wanted name has two different release dates.

    """
    names = set(wanted)
    dates: dict[str, dt.date | None] = dict.fromkeys(names)
    for product in products:
        name, date = product.product_name, product.release_date
        if name not in names or date is None:
            continue
        known = dates[name]
        if known is not None and known != date:
            msg = f"product {name!r} has two release dates: {known} and {date}"
            raise ProductsError(msg)
        dates[name] = date
    return dict(sorted(dates.items()))


def unlisted_products(
    products: Iterable[Product], wanted: Iterable[str]
) -> tuple[str, ...]:
    """Return the ``wanted`` names the products list doesn't name at all, sorted.

    They get no release date like undated products, but the fetch reports
    them and ``legality.json`` keeps them apart (owner decision 2026-11-17).
    """
    listed = {product.product_name for product in products}
    return tuple(sorted(set(wanted) - listed))
