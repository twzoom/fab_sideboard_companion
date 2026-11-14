"""Sample-card text exports for the UI tests (the placeholder deck link)."""

LINK = "01ARZ3NDEKTSV4RRFFQ69G5FAV"


def text_export(
    *, name: str = "Test deck", arena: str = "1x Talishar, the Lost Prince"
) -> str:
    """Return a Dorinthea text export of sample cards with the placeholder link."""
    return f"""Name: {name}
Hero: Dorinthea Ironsong
Format: Classic Constructed

Arena cards
{arena}

Deck cards
3x Sink Below (red)
2x Glistening Steelblade (yellow)
2x Blood on Her Hands (yellow)
1x Hala Goldenhelm

See the full deck @ https://fabrary.net/decks/{LINK}
"""
