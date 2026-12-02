# T13 — usage limits, provider availability and interruption recovery: how it was judged

**What an editor can meet in this release.** Codex is the only AI reasoning provider the product lets an editor use.
Claude Code, Grok and Antigravity are blocked (`bangonpro/ai_engine/mcp/subscriptions.py`, `BLOCKED`) because none of
them exposes a check that rules out a fall-back to paid usage credits. So a live failover between two subscriptions
cannot happen for a real editor today. The router's failover, cooldowns, shared budget and return to the preferred
provider are covered by `tests/bangonpro/test_v15_intelligence.py` with fake providers. **This conflicts with the owner's
rule to preserve Claude Code/Codex/Grok/Antigravity failover; it is the owner's decision whether to unblock any of them.**

**Checks** (`tests/bangonpro/acceptance/run_t13.py`, on the FX3 T1 draft and real FX3 productions):

| Check | How |
|---|---|
| T13.1 out of usage, nothing to turn to | Codex is recorded as out of usage until two hours ahead, exactly as the router records a real limit (`provider_state.json`, parked `usage_exhausted`). "add a title that says Why YouTube Won TV" (T3 #7, a Director request) must change nothing, not be called done, and tell the editor in plain words that nothing changed and when reasoning is back (local time). |
| T13.2 after the reset | The limit is cleared and the same request goes through the real Codex subscription: verified, the title on the timeline exactly once, and undo restores the cut exactly. |
| T13.3 interrupted production | A production ("cut all the silences" on FX3) is killed with SIGKILL while the Rough Cut agent runs. It must be reported as interrupted; `department resume` finishes it after one resume; its edit (every clip of every track) must be identical to an uninterrupted run of the same production. |

The reasoning settings, provider state and ledger live in the run's own folder (`BANGONPRO_CONFIG_DIR`); the editor's
own settings and budget are never touched. Learning goes to the run's own store.

**Found and fixed while building it.**

- A moved or copied job wrote its revisions into the folder it came from. Loaded states now write into their own job.
- The blocked answer carried only a trace entry with a UTC timestamp. It now says that nothing changed, why, the local
  time reasoning should be back, and that the request can be resumed.
