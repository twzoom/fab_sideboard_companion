"""Tests for the downloads of ``fetch/``: card data and Pango.

Trap: the card data tests read the sample files of ``tests/fixtures`` and never
the downloaded data; nothing here may reach the network (``FakeGet`` and the
transports stand in).
"""
