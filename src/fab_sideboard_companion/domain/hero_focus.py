"""Where each hero's face is in its art, so portraits and banners can center on it.

A focal point is ``(x, y)``, fractions of the art box (0 left / top, 1 right /
bottom). Heroes not in ``HERO_FOCUS`` use ``DEFAULT_FOCUS``, a guess for the
usual hero art. The owner sets the exceptions with ``scripts/hero_focus_review.py``
(click each wrong face, copy the table); after a card data update the fetch lists
the heroes that have no entry yet, so a new hero gets a look. A hero without a
face (abstract art) simply keeps the default.
"""

import ast

Focus = tuple[float, float]

DEFAULT_FOCUS: Focus = (0.5, 0.3)
"""Where the face is unless the table says otherwise."""

HERO_FOCUS: dict[str, Focus] = {}
"""Per-hero focal points (owner decision: set by eye, by hero name)."""


def focus_of(hero: str) -> Focus:
    """Return the focal point of a hero's art."""
    return HERO_FOCUS.get(hero, DEFAULT_FOCUS)


def heroes_without_focus(heroes: list[str] | tuple[str, ...]) -> list[str]:
    """Return the heroes that have no entry in ``HERO_FOCUS``, in order."""
    return [hero for hero in heroes if hero not in HERO_FOCUS]


def format_table(table: dict[str, Focus]) -> str:
    """Return ``table`` as the body of ``HERO_FOCUS``: one entry per line, sorted."""
    return "".join(
        f"    {name!r}: ({x:.2f}, {y:.2f}),\n" for name, (x, y) in sorted(table.items())
    )


def parse_table(text: str) -> dict[str, Focus]:
    """Parse what ``format_table`` wrote (with or without the braces).

    Raises:
        ValueError: if it is not a table of names and points inside the art.

    """
    body = text.strip()
    if not body.startswith("{"):
        body = "{" + body + "}"
    try:
        raw = ast.literal_eval(body)
    except (SyntaxError, ValueError) as error:
        msg = f"not a focal point table: {error}"
        raise ValueError(msg) from error
    table: dict[str, Focus] = {}
    for name, point in raw.items():
        match point:
            case (float() | int() as x, float() | int() as y) if (
                isinstance(name, str) and 0 <= x <= 1 and 0 <= y <= 1
            ):
                table[name] = (float(x), float(y))
            case _:
                msg = f"{name!r}: {point!r} is not a point inside the art"
                raise ValueError(msg)
    return table
