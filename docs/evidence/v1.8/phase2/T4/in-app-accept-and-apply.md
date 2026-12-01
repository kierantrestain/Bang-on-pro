# T4 (start) — "cut all the silences" through the AI Assistant, Accept & apply and Undo, in the real app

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
| **`b406d9fb7`** | **Applied: status ok, revision 0 → 1, 57 of 57 steps; Undo restored the project exactly** | — | — |

## The applied cut (acceptance checks on the project the app saved)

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

## Still wrong (next)

1. The project profile is not switched to the footage's format (T1.1, and the clipped word follows from it).
2. The proposal's `create_sequence` makes an empty "AI Sequence" and opens it, while its clips go into the
   current sequence on four extra tracks: after "Applied" the editor looks at an empty timeline.
   Planned fix: when the current sequence is empty, adopt it (switch the project to the footage's profile
   before the batch, reuse its tracks); otherwise create the new sequence and put the clips in it.
