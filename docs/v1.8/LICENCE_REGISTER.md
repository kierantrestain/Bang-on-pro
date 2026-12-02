# Bang On Pro V1.8 — Release Licence Register

*Release Candidate Audit — 2 December 2026*  
*Primary Distribution Licence:* **`GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL`** (preserved in [`COPYING`](../../COPYING) and [`LICENSES/`](../../LICENSES/), and bundled into every macOS `.app` under `Contents/Resources/`).

This register summarises every software component, bundled runtime, optional local AI model, and external skill-library source audited for Bang On Pro V1.8, confirming GPL-3.0 compatibility and compliance hygiene. Detailed upstream packaging notes live in [`docs/OPEN_SOURCE_COMPONENTS.md`](../OPEN_SOURCE_COMPONENTS.md) and [`docs/v1.8/SKILL_LIBRARY_RESEARCH.md`](SKILL_LIBRARY_RESEARCH.md).

---

## 1. Core Application & Media Stack (Bundled in macOS `.dmg` & Linux Builds)

| Component | Version / Pin | SPDX Licence | GPL-3.0 Status | Notes |
|---|---|---|---|---|
| **Bang On Pro** (Kdenlive derivative) | `1.8.0-rc1` (Kdenlive `24.08.3` base) | `GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL` | Native | Upstream Kdenlive copyright headers & licence texts preserved |
| **Qt** | `6.6+` (macOS arm64) / `5.15.x` (Linux CI) | `LGPL-3.0-only` / `GPL-3.0-only` | Compatible | GUI, QML timeline, threading |
| **KDE Frameworks** | `KF6 6.0+` / `KF5 5.115+` | `LGPL-2.1-or-later` / `LGPL-3.0-only` / `BSD-2-Clause` | Compatible | KConfig, KXmlGui, KIO, KCoreAddons, Breeze icons, KCrash |
| **MLT Framework** | `>= 7.22.0` | `LGPL-2.1-or-later` / `GPL-3.0-or-later` | Compatible | Frame-accurate timeline engine & `melt` renderer |
| **FFmpeg** | `>= 6.1` (`--enable-gpl --enable-version3`) | `GPL-3.0-or-later` | Compatible | Strictly no `--enable-nonfree`; Apple `VideoToolbox.framework` used via GPL-3.0 System Library Exception |
| **frei0r-plugins** | `>= 1.8.0` | `GPL-2.0-or-later` | Compatible | Real-time compositing & video effects |
| **RNNoise** | `xiph/rnnoise` (via FFmpeg `arnndn`) | `BSD-3-Clause` | Compatible | Speech denoising |
| **ArtCraft** (selective patterns) | `storytold/artcraft` | `MIT OR Apache-2.0` | Compatible | Architecture patterns only; third-party media folders (`sound/`, `memes/`, `skybox/`, `pose/`, `characters_gif/`) strictly excluded and CI-enforced |

---

## 2. Embedded Python Runtime & Locked Dependencies (`requirements-bangonpro.lock`)

| Package | Locked Version | SPDX Licence | GPL-3.0 Status | Role |
|---|---|---|---|---|
| **NumPy** | `2.5.5` | `BSD-3-Clause` | Compatible | Waveform, loudness & cross-correlation DSP |
| **SciPy** | `1.18.1` | `BSD-3-Clause` | Compatible | FFT audio sync & signal processing |
| **defusedxml** | `0.7.1` | `PSF-2.0` | Compatible | XXE-hardened `.kdenlive` / `.prfpset` XML parsing |
| **jsonschema** | `4.26.0` | `MIT` | Compatible | Contract validation for Timeline API & show profiles |
| **OpenTimelineIO** | `0.18.1` | `Apache-2.0` | Compatible | Non-destructive `.otio` timeline interchange |
| **PySceneDetect** | `0.7.3` | `BSD-3-Clause` | Compatible | Shot boundary detection |
| **OpenCV** (`opencv-python`) | `5.1.0.95` | `Apache-2.0` | Compatible | Optical flow, YuNet face detection, visual QC |
| **Pillow** | `13.0.0` | `MIT-CMU` | Compatible | Alpha masks, contact sheets & graphic plates |
| **PyYAML** | `6.0.4` | `MIT` | Compatible | Show profile & workflow parsing |
| **faster-whisper** | `>= 1.0.3, < 2.0.0` | `MIT` | Compatible | Local Whisper ASR (CTranslate2, bundled in managed runtime) |
| **CTranslate2** | Managed runtime | `MIT` | Compatible | Fast CPU/int8 Whisper inference engine |
| **onnxruntime** | Managed runtime | `MIT` | Compatible | Silero VAD, MobileSAM & WeSpeaker ONNX inference |
| **tokenizers / huggingface_hub** | Managed runtime | `Apache-2.0` | Compatible | Tokenizer & model metadata handling |
| **PyAV** | Managed runtime | `BSD-3-Clause` | Compatible | Audio decoding for faster-whisper |
| **Transitive closure** | Pinned in `requirements-bangonpro.lock` | `MIT` / `BSD` / `Apache-2.0` / `PSF-2.0` / `MPL-2.0 AND MIT` | Compatible | Verified in CI security & licence suite |

---

## 3. On-Demand Local AI Models (Downloaded via Model Manager, Never Bundled in DMG)

All model downloads occur over HTTPS with SHA-256 verification and user consent inside **Bang On Pro → AI Model & Storage Manager** (`bangonpro/ai_engine/model_manager.py`):

| Model ID | Upstream Reference | SPDX Licence | Status | Use |
|---|---|---|---|---|
| `faster-whisper-tiny` / `small` / `medium` / `large-v3` | `Systran/faster-whisper-*` | `MIT` | Compatible | Word-level local speech transcription |
| `openai-whisper-tiny` / `small` | `openai/whisper` | `MIT` | Compatible | Reference PyTorch Whisper checkpoints (SHA-256 pinned) |
| `mobilesam-onnx` | `ChaoningZhang/MobileSAM` | `Apache-2.0` | Compatible | CoreML / ONNX CPU rotoscoping segmentation |
| `sam2.1-hiera-tiny` / `small` | `facebook/sam2.1-hiera-*` | `Apache-2.0` | Compatible | Interactive video masking |
| `yunet-face-2023mar` | `opencv/opencv_zoo` | `MIT` | Compatible | Face & mouth-landmark active speaker detection (T8, SHA-256 pinned) |
| `wespeaker-en-voxceleb-resnet34` | `wenet-e2e/wespeaker` (sherpa-onnx) | `CC-BY-4.0` (weights) / `Apache-2.0` (code) | Data-file isolation | Shared-mix multicam speaker embeddings (T8, SHA-256 pinned; loaded strictly as external ONNX weights file) |

*Note on WhisperX (`BSD-4-Clause`):* Never vendored or linked in-process; optional external subprocess only.

---

## 4. V1.8 Built-In Skill Library Provenance (`department/skill_library.py`)

All **56 built-in declarative skills** across the 14 production agents carry audited SPDX provenance (`docs/v1.8/SKILL_LIBRARY_RESEARCH.md` and `docs/v1.8/SKILL_INVENTORY.md`):

- **Clean-room adapted (GPL-3.0-compatible):** `FireRedTeam/FireRed-OpenStoryline` (`Apache-2.0`), `vidmoat/skills` (`Apache-2.0`), `EditAtlas/skills` (`Apache-2.0`), `social-media-skills/video-editing-skill` (`MIT`), `kmilo93sd/agent-video-editor` (`MIT`), `AskEditor/ai-video-editing-skills` (`MIT`), `jdjf39/video-creator-skills` (`MIT`), `Melvynx/video-agent-skills` (`MIT`, promotional skill strictly excluded).
- **Explicitly excluded:** `remotion-dev/skills` (**no licence file — all rights reserved**; zero code or prose copied), `Donieaf1/ffmpeg-skill` (low domain relevance), all external shell/Python download scripts, and all promotional/SaaS upsell prompts.

---

## 5. Third-Party Proprietary Media & User Subscriptions

- **Premiere `.prfpset` packs:** Never committed or redistributed; blocked by `.gitignore` and CI (`tests/bangonpro/test_security_and_compliance.py`).
- **AI Reasoning Providers (Codex, Claude Code, Grok, Antigravity):** Accessed strictly through the user's own installed CLI/subscription at runtime with explicit per-provider authorization; zero API keys, tokens, or proprietary SDK binaries are bundled.
- **Public Repository Privacy:** No source footage, identifiable video frames, local machine usernames, or personal workspace paths are committed to this repository.
