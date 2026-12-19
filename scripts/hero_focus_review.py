"""Write a local page to set where each hero's face is in its art.

    uv run python scripts/hero_focus_review.py [--out hero_focus.html]

It reads the art ``scripts/fetch_cards.py`` saved in ``data/cards/hero_art/`` and
writes one page (it needs no server). It shows the pictures by their path from the
folder of ``--out``, so it names no local folder above what the two share, and it
has to stay where it was written. Click a hero's face and the
marker moves, the round preview shows the portrait the app will draw; "Copy
table" copies the heroes whose point differs from the default, as the entries of
``HERO_FOCUS`` in ``domain/hero_focus.py``. Paste them there (replacing the old
entries: the page starts from the table's current ones).

The "Banner" section at the top shows the real deck banner for any hero, with sliders
for the four values every hero shares (zoom, how much of the art shows, where the face
sits across and down). The art is on the left and the title starts inside its right edge. "Copy banner values" copies them as the constants of
``web/src/frame/heroCrop.ts``; paste them there.

The previews use ``PORTRAIT_ZOOM`` and the ``BANNER_*`` values of
``web/src/frame/heroCrop.ts``: keep them equal.
"""

import argparse
import html
import json
import os
import sys
from pathlib import Path
from typing import NamedTuple
from urllib.parse import quote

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

BANNER_HEIGHT = 165
BANNER_ZOOM = 1.5
BANNER_SHOW = 0.85
BANNER_FACE_X = 0.55
BANNER_FACE_Y = 0.45
BANNER_OVERLAP = 0.15
"""The banner's height in px and its shared art values, as in ``heroCrop.ts``."""


class HeroEntry(NamedTuple):
    """One hero on the page: its name, the art file and its current focal point."""

    name: str
    image: str
    focus: Focus


_SCRIPT = """
const heroes = %(data)s, zoom = %(zoom)s, ratio = %(ratio)s, dflt = %(default)s;
const points = {};
const banner = %(banner)s;
function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }
function centerPercent(f, r, at) {
  return 100 * clamp((at - f * r) / (1 - r), 0, 1);
}
function drawBanner() {
  const i = Number(document.getElementById('bhero').value);
  const v = {};
  ['zoom', 'show', 'fx', 'fy'].forEach((k) => {
    v[k] = Number(document.getElementById('b' + k).value);
    document.getElementById('b' + k + 'v').textContent = v[k].toFixed(2);
  });
  const art = document.getElementById('bart');
  const h = v.zoom * banner.height, w = h / ratio;
  const f = points[i] || heroes[i].focus;
  art.style.backgroundImage = "url('" + heroes[i].image + "')";
  art.style.width = Math.round(w * v.show) + 'px';
  document.getElementById('btitle').style.marginLeft =
    Math.round(w * v.show * (1 - banner.overlap)) + 'px';
  art.style.backgroundSize = 'auto ' + Math.round(h) + 'px';
  art.style.backgroundPosition =
    centerPercent(f[0], 1 / v.show, v.fx) + '%% ' + centerPercent(f[1], v.zoom, v.fy) + '%%';
  document.getElementById('btitle').textContent = heroes[i].name;
  document.getElementById('bsharp').textContent =
    h > 314 ? 'blurry: the art is only 314 px high' : 'sharp (' + Math.round(h) + ' of 314 px)';
}
document.querySelectorAll('.sliders input, #bhero').forEach((el) =>
  el.addEventListener('input', drawBanner));
document.getElementById('bcopy').addEventListener('click', () => {
  const g = (k) => Number(document.getElementById('b' + k).value).toFixed(2);
  const text = 'export const BANNER_ZOOM = ' + g('zoom') + ';\\n' +
    'export const BANNER_SHOW = ' + g('show') + ';\\n' +
    'export const BANNER_FACE_X = ' + g('fx') + ';\\n' +
    'export const BANNER_FACE_Y = ' + g('fy') + ';\\n';
  navigator.clipboard.writeText(text).then(() => {
    document.getElementById('bdone').textContent = 'copied';
  });
});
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
  drawBanner();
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
drawBanner();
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
.banner { position: relative; height: %(banner_height)spx; overflow: hidden; background: #14161b;
  border: 1px solid #333844; margin: 8px 0; display: flex; align-items: center; padding: 0; }
.banner #bart { position: absolute; top: 0; left: 0; bottom: 0; background-repeat: no-repeat;
  -webkit-mask-image: linear-gradient(90deg, #000 55%%, transparent 100%%);
  mask-image: linear-gradient(90deg, #000 55%%, transparent 100%%); }
.banner b { position: relative; font: 600 34px Georgia, serif; }
.sliders { display: flex; flex-wrap: wrap; gap: 16px; align-items: center; margin-bottom: 12px; }
.sliders label { display: flex; gap: 6px; align-items: center; }
"""


def build_page(heroes: list[HeroEntry]) -> str:
    """Return the review page for ``heroes``."""
    data = json.dumps(
        [
            {"name": hero.name, "image": hero.image, "focus": list(hero.focus)}
            for hero in heroes
        ]
    ).replace("</", "<\\/")
    cards = "".join(
        f'<div class="card" id="h{index}"><div class="art"><img src="{html.escape(hero.image)}" alt="">'
        f'<i></i></div><div class="row"><span class="p" style="background:url('
        f"'{html.escape(hero.image)}') no-repeat\"></span>"
        f"<div><b>{html.escape(hero.name)}</b><br><small></small></div></div></div>"
        for index, hero in enumerate(heroes)
    )
    banner_values = {
        "height": BANNER_HEIGHT,
        "zoom": BANNER_ZOOM,
        "show": BANNER_SHOW,
        "fx": BANNER_FACE_X,
        "fy": BANNER_FACE_Y,
        "overlap": BANNER_OVERLAP,
    }

    def slider(key: str, low: float, high: float, label: str) -> str:
        return (
            f'<label>{label} <input type="range" id="b{key}" min="{low}" max="{high}" '
            f'step="0.01" value="{banner_values[key]}"> <small id="b{key}v"></small></label>'
        )

    options = "".join(
        f'<option value="{index}">{html.escape(hero.name)}</option>'
        for index, hero in enumerate(heroes)
    )
    banner_section = (
        '<h3>Banner (the same for every hero)</h3><div class="sliders">'
        f'<select id="bhero">{options}</select>'
        + slider("zoom", 0.6, 2.0, "Zoom")
        + slider("show", 0.4, 1.0, "Art shown")
        + slider("fx", 0.1, 0.9, "Face across")
        + slider("fy", 0.1, 0.9, "Face down")
        + '<button id="bcopy">Copy banner values</button> <span id="bdone"></span>'
        '</div><div class="banner"><div id="bart"></div><b id="btitle"></b></div>'
        '<small id="bsharp"></small><h3>Faces</h3>'
    )
    script = _SCRIPT % {
        "banner": json.dumps(banner_values),
        "data": data,
        "zoom": PORTRAIT_ZOOM,
        "ratio": ART_RATIO,
        "default": json.dumps(list(DEFAULT_FOCUS)),
    }
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        "<title>Hero focal points</title><style>"
        f"{_STYLE % {'banner_height': BANNER_HEIGHT}}</style></head><body>"
        '<div class="bar"><b>Click each hero\'s face.</b> Heroes you leave alone keep '
        f'the default. <button id="copy">Copy table</button> <span id="done"></span> '
        f"({len(heroes)} heroes)</div>"
        f'{banner_section}<div class="grid">{cards}</div><script>{script}</script></body></html>'
    )


def picture_url(picture: Path, page_dir: Path) -> str:
    """Return the address of ``picture`` relative to a page in ``page_dir``.

    Raises:
        ValueError: On Windows, when the two are on different drives.
    """
    return quote(Path(os.path.relpath(picture, page_dir)).as_posix())


def entries(cards_dir: Path, version: str, page_dir: Path) -> list[HeroEntry]:
    """Return the heroes of ``version`` that have art, for a page in ``page_dir``."""
    database = CardDatabase.load(version, cards_dir)
    names = sorted(
        card.key.name
        for card in database
        if (card.is_hero or card.is_demi_hero) and not card.is_back_face
    )
    folder = cards_dir / ART_DIR
    return [
        HeroEntry(
            name, picture_url(folder / art_file_name(name), page_dir), focus_of(name)
        )
        for name in names
        if (folder / art_file_name(name)).is_file()
    ]


def main(argv: list[str] | None = None) -> int:
    """Write the page; return a process exit code."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=Path("hero_focus.html"))
    args = parser.parse_args(argv)
    try:
        heroes = entries(CARDS_DIR, installed_version(CARDS_DIR), args.out.parent)
    except (CardDataMissingError, CardDataError, OSError, ValueError) as error:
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
