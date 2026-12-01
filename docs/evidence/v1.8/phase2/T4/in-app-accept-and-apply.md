# T4 (start) — "cut all the silences" through the AI Assistant, Accept & apply and Undo, in the real app

## Latest run: `8064754fe` (CI-built DMG, 1 December 2026) — PASS

Full output: [run-8064754fe/result.md](run-8064754fe/result.md) and [result.json](run-8064754fe/result.json).
The app's screenshots show the owner's footage, so they are kept outside this public repository.
Run with `python -m tests.bangonpro.acceptance.run_in_app` (199.8 s, app exit 0).

| Project | Profile | Sequence 1 (tracks / clips) |
|---|---|---|
| start (after import) | 1920x1080 @ 25/1 | 4 / 0 |
| after Accept & apply | **3840x2160 @ 60000/1001** | **4 / 18** (9 picture + 9 sound); no "AI Sequence" |
| after Undo | 3840x2160 @ 60000/1001 | 4 / 0 |

T1 on the applied cut: T1.1–T1.6 all PASS, including T1.3c (no clipped word). T1.7 (captions) and T1.8
(planned length) are not applicable to this brief. Undo removes the cut but keeps the footage's format: the
format switch is what Kdenlive's own "Switch to clip profile" does on import, not part of the AI's edit.

Found by looking at the screenshot, not by the checks (fixed after this run, not yet re-run in the app):

* 31 markers from the transcription agent sat at their *footage* times (the last at 88 s on a 62 s cut). They
  are now placed where that moment plays in the cut; review markers on removed speech are dropped
  (`bangonpro/ai_engine/marker_timebase.py`). 30 of them were "Review Diarisation" on a one-speaker recording:
  those are no longer made when there is only one speaker.
* Kdenlive's "Switch to clip profile 4K UHD 2160p 59.94 fps?" question stayed in the Project Bin after the AI
  had already switched the format. It is now hidden when the switch happens.

## Earlier runs

- **App:** the CI-built macOS app (`BangOnPro-1.7.0-arm64.dmg`, ad-hoc signed, SHA-256 checked) from commit
  `b406d9fb7`, with the engine from the same commit.
- **Driver:** the app's own acceptance runner (`BANGONPRO_AUTOTEST`), which clicks the real buttons by name:
  import `FX3_20261107_7580.MP4` → AI Assistant → "Use bin media" → "cut all the silences" → Generate proposal →
  Accept & apply → save → Undo last AI batch → save. Isolated home folder: no owner settings or sign-ins used.
- **Judged by:** `apply_result.json` (written by the app for every approval) and the acceptance harness reading
  the project files the app saved.

## History of this test (each run found the next defect)

| Build | What happened | Cause | Fixed in |
|---|---|---|---|
| `c9690d200` | No proposal: "Could not map 'cut all the silences'…" | the panel's parser knew only the singular "silence" | `62899de0b` |
| `c9690d200` + engine fix | Proposal, but its cut clipped 9 words (headless check) | the panel never named a speech model, so it cut on loudness alone | `62899de0b` |
| `62899de0b` | Accept & apply: `execution_failed`, timeline unchanged | 57 of 58 steps applied, then the export step failed ("requires params.output_path"); the export had been removed only from a copy of the request, not from the approved selection | `676fc50ff` |
| `62899de0b` | The rollback reported "undo lambdas returned false" | undo functions were chained `v && prevUndo()`: one failure stopped the rest (a second marker on the same frame) | `b406d9fb7` |
| `b406d9fb7` | Applied: status ok, revision 0 → 1, 57 of 57 steps; Undo restored the project exactly. But the project stayed 1080p 25 fps, a word was clipped, and the cut landed on 4 extra tracks while an empty "AI Sequence" opened | the batch never switched the project format or targeted the current sequence | `8064754fe` |
| **`8064754fe`** | **Applied: status ok, 57 of 57 steps, in Sequence 1 at 3840x2160 59.94 fps; every T1 check passes; Undo leaves an empty timeline** | — | — |

## The `b406d9fb7` run in detail

### The applied cut (acceptance checks on the project the app saved)

| Check | Result |
|---|---|
| T1.1 sequence format = source (3840x2160 @ 60000/1001) | **FAIL**: 1920x1080 @ 25/1 (the project keeps Kdenlive's default profile) |
| T1.2 edit starts within 0.15 s of the first word | PASS (0.13 s) |
| T1.3 / T1.3b no pause over 0.35 s | PASS |
| T1.3c no word clipped at a cut | **FAIL**: 'Netflix,' at 0:42.46 (cuts planned at 59.94 fps rounded to 25 fps frames; the same cut passes at the native rate) |
| T1.4 no gaps | PASS |
| T1.5 picture and sound clip lists identical | PASS (9 / 9) |
| T1.6 every edit point removes time | PASS |

| | Sequence 1 | AI Sequence |
|---|---|---|
| Before | 4 empty tracks | — |
| After Accept & apply | 8 tracks: the 4 original (empty) + 4 new ones holding the 18 clips | created empty, and opened as the visible tab |
| After Undo | 4 empty tracks | removed |

### Still wrong after that run (both fixed in `8064754fe`)

1. The project profile is not switched to the footage's format (T1.1, and the clipped word follows from it).
2. The proposal's `create_sequence` makes an empty "AI Sequence" and opens it, while its clips go into the
   current sequence on four extra tracks: after "Applied" the editor looks at an empty timeline.
   Planned fix: when the current sequence is empty, adopt it (switch the project to the footage's profile
   before the batch, reuse its tracks); otherwise create the new sequence and put the clips in it.
