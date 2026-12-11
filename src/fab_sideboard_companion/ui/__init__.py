"""Streamlit app.

Never put ``src`` on ``PYTHONPATH`` when running it (the ``just run`` recipes
don't; an IDE run configuration must not either, e.g. PyCharm's "Add content
roots / source roots to PYTHONPATH" must be off): Streamlit's source watcher
then watches the whole package and, after any save, re-imports
``store.models``, so SQLModel raises "Table 'deck' is already defined" until a
restart. The editable install already makes the package
importable.

Never keep process-wide state in a ``ui`` module: the watcher evicts changed app
modules from ``sys.modules`` on a save, and a re-import resets their globals.
The screens reach the library only through ``services`` (no Streamlit there).
"""
