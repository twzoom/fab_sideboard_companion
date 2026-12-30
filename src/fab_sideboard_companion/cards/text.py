"""The card text as plain text, for ``Card.text``.

The vault's textbox is markup (see ``docs/card_data.md``): ``{br}`` and ``||``
separate paragraphs and split halves, ``**`` marks keywords. Phrases of the
text are matched on the plain reading, so a change of the markup alone never
changes a match. Reminder text is not the card's own text (owner decision).
"""

import re

_REMINDER = re.compile(r"_\(.*?\)_", re.DOTALL)
_BREAK = re.compile(r"\{br\}|\|\|")


def plain_text(textbox: str) -> str:
    """Return a textbox without markup: one line per paragraph.

    Reminder text and ``*`` go, curly apostrophes become ``'``, runs of
    whitespace become one space and empty lines are dropped. Symbols such as
    ``{r}`` and ``{p}`` stay.
    """
    text = _BREAK.sub("\n", _REMINDER.sub(" ", textbox))
    text = text.replace("*", "").replace("\N{RIGHT SINGLE QUOTATION MARK}", "'")
    lines = (" ".join(line.split()) for line in text.splitlines())
    return "\n".join(line for line in lines if line)
