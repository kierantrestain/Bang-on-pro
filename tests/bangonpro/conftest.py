# SPDX-FileCopyrightText: 2026 Bang On Pro Contributors
# SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
"""Shared test isolation for the Bang On Pro suite.

Tests never use the developer's own AI-provider authorisation or learned preferences. Before V1.8 the
suite read ``~/.config/bangonpro``: on a machine with Codex authorised in AI Providers & Subscriptions,
every brief the rules could not settle went to the real subscription (about 390 calls and 1.2 million
tokens over one day of local test runs), and the answers made results vary (a test brief "Legacy" came back
as a profile name). CI has no provider installed, so it never showed.

The variables are set for the whole session, before any module-scoped fixture creates a job, and
subprocesses inherit them. A test that needs its own directory still sets it with ``monkeypatch``. The
model cache (``BANGONPRO_CACHE_DIR``) is left alone: the ASR tests need the installed models.
"""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest

_ISOLATED = ("BANGONPRO_CONFIG_DIR", "BANGONPRO_PREFS_DIR")


@pytest.fixture(scope="session", autouse=True)
def _isolated_user_state(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    saved = {k: os.environ.get(k) for k in _ISOLATED}
    os.environ["BANGONPRO_CONFIG_DIR"] = str(tmp_path_factory.mktemp("bop_config"))
    os.environ["BANGONPRO_PREFS_DIR"] = str(tmp_path_factory.mktemp("bop_prefs"))
    try:
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
