# T3 — three more free-form requests through the Director (FX3)

Each request ran on a fresh copy of the same T1 draft (FX3_20261107_7580.MP4, 65.949 s, 3840x2160 @
60000/1001) through `department.cli revise` → the Director (Codex, the owner's authorised subscription,
one call each). Each emitted timeline was then judged by the acceptance harness's T1 integrity checks,
which use their own transcription and measured word edges, not the Director's report.

| Request | Director's reading (its words, shortened) | Edit | Harness on the edited timeline |
|---|---|---|---|
| "add a title at the start that says Why YouTube Won TV" | Overlay the title on the opening presenter shot, 0.0–5.4 s; alternative: a standalone title card before the presenter | `bop_add_title` (graphics) | all integrity checks pass (no gaps, picture = sound, no clipped word) |
| "zoom in slowly when I say not even close" | A 10% push-in from "not even close" at 22.7 s, full at 23.6 s, held to the cut at 25.6 s; alternative: start just before the line | `bop_edit` affine keyframes (vfx) | all integrity checks pass; rendered frames at 22.3 s and 23.9 s show the tighter framing |
| "end the video on the line about the gap" | End on "That's the gap.", cutting at 60.492 s; alternative: keep "And a few people have noticed" | `bop_remove_range` (rough cut) | **T1.3c fails: the cut clips "gap."** (T1.8 differs by design: the editor asked for a shorter video) |

## What the third request exposed (fixed in the same checkpoint)

- The Director took the cut point from transcript timing (±0.3 s), and the word's sound runs past it. Quality
  Control had no clipped-word check on agents' edits (the pacing plan avoids such cuts by construction), so
  the task reported "verified".
- **Detection:** `draft_qc._clipped_word_defects` reports `CLIPPED_WORD` for any dialogue cut inside a
  word's measured sound, including the programme start and end. On this draft it reports exactly
  "The cut where a clip ends at 60.49s passes through the word 'gap.'"; on the T1 draft it reports nothing.
  A new defect after an agent's edit leaves the task needing attention.
- **Prevention:** `bop_remove_range` and `bop_move_range` move an edge that falls inside a word to the nearer
  edge of that word (`snap_out_of_words`). The same request, applied through the tool, now cuts at 60.691 s;
  the harness passes T1.3c with 0.061 s of padding after "gap.".

## Still not good enough

- "Slowly": a 0.9 s push-in is not slow. The Director's reading was defensible about *where*, not about the
  speed asked for.
- The frames tool's preview render (what the Director looks at) is heavily compressed; adequate to see a
  zoom, not to judge image quality.
