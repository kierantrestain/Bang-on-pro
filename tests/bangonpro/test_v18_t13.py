# SPDX-FileCopyrightText: 2026 Bang On Pro Contributors
# SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
"""V1.8 T13: when no reasoning is available the editor is told so in plain words, with the local time it returns."""

from __future__ import annotations

from datetime import datetime

from bangonpro.ai_engine.mcp.execution import blocked_message
from bangonpro.ai_engine.mcp.reasoning import AllProvidersUnavailable, BudgetExhausted


def test_out_of_usage_says_nothing_changed_and_when_it_is_back() -> None:
    now = 1_800_000_000.0
    msg = blocked_message(AllProvidersUnavailable("No authorised reasoning provider is available", retry_at=now + 7200, attempts=[]), now + 7200, now=now)
    local = datetime.fromtimestamp(now + 7200).astimezone().strftime("%H:%M")
    assert msg.startswith("Nothing was changed") and "usage limit" in msg and local in msg and "2.0 hours" in msg
    assert "T" not in msg.split("at ")[-1][:6]  # a local clock time, not an ISO timestamp
    assert "budget" in blocked_message(BudgetExhausted("daily limit"), None, now=now)
    assert "available again" not in blocked_message(BudgetExhausted("daily limit"), None, now=now)  # no time when none is known
