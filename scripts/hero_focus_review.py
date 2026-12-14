"""Write a local page to set where each hero's face is in its art.

    uv run python scripts/hero_focus_review.py [--out hero_focus.html]

It reads the art ``scripts/fetch_cards.py`` saved in ``data/cards/hero_art/`` and
writes one self-contained page (it needs no server). Click a hero's face and the
marker moves, the round preview shows the portrait the app will draw; "Copy
table" copies the heroes whose point differs from the default, as the entries of
``HERO_FOCUS`` in ``domain/hero_focus.py``. Paste them there (replacing the old
entries: the page starts from the table's current ones).

The preview uses the portrait zoom of ``web/src/frame/heroCrop.ts``
(``PORTRAIT_ZOOM``): keep the two equal.
"""

import argparse
import html
import json
import sys
from pathlib import Path
from typing import NamedTuple

from fab_sideboard_companion.cards.database import (
    CardDatabase,
    CardDataError,
    CardDataMissingError,
    installed_version,
)
from fab_sideboard_companion.domain.hero_focus import (
    DEFAULT_FOCUS,
    Focus,
    focus_of,
)
from fab_sideboard_companion.fetch.cards_fetch import CARDS_DIR
from fab_sideboard_companion.fetch.hero_art import ART_DIR, art_file_name

PORTRAIT_ZOOM = 2.4
"""How many times wider than its round window the art is drawn."""

ART_RATIO = 314 / 422
"""Height / width of the art box."""


class HeroEntry(NamedTuple):
    """One hero on the page: its name, the art file and its current focal point."""

    name: str
    image: str
    focus: Focus


_SCRIPT = """
const heroes = %(data)s, zoom = %(zoom)s, ratio = %(ratio)s, dflt = %(default)s;
const points = {};
function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }
function preview(span, fx, fy) {
  const d = 64, w = d * zoom, h = w * ratio;
  span.style.backgroundSize = w + 'px ' + h + 'px';
  span.style.backgroundPosition =
    clamp(d / 2 - fx * w, d - w, 0) + 'px ' + clamp(d / 2 - fy * h, d - h, 0) + 'px';
}
function place(i, fx, fy) {
  points[i] = [fx, fy];
  const card = document.getElementById('h' + i);
  card.querySelector('i').style.left = fx * 100 + '%%';
  card.querySelector('i').style.top = fy * 100 + '%%';
  card.querySelector('.p').dataset.set = '1';
  preview(card.querySelector('.p'), fx, fy);
  card.querySelector('small').textContent = fx.toFixed(2) + ', ' + fy.toFixed(2);
  card.classList.toggle('changed', fx !== dflt[0] || fy !== dflt[1]);
}
heroes.forEach((hero, i) => {
  const card = document.getElementById('h' + i);
  const img = card.querySelector('img');
  img.addEventListener('click', (event) => {
    const box = img.getBoundingClientRect();
    place(i, (event.clientX - box.left) / box.width, (event.clientY - box.top) / box.height);
  });
  place(i, hero.focus[0], hero.focus[1]);
});
document.getElementById('copy').addEventListener('click', () => {
  const lines = heroes
    .map((hero, i) => [hero.name, points[i]])
    .filter(([, p]) => p[0] !== dflt[0] || p[1] !== dflt[1])
    .sort((a, b) => (a[0] < b[0] ? -1 : 1))
    .map(([name, p]) => '    ' + JSON.stringify(name) + ': (' + p[0].toFixed(2) + ', ' + p[1].toFixed(2) + '),');
  const text = lines.join('\\n') + '\\n';
  navigator.clipboard.writeText(text).then(() => {
    document.getElementById('done').textContent = lines.length + ' entries copied';
  });
});
"""

_STYLE = """
body { font: 14px/1.4 'Segoe UI', sans-serif; background: #14161b; color: #eceef2; margin: 16px; }
.bar { position: sticky; top: 0; background: #14161b; padding: 8px 0; z-index: 1; }
.grid { display: flex; flex-wrap: wrap; gap: 12px; }
.card { width: 300px; background: #1c1f26; border: 1px solid #333844; border-radius: 8px; padding: 8px; }
.card.changed { border-color: #e0a548; }
.art { position: relative; cursor: crosshair; }
.art img { width: 100%%; display: block; border-radius: 4px; }
.art i { position: absolute; width: 14px; height: 14px; margin: -7px; border: 2px solid #0f0;
  border-radius: 50%%; box-shadow: 0 0 0 1px #000; pointer-events: none; }
.row { display: flex; align-items: center; gap: 8px; margin-top: 6px; }
.p { width: 64px; height: 64px; border-radius: 50%%; border: 2px solid #e0a548; flex: none; box-sizing: border-box; }
small { color: #9aa2b1; }
"""


def build_page(heroes: list[HeroEntry]) -> str:
    """Return the review page for ``heroes``."""
    data = json.dumps(
        [{"name": hero.name, "focus": list(hero.focus)} for hero in heroes]
    ).replace("</", "<\\/")
    cards = "".join(
        f'<div class="card" id="h{index}"><div class="art"><img src="{html.escape(hero.image)}" alt="">'
        f'<i></i></div><div class="row"><span class="p" style="background:url('
        f"'{html.escape(hero.image)}') no-repeat\"></span>"
        f"<div><b>{html.escape(hero.name)}</b><br><small></small></div></div></div>"
        for index, hero in enumerate(heroes)
    )
    script = _SCRIPT % {
        "data": data,
        "zoom": PORTRAIT_ZOOM,
        "ratio": ART_RATIO,
        "default": json.dumps(list(DEFAULT_FOCUS)),
    }
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        f"<title>Hero focal points</title><style>{_STYLE % {}}</style></head><body>"
        '<div class="bar"><b>Click each hero\'s face.</b> Heroes you leave alone keep '
        f'the default. <button id="copy">Copy table</button> <span id="done"></span> '
        f"({len(heroes)} heroes)</div>"
        f'<div class="grid">{cards}</div><script>{script}</script></body></html>'
    )


def entries(cards_dir: Path, version: str) -> list[HeroEntry]:
    """Return the heroes of ``version`` that have art in ``cards_dir``."""
    database = CardDatabase.load(version, cards_dir)
    names = sorted(
        card.key.name
        for card in database
        if (card.is_hero or card.is_demi_hero) and not card.is_back_face
    )
    folder = cards_dir / ART_DIR
    return [
        HeroEntry(name, (folder / art_file_name(name)).as_uri(), focus_of(name))
        for name in names
        if (folder / art_file_name(name)).is_file()
    ]


def main(argv: list[str] | None = None) -> int:
    """Write the page; return a process exit code."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=Path("hero_focus.html"))
    args = parser.parse_args(argv)
    try:
        heroes = entries(CARDS_DIR, installed_version(CARDS_DIR))
    except (CardDataMissingError, CardDataError, OSError) as error:
        sys.stderr.write(f"hero_focus_review: {error}\n")
        return 1
    if not heroes:
        sys.stderr.write(
            "hero_focus_review: no hero art yet: run scripts/fetch_cards.py\n"
        )
        return 1
    args.out.write_text(build_page(heroes), encoding="utf-8")
    sys.stdout.write(f"{len(heroes)} heroes: open {args.out.resolve()}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
