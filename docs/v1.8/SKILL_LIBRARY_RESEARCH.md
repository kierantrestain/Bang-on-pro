# Bang On Pro V1.8 — Skill Library Research & Security/Licence Audit

*Audited 2 December 2026 against Bang On Pro's GPL-3.0-only / LicenseRef-KDE-Accepted-GPL licence and declarative-data security model.*

## 1. Security & Licensing Rules for Bang On Pro Skills

1. **GPL-3.0 Compatibility:** Bang On Pro is a Kdenlive fork under `GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL`.
   - **Compatible for clean-room adaptation with attribution:** `MIT`, `Apache-2.0`, `BSD-2-Clause`, `BSD-3-Clause`, `CC0-1.0`, `GPL-3.0-only`.
   - **Excluded from copying:** repositories with **no licence** (all rights reserved) or GPL-3.0-incompatible licences (e.g. Apache-1.1, non-commercial, proprietary). Concepts may be studied only in clean room; zero code or prose may be copied.
2. **Declarative Data, Never Arbitrary Code:**
   - External repos frequently ship shell scripts (`.sh`), Node/Python downloaders, or promotional prompts.
   - Bang On Pro skills are **strictly declarative JSON/dataclass records** validated by `department/skill_library.py` and `department/skills.py`. They reference only allowlisted `bop_*` MCP tools and measurable QC checks — never raw shell execution, external URLs, or untrusted scripts.
3. **Truthfulness & Provenance:** Every built-in skill records its applicability, inputs, decision logic, allowlisted tools, hard constraints, measurable validation checks, and GPL-3.0-compatible provenance.

---

## 2. Audit of the 10 Owner-Listed Repositories

| # | Repository | Licence (SPDX) | GPL-3.0 Compatible? | Security & Quality Audit | Decision |
|---|---|---|---|---|---|
| 1 | `FireRedTeam/FireRed-OpenStoryline` | `Apache-2.0` | **Yes** | 3,777 stars; 141 files (64 scripts). Strong structured workflows (`speech_rough_cut_skill`, `create_profile_style_skill`, `subtitle_imitation_skill`, `ai_transition_editing_skill`). Python bridge & Feishu sender scripts are excluded; editorial stage concepts adapted cleanly. | **Clean-room adapt** (Apache-2.0) |
| 2 | `social-media-skills/video-editing-skill` | `MIT` | **Yes** | 20 stars; talking-head rules (`references/editing-rules.md`), evals, caption/chapter output structure. Also ships a SaaS ref (`woopsocial.md`) and setup script — excluded. | **Clean-room adapt** (MIT) |
| 3 | `kmilo93sd/agent-video-editor` | `MIT` | **Yes** | 13 stars; strong editorial judgment taxonomy (pacing, cuts, captions, audio, colour, graphics catalog, evals) with explicit graphics licence tracking (`LICENSES.md`). | **Clean-room adapt** (MIT) |
| 4 | `vidmoat/skills` | `Apache-2.0` (+ `LICENSE-CONTENT`) | **Yes** | Dedicated `SECURITY.md`, structured `skills/core/` + `skills/vidmoat/` taxonomy (65 entries: `audio-ducking`, `dead-air-cleanup`, `j-l-cuts`, `long-to-shorts`, `colour-grade`, `podcast-editor`, `interview-editor`, `reframing`, `pacing`, `captions`, `titles`, `music-bed`) with eval fixtures. Highest structural quality of the set. | **Clean-room adapt** (Apache-2.0) |
| 5 | `Donieaf1/ffmpeg-skill` | `MIT` | **Yes** | 0 stars; 428 files — mostly generic Claude coding workflow skills (`.claude/skills/code-review`, `ci-pipeline-synthesizer`) rather than video-editing domain rules. Low editorial signal; scripts excluded. | **Not adopted** (low domain relevance) |
| 6 | `remotion-dev/skills` | **None** *(no LICENSE file)* | **NO — All Rights Reserved** | 8,603 stars; Remotion-specific React/Tailwind rendering rules. Missing open-source licence file makes copying legally unsafe for a GPL-3.0 project. | **Excluded** (no licence) |
| 7 | `EditAtlas/skills` | `Apache-2.0` | **Yes** | 55 stars; 8 well-scoped skills (`editable-export`, `media-picker`, `sound-design`, `talking-head-cut`, `transcribe`, `video-breakdown`, `video-check`) with explicit graders ensuring editable non-destructive output and user-edit preservation. | **Clean-room adapt** (Apache-2.0) |
| 8 | `AskEditor/ai-video-editing-skills` | `MIT` | **Yes** | 12 stars; 41 editing & graphics effects (`clean-cut`, `hook`, `punch-in`, `broll-cutaways`, `chapter-cards`, `ranked-list`, `quote-card`, `comparison-grid`, `reframe`, `long-to-shorts`, `qc-check`, `music-bed`, `sound-effects`). Ships 113 scripts — excluded; pure editorial/graphics taxonomy adapted cleanly. | **Clean-room adapt** (MIT) |
| 9 | `jdjf39/video-creator-skills` | `MIT` | **Yes** | 2 stars; multi-critic review pattern (`director`, `forensics`, `sound-sync`, `verifier`) useful for QC and audio-sync verification. Starter web templates excluded. | **Clean-room adapt** (MIT) |
| 10 | `Melvynx/video-agent-skills` | `MIT` | **Yes** | 242 stars; short-form editing, b-roll and clip-selection workflows. **Security/quality finding:** contains a promotional/upsell skill (`pourquoi-acheter-editing-ia-pro/SKILL.md`) — strictly excluded. Only neutral short-form/b-roll selection concepts considered. | **Selective clean-room** (MIT; promotional skill excluded) |

### Audited Open-Source Alternatives Considered
- **Kdenlive / MLT Native Documentation (`GPL-3.0-only` / `LGPL-2.1`):** Source of truth for native MLT filter parameters (`dynamic_loudness`, `lift_gamma_gain`, `avfilter.afftdn`, `avfilter.lut3d`, `qtblend`, `kdenlivetitle`).
- **OpenTimelineIO (`Apache-2.0`):** Reference for non-destructive timeline interchange, marker/track preservation, and Premiere/Resolve export validation.
- **EBU R128 / ITU-R BS.1770-4 (public broadcast standard):** Reference targets for dialogue loudness (−14 LUFS YouTube, −16 LUFS podcast, true peak ≤ −1 dBTP).

---

## 3. Resulting Built-In Skill Library (`department/skill_library.py`)

- **56 validated declarative skills** across **all 14 production agents** (4 skills per agent).
- Every skill defines: `id`, `name`, `agent`, `title`, `summary`, `triggers`, `applicability`, `inputs`, `decision_logic`, `tools`, `constraints`, `validation`, and `provenance`.
- Every skill is validated automatically by `validate_skill_library()` and `tests/bangonpro/test_v18_skill_library.py` against:
  1. `AGENT_ORDER` (all 14 agents covered),
  2. real MCP tool names in `bangonpro/ai_engine/mcp/tools.py`,
  3. GPL-3.0-compatible SPDX licences in `provenance`,
  4. non-empty `applicability`, `inputs`, `decision_logic`, `tools`, `constraints`, `validation`,
  5. contextual retrieval relevance (BM25/token + synonym + applicability scoring via `department/skills.py::retrieve_skills`).
