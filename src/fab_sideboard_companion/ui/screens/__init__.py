"""The app's screens; each draws one board of the approved mockups.

Keep logic out of this package: it is left out of coverage and tested only by
``AppTest``. The folder is never named ``pages/``: Streamlit turns such a folder
next to the entry script into page links in the sidebar.

``on_click``/``on_change`` callbacks run before the sidebar notices a deck,
matchup or rule deleted in another tab, so a callback that writes swallows the
not-found errors; the next draw leaves the gone item.
"""
