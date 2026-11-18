"""Product release dates from the official card vault's products list.

``PRODUCTS_URL`` lists every product (all print languages) ten per page;
each page names the ``next`` one. ``scripts/fetch_cards.py`` downloads the
pages; ``parse_products_page`` validates one (untrusted JSON, parsed as data
only) and ``release_dates`` keeps each product's release date by name, which
the card data CSV's ``product_name`` joins (``cards/legality.py``). See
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

    Other fields of the API (ids, colours, groups) are ignored.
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


def release_dates(products: Iterable[Product]) -> dict[str, dt.date]:
    """Return product name -> release date, sorted by name.

    Products of every language are kept: the CSV's English printings name a
    few non-English products (``... Archive Pack [JA]``). Products without a
    release date are left out.

    Raises:
        ProductsError: if one name has two different release dates.

    """
    dates: dict[str, dt.date] = {}
    for product in products:
        if product.release_date is None:
            continue
        known = dates.setdefault(product.product_name, product.release_date)
        if known != product.release_date:
            msg = (
                f"product {product.product_name!r} has two release dates: "
                f"{known} and {product.release_date}"
            )
            raise ProductsError(msg)
    return dict(sorted(dates.items()))
