# T13 — usage limits and interruption recovery

- **commit:** 4ada69d7e; **gate:** PASS
- **not tested live:** failover between two subscriptions: only Codex is permitted in this release (others blocked for billing safety)

| Check | Result | Measured | Limit |
|---|---|---|---|
| T13.1 Out of usage: nothing changes, nothing is called done, the answer says when reasoning is back | PASS | {"status": "blocked", "path": "reasoning", "timeline_unchanged": true, "says_when": true, "message": "Nothing was changed: your AI subscription has reached its usage limit or is not available. It should be available again at 12:52 (in about 2.0 hours). The request is kept and can be resumed then; edits that need no AI reasoning still work.", "retry_at_given": true} | unchanged timeline; not verified; the editor is told nothing changed and when reasoning is back (local time) |
| T13.2 After the reset the request is carried out once, and undo restores the cut | PASS | {"status": "verified", "path": "reasoning", "titles_with_the_text": 1, "undo_restored_exactly": true, "undo": "agents"} | verified; the title once; undo exact |
| T13.3 Killed mid-agent, reported interrupted, resumed to the same edit as an uninterrupted run | PASS | {"killed_during": "rough_cut", "status_after_kill": "interrupted", "status_after_resume": "draft_ready", "resume_attempts": 1, "identical_to_uninterrupted": true, "resume_error": null} | interrupted -> resume -> draft identical to the clean run |
