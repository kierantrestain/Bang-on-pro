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
| T1 cut all the silences | PASS (FX3, headless). T1.7 caption timing still fails (worst cue 18 frames; limit ±2) |
| T2 full brief (Appendix A) | PASS 8/8 measured checks; T2.1, T2.2 and T2.10 are for a person to judge |
| T3 free-form requests | PASS 10/10 |
| T4 apply / rollback | Accept and apply PASS in the app (`8064754fe`); a forced mid-batch failure test still to be written |
| T5 QC seeded faults | PASS |
| T6 live view | **Not started** |
| T7 manual edits respected | PASS headless; not verified in the app |
| T8 multi-camera | PASS 4/4 on the owner's podcast (`8505b866a`) |
| T9 shortcuts and UI | **Not started** |
| T10 export | PASS 4/4 (opening the OTIO in Premiere/Resolve is not automated) |
| T13 provider limits and recovery | PASS 3/3 (`4ada69d7e`); live two-provider failover not testable (only Codex is permitted) |
| T14 learning | PASS 4/4 (`96f43e768`; simulated editor, held-out episode, rollback exact) |
| T11, T12 | **Not started** |
| T15 reference style | PASS (`5315609dc`) |
| Full test suite | 314 passed, 4 skipped (`5315609dc`) |
| CI | macOS long-form revision: fixed in `e7c45bdda` (pauses kept from the previous edit); check the next run. Linux: QA job hits its 30-minute limit when apt is slow (fix needs the `workflow` scope); Kdenlive `modeltest` timed out once |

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
- **T11: zero manual edits** (in progress). Count the timeline edits a production still needs: a QC block, or a brief
  instruction the timeline doesn't show. For FX3 with Appendix A, the one "not done" instruction in T2's coverage is
  "Use simple diagrams or numbered steps where the spoken content supports them". The speech does support it ("Proper TV
  is different. Sets, multiple cameras, formats…" is a spoken list; "15.8% … Netflix 7.7" is a figure comparison), so it
  is a real gap. Plan:
  1. Detect spoken lists (3+ comma-separated items in one sentence; first/second/third) and figure comparisons in the
     transcript.
  2. Give them, with timecodes, to the Director's context and the graphics/VFX planning (`bop_add_graphic` numbered_list /
     stat_card).
  3. Let the coverage ledger mark such conditional instructions "not applicable" only when no list or figure exists.
  4. Then rerun T2, and a T11 harness over the T1, T2, T8 and T15 jobs (status, QC errors, ledger not-done count).
- **T12: unfamiliar footage.** The owner's podcast (new to the pipeline before 2 December) is a candidate; ask the owner
  for more footage.
- **T6: live view** (Phase 6 live editing). Edits appear step by step on the live timeline while the playhead follows the
  agents; Pause halts within one step; Stop leaves a consistent, undoable timeline; "Undo last agent step" reverts exactly
  one step. Needs the app (C++ bridge plus AI panel).
- **T9: shortcuts and UI** (Phase 8). Every key in the master prompt's section 5 table does the Premiere action; the default
  workspace matches section 5; no internal codes or raw markdown in the main UI.
- **T1.7: caption timing.** It needs a ground truth for word boundaries inside continuous speech (see TRACKER open item 7).
- **T4 forced failure.** A forced failure halfway through a batch must leave no partial changes (TimelineCommandEngine
  transactions).

### 5.4 Phases 3–5: the skill library (not started)

- Research the owner's listed repositories plus alternatives for licences (GPL compatibility), quality and security:
  - FireRed-OpenStoryline;
  - social-media-skills/video-editing-skill;
  - kmilo93sd/agent-video-editor;
  - vidmoat/skills;
  - Donieaf1/ffmpeg-skill;
  - remotion-dev/skills;
  - EditAtlas/skills;
  - askeditor/ai-video-editing-skills;
  - jdjf39/video-creator-skills;
  - Melvynx/video-agent-skills.
- Build 50–60 validated skills across the 14 agents. Each needs applicability, inputs, decision logic, tools, constraints,
  validation and provenance.
- Extend `department/skills.py` beyond its four compound tools, with contextual retrieval instead of exact matching.

### 5.5 Known product issues to fix

- **MLT stall:** the root cause of the stall when an output size is set is not found. Review proxies set a size, so
  they are at risk; the watchdog now stops them after 120 s without progress.
- **Long 4K exports:** a 47 s 4K render peaked at 3.6 GB, so long exports must be measured before release.
- **Interim card text:** full-screen cards from a learned style carry the sentence's opening words. Content-aware
  cards come from the Director (`bop_add_graphic`).

### 5.6 Release (Phase 10)

- Linux and Apple Silicon CI green.
- A clean install of the DMG, with T1–T10 run on it.
- The commit and build shown in the app.
- Checksums, manifest, skill inventory, licence register (the new models: YuNet MIT, WeSpeaker weights CC BY 4.0),
  benchmark V1.7 against V1.8, and release notes.
- Signing is deferred, so the release is labelled an internal release candidate.

## 6. Things only the owner can do

1. Free disk space on the Mac's internal drive (long renders get killed at 99% full).
2. Run `gh auth refresh -s workflow` so the CI workflow fix can be pushed.
3. Retire their own learned skill "cut all the silences" (from job `job_20261130-114743_404cb7`): it replays one fixed cut.
4. Say whether more unfamiliar footage is available for T12, and when to do Developer ID signing.

## 7. How the last session worked (to avoid repeating it)

- Long jobs ran in the background with logs on the SSD. Results were judged only from delivered files (the Kdenlive
  project, transcript.json, renders), never from the pipeline's own claims.
- Each gate's evidence lives in `docs/evidence/v1.8/phase2/T*/` (README with the method, `result.md`/`result.json`)
  with no local paths.
- Commit messages explain what was wrong and what changed.
