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


def test_codex_is_parked_until_its_earliest_reset_not_its_latest(monkeypatch) -> None:
    """Codex was parked until a reset the next day while it already worked again. Usage is checked before every call, so
    parking until the earliest reset costs at most one extra check when a later window is still full."""
    import time

    from bangonpro.ai_engine.mcp import subscriptions

    now = time.time()
    soon, later = int(now + 3600), int(now + 86400)
    monkeypatch.setattr(subscriptions, "codex_auth_config", list)
    monkeypatch.setattr(subscriptions, "codex_account", lambda *_: (
        {"type": "chatgpt", "planType": "plus"},
        {"ordinaryUsageAllowed": False, "rateLimits": {"credits": {"hasCredits": False, "unlimited": False, "balance": "0"},
                                                       "primary": {"usedPercent": 100, "resetsAt": soon}, "secondary": {"usedPercent": 100, "resetsAt": later}}},
    ))
    access = subscriptions.subscription_access("codex", "/official/codex")
    assert access["ready"] is False and access["retry_at"] == soon
