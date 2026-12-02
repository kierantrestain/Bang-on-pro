# Bang On Pro V1.8 Release Notes (Internal Release Candidate — `1.8.0-rc1`)

*Date:* 2 December 2026  
*Branch:* `bangonpro/v1.8-integration`  
*Verified Build Commit:* `901423cbb` (`1.8.0-rc1 (build 901423cbb, Kdenlive 24.08.3)`)  
*Linux CI (Build, CTest, QA & 10-min Long-Form):* **PASS** (`46932503744`)  
*macOS Apple Silicon CI (arm64 DMG + 7/7 Qt6 CTest + Smoke-Tests):* Verified DMG (`46932503808`; `43b9d208b` full sustained benchmark run `46888334763` PASS)  
*Verified macOS arm64 DMG SHA-256 (`901423cbb`):* `fc65f2c9da3a0ba307fc4b1485338a8b2de4f1a963d93753133a9ef1a883d951` (`258.8 MB`)  
*In-App Verified Gates (`1.8.0-rc1` macOS arm64):* **T4/T1 Accept & Apply PASS (8/8)**, **T4 Forced Mid-Batch Rollback PASS (5/5)**, **T6 Live View PASS (5/5)**  
*Distribution Status:* **Internal Release Candidate (ad-hoc signed, unsigned / un-notarised)**. Apple Developer ID signing and notarisation are explicitly deferred by the project owner.  
*Licence:* `GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL` — see [`LICENCE_REGISTER.md`](LICENCE_REGISTER.md).

---

## 1. What Changed from V1.7 to V1.8 ("Premiere Pro for AI Agents")

Bang On Pro V1.8 transforms the AI editing workflow from a brittle draft generator into a frame-accurate, QC-enforced, Premiere-ergonomic studio editor built natively on Kdenlive (`24.08.3`) and MLT (`7.22+`):

### Core Editorial & Timeline Integrity
- **Exact Source-Rate Conformance (Defect #1):** Sequences conform automatically to the source's exact rational frame rate and resolution (e.g., `3840×2160 @ 60000/1001`) across Python pipelines and the C++ `KdenliveTimelineBridge`.
- **Acoustic Word-Edge Silence Cutting & Linked Edits (Defect #2):** `"cut all the silences"` removes dead air with acoustic word-edge refinement, head/tail trims to measured speech, contiguous clip merging (zero empty edit points), and automatic picture/dialogue linking (`draft_qc.link_ops`) while still allowing explicit J/L cuts (`unlinked: true`).
- **Hard-Blocking QC Gate (Defect #4, T5):** QC always runs on footage-backed jobs and blocks completion (`completed_with_errors` / `qc_blocked`) on dead air, accidental gaps, empty edit points, A/V desync, clipped words, frame-rate mismatch, duration drift, caption drift, or missed EBU R128 loudness.
- **MLT Consumer Resize Stall Fix (§5.5):** `render_kdenlive_project_with_melt()` strips `width=`/`height=`/`s=WxH` consumer resize properties before invoking `melt`, rendering natively at the project size and post-scaling via `ffmpeg` (`-c:a copy`), eliminating MLT 7 swscale stalls on 4K60 `qtblend`/`kdenlivetitle` timelines.

### Director, Skills & Learning
- **Free-Form Editorial Director (Defects #5–#7, T3 10/10):** Replaces fixed-phrasing limits with rule fast-paths + full-instruction delegation to the Director (`mcp/execution.py`), compound tools (`bop_move_range`, `bop_remove_range`, `bop_switch_camera`, `bop_punch_in`, `bop_add_title`, `bop_add_graphic`, `bop_vertical`, `bop_lock`, `bop_revise`), strict post-edit verification, and exact 1-step undo.
- **56 Built-In Declarative Skills Across All 14 Agents (Phases 3–5):** Audited 10 open-source editing skill repositories for GPL-3.0 licence compatibility and security (`SKILL_LIBRARY_RESEARCH.md`), excluded unlicensed/promotional sources, and shipped 56 declarative skills (`SKILL_INVENTORY.md`) with applicability-filtered contextual matching wired into the Director.
- **Active-Speaker Multicam (T8 4/4):** Voice + YuNet face/mouth-landmark speaker tracking (`department/active_speaker.py`) for shared-mix multi-camera podcasts, with 0-frame sync offset and speaker-following cutaways.
- **Reference-Style Editing (T15) & Measurable Learning (T14):** Learns pacing, framing, titles, colour, and loudness from a professionally edited reference (7/8 diverging dimensions moved closer on FX3 vs Kallaway reference) and safely learns/rolls back recurring editor preferences across episodes.
- **Usage-Limit Recovery & SIGKILL Resume (T13):** Plain-language limit reporting with reset time, preserved prompt, and exact crash-resume recovery.

### Live View, Premiere Ergonomics & Plain-Language UI
- **T6 Live View Step-by-Step Editing:** `TimelineCommandServer` + `BangOnProIntegration` + `AiAssistantDock` support step-by-step live execution (`Watch` / `Fast` / `Instant`), `Follow agents` playhead tracking, `Pause` / `Resume` / `Stop` controls, and `"Undo last agent step"`.
- **T9 Premiere Pro Shortcuts & Plain-Language UI (Defects #11–#12):** Complete Premiere Pro default shortcut preset (`X`, `Alt+X`, `Q`, `W`, `E`, `N`, `R`, `U`, `P`, `H`, `Z`, `T`, `Shift+Left/Right`, `Ctrl+L`, `Ctrl+D`, `Ctrl+Shift+D`, `` ` ``, `Ctrl+I`, `Ctrl+N`) plus 5 conflict-free Agent shortcuts (`Ctrl+Shift+A`, `Ctrl+Return`, `Alt+Shift+P`, `Alt+Shift+S`, `Alt+Shift+Z`), plain-English review/summary sanitization (zero raw markdown or internal status codes), clickable **Jump to** & **Fix** issue buttons, fixed revision elapsed-timer reset, and embedded build/commit ID in **About Bang On Pro**.

---

## 2. V1.7 Baseline vs V1.8 Measured Benchmark Comparison (Real 4K60 FX3 Footage)

| Metric | V1.7 Baseline (`1dc5f3dc9`) | V1.8 (`bangonpro/v1.8-integration`) | Status |
|---|---|---|---|
| Sequence resolution & FPS (T1.1) | `1920×1080 @ 25/1` (wrong) | `3840×2160 @ 60000/1001` (exact) | **PASS** |
| First word onset (T1.2, limit ≤ 0.15 s) | `15.13 s` | `0.115 s` | **PASS** |
| Longest remaining silence (T1.3 / T1.3b, limit ≤ 0.35 s) | `2.85 s` / `3.08 s` | `0.35 s` / `0.35 s` | **PASS** |
| Clipped words at cuts (T1.3c, limit 0) | `4` words clipped | `0` words clipped | **PASS** |
| Empty edit points (T1.6, limit 0) | `7` empty splits | `0` empty splits | **PASS** |
| Caption timing vs ground truth (T1.7, limit ±2 frames) | Up to 18 frames drift | `0.41 frames` worst (6/6 cues on known boundaries) | **PASS** |
| Free-form editorial requests (T3) | 8 fixed phrasings | **10/10 PASS** (exact 1-step undo) | **PASS** |
| Full brief coverage (T2, Appendix A) | Partial / unverified | **8/8 measured checks PASS**, −14.1 LUFS | **PASS** *(human review of opening/ending pending)* |
| Master & Shorts Export (T10) | 1080p / cropped shorts / 1-frame SRT | **4/4 PASS** (4K60 68 Mbit/s, −14.7 LUFS, face-framed 9:16 shorts, frame-accurate SRT, OTIO) | **PASS** |
| Multicam speaker-following (T8) | Audio-only | **4/4 PASS** (0-frame sync, 13/13 turn openings, 100% crosstalk wide) | **PASS** |
| Zero mandatory manual edits (T11) | Failed | **PASS** across 4 productions (0 QC errors) | **PASS** |
| Reference-style editing (T15) | N/A | **PASS** (7/8 diverging dimensions moved closer, 0 further) | **PASS** |
| Unfamiliar footage generalisation (T12) | Untested | **PASS** on unseen 4m 06s iPhone 4K30 HEVC `.MOV`: `T12-A` **9/9 PASS** (`3840×2160 @ 30/1`, `0` clipped words, `0` gaps), `T12-B` full 14-agent production `draft_ready` (`0` QC blocks, `-14.0 LUFS`, `.srt` + `.otio`) | **PASS** |
| Built-in skill library (Phases 3–5) | 0 built-in skills | **56 validated skills** across 14 agents | **PASS** |
| MLT 4K60→720p resized render (§5.5) | Stalled / crashed in MLT swscale | Completes cleanly in `117.0 s` (`1280×720 @ 60000/1001`, AAC audio intact) | **PASS** |
| Long 4K60 export memory scaling (§5.5) | Unmeasured (`3.6 GB` at 47 s) | **Bounded O(1) (`1.02×` across `3×` duration)**: `3,354 MB` (46.6 s) → `3,417 MB` (139.8 s / 1.13 GB); `real_time=-1 buffer=8` cuts RSS by `544.5 MB` to `2,810 MB` | **PASS** |

---

## 3. Known Limitations & Items Remaining Before `main` Merge

1. **Automated & In-App Gates Complete:** T1 (+ T1.7), T2 (8/8 measured), T3 (10/10), T4 Accept & Apply (8/8 in-app), T4 Forced Rollback (5/5 in-app), T5, T6 Live View (5/5 in-app), T7, T8 (4/4), T9 (7/7 CTest + live screenshots), T10 (4/4), T11, **T12 Unfamiliar Footage (9/9 silence cut + full production PASS)**, T13 (3/3), T14 (4/4), T15, Phases 3–5 (56 skills), MLT resize stall fix, and 4K60 O(1) memory benchmark all **PASS**.
2. **Human Sign-Off:** Owner's subjective check of the T2 opening/order/ending, optional `.otio` open check in Premiere Pro / DaVinci Resolve, and quick hands-on spin of `/Applications/Bang On Pro.app` (`1.8.0-rc1`).
3. **Live Multi-Provider Failover (T13 failover sub-case):** Only Codex is enabled on the test Mac for billing safety (Claude Code, Grok, and Antigravity remain blocked unless explicitly authorised by the owner).
4. **Code Signing & Notarisation:** Intentionally deferred for this internal release candidate; macOS Gatekeeper quarantine is cleared on `/Applications/Bang On Pro.app`.
