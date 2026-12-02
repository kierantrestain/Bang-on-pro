# Bang On Pro V1.8 — implementation tracker

Resumable record of the V1.8 work ("Premiere Pro for AI agents"). Specifications: the Master Prompt and
the Fix Report (attached to the V1.8 brief), plus the V1.8 engineering brief. Update this file with every
checkpoint commit. **Never mark a gate passed without the evidence file it names.**

**Continuing this work? Start with [`HANDOFF.md`](HANDOFF.md)**: the current state, the environment, and exactly what is
left, in order.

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
| T1 captions variant ("…and add captions") | **PASS on known word boundaries** (`T1-known-words`: 6/6 cues matched, worst **0.41 frames** vs ±2 limit, including 3 mid-sentence cues; all 10 T1 checks pass). On FX3 (`T1b-captions`, where the harness reference also comes from Whisper), 10/16 cues are ≤2 frames, 5 within 5 frames, 1 at 18 frames inside unbroken speech | `docs/evidence/v1.8/phase1/T1-known-words/result.md`, `docs/evidence/v1.8/phase1/T1b-captions/result.md` |
| T5 QC seeded faults | **PASS** (synthetic media, real compiled timeline) | `tests/bangonpro/test_v18_phase1_gates.py::test_t5_*` |
| T4 apply / rollback | **Partial**: export removed from approved batches (C++); atomic rollback not yet re-engineered or GUI-tested | — |
| T4 apply / rollback in the app | **PASS on `1.8.0-rc1` (`901423cbb`)**: Accept & apply 26/26 steps into Sequence 1, auto-switched to `3840x2160 @ 60000/1001` (dismissing Kdenlive's stale "switch profile?" prompt), 2 markers (0 past end of cut), all 8 applicable T1 checks PASS, Undo restores 0 clips cleanly. **Forced mid-batch rollback (`run_t4_rollback.py`)**: **PASS 5/5** (`T4.F0–F4`) — 3 real mutations (new track + new clip + new marker) rolled back cleanly on forced step-4 failure (`tracks 4->4, clips 1->1, identical=True`), revision unchanged, and 1 undo cleanly reverted the baseline edit (`clips 1->0`) after fixing `MarkerListModel::addMarker` `QUndoStack` pollution | `docs/evidence/v1.8/phase2/T4/v18-rc1/result.md`, `docs/evidence/v1.8/phase2/T4/forced-failure/result.md` |
| T3 free-form requests | **PASS 10/10 on FX3** (`678292781`): each of the ten requests through the app's revision path (rules first, the Director for the rest), judged by the harness's own transcription (integrity T1.1/3c/4/5 plus a request-specific check) and undone as one step with the cut restored exactly. T3.10's check is the spec's (only the range changes; tighter, re-cut or re-framed inside) | `docs/evidence/v1.8/phase2/T3/final/result.md`, `tests/bangonpro/acceptance/run_t3.py` |
| V1.7 long-form journey (10 min, 3 cameras) | **PASS on macOS locally and on Linux CI**. **macOS CI fails** at `8064754fe`: production now passes (the dead air of earlier runs is gone), but the revision ("Tighten the opening…") ends `completed_with_errors` with no QC block, so an agent failed; the report did not say which (it now does) | `tests/bangonpro/run_v17_longform.py` |
| T2 full brief (Appendix A) | **PASS 8/8 measured checks** (`678292781`): animated title, 3 section headings, callouts only of spoken facts, punch-ins covering every jump cut (2 punch-ins; FX3's edit has one jump cut), captions, −14.1 LUFS on a melt render of the draft's sound, natural colour, a complete verified coverage report (35 instructions: 21 done with evidence, 1 not done with reason, 13 for the editor). T2.6 is judged as the owner decided on 1 December: every jump cut covered and at least 2 punch-ins (the spec's "covering at least 2 jump cuts" cannot hold on a clip whose edit has one). Opening, order and ending are for a person to judge (first and last sentences in the report) | `docs/evidence/v1.8/phase2/T2/final/` |
| T7 manual edits respected | **PASS (headless)**: a hand trim of the draft survives "tighten the pacing" (the editor's changed range is locked and their cut kept; their version is saved beside the draft); a locked range is never modified (existing tests). Not yet verified in the app | `test_a_hand_trim_survives_a_pacing_revision` |
| T10 export | **PASS 4/4** (`7b424b432`+): master 3840x2160 @ 60000/1001 at −14.7 LUFS (bitrate raised to YouTube's 4K60 recommendation, 68 Mbit/s); three 9:16 shorts framed on the face (head estimate; was cut off at the edge on one short); the .srt matches the timeline captions frame for frame (captions were one frame long); the OTIO has the project's cuts. Opening the OTIO/XML in Premiere or Resolve is not automated | `docs/evidence/v1.8/phase2/T10/result.md`, `tests/bangonpro/acceptance/run_t10.py` |
| T8 multi-camera | **PASS 4/4** (`8505b866a`) on the owner's two-camera podcast (four people, one shared sound mix). Sync is 0 frames off at all 46 clip edges, measured with a copy of camera 2 shifted by a known 34 frames. 13/13 speaker turns open on the speaker and 80% of speech is on the speaker's camera; one turn of each of the four voices was checked by eye. 100% of crosstalk is on the wide (synthetic side-by-side wide: none was shot). "More reaction shots": 7 → 12 cutaways with turns still on the speaker, and undo is exact. Speakers come from voices and faces when the cameras share one mix (`department/active_speaker.py`) | `docs/evidence/v1.8/phase2/T8/`, `tests/bangonpro/acceptance/run_t8.py` |
| T15 reference-style editing | **PASS** (`5315609dc`; FX3 edited with the default profile and with the style learned from the owner's Kallaway reference, each rendered and measured by the reference's own analyser): 7 of the 8 dimensions where the default edit differs moved closer, none further. Cuts 0 → 4.4/min (reference 5.3), median shot 68 → 8.2 s (7.8), full-screen cards 0 → 23% (19%), brightness 0.40 → 0.19 (0.19), saturation 0.19 → 0.33 (0.39), warmth −0.08 → −0.26 (−0.19), loudness −14.2 → −13.6 (−13.3); pauses unchanged (FX3's are kept as meaningful) | `docs/evidence/v1.8/phase2/T15/`, `tests/bangonpro/acceptance/run_t15.py` |
| T13 usage limits and interruption recovery | **PASS 3/3** (`4ada69d7e`, real FX3 material): with the provider out of usage and nothing else to turn to, a Director request changes nothing and the editor reads "Nothing was changed: … available again at HH:MM (in about 2 hours) … the request is kept"; after the reset the same request goes through the real Codex subscription (title once, undo exact); a production killed with SIGKILL during the Rough Cut resumes to an edit identical to an uninterrupted run. **Not testable live:** failover between two subscriptions, because only Codex is permitted (Claude Code, Grok and Antigravity are blocked for billing safety); the owner should decide | `docs/evidence/v1.8/phase2/T13/`, `tests/bangonpro/acceptance/run_t13.py` |
| T14 learning with a held-out production | **PASS 4/4** (`96f43e768`; podcast in three episodes, simulated editor holding shots ≥ 3.5 s on episodes 1–2): on held-out episode 3, shots under 3.5 s went 2 → 0 after the learned preference (found from 2 jobs, approved as version 1); no QC errors added, same turn openings (3/4), speech on speaker 88% → 83% (the cost of longer shots); rollback restores the pre-learning edit exactly | `docs/evidence/v1.8/phase2/T14/`, `tests/bangonpro/acceptance/run_t14.py` |
| T11 zero mandatory manual edits | **PASS** (4 productions: FX3 with Appendix A, FX3 cut all the silences, the podcast, FX3 in the Kallaway style): 0 QC blocks or errors, 0 failed agents, 0 brief instructions not on the timeline (Appendix A: 22 done, 13 for the editor's judgement). Needed: spoken lists become numbered steps (`a7d111696`) | `docs/evidence/v1.8/phase2/T11/`, `tests/bangonpro/acceptance/run_t11.py` |
| T6 live view (in-app) | **PASS 5/5 on `1.8.0-rc1` (`43b9d208b`)**: `seek_playhead`/`get_playhead` (`90->90`), `live_pause` halts within 1 step (`2->2`), step-by-step resume completes (`rev 0->4`) with `Follow agents` moving playhead (`240`), `undo` reverts exactly 1 step (`undo_depth 4->3`), `live_stop` stops cleanly (`running=False`) | `docs/evidence/v1.8/phase2/T6/result.md`, `tests/bangonpro/acceptance/run_t6_live_view.py` |
| T9 shortcuts & UI | **PASS (7/7 CTest green on Linux & macOS; verified visually on `1.8.0-rc1` screenshots)**: complete Master Prompt §5 Premiere shortcut preset + 5 Agent shortcuts with zero conflicts across all 3 presets, plain-English review/summary sanitization, clickable `Jump to` & `Fix` buttons, revision elapsed-timer reset | `src/bangonpro/tests/test_ai_assistant_dock.cpp`, `test_agent_control_centre.cpp`, `test_pro_workspace.cpp` |
| T12 unfamiliar footage | **PASS on unseen 4m 06s iPhone 4K30 HEVC `.MOV` (`Test video.MOV`, VFR, `-180°` rotation, stereo + 4-ch spatial audio)**: `T12-A` silence cut **PASS 9/9** (`3840×2160 @ 30/1`, `0.070 s` onset, `0` clipped words, `0.36 s` acoustic silence within 1-frame tolerance, `0` gaps, `V47/A47` identical, `0` empty splits, exact `6773` frames); `T12-B` full 14-agent production **PASS** (`draft_ready`, `0` failed agents, `0` QC blocks, `-14.0 LUFS` calibrated render loudness, 48 captions + `.srt` + `.otio`, 1 animated title, 19 punch-ins). Uncovered & fixed two real pacing edge cases (`_snap_cut_to_silence` acoustic cut guard + `0.32 s` inner-word split under `remove_all_silence`, regression-verified 9/9 PASS on FX3) | `docs/evidence/v1.8/phase2/T12/silence-cut/result.md`, `docs/evidence/v1.8/phase2/T12/full-production/result.md` |
| Phases 3–5 Skill Library | **PASS (56 validated skills across all 14 agents)**: audited 10 repos for GPL-3.0 & security (`docs/v1.8/SKILL_LIBRARY_RESEARCH.md`), built `department/skill_library.py` (4 skills × 14 agents), extended `SKILL_TOOLS` to 10 compound tools, added applicability-filtered contextual retrieval wired into Director | `tests/bangonpro/test_v18_skill_library.py` (14/14 pass) |

T1 passes in the headless department pipeline. It still has to be confirmed **in the running app**
(the live bridge applies the same batches); that needs a built binary — see "Open items".

## The 12 reported defects

| # | Defect | Outcome so far |
|---|---|---|
| 1 | 25 fps / 1080p profiles; cuts written unconverted into a 59.94 project | **Fixed (Python, verified on FX3)**: sequences take the source's exact rational rate and size (`ProjectAnalysisState.conform_sequence_to_source`, called by Media Ingest, Ingest/Sync and the Rough Cut). **Fixed (C++, CI to verify)**: the live bridge converts stated frame ranges to the project's exact rate with timeline contiguity kept (`KdenliveTimelineBridge::toProjectTimebase`) and reports `60000/1001` and the real frame size instead of `60/1` and 1920x1080. |
| 2 | Silence left in; empty cuts; A/V lists differ; micro-clips | **Fixed for T1**: "cut all the silences" switches the pause policy to remove (0.1 s padding); head and tail trimmed to the first/last word's measured sound; pauses found between acoustically refined word edges; consecutive same-camera shots with nothing removed are one clip. QC now flags `EMPTY_EDIT_POINT`, `ACCIDENTAL_GAP`, dead air and multi-point `AV_DESYNC` on the emitted timeline. Edit-layer replays that split picture from sound (the 14 vs 12 clip draft) are not yet prevented at the tool level (Phase 2: linked edits). |
| 3 | Accept & apply fails on `export_sequence`; rollback fails | **Fixed and verified in the app** (`8064754fe`: 57/57 steps applied, Undo exact): export steps are left out of the approved selection; a rollback undoes every step even when one fails. Still to do: the forced mid-batch failure test from T4. |
| 4 | QC passes broken edits | **Fixed (Python)**: QC always runs when there is footage; new timeline checks (dead air, opening dead air, accidental gaps, empty edit points, A/V sync sampled per shot, frame rate vs source, planned vs actual length, caption drift, dialogue loudness via EBU R128); any critical defect sets the job to `completed_with_errors`, which the app shows as "Editing finished with problems", with the defects listed (`qc_blocked`). |
| 5 | Revisions limited to 8 fixed phrasings | Open (Phase 2) |
| 6 | Brief chopped up / declined | Open (Phase 2) |
| 7 | AI status contradictory; runs anyway | Open (Phase 2) |
| 8 | Missing editing tools | Open (Phases 3–6) |
| 9 | Two AI panels | Open (Phase 8) |
| 10 | Wrong profile picked | **Fixed for the AI panel (CI and in-app to verify)**: its default is now "Automatic (from the footage)", the department's rule shared in `pipeline.automatic_profile_id` (one camera: YouTube talking head, two: interview, more: podcast multicam); "YouTube talking head" is listed. The project *format* (size and rate) is switched by the bridge (in-app verified on `8064754fe`). |
| 11 | Jargon / raw markdown / cut-off text | Open (Phase 8) |
| 12 | Wrong target sequence; stale progress | **Target sequence fixed and verified in the app** (`8064754fe`): an agent's cut on an empty project fills the current sequence instead of opening an empty "AI Sequence". Stale progress: open (Phase 8). |

## QC policy decisions (review these)

- **What blocks "complete"** (`draft_qc.BLOCKING_CODES`): the master specification's QC errors — frame rate
  not the source's, picture gaps, accidental gaps, empty edit points, A/V desync, planned vs actual length,
  dead air (opening and residual), caption drift, captions after the programme, loudness missed. Older error
  codes (for example `FLASH_SHOT`) keep their severity and stay in the review list, as before V1.8; the
  correction loop (Phase 2) should fix them before they are promoted to blocking.
- **Dead air** blocks only when the job asked to remove silence (a first cut that keeps the conversation
  natural reports it as a warning). A pause the pacing plan kept on purpose (after a question, before a
  punchline, or compressed to the format's natural pause length) is reported as `DELIBERATE_PAUSE` only
  while it plays no longer than planned (+0.15 s measurement slack); under "cut all the silences" nothing
  is protected.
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
7. **Caption timing (T1.7)**: re-run at checkpoint 2, per cue: 10 of 16 matched cues within ±2 frames,
   5 start 2–5 frames (40–80 ms) before the word, 1 is 18 frames late, 1 unmatched (the retake). The
   18-frame cue ("you can explain…", source 76.0 s) is a word boundary inside continuous speech: the sound
   runs unbroken through "formats, you can", so energy cannot place it, and the two Whisper passes disagree
   (pipeline "you" at 76.29 s lasting 20 ms; harness "you" at 75.98 s).
   **Forced alignment tried and not adopted** (owner approved the download): wav2vec2-base-960h (ONNX,
   Xenova export pinned at `a19f851b3d42`, SHA-256 checked, 378 MB, in the local model cache) with a numpy
   CTC Viterbi aligner. Against the harness's independent starts, Whisper + acoustic refinement puts 86% of
   word starts within 2 frames; the aligned starts only 25% (median 5.4 frames late). CTC letter spikes fall
   40–340 ms after the sound onset and the lag varies, so a constant correction does not fix it. The code is
   on the local branch `experiment/ctc-word-align` (not pushed, not wired in, no catalogue entry, so the app
   never offers a model that does nothing).
   **What T1.7 really needs**: a ground-truth reference for word boundaries inside continuous speech. The
   harness's own word starts come from Whisper too, so for the failing cue it cannot say which side is
   right. Next: a test clip with known word timings (synthesised speech with recorded boundaries), and
   T1.7 judged against it; the FX3 cue list stays as a report.
8. **Phase 2** onwards: unify the Director around `mcp/execution.py`; replace the 8-pattern gate.

## Checkpoint 2

- **CI on checkpoint 1** (`bc5cf98e5`): the Linux C++ build and CTest pass (the bridge changes compile).
  Python suite: 1 failure, `test_v14_agents_mcp.py::test_stdio_protocol_conventions` (KeyError 'result'
  on initialize, Linux only, passes on macOS). The test now prints the line it received instead of the
  initialize reply, so the next Linux run names the cause. The long-form journey ended `completed_with_errors`.
- **WIP commit `f5950ee42`** broke 8 tests on CI (pushed without the full suite): partial execution of
  revisions, and `link_ops` mirroring a camera switch onto the dialogue with a duplicate split id. Both
  are fixed here (below).
- **Linked edits** (defect 2): `draft_qc.link_ops` mirrors trims/moves/splits/deletes onto a clip's own
  sound or picture (same source, same span) in `Workspace.apply`; `params.unlinked: true` keeps a J/L cut.
  On a multi-camera project, picture-only agents (`multicam_director`, `colourist`, `vfx`) are never
  mirrored onto the dialogue; a mirrored split gets its own new clip id.
- **Revisions** (defect 5, Phase 2 start): `revisions.py` checks every clause; deterministic fast paths
  for "cut all the silences", "remove the dead air", "make it tighter/punchier" (whole or a selected part),
  "make N vertical shorts". **An instruction with any part the rules do not understand is not partly
  executed**: the whole instruction goes to the Director (`mcp/__main__.reasoning_fallback`, the MCP
  execution cycle with the authorised reasoning provider; a validated learned skill first). The CLI
  `revise` and `instruct` already route there; `test_unknown_part_defers_the_entire_instruction` holds the rule.
- **Long-form journey (macOS) fixes**, found by tracing each `qc_blocked` defect to its cause:
  - *Residual dead air 1.2–1.3 s at turn changes*: Whisper emits a "-" token over the silence after a
    cut-off question ("And how do you -"), which held the pause open by ~0.5 s before the planned 0.7 s
    turn pause. Tokens with no letters or digits are not speech (`editorial_text.is_speech_token`):
    `refined_words` collapses them onto the word they touch (same speaker first), and the cut-safety
    checks (`CUT_INSIDE_WORD`, words lost) ignore them. Pause candidates come from acoustic word gaps for
    every policy. The same 13 gaps were left by the v1.7 baseline on macOS (`78f4f7133`, run today:
    "dead air left in 13 places"), so this is a pre-existing bug that V1.8 QC now blocks on.
  - *Pause misclassified*: gap edges are acoustic, segment edges are ASR (early starts, late ends); the
    50 ms edge match skipped the bounding segment and called a pause inside one host turn a turn change to
    the guest. `SegmentIndex.neighbours` now takes the segment that started before the gap and the one
    that ends after it; a gap inside one segment is a beat or dead air.
  - *Caption drift +0.17 s after camera switches*: a word that starts just before a camera change was
    clamped to the shot's first frame although its sound plays through the cut. `edited_words` maps the
    start through the preceding shot when the two are continuous in source and timeline.
  - *Overlapping caption cues*: in crosstalk Whisper gives a line's words zero length, packing a cue into
    ~0.1 s; the cue builder then stretched it to a 0.2 s minimum over the next cue. Cues never overlap now;
    the minimum duration gives way first.
  - *Memory*: "RSS grew by more than 512 MB across a revision" also fails on the v1.7 baseline on macOS;
    not investigated yet (CI on Linux grows ~10 MB).
  - Scripted reflective pauses still score 0.5 s kept against 0.7 s in the runner's report on macOS (not a
    failure condition): the macOS TTS fill stops ~0.35 s before the scripted speech end, so the 0.85 s the
    pacing keeps only partly overlaps the scripted window.
  - The runner now prints the job's `qc_blocked` codes in its failure lines and diagnostics.
- **Director (T3 start)**, from the first free-form request on FX3 (evidence: `docs/evidence/v1.8/phase2/T3/`):
  - *Autonomy*: the planner chooses the reading an experienced editor would most likely mean, carries it out
    and states the alternative in its understanding (shown to the editor in `last_revision.understanding`);
    it asks only when no reading is safe, and a question reaches the editor verbatim.
  - *No false success*: a planned edit that fails makes the task `needs_attention` (`STEP_FAILED`), goes back
    to the planner as feedback, and is never learned. Before this, a failed move whose checks held anyway
    was reported "verified" with 0 edits.
  - *New tool* `bop_move_range` (ripple move of a section on every track, `draft_qc.move_range_ops`) and
    *new check* `words_at` (what is heard over a timeline range); every check must prove the change.
  - Open: the Director does not yet tidy lead-ins a move leaves behind ("Let me say that again…").
  - *Clipped words* (from "end the video on the line about the gap", which cut through "gap."): QC reports
    `CLIPPED_WORD` for any dialogue cut inside a word's measured sound (programme start and end included),
    and `bop_remove_range` / `bop_move_range` move an edge out of a word to its nearer edge. The T5 "clean"
    fixture now starts and ends 0.6 s clear of its words (its tone never stops, so its old edges were inside
    the sound of the first and last word).
- **Linux-only stdio failure, diagnosed and fixed**: the new failure message showed the server answering
  `initialize` with a parse error. Since checkpoint 1 the server runs ffmpeg (loudness), and ffmpeg reads
  standard input: it inherited the protocol pipe and swallowed the client's first message. `mcp serve` now
  keeps the protocol stream on a private descriptor and gives children `/dev/null`
  (`test_media_tools_cannot_read_the_clients_messages`; without the fix a child `cat` reads the whole
  `initialize`). The loudness call also passes `-nostdin`. CI on `7c51c1410`: C++ build and CTest pass,
  long-form journey passes on Linux, this was the only failing test.
- **Test isolation (found at this checkpoint)**: the suite read the developer's real
  `~/.config/bangonpro`. With Codex authorised on the test Mac, every brief the rules could not settle went
  to the real subscription: 389 calls, about 1.19 million tokens over one day of local test runs
  (`reasoning_ledger.jsonl`), and the answers made results vary (the brief "Legacy" came back as a profile
  name and failed `test_project_isolation_in_jobs_history_and_queue`). `tests/bangonpro/conftest.py` now
  points `BANGONPRO_CONFIG_DIR` and `BANGONPRO_PREFS_DIR` at temp folders for the whole session. CI never
  showed it (no provider installed).
- **Verification at this checkpoint (macOS, bundled Python)**: full suite (see the commit); FX3 T1 PASS
  (unchanged figures); FX3 T1b fails only T1.7 (unchanged, diagnosed above); long-form journey PASS.
- **In-app test of the AI Assistant (T4 start)**: the CI-built app (DMG from `c9690d200`, SHA-256 checked) driven by
  its own acceptance runner (`BANGONPRO_AUTOTEST`: import the FX3 clip, "cut all the silences", Generate, Accept &
  apply, Undo), with an isolated home so it never touches the owner's settings or provider sign-ins:
  1. *The panel did not understand the request*: "Could not map 'cut all the silences'…" — the panel's parser
     (`ai_engine/intent.py`) only matched the singular "silence". Fixed (plural and quantified phrasings, "get rid of
     the dead air", "jump cut it"); `test_ai_assistant_understands_cut_all_the_silences`.
  2. *The panel cut on loudness alone*: it never named a speech model, so it ran voice-activity detection only and
     clipped 9 words on FX3. It now picks an installed local Whisper model as the department does
     (`pipeline.run_production_pipeline`); headless, the panel's engine then passes every T1 check on FX3
     (`test_ai_assistant_uses_an_installed_speech_model`).
  3. *Accept & apply failed in the real app* (the owner's original report reproduced): the proposal (58 steps:
     import, sequence, tracks, 18 clips, markers) came back `execution_failed`, timeline unchanged. The project
     stayed at Kdenlive's default HD 1080p 25 fps (the "switch to the clip's 4K 59.94 profile?" banner is not
     answered by anything). The engine's reason was only in the scrolling activity log, so the cause is not yet
     identified. Every approval now writes `apply_result.json` beside its proposal (status, error, each step's
     result) and the panel says "Not applied - the timeline is unchanged. Step '…' failed: …".
     **Cause found with that build** (`62899de0b`): 57 of 58 steps applied, then the planner's `export_sequence`
     failed ("requires params.output_path") and the whole batch rolled back - the owner's original defect 3.
     Checkpoint 1 had removed export steps only from the batch the panel *emits*, but the integration applies the
     stored proposal by the *selected operation ids*, which still held the export. The panel now leaves export
     steps out of the approved selection itself (C++ test `testAcceptLeavesExportOutOfTheApprovedSelection`).
     The rollback reported "one or more Kdenlive rollback undo lambdas returned false": the bridge chained undo
     functions as `v && prevUndo()`, so the first one to fail stopped the chain and every earlier step stayed
     applied (a partial rollback). Here the false came from a second marker on the same frame (addMarker edits
     in place; its undo then deleted a marker already gone). Every step is now undone regardless, and an edited
     marker is restored instead of deleted (`KdenliveTimelineBridge::composeUndoRedo`, `handleAddMarker`).
     **Profile and target sequence** (after the in-app run on `b406d9fb7` showed the cut on four extra tracks of
     "Sequence 1", an empty "AI Sequence" opened, and the project at HD 1080p 25 fps): a new backend hook,
     `ITimelineBackend::prepareBatch`, runs once before a real batch (never a dry run, and only after the
     freshness check). The live bridge uses it when the batch creates a sequence and the current one is empty:
     the project switches to the installed profile with the requested size and exact rate (the same steps as
     Kdenlive's "Switch to clip profile", through public calls), it waits for the reloaded bin clips, and the batch
     fills the current sequence (`create_sequence` adopts it, `create_track` reuses its empty tracks). A rolled-back
     batch switches the profile back; an undone batch keeps the footage's format on the then-empty project. With
     an edit already on the timeline nothing changes. Engine test `testPrepareBatchRunsBeforeRealBatchesOnly`;
     the bridge is verified in the app.
  4. Seen in passing: the show profile defaults to "Podcast multicam" for a single-camera talking head (defect 10).
- **Words heard in silence** (macOS CI long-form journey, Whisper tiny): tiny wrote "about." over the pause after a
  cut-off question, a lettered word the punctuation rule could not catch, so a 1.3 s pause stayed. A word with no
  sustained sound anywhere around it is not speech: `refined_words` collapses it like a punctuation token, and the
  cut-safety checks use `audible_words` (when a recording has almost no detectable sound the words are left alone).
  Reproduced locally with only the tiny model installed: the journey now passes. On the macOS runner a second
  form remained: the fake word began exactly where the previous word's sound ended, so the tail of real sound
  in its first frames hid it. Words whose only sound is the previous word's tail (under 20% of the span, nothing
  just after) are found before refining, and no longer cap their neighbour's end. The memory check ("RSS grew by
  more than 512 MB across a revision") failed once locally, as it does on the v1.7 baseline; it passes on Linux CI.
- **In-app run on `8064754fe` passes** (see the T4 row). Two defects found on its screenshot, fixed after it:
  1. *Markers at footage times*: the transcription agent runs before the cut, so its 31 markers (setup delay,
     sections, diarisation reviews) were at footage times; on the 62 s cut the last sat at 88 s. Its markers now say
     `timebase: master`, and every output (the batches the app applies, the engine's project, the department draft)
     places them on the edit with the rough cut's own mapping (`ai_engine/marker_timebase.py`). Section markers are
     dropped (the rough cut places its own copy); review markers on removed speech are dropped; setup and take
     markers whose moment was cut sit at the edit point that replaced it. The agents' records stay in footage time,
     so a re-run of the cut never maps a marker twice. Tests `test_footage_time_markers_are_placed_on_the_edit`,
     `test_transcription_markers_are_marked_as_footage_time`. Not covered: an agent edit made after the cut
     (MCP remove/move range) does not move these markers.
     Also: 30 of those markers were "Review Diarisation: cam_wide", a low *speaker attribution* score on a
     recording with one speaker. With one speaker there is nothing to attribute, so no such marker is made
     (overlap markers still are; the segment's low-confidence flag itself is unchanged).
  2. *Stale "Switch to clip profile?" question*: Kdenlive's Bin kept asking after the AI had switched the format;
     clicking Switch would have reloaded the project. The bridge's format switch now hides it
     (`Bin::hideMessage`, a small addition to Kdenlive's Bin).
- **macOS CI** (`build-macos-arm64.yml`) has failed on every commit of this branch in its Python QA step: first
  RESIDUAL_DEAD_AIR in the long-form journey (fixed by the words-heard-in-silence work), now the journey's revision
  step (see the long-form row). The DMG is still built and uploaded, which is how the in-app runs get their app.
- **Checkpoint 3 (1 December, T2 and T3)**. What T2 and T3 on FX3 exposed, and what changed:
  1. *False success*: the brief coverage said "Add a title card", "Add topic cards" and "Add motion graphics and callouts"
     were handled while the timeline had none. Each instruction (whole sentences and bullets; capitalised headings are
     context) is now done only when the emitted timeline shows it, with timecodes (`department/coverage_ledger.py`).
  2. *One Director*: after an autonomous production, every creative instruction the timeline does not show yet goes
     verbatim to the Director with the whole brief (`ProductionJob._director_pass`); new tools `bop_add_graphic`
     (animated title card, section heading, callout, stat card, numbered list from the Graphics templates; no template
     placeholders) and `bop_punch_in`. The VFX agent covers alternate jump cuts with a 1.1x punch-in when asked.
  3. *Audio*: the Audio Engineer measures the assembled dialogue through its chain and trims after the normaliser
     (FX3: −15.3 → −14.0 LUFS; −14.1 on a melt render).
  4. *Retakes*: obvious retakes (≥6 words, ≥70% in-order match with the sentence said again after a pause) are removed
     when the brief or "make it tighter" asks; FX3's flubbed opening is. Words the recogniser was under 50% sure of get
     "Check word" markers.
  5. *Revisions*: a rule revision that changes nothing and was asked for a relative change (tighter, punchier...) goes
     to the Director, fenced to a timeline selection by temporary locks; a Director request is undone as one step; kept
     shots no longer lose a frame per revision at 60000/1001; cut, move and punch-in edges go to the quietest moment
     beside a word; "make three vertical shorts" works on any draft.
  6. *Test isolation*: acceptance runs learn into their own store. Earlier runs this session wrote three candidate
     skills into the owner's store (origin jobs `t1`, `t1-base`); the owner's own validated skill "cut all the silences"
     (from the 30 November app run) replays one fixed cut and should be retired by the owner (it cut through "where" on
     a draft that needed no change; the rules now answer that request first).
  7. *Not verified yet*: none of this in the running app (the next CI DMG); the macOS CI long-form revision failure
     (the next run names the agent). T2.6: the owner chose "every jump cut covered, at least 2 punch-ins".
- **Release risk found**: a full 4K render of the 47 s T2 draft peaked at 3.6 GB (the 66 s cut without graphics at 2.6 GB);
  memory grows with programme length and graphics. A long 4K export must be measured before release.
- **Next**: find the agent that fails in the macOS CI revision; the full T3 request set on FX3, judged independently; caption alignment (T1.7, needs an aligner
  model); rollback (T4); the Linux-only stdio test (read its new failure message on CI).
- **Checkpoint 4 (2 December, T8 on the owner's podcast)**. Two cameras, four people, and one sound mix on both cameras.
  What it exposed, and what changed:
  1. *Shared sound*: the transcription tells speakers apart by microphone loudness, so one mix gave one speaker and every
     cut went to camera 1 plus timed cutaways. The product now measures whether the cameras carry one mix: the spread of
     the level difference between cameras, 0.00 dB here, while separate microphones swing by several dB. When they do,
     it finds speakers from voices and faces. The voice side is WeSpeaker ResNet34 embeddings with spectral clustering
     (an eigengap picks the number of voices; long shows are clustered on a 2,000-window sample). The face side is YuNet
     faces followed as seats; still faces (the TV poster) are left out, and each voice goes to the mouth that moves while
     it talks, closer angles before a wide. The transcript is relabelled word by word and `active_speakers.json` says who
     is who. Both models are in the Model Manager catalogue with SHA-256 and licences (MIT; CC BY 4.0 weights).
  2. *Roles*: ingest gave every unnamed camera the role "wide". Roles now come from the faces each camera frames.
     Without a real wide, crosstalk and quick exchanges follow whoever has the floor.
  3. *Cut rules*: a cutaway never covers the first moments of someone starting to talk. A jump-cut cover changes angle
     exactly at the splice (it used to straddle it, moving the jump into the cover). The dialogue stays on one source
     when the cameras share sound (two words were clipped at audio switches).
  4. *Dead air*: Whisper stretched "the" over a 1.15 s hesitation, so no pause cut could reach it. A word now never holds
     0.6 s of silence; the leftover sound goes to the neighbouring word it touches.
  5. *Revisions*: "more reaction shots" read the raw profile key, which could have made fewer, and it only changed which
     angle a cutaway used. It now also shortens the longest shot and the cutaway interval. The quality loop no longer
     undoes a cutting rhythm the editor asked for (it had raised the minimum shot twice).
  6. *transcript.json* was not written when the transcript came from the cache; it is now rebuilt every run.
  7. *Not verified yet*: none of this in the running app; no hour-long multicam show has been run.
- **Checkpoint 5 (2 December, T15 against the owner's reference)**. The two references the owner gave (the "Kallaway
  reference" and the one sent with the podcast) are the same video. What T15 exposed, and what changed:
  1. *The style learner measured the wrong frames*. It compared 18 frames from the first three minutes, about 10 s
     apart. Hard cuts read as 85% dissolves, card text as centred captions, and content changes as punch-ins. Fades
     were judged 10 s apart, and the grade aimed at an average that included blue cards. Each is now measured where it
     happens: transitions and punch-ins at the cuts (net of motion), captions on presenter frames, fades at the ends,
     frames spread over the whole video, and the grade from presenter frames.
  2. *Cards*: a style whose reference cuts to full-screen graphics now gets full-screen cards (the same share of the
     programme, as long as its typical shot, on sentence starts).
  3. *Profiles on external drives*: macOS `._` resource forks beside a learned style stopped a job loading it. Profile
     scans now skip them, and a style can be named with a hyphen or an underscore.
  4. *Render stall (MLT)*: on the FX3 draft, melt froze for good at the same frame whenever an output size was asked
     for (even the project's own 3840x2160); without a size it renders. The product's master export sets no size, but
     review proxies do. Every melt render now has a watchdog: no progress for 120 s stops it with the frame it stuck at,
     instead of hanging the export. Root cause in MLT not found yet.
  5. *Loudness gap (fixed)*: both T15 renders and T10's master came out 0.7–1.3 dB under the Audio Engineer's target
     (T10's master: −14.7 against −14). The chain ends in MLT's `dynamic_loudness`, which the engineer measured through
     an ffmpeg stand-in (`loudnorm`) that behaves differently. The emitted draft's sound is now rendered through MLT
     (audio only), the trim is corrected by the difference, and QC's stand-in is calibrated by it. FX3: default
     −14.3 → −14.0, styled −14.2 → −13.3 (`job.json` → `render_loudness`). Open item 5 is done.
  6. *Environment*: the Mac's internal disk is at 99% (5.5 GB free; Adobe's cache alone is 46 GB). A one-piece 4K render
     was killed half way. The owner should free space before long renders.
  7. *CI*: macOS long-form revision is blocked by QC: RESIDUAL_DEAD_AIR after "Tighten the opening but keep the natural
     conversation" (the journey now names the agent and, next run, the timecode). Not reproduced locally. Linux QA was
     cancelled twice at its 30-minute limit when apt took 26 minutes; the 60-minute limit is changed in the working copy but
     cannot be pushed until the GitHub login has the `workflow` permission.
- **Checkpoint 6 (2 December, CI and T13)**.
  1. *macOS CI*: the long-form revision was blocked for three 1.20 s pauses at 120.8, 159.7 and 237.0 s. They lie outside
     the revised range ("tighten the opening"), where the previous edit is kept, but QC judged them against the tightened
     plan. Pauses outside a revision's range or inside a lock are now the previous edit's (reported as information);
     inside the range dead air is still an error (`e7c45bdda`).
  2. *Linux CI*: Kdenlive's own `modeltest` timed out at 120 s once (C++, untouched by V1.8; it passed before). Watch
     for it again.
  3. *Moved jobs*: a copied or moved job wrote its revisions into the folder it came from (states remembered their
     folder). Fixed (`a64ec9641`).
  4. *T13*: passes 3/3 (see the gate table). The blocked-reasoning answer now speaks plainly in local time.
  5. *Owner decision needed*: the brief says to keep Claude Code, Codex, Grok and Antigravity failover, but three of
     the four are blocked in `mcp/subscriptions.py` (no check rules out paid-credit fallback). Unblocking any is the
     owner's call.

- **Checkpoint 7 (2 December, T11)**. T11 passes. Two product changes: spoken lists ("Sets, multiple cameras, formats")
  become numbered-list cards when the brief asks for numbered steps, and the ledger leaves the instruction to the
  editor when nothing is said as a list. Codex is now parked until the earliest reset of a full usage window: on the
  owner's Mac a check at 00:32 parked it until the next day though it worked again by 11:00 (usage is re-checked before
  every call, so the earlier time costs at most one extra check).

- **Checkpoint 8 (2 December, MLT resize stall fix, Build ID, Phase 10 docs & CTest fixes)**.
  1. *MLT resize stall fix (§5.5)*: `project_builder.render_kdenlive_project_with_melt()` strips consumer resize props
     (`width=`, `height=`, `s=WxH`) before invoking `melt` and post-scales cleanly via `ffmpeg` (`-c:a copy`), avoiding
     MLT 7's swscale stall on 4K60 `qtblend`/`kdenlivetitle` timelines. Verified on real 4K60 FX3 T2 draft (`1280×720 @ 60000/1001`,
     AAC audio intact, 117.0 s, zero stall) + 4 unit tests in `tests/bangonpro/test_v18_render_stability.py`.
  2. *Build ID in app (Phase 10)*: `CMakeLists.txt` embeds `BANGONPRO_BUILD_ID` (`git rev-parse --short HEAD`), shown in
     **About Bang On Pro** (`1.8.0-rc1 (build <sha>)` in `BangOnProWorkspace.cpp` and `src/main.cpp`).
  3. *Phase 10 release artefacts*: generated `docs/v1.8/SKILL_INVENTORY.md` (56 skills × 14 agents), wrote
     `docs/v1.8/LICENCE_REGISTER.md` and `docs/v1.8/RELEASE_NOTES_v1.8_RC.md`, and added the T6 in-app harness
     (`tests/bangonpro/acceptance/run_t6_live_view.py`) and 4K60 peak-memory benchmark (`tests/bangonpro/acceptance/bench_4k_memory.py`).
  4. *CI CTest fixes from `1192deb5f`*: fixed macOS 104-byte Unix socket path + same-thread IPC event-loop spin in
     `testLiveViewRpcAndPerStepUndo()`, and updated `pollsJobFileAndEmitsFinishedWithSummary()` to assert Defect #11's
     stripped plain-language summary (`Production summary` without raw `# ` markdown).
  5. *4K60 peak-memory scaling (§5.5 PASS)*: verified on real 4K60 FX3 T2 timelines (`docs/evidence/v1.8/phase10/4k-memory/result.md`):
     `1×` (46.61 s, 371.8 MB) peaked at `3354.0 MB` (98.6 s); `3×` (139.84 s, 1127.7 MB) peaked at `3416.8 MB` (273.9 s) —
     a **`1.02×` RSS ratio across `3×` duration**, confirming O(1) bounded MLT working-set memory (no leak). Setting
     `real_time=-1 buffer=8` cuts baseline RSS by a further `544.5 MB` (`2809.5 MB`).
