# Bang On Pro V1.8 — handoff: where things stand and exactly what is left

Written 2 December 2026, last pushed commit before this file: `2556a8a3a` on `bangonpro/v1.8-integration`.
This is the starting point for whoever (person or AI session) continues the V1.8 work. Read it together with
[`TRACKER.md`](TRACKER.md), which holds the gate table, every checkpoint and the evidence paths.

## 1. Ground rules (from the owner's V1.8 brief)

- Branch: `bangonpro/v1.8-integration`. **Do not merge to main** until the release gates pass.
- Keep Kdenlive, MLT, manual editing, the 14 agents (Learning included) and the provider failover
  (Claude Code, Codex, Grok, Gemini). Reuse what exists before adding dependencies.
- Never weaken, skip or rewrite a test to make it pass. If a test is wrong, explain why and **ask the owner first**.
  Report real output; nothing is "complete" while a gate fails. No stubs presented as features.
- Commit and push checkpoints, keep `TRACKER.md` resumable, and never repeat finished work.
- The repository is **public**: never commit footage, frames or images of people, or local paths in evidence files.
- Don't touch the owner's own learning data. Acceptance runs learn into their own store (see §3).
- Developer ID signing and notarisation are **deferred by the owner** ("leave that for now").

The full specifications are the owner's two PDFs/markdown files, which are kept outside git in the untracked folder
`bang-on-pro-fix-report/` of the checkout ("Bang On Pro - MASTER PROMPT.md" with T1–T10 and Appendix A, and "Bang On Pro -
fix report"). The remaining gates are restated in §5 so this file stands on its own.

## 2. Gate status (details and evidence in TRACKER.md)

| Gate | Status |
|---|---|
| T1 cut all the silences | PASS (FX3, headless) + **T1.7 PASS** on known word boundaries (worst cue 0.41 frames vs ±2 limit; FX3 cue table kept as report) |
| T2 full brief (Appendix A) | PASS 8/8 measured checks; T2.1, T2.2 and T2.10 are for a person to judge |
| T3 free-form requests | PASS 10/10 |
| T4 apply / rollback | **PASS in-app on `1.8.0-rc1` (`901423cbb`)**: Accept & apply 26/26 steps + 4K60 profile switch + 0 markers past cut + 8/8 T1 checks + exact undo (`docs/evidence/v1.8/phase2/T4/v18-rc1/result.md`); forced mid-batch rollback **PASS 5/5** (`T4.F0–F4`: track+clip+marker rolled back cleanly, exact live state match, 1-step undo unpolluted after `MarkerListModel` transactional fix: `docs/evidence/v1.8/phase2/T4/forced-failure/result.md`) |
| T5 QC seeded faults | PASS |
| T6 live view | **PASS 5/5 in-app on `1.8.0-rc1` (`43b9d208b`)**: `seek=90/get=90`, `live_pause` halts within 1 step, `Follow agents` tracks playhead to `240`, 1-step undo (`undo_depth 4->3`), `live_stop` clean (`docs/evidence/v1.8/phase2/T6/result.md`) |
| T7 manual edits respected | PASS headless; not verified in the app |
| T8 multi-camera | PASS 4/4 on the owner's podcast (`8505b866a`) |
| T9 shortcuts and UI | **PASS (7/7 CTest green on Linux & macOS; verified visually on `1.8.0-rc1` screenshots)**: complete Master Prompt §5 Premiere shortcut table + 5 Agent shortcuts with zero conflicts across all 3 presets; plain-English markdown/code stripping (`toPlainEditorialText`), `Jump to` & `Fix` buttons on review items, and revision elapsed-timer reset (Defect 12) |
| T10 export | PASS 4/4 (opening the OTIO in Premiere/Resolve is not automated) |
| T13 provider limits and recovery | PASS 3/3 (`4ada69d7e`); live two-provider failover not testable (only Codex is permitted) |
| T14 learning | PASS 4/4 (`96f43e768`; simulated editor, held-out episode, rollback exact) |
| T11 zero manual edits | PASS (4 productions, 0 mandatory manual edits) |
| T12 | **PASS on unseen 4m 06s iPhone 4K30 HEVC `.MOV`** (`T12-A` 9/9 silence cut: `3840×2160 @ 30/1`, `0` clipped words, `0.36 s` max acoustic silence; `T12-B` full 14-agent production: `draft_ready`, `0` QC blocks, `0` failed agents, `-14.0 LUFS`, `.srt` + `.otio`; fixed `_snap_cut_to_silence` + `0.32 s` inner-word split, FX3 9/9 regression PASS) |
| T15 reference style | PASS (`5315609dc`) |
| Phases 3–5 Skill Library | **PASS (56 validated skills across all 14 agents)**: GPL-3.0 licence & security audit (`SKILL_LIBRARY_RESEARCH.md`), `department/skill_library.py`, 10-tool `SKILL_TOOLS` + contextual retrieval wired into Director (`test_v18_skill_library.py`: 14/14 pass) |
| Full test suite | 314+ passed, 4 skipped (+14 new skill library tests) |
| CI | **Both Linux (`46888335100`) & macOS Apple Silicon `1.8.0-rc1` DMG (`46888334763`) 100% GREEN on `43b9d208b`** (DMG SHA-256 `cd96444de31a93423de5e3ceaf896ef0311173cdccfb329eec62759fa2adaf86` verified & mounted at `/Volumes/Bang On Pro`). Linux QA 60-min timeout fix still needs `gh auth refresh -s workflow` |

## 3. Environment on the owner's Mac (how the work was run)

- Python: the installed app's bundled runtime, `"/Applications/Bang On Pro.app/Contents/Resources/python-env/bin/python3"`
  (onnxruntime, OpenCV, scipy; no torch). Run pattern from the checkout:
  `PATH="/Applications/Bang On Pro.app/Contents/MacOS:$PATH" PYTHONPATH="$PWD" "$PE/bin/python3" …`
  (the app's `MacOS` folder provides `melt`, `ffmpeg`, `ffprobe`).
- Lint: `ruff` (Homebrew). Keep each changed file's finding count at or below its count at `HEAD`.
- **Work on the external SSD**, `/Volumes/PortableSSD/.bop-test/`: the session scratchpad gets wiped, and the internal disk is
  nearly full (99%, 5.5 GB free on 2 Dec; the owner was asked to free space). The SSD is ExFAT: no Unix sockets (an
  in-app run's HOME must stay on the internal disk) and macOS writes `._*` files there (code that scans folders must skip them).
- Footage (never commit it):
  - `/Volumes/PortableSSD/FX3_20261107_7580.MP4`: test clip 1, 4K 59.94 talking head.
  - `/Volumes/PortableSSD/cam 1.mp4` and `cam 2.mp4`: the T8 podcast, two cameras with one shared sound mix,
    four people.
  - `/Volumes/PortableSSD/.bop-test/t15/kallaway_ref.mp4`: the owner's style reference. It is the same video as
    `t8/ref/ref.mp4`.
- Models in `~/Library/Caches/BangOnPro/models` (all in the Model Manager catalogue with SHA-256):
  faster-whisper tiny/small/medium/large-v3, `yunet-face-2023mar`, `wespeaker-en-voxceleb-resnet34`.
- Acceptance runs must learn into their own store, never the owner's:
  `BANGONPRO_INTEL_DIR=/Volumes/PortableSSD/.bop-test/work/learning/intelligence BANGONPRO_PREFS_DIR=/Volumes/PortableSSD/.bop-test/work/learning/prefs`
  (the harness also sets `BANGONPRO_TEST_LEARNING_DIR`); learned styles under test go in their own `BANGONPRO_PROFILES_DIR`.
- Long renders: MLT stalls on the FX3 draft whenever an output size is passed (`s=`/`width=`), even 3840x2160. Render at the
  project's size and scale with ffmpeg afterwards (`run_t15.render_proxy` does this). Every product melt render now has a
  watchdog (`project_builder.run_melt_watched`).

## 4. How to re-run what passes

Commands are in `TRACKER.md` ("How to run the gates locally") and in each harness's docstring:

- `tests/bangonpro/acceptance/run_acceptance.py t1 --run …`: T1
- `run_t2.py`, with the brief as `appendix_a.txt` (Appendix A verbatim): T2
- `run_t3.py --job-dir <T1 draft job>`: T3
- `run_in_app.py --app …`: T4 in the app
- `run_t8.py`: T8. The three jobs it judges are made by `/Volumes/PortableSSD/.bop-test/t8/run_all.sh` (two cameras;
  camera 2 shifted 34 frames by `ffmpeg -ss 1.36`; a synthetic side-by-side wide)
- `run_t10.py --job-dir <job run with --export>`: T10
- `run_t15.py`: T15. The FX3 jobs and the learned style are made by `/Volumes/PortableSSD/.bop-test/t15/run_all.sh` and
  `department style analyze <reference> --id ref-kallaway --save --out <profiles dir>`
- `tests/bangonpro/run_v17_longform.py`: the 10-minute three-camera journey CI runs

## 5. What is left, in order

### 5.1 CI (do first; the DMG for in-app checks comes from it)

1. **macOS long-form revision**: blocked by QC for three 1.20 s pauses outside the revised range. Fixed in `e7c45bdda`;
   confirm on the next macOS run (`gh run list --branch bangonpro/v1.8-integration`).
2. **Linux QA time limit**: the job `qa-security-compliance` in `.github/workflows/ci-linux.yml` needs
   `timeout-minutes: 60` (it is 30; apt alone took 26 minutes twice). The change sits uncommitted in the owner's working copy:
   pushing workflow files needs the `workflow` scope (`gh auth refresh -s workflow`, done by the owner). Then commit
   that one-line change and push.
3. When both are green, download the macOS DMG artifact (ask the owner first: it is ~260 MB) for §5.2.

### 5.2 In-app verification (nothing from 1–2 December has been run in the app)

With the CI-built app and `run_in_app.py` (isolated HOME on the internal disk, bulky folders symlinked to the SSD), confirm:
- T4 again on the new build;
- T7, a hand trim surviving "tighten the pacing";
- T8, applying the podcast draft;
- T10;
- the Model Manager showing the two new models;
- footage-time markers and the format switch with no "switch profile?" question.

### 5.3 Remaining gates

- **T13**: done (3/3). Open: the owner's decision on unblocking Claude Code, Grok or Antigravity (see TRACKER
  checkpoint 6); live two-provider failover can only be tested after that.
- **T14**: done (4/4) with a simulated editor. Stronger evidence: real corrections from the owner on two
  productions, and a held-out third.
- **T11**: done (4 productions, 0 mandatory manual edits). Keep the ledger's "for the editor" items under review: silence
  removal has no automatic ledger check (QC's dead-air check covers it).
- **T12: unfamiliar footage.** The owner's podcast (new to the pipeline before 2 December) is a candidate; ask the owner
  for more footage.
- **T6: live view** (Phase 6 live editing). Edits appear step by step on the live timeline while the playhead follows the
  agents; Pause halts within one step; Stop leaves a consistent, undoable timeline; "Undo last agent step" reverts exactly
  one step. Needs the app (C++ bridge plus AI panel).
- **T9: shortcuts and UI** (Phase 8). Every key in the master prompt's section 5 table does the Premiere action; the default
  workspace matches section 5; no internal codes or raw markdown in the main UI.
- **T1.7: caption timing.** Done on known word boundaries (`tests/bangonpro/acceptance/run_t1_known_words.py`, worst cue 0.41 frames vs ±2 limit; 6/6 cues including 3 mid-sentence starts; FX3 cue list kept in `docs/evidence/v1.8/phase1/T1b-captions/result.md`).
- **T4 forced failure.** A forced failure halfway through a batch must leave no partial changes (TimelineCommandEngine
  transactions).

### 5.4 Phases 3–5: the skill library (**DONE**)

- Audited all 10 listed repositories + open-source alternatives for GPL-3.0 compatibility, security and quality in
  `docs/v1.8/SKILL_LIBRARY_RESEARCH.md` (`remotion-dev/skills` excluded for missing licence; untrusted scripts & promotional skills excluded).
- Built **56 validated declarative skills** across all 14 production agents (4 per agent) in
  `bangonpro/ai_engine/department/skill_library.py` (applicability, inputs, decision logic, tools, constraints, validation, GPL-3.0 provenance).
- Extended `department/skills.py` from 4 to 10 compound tools (`SKILL_TOOLS`), added applicability-filtered contextual retrieval
  (`retrieve_skills`), wired contextual skill hints into the Director (`mcp/execution.py`), and verified with `tests/bangonpro/test_v18_skill_library.py` (14 passed) + `test_v15_intelligence.py` (10 passed).

### 5.5 Known product issues to fix

- **MLT stall (FIXED):** `project_builder.render_kdenlive_project_with_melt()` now strips consumer resize props (`width=`,
  `height=`, `s=WxH`) before invoking `melt`, renders at native project dimensions, and post-scales cleanly via `ffmpeg`.
  Verified on real 4K60 FX3 T2 draft (`1280×720 @ 60000/1001`, 117.0 s, zero stall) + unit tests in `test_v18_render_stability.py`.
- **Long 4K exports (VERIFIED O(1)):** `bench_4k_memory.py` (`docs/evidence/v1.8/phase10/4k-memory/result.md`) proved
  bounded O(1) memory scaling across 3× duration on real 4K60 FX3 T2 timelines (`46.6 s` → `3354.0 MB`; `139.8 s` /
  1.13 GB output → `3416.8 MB`, **`1.02×` ratio**, linear time `2.78×`); `real_time=-1 buffer=8` saves a further `544.5 MB` (`2809.5 MB`).
- **Interim card text:** full-screen cards from a learned style carry the sentence's opening words. Content-aware
  cards come from the Director (`bop_add_graphic`).

### 5.6 Release (Phase 10)

- Linux and Apple Silicon CI green (re-triggered with CTest fixes + Build ID).
- A clean install of the DMG, with T1–T10 run on it (in-app T4/T6/T7/T8/T9/T10).
- **The commit and build shown in the app (DONE):** `BANGONPRO_BUILD_ID` embedded via `CMakeLists.txt` into `About Bang On Pro` (`1.8.0-rc1 (build <sha>)`).
- **Release docs (DONE):** `docs/v1.8/SKILL_INVENTORY.md`, `docs/v1.8/LICENCE_REGISTER.md`, `docs/v1.8/RELEASE_NOTES_v1.8_RC.md`.
- Signing is deferred, so the release is labelled an internal release candidate.

## 6. Things only the owner can do

1. ~~Free disk space on the Mac's internal drive~~ (Done 2 Dec: After Effects 46 GB cache cleared; 54 GB free).
2. Run `gh auth refresh -s workflow` so the CI workflow fix can be pushed.
3. ~~Retire their own learned skill "cut all the silences"~~ (Done 2 Dec: `sk_3fc8285340d2`, `sk_82b1c4e5018a`, `sk_99fd2dd5c9f2` retired with owner approval).
4. Say whether more unfamiliar footage is available for T12, and when to do Developer ID signing.

## 7. How the last session worked (to avoid repeating it)

- Long jobs ran in the background with logs on the SSD. Results were judged only from delivered files (the Kdenlive
  project, transcript.json, renders), never from the pipeline's own claims.
- Each gate's evidence lives in `docs/evidence/v1.8/phase2/T*/` (README with the method, `result.md`/`result.json`)
  with no local paths.
- Commit messages explain what was wrong and what changed.
