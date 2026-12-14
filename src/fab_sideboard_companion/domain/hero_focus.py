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

DEFAULT_FOCUS: Focus = (0.50, 0.22)
"""Where the face is unless the table says otherwise (the median of the owner's own points)."""

HERO_FOCUS: dict[str, Focus] = {
    "Arakni": (0.48, 0.22),
    "Arakni, 5L!p3d 7hRu 7h3 cR4X": (0.58, 0.61),
    "Arakni, Black Widow": (0.51, 0.22),
    "Arakni, Funnel Web": (0.53, 0.41),
    "Arakni, Huntsman": (0.62, 0.35),
    "Arakni, Marionette": (0.64, 0.47),
    "Arakni, Orb-Weaver": (0.54, 0.35),
    "Arakni, Redback": (0.42, 0.34),
    "Arakni, Solitary Confinement": (0.36, 0.39),
    "Arakni, Tarantula": (0.49, 0.33),
    "Arakni, Trap-Door": (0.51, 0.40),
    "Arakni, Web of Deceit": (0.34, 0.24),
    "Aurora": (0.57, 0.25),
    "Aurora, Emissary of Lightning": (0.46, 0.23),
    "Aurora, Legacy of Tempest": (0.50, 0.31),
    "Aurora, Shooting Star": (0.54, 0.23),
    "Azalea": (0.50, 0.29),
    "Azalea, Ace in the Hole": (0.54, 0.19),
    "Azalea, Ace of Spades": (0.48, 0.16),
    "Azalea, Lone Vigilante": (0.54, 0.17),
    "Baalghor, Omen of the End": (0.69, 0.34),
    "Babaza": (0.50, 0.28),
    "Babaza, Bloodbeat Heartfather": (0.47, 0.15),
    "Benji, the Piercing Wind": (0.69, 0.30),
    "Betsy": (0.60, 0.19),
    "Betsy, Skin in the Game": (0.56, 0.20),
    "Blaze, Firemind": (0.54, 0.24),
    "Bolfar, Bear Hands": (0.49, 0.17),
    "Boltyn": (0.56, 0.25),
    "Bravo": (0.51, 0.18),
    "Bravo, Flattering Showman": (0.37, 0.40),
    "Bravo, Showstopper": (0.46, 0.14),
    "Bravo, Star of the Show": (0.53, 0.18),
    "Brevant, Civic Protector": (0.47, 0.20),
    "Briar": (0.50, 0.23),
    "Briar, Warden of Thorns": (0.46, 0.15),
    "Brutus, Summa Rudis": (0.49, 0.33),
    "Chane": (0.47, 0.10),
    "Chane, Bound by Shadow": (0.47, 0.24),
    "Cindra": (0.50, 0.37),
    "Cindra, Dracai of Retribution": (0.50, 0.27),
    "Dash": (0.45, 0.23),
    "Dash I/O": (0.48, 0.18),
    "Dash, Database": (0.57, 0.31),
    "Dash, Inventor Extraordinaire": (0.35, 0.22),
    "Data Doll MKII": (0.54, 0.27),
    "Dorinthea": (0.57, 0.25),
    "Dorinthea Ironsong": (0.34, 0.18),
    "Dorinthea, Quicksilver Prodigy": (0.49, 0.22),
    "Dr. Mortimer": (0.52, 0.20),
    "Dr. Mortimer, Blight of the Pits": (0.52, 0.13),
    "Dromai": (0.48, 0.30),
    "Dromai, Ash Artist": (0.48, 0.22),
    "Emperor, Dracai of Aesir": (0.48, 0.32),
    "Enigma": (0.40, 0.37),
    "Enigma, Ledger of Ancestry": (0.49, 0.24),
    "Enigma, New Moon": (0.54, 0.31),
    "Fai": (0.52, 0.23),
    "Fai, Rising Rebellion": (0.54, 0.20),
    "Fang": (0.50, 0.16),
    "Fang, Dracai of Blades": (0.57, 0.20),
    "Fightmaster Kox": (0.46, 0.38),
    "Florian": (0.42, 0.25),
    "Florian, Rotwood Harbinger": (0.50, 0.18),
    "Frankie, Make Ends Meat": (0.48, 0.20),
    "Genis Wotchuneed": (0.52, 0.21),
    "Gravy Bones": (0.53, 0.30),
    "Gravy Bones, Shipwrecked Looter": (0.50, 0.22),
    "Groundbreaker Crix": (0.50, 0.29),
    "Hala": (0.43, 0.23),
    "Hala, Bladesaint of the Vow": (0.50, 0.21),
    "Huxley": (0.50, 0.17),
    "Huxley, Racketeer": (0.45, 0.15),
    "Ira, Crimson Haze": (0.49, 0.15),
    "Ira, Scarlet Revenger": (0.48, 0.38),
    "Iyslander": (0.55, 0.16),
    "Iyslander, Stormbind": (0.47, 0.24),
    "Jarl Vetreiði": (0.50, 0.16),
    "Kano": (0.63, 0.25),
    "Kano, Dracai of Aether": (0.50, 0.25),
    "Kassai": (0.52, 0.22),
    "Kassai of the Golden Sand": (0.52, 0.20),
    "Kassai, Cintari Sellsword": (0.55, 0.22),
    "Katsu": (0.54, 0.46),
    "Katsu, the Wanderer": (0.56, 0.23),
    "Kavdaen, Trader of Skins": (0.61, 0.22),
    "Kayo": (0.55, 0.27),
    "Kayo, Armed and Dangerous": (0.46, 0.57),
    "Kayo, Berserker Runt": (0.50, 0.27),
    "Kayo, Strong-arm": (0.60, 0.47),
    "Kayo, Underhanded Cheat": (0.19, 0.41),
    "Killjoy, the Crooked Blade": (0.41, 0.28),
    "Levia": (0.33, 0.18),
    "Levia, Redeemed": (0.50, 0.19),
    "Levia, Shadowborn Abomination": (0.52, 0.29),
    "Lexi": (0.48, 0.31),
    "Lexi, Livewire": (0.41, 0.22),
    "Lyath Goldmane": (0.57, 0.32),
    "Lyath Goldmane, Vile Savant": (0.49, 0.26),
    "Malice": (0.47, 0.21),
    "Malice, Domina of the Dead": (0.50, 0.26),
    "Marlynn": (0.55, 0.20),
    "Marlynn, Treasure Hunter": (0.49, 0.24),
    "Maxx 'The Hype' Nitro": (0.49, 0.21),
    "Maxx Nitro": (0.60, 0.21),
    "Melody, Sing-along": (0.50, 0.25),
    "Min, Genius": (0.41, 0.23),
    "Min, Half-Genius": (0.52, 0.18),
    "Mortimer, Living Virus": (0.50, 0.25),
    "Nuu": (0.48, 0.26),
    "Nuu, Alluring Desire": (0.51, 0.31),
    "Oldhim": (0.49, 0.22),
    "Oldhim, Grandfather of Eternity": (0.42, 0.19),
    "Olympia": (0.45, 0.22),
    "Olympia, Prized Fighter": (0.53, 0.29),
    "Oscilio": (0.51, 0.30),
    "Oscilio, Constella Intelligence": (0.50, 0.28),
    "Oscilio, Forked Continuum": (0.49, 0.27),
    "Oscilio, Scion of the Third Age": (0.45, 0.26),
    "Pleiades": (0.37, 0.20),
    "Pleiades, Superstar": (0.43, 0.22),
    "Prism": (0.60, 0.32),
    "Prism, Advent of Thrones": (0.51, 0.23),
    "Prism, Awakener of Sol": (0.49, 0.19),
    "Prism, Sculptor of Arc Light": (0.51, 0.20),
    "Professor Teklovossen": (0.55, 0.18),
    "Puffin": (0.51, 0.30),
    "Puffin, Hightail": (0.59, 0.23),
    "Reya, the Unyielding": (0.47, 0.19),
    "Rhinar": (0.50, 0.18),
    "Rhinar, Reckless Rampage": (0.48, 0.28),
    "Riptide": (0.50, 0.20),
    "Riptide, Lurker of the Deep": (0.42, 0.20),
    "Ruu'di, Gem Keeper": (0.43, 0.32),
    "Scurv, Stowaway": (0.64, 0.34),
    "Ser Boltyn, Breaker of Dawn": (0.45, 0.19),
    "Shiyana, Diamond Gemini": (0.52, 0.27),
    "Squizzy & Floof": (0.38, 0.42),
    "Taipanis, Dracai of Judgement": (0.35, 0.16),
    "Taylor": (0.44, 0.28),
    "Teklovossen": (0.54, 0.21),
    "Teklovossen, Esteemed Magnate": (0.45, 0.20),
    "Terra": (0.48, 0.19),
    "The Librarian, Magister of History": (0.51, 0.33),
    "Theryon, Magister of Justice": (0.52, 0.26),
    "Tuffnut": (0.43, 0.26),
    "Tuffnut, Bumbling Hulkster": (0.47, 0.15),
    "Uzuri": (0.49, 0.20),
    "Uzuri, Switchblade": (0.45, 0.15),
    "Valda Brightaxe": (0.48, 0.22),
    "Valda, Seismic Impact": (0.57, 0.20),
    "Verdance": (0.48, 0.26),
    "Verdance, Thorn of the Rose": (0.50, 0.21),
    "Victor Goldmane": (0.51, 0.16),
    "Victor Goldmane, High and Mighty": (0.51, 0.14),
    "Victor Goldmane, Match Fixer": (0.48, 0.21),
    "Viserai": (0.52, 0.22),
    "Viserai, Between Worlds": (0.46, 0.11),
    "Viserai, Rune Blood": (0.69, 0.21),
    "Viserai, the Forsaken": (0.53, 0.20),
    "Vyle": (0.22, 0.31),
    "Vyle, Catalyst of Collapse": (0.57, 0.21),
    "Vynnset": (0.50, 0.15),
    "Vynnset, Iron Maiden": (0.51, 0.16),
    "Yoji, Royal Protector": (0.50, 0.20),
    "Yorick, Weaver of Tales": (0.56, 0.19),
    "Zane, Broadly Beloved": (0.53, 0.17),
    "Zen": (0.48, 0.31),
    "Zen, Tamer of Purpose": (0.50, 0.21),
    "Zuul": (0.61, 0.42),
    "Zuul, Clubcaste": (0.48, 0.16),
    "Zyggy": (0.60, 0.16),
    "Zyggy Starlight": (0.49, 0.16),
    "α-01, First Cogwarden": (0.56, 0.19),  # noqa: RUF001
}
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
