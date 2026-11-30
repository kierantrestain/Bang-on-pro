# T3 — free-form request through the Director: "move the bit about Netflix to the start"

- **Source:** FX3_20261107_7580.MP4 (3840x2160 @ 60000/1001), starting from the T1 draft ("cut all the silences", 65.949 s)
- **Path:** the rule interpreter does not understand "move …", so the whole instruction goes to the Director
  (`department.cli revise` → `mcp.__main__.reasoning_fallback` → `mcp.execution.run_cycle`)
- **Provider:** Codex (the owner's authorised subscription in AI Providers & Subscriptions), 1 call, 4,651 tokens, 18.4 s
- **Result:** verified, 1 edit (`bop_move_range`, agent `rough_cut`)

## What the Director decided

> Open with the full ratings comparison, from YouTube's 15.8% through "Netflix, 7.7, not even close."
> The existing opening already mentions Netflix. I'm moving the later comparison so viewers hear both
> numbers together. The other plausible reading is to move just the Netflix line.

## Independent check of the edited timeline (the emitted .kdenlive, words mapped from the dialogue track)

| | First clip (timeline 0 s) | Second clip | Clips | Gaps | V1 = A1 | Length |
|---|---|---|---|---|---|---|
| Before | "YouTube now gets twice as much as of America's TV time as Netflix." | "YouTube now gets us twice as much …" (the retake) | 9 | 0 | yes | 65.949 s |
| After | "15.8% of everything Americans watch on their TV is YouTube." | "Netflix, 7.7, not even close." | 11 | 0 | yes | 65.949 s |

`words_at` (new completion check) on the drafts, 0–5 s, text "15.8% of everything Americans watch":
before **false**, after **true**.

## What this run exposed (fixed in the same checkpoint)

1. **First attempt asked instead of editing.** The planner was told to "cover every requirement or return
   questions", so it asked which of the two Netflix passages to move. The planner prompt now tells it to
   choose the reading an experienced editor would most likely mean, carry it out and state the alternative;
   it asks only when no reading is safe. A question it still asks reaches the editor verbatim.
2. **Second attempt reported "verified" with 0 edits.** Its only edit (`move_clip`) failed ("Move destination
   overlaps clip …"), and its checks (camera at 0 s, unchanged duration) already held before the edit. A
   failed planned step now makes the task `needs_attention` (`STEP_FAILED`), is fed back to the planner, and
   is never learned as a skill (`test_a_failed_step_is_never_reported_as_verified`).
3. **No tool could rearrange the programme.** `bop_move_range` (new) moves a section on every track as a
   ripple move: split at the boundaries, park past the end, place in the new order. The planner is now told
   that every check must prove the change, using `words_at` when speech moves or is cut.

## Not yet good enough

- "Let me say that again. Because it's wild," still plays where the statistic used to be, so it now
  introduces nothing. A human editor would also remove or move that lead-in. The Director does not yet clean
  up references the move leaves behind.
- One request on one clip is not the T3 gate: the gate needs the full T3 request set, judged independently.
