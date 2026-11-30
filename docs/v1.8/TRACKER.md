# Bang On Pro V1.8 — implementation tracker

Resumable record of the V1.8 work ("Premiere Pro for AI agents"). Specifications: the Master Prompt and
the Fix Report (attached to the V1.8 brief), plus the V1.8 engineering brief. Update this file with every
checkpoint commit. **Never mark a gate passed without the evidence file it names.**

- **Branch:** `bangonpro/v1.8-integration` (from `bangonpro/v1.7-release` @ `1dc5f3dc9`, plus `ffe0f7819`
  "Fix macOS long-form pause edge cases" cherry-picked from `feat/v17-macos-pause-closeout`).
- **Not merged:** `claude/project-thread-9v42xx` (`33c9266e7`, production reliability, 35 commits behind
  the baseline; review before porting), `claude/bang-on-pro-v1.3` (docs only).
- **Do not merge to `main`** until the Phase 10 release gates pass.

## How to run the gates locally (macOS, no build needed)

The installed app bundles everything the Python side needs:

```bash
APP="/Applications/Bang On Pro.app/Contents"
PE="$APP/Resources/python-env"
export PATH="$APP/MacOS:$PATH"          # melt, ffmpeg, ffprobe
export PYTHONPATH="$PWD"                # this checkout

# Unit and gate tests (about 13 minutes for the whole suite)
"$PE/bin/python3" -m pytest tests/bangonpro -q -p no:cacheprovider --ignore=tests/bangonpro/test_macos_perf.py

# T1 on the real FX3 clip: runs the department pipeline headlessly, then judges its native timeline
"$PE/bin/python3" -m tests.bangonpro.acceptance.run_acceptance t1 --run \
  --source /Volumes/PortableSSD/FX3_20261107_7580.MP4 \
  --model-dir ~/Library/Caches/BangOnPro/models \
  --job-root /tmp/bop-acceptance --out docs/evidence/v1.8/phase1/T1
```

The harness (`tests/bangonpro/acceptance/`) reads the emitted `.kdenlive` file and measures the source
independently: its own faster-whisper word pass (cached), word edges moved to the audio (sound = at least
6 dB over the room-tone floor for 30 ms), and silence measured acoustically. A pause is silence; gaps
filled with audible non-speech sound (a laugh, an exhale) are listed in the evidence, not hidden.

## Gate status

| Gate | Status | Evidence |
|---|---|---|
| Phase 0 harness | Built; reproduces the V1.7 failures | `docs/evidence/v1.8/baseline/T1/result.md` (FAIL: 7 checks) |
| T1 cut all the silences | **PASS** on FX3 (Python pipeline, headless) | `docs/evidence/v1.8/phase1/T1/result.md` |
| T1 captions variant ("…and add captions") | **FAIL T1.7 only** (every other check passes): captions now follow measured word edges; most cues are within 5 frames, the worst is 18 frames (limit 2) | `docs/evidence/v1.8/phase1/T1b-captions/result.md` |
| T5 QC seeded faults | **PASS** (synthetic media, real compiled timeline) | `tests/bangonpro/test_v18_phase1_gates.py::test_t5_*` |
| T4 apply / rollback | **Partial**: export removed from approved batches (C++); atomic rollback not yet re-engineered or GUI-tested | — |
| T2, T3, T6–T15 | Not started | — |

T1 passes in the headless department pipeline. It still has to be confirmed **in the running app**
(the live bridge applies the same batches); that needs a built binary — see "Open items".

## The 12 reported defects

| # | Defect | Outcome so far |
|---|---|---|
| 1 | 25 fps / 1080p profiles; cuts written unconverted into a 59.94 project | **Fixed (Python, verified on FX3)**: sequences take the source's exact rational rate and size (`ProjectAnalysisState.conform_sequence_to_source`, called by Media Ingest, Ingest/Sync and the Rough Cut). **Fixed (C++, CI to verify)**: the live bridge converts stated frame ranges to the project's exact rate with timeline contiguity kept (`KdenliveTimelineBridge::toProjectTimebase`) and reports `60000/1001` and the real frame size instead of `60/1` and 1920x1080. |
| 2 | Silence left in; empty cuts; A/V lists differ; micro-clips | **Fixed for T1**: "cut all the silences" switches the pause policy to remove (0.1 s padding); head and tail trimmed to the first/last word's measured sound; pauses found between acoustically refined word edges; consecutive same-camera shots with nothing removed are one clip. QC now flags `EMPTY_EDIT_POINT`, `ACCIDENTAL_GAP`, dead air and multi-point `AV_DESYNC` on the emitted timeline. Edit-layer replays that split picture from sound (the 14 vs 12 clip draft) are not yet prevented at the tool level (Phase 2: linked edits). |
| 3 | Accept & apply fails on `export_sequence`; rollback fails | **Partly fixed**: export steps are removed from approved batches (exporting stays the editor's action). Rollback robustness still to do. |
| 4 | QC passes broken edits | **Fixed (Python)**: QC always runs when there is footage; new timeline checks (dead air, opening dead air, accidental gaps, empty edit points, A/V sync sampled per shot, frame rate vs source, planned vs actual length, caption drift, dialogue loudness via EBU R128); any critical defect sets the job to `completed_with_errors`, which the app shows as "Editing finished with problems", with the defects listed (`qc_blocked`). |
| 5 | Revisions limited to 8 fixed phrasings | Open (Phase 2) |
| 6 | Brief chopped up / declined | Open (Phase 2) |
| 7 | AI status contradictory; runs anyway | Open (Phase 2) |
| 8 | Missing editing tools | Open (Phases 3–6) |
| 9 | Two AI panels | Open (Phase 8) |
| 10 | Wrong profile picked | Open (Phase 8) |
| 11 | Jargon / raw markdown / cut-off text | Open (Phase 8) |
| 12 | Wrong target sequence; stale progress | Open (Phase 8) |

## QC policy decisions (review these)

- **What blocks "complete"** (`draft_qc.BLOCKING_CODES`): the master specification's QC errors — frame rate
  not the source's, picture gaps, accidental gaps, empty edit points, A/V desync, planned vs actual length,
  dead air (opening and residual), caption drift, captions after the programme, loudness missed. Older error
  codes (for example `FLASH_SHOT`) keep their severity and stay in the review list, as before V1.8; the
  correction loop (Phase 2) should fix them before they are promoted to blocking.
- **Dead air** blocks only when the job asked to remove silence (a first cut that keeps the conversation
  natural reports it as a warning). A pause the pacing plan kept on purpose (after a question, before a
  punchline) is reported as `DELIBERATE_PAUSE`; under "cut all the silences" nothing is protected.
- **Loudness** is measured with EBU R128 on the assembled dialogue through the audio engineer's own chain,
  against the target that chain normalised to; it is an error only when the job included audio finishing.
- **Duration** is checked only while the programme is still the rough cut's (`planned_program_clips`).
- **Existing tests** that assert `draft_ready` only as "no agent failed" now accept `completed_with_errors`
  when it is caused purely by QC findings (`qc_blocked`) and no agent failed (`_finished` helper in the
  v13–v16 tests). QC blocking itself is asserted strictly by the T5 gate.

## Changed modules (Phase 0–1 checkpoint)

- `bangonpro/ai_engine/state.py` — `snap_fps_rational`, `conform_sequence_to_source`, `conform_sequence_to_media_assets`.
- `bangonpro/ai_engine/department/agents.py` — Media Ingest conforms the sequence; QC is always active.
- `bangonpro/ai_engine/agents/ingest_sync.py` — probe first, conform before any frame number is written.
- `bangonpro/ai_engine/agents/rough_cut_multicam.py` — conform at sequence creation; merge contiguous same-source shots; record the planned length.
- `bangonpro/ai_engine/department/editorial_brief.py` — `remove_all_silence` and `keep_natural_pauses` directives.
- `bangonpro/ai_engine/department/editorial_pacing.py` — remove policy for "cut all the silences"; acoustic word edges (`refined_words`); head/tail trims; pause candidates from word gaps.
- `bangonpro/ai_engine/department/draft_qc.py` — `timeline_integrity_defects`, dead air, caption drift, loudness (EBU R128 through the
  audio engineer's chain), new fixes (`remove_range`, `trim_head`, `join`). A split that follows a real cut on the linked track
  (a camera switch over continuous dialogue) is a linked edit, not an `EMPTY_EDIT_POINT`.
- `bangonpro/ai_engine/department/jobs.py` — blocking draft defects set `completed_with_errors` (`qc_blocked`).
- `bangonpro/ai_engine/department/strategies.py` — a rejected strategy now names the new defect codes.
- `bangonpro/ai_engine/department/editorial_captions.py` — caption cues use measured word edges (`acoustic_word_map`).
- `tests/bangonpro/test_ai_production.py` — the 4-camera render now expects the cameras' native 640x360 at the 25 fps majority (V1.8 rule), not an upscale to the profile's 1920x1080.
- `src/bangonpro/BangOnProContracts.h`, `timeline_api/TimelineCommandEngine.cpp`, `timeline_api/KdenliveTimelineBridge.cpp` — explicit timebase flag, exact conversion, exact reporting.
- `src/bangonpro/ui/AiAssistantDock.cpp` — export never part of an approved edit.
- `tests/bangonpro/acceptance/*` — the harness; `tests/bangonpro/test_v18_phase1_gates.py` — T5 and unit gates.

## Open items and exact continuation

1. **CI**: push, then check `ci-linux.yml` and `build-macos-arm64.yml` compile the C++ changes. The macOS
   workflow failed at the baseline (run 46114843754); fix that in Phase 10 or earlier if it blocks testing.
2. **In-app T1/T4**: with a built binary, apply a T1 job to a 59.94 project through the bridge
   (BANGONPRO_AUTOTEST) and judge the live timeline (`runs/*/timeline_state.json` now reports exact rates).
3. **Rollback**: make Accept & apply all-or-nothing with tested rollback (TimelineCommandEngine transactions);
   add the forced-mid-batch-failure test from T4.
4. **Linked edits** (defect 2 remainder): MCP/edit-layer tools must edit picture, dialogue and captions
   together unless explicitly unlinked.
5. **Rendered-media loudness**: when dialogue carries processing beyond gain, measure loudness on a melt
   render of the draft in `_finalise` (the assembled-dialogue measurement skips that case today).
6. **Retakes**: the FX3 clip opens with a flubbed first take and a 6.6 s pause before the retake; T1 keeps
   both takes (silence removal only). Retake/repetition removal belongs to the Rough Cut skills (Phases 2–4)
   and is required by T2.
7. **Caption timing (T1.7)**: cues follow `refined_words`, but a few still start up to 18 frames off the
   word's sound (ASR places some word boundaries wrongly, e.g. "means. / YouTube" at 47.3 s on FX3). Next:
   forced alignment of the cue's first word against the audio (or a CTC aligner from the bundled models),
   then re-run `run_acceptance t1 --brief "cut all the silences and add captions"`.
8. **Phase 2** onwards: unify the Director around `mcp/execution.py`; replace the 8-pattern gate.

## Checkpoint 2 (in progress, not full-suite verified)

- **CI on checkpoint 1** (`bc5cf98e5`): the Linux C++ build and CTest pass (the bridge changes compile);
  Python suite 259 passed, 1 failed (`test_v14_agents_mcp.py::test_stdio_protocol_conventions`, KeyError
  'result' on initialize, Linux only, passes on macOS; not yet diagnosed). The long-form journey ended
  `completed_with_errors` (a blocking QC defect in the 10-minute 3-camera show; run
  `tests/bangonpro/run_v17_longform.py` and read `qc_blocked` in the job to see which). macOS build cancelled.
- **Linked edits** (defect 2): `draft_qc.link_ops` mirrors trims/moves/splits/deletes onto a clip's own
  sound or picture (same source, same span) in `Workspace.apply`; `params.unlinked: true` keeps a J/L cut.
- **Phase 2 start** (defect 5): `revisions.py` reads requests clause by clause; new deterministic fast
  paths ("cut all the silences", "remove the dead air", "make it tighter"); understood clauses run, the
  rest are reported as "Not done yet" (`not_done`); a qualifying clause ("but leave…", "except…") stops
  partial execution and goes to the reasoning fallback; suggestions fit the footage.
- **Next**: full suite; diagnose the two CI failures; route `not_done` clauses to `reasoning_fallback`
  from the CLI `revise`; T3 on FX3; caption alignment (T1.7); rollback (T4).
