"""Tests of the HTTP API (FastAPI's ``TestClient``, no server).

``conftest.py`` makes ``app_argv`` autouse and gives a ``client`` for
``http://127.0.0.1``: the app refuses Starlette's default host ``testserver``.
Routes reach the library through ``services``: patch it in ``services.core``
as the services tests do (the ``library`` fixture and friends).
"""
