# Bang On Pro V1.8 — Built-In Skill Inventory

Generated programmatically from `bangonpro/ai_engine/department/skill_library.py` (56 validated declarative skills across all 14 production agents).

- Every skill is strictly declarative (no shell commands, no external downloads, no arbitrary scripts).
- Every skill lists allowlisted MCP tools, applicability predicates, hard constraints, measurable validation checks, and GPL-3.0-compatible provenance.
- Verified by `tests/bangonpro/test_v18_skill_library.py`.

## Summary by Agent

| # | Agent | Skills | Provenance Licences |
|---|---|---|---|
| 1 | `executive` | 4 | Apache-2.0, MIT |
| 2 | `learning` | 4 | Apache-2.0, GPL-3.0-only |
| 3 | `media_ingest` | 4 | Apache-2.0, GPL-3.0-only |
| 4 | `synchronisation` | 4 | GPL-3.0-only, MIT |
| 5 | `editorial_intelligence` | 4 | Apache-2.0, GPL-3.0-only, MIT |
| 6 | `multicam_director` | 4 | Apache-2.0, GPL-3.0-only, MIT |
| 7 | `rough_cut` | 4 | Apache-2.0, MIT |
| 8 | `audio_engineer` | 4 | Apache-2.0, Public-Standard |
| 9 | `colourist` | 4 | Apache-2.0, GPL-3.0-only, MIT |
| 10 | `captions` | 4 | Apache-2.0, GPL-3.0-only, MIT |
| 11 | `graphics` | 4 | MIT |
| 12 | `vfx` | 4 | Apache-2.0, MIT |
| 13 | `quality_control` | 4 | Apache-2.0, GPL-3.0-only, MIT |
| 14 | `distribution` | 4 | Apache-2.0, GPL-3.0-only, MIT |

## Full Skill Catalogue

### `executive` (4 skills)

| Skill ID | Title | Tools | Provenance |
|---|---|---|---|
| `lib_exec_brief_decomposition` | Decompose plain-language or structured briefs into verified agent steps | `bop_status`, `bop_agents`, `bop_project`, `bop_transcript`, `bop_task`, `bop_revise` | Bang On Pro V1.8 + FireRedTeam/FireRed-OpenStoryline (Apache-2.0) |
| `lib_exec_strongest_hook_opening` | Open on the strongest clear statement or hook | `bop_transcript`, `bop_search`, `bop_move_range`, `bop_project`, `bop_qc` | Bang On Pro V1.8 + AskEditor/ai-video-editing-skills (MIT) |
| `lib_exec_strong_ending_trim` | End cleanly on the strongest concluding thought | `bop_transcript`, `bop_search`, `bop_remove_range`, `bop_project`, `bop_qc` | Bang On Pro V1.8 + kmilo93sd/agent-video-editor (MIT) |
| `lib_exec_selection_scoped_revision` | Scope edits strictly to the editor's selected range | `bop_project`, `bop_lock`, `bop_revise`, `bop_remove_range`, `bop_punch_in`, `bop_qc` | Bang On Pro V1.8 + vidmoat/skills (Apache-2.0) |

### `learning` (4 skills)

| Skill ID | Title | Tools | Provenance |
|---|---|---|---|
| `lib_learn_recurring_pacing_preference` | Detect recurring shot-length and pacing corrections across episodes | `bop_learn`, `bop_project`, `bop_history` | Bang On Pro V1.8 (GPL-3.0-only) |
| `lib_learn_reference_style_extraction` | Extract editing rhythm, framing, colour, and card cadence from a reference video | `bop_learn`, `bop_frames`, `bop_audio`, `bop_run_agent` | Bang On Pro V1.8 + FireRedTeam/FireRed-OpenStoryline (Apache-2.0) |
| `lib_learn_protect_manual_edits` | Detect and lock the editor's manual timeline edits before revising | `bop_status`, `bop_project`, `bop_lock`, `bop_learn` | Bang On Pro V1.8 + EditAtlas/skills (Apache-2.0) |
| `lib_learn_skill_lifecycle_governance` | Validate acquired skills on a second production and retire brittle ones | `bop_learn`, `bop_qc`, `bop_history` | Bang On Pro V1.8 (GPL-3.0-only) |

### `media_ingest` (4 skills)

| Skill ID | Title | Tools | Provenance |
|---|---|---|---|
| `lib_ingest_native_timebase_conform` | Conform sequence settings to source native resolution and exact rational frame rate | `bop_media`, `bop_project`, `bop_run_agent` | Bang On Pro V1.8 + Kdenlive/MLT (GPL-3.0-only) |
| `lib_ingest_auto_format_detection` | Select the right show format automatically from camera and speaker count | `bop_media`, `bop_status`, `bop_run_agent` | Bang On Pro V1.8 + EditAtlas/skills (Apache-2.0) |
| `lib_ingest_proxy_and_storage_guard` | Guard storage headroom and prepare safe edit proxies for 4K footage | `bop_media`, `bop_status`, `bop_preview` | Bang On Pro V1.8 + Kdenlive/MLT (GPL-3.0-only) |
| `lib_ingest_camera_role_classification` | Classify unnamed camera angles from face framing rather than defaulting to wide | `bop_media`, `bop_frames`, `bop_run_agent` | Bang On Pro V1.8 (GPL-3.0-only) |

### `synchronisation` (4 skills)

| Skill ID | Title | Tools | Provenance |
|---|---|---|---|
| `lib_sync_gcc_phat_multicam` | Sync multi-camera angles and external recorders to sub-frame accuracy | `bop_media`, `bop_audio`, `bop_run_agent`, `bop_qc` | Bang On Pro V1.8 + jdjf39/video-creator-skills (MIT) |
| `lib_sync_clock_drift_compensation` | Detect and compensate clock drift on long multi-device recordings | `bop_media`, `bop_audio`, `bop_run_agent`, `bop_qc` | Bang On Pro V1.8 (GPL-3.0-only) |
| `lib_sync_shared_audio_mix_detection` | Detect when all cameras carry one shared audio mix and pin dialogue to one source | `bop_audio`, `bop_media`, `bop_run_agent` | Bang On Pro V1.8 (GPL-3.0-only) |
| `lib_sync_marker_timebase_mapping` | Map footage-time markers accurately onto the edited timeline | `bop_project`, `bop_qc` | Bang On Pro V1.8 (GPL-3.0-only) |

### `editorial_intelligence` (4 skills)

| Skill ID | Title | Tools | Provenance |
|---|---|---|---|
| `lib_ei_acoustic_word_refinement` | Refine Whisper word boundaries against actual acoustic sound energy | `bop_transcript`, `bop_audio`, `bop_run_agent` | Bang On Pro V1.8 + EditAtlas/skills (Apache-2.0) |
| `lib_ei_voice_face_active_speaker` | Attribute speakers from voice embeddings and mouth motion on shared-mix multicam | `bop_transcript`, `bop_frames`, `bop_run_agent` | Bang On Pro V1.8 (GPL-3.0-only) |
| `lib_ei_retake_and_false_start_detection` | Detect flubbed takes, repeated sentences, and false starts | `bop_transcript`, `bop_search`, `bop_remove_range` | Bang On Pro V1.8 + social-media-skills/video-editing-skill (MIT) |
| `lib_ei_spoken_structure_and_highlights` | Extract topic sections, quotable stats, and spoken numbered lists | `bop_transcript`, `bop_search`, `bop_agents` | Bang On Pro V1.8 + EditAtlas/skills (Apache-2.0) |

### `multicam_director` (4 skills)

| Skill ID | Title | Tools | Provenance |
|---|---|---|---|
| `lib_mc_active_speaker_switching` | Cut cleanly to the active speaker at the start of every turn | `bop_switch_camera`, `bop_project`, `bop_transcript`, `bop_qc` | Bang On Pro V1.8 + vidmoat/skills (Apache-2.0) |
| `lib_mc_crosstalk_wide_reset` | Cut to the wide shot during crosstalk and overlapping banter | `bop_switch_camera`, `bop_transcript`, `bop_media`, `bop_qc` | Bang On Pro V1.8 + vidmoat/skills (Apache-2.0) |
| `lib_mc_reaction_cutaways` | Add natural listener reaction shots without interrupting turn openings | `bop_switch_camera`, `bop_revise`, `bop_project`, `bop_qc` | Bang On Pro V1.8 + AskEditor/ai-video-editing-skills (MIT) |
| `lib_mc_host_intro_hold` | Hold a requested camera angle for a specific section (e.g. intro or outro) | `bop_switch_camera`, `bop_search`, `bop_lock`, `bop_qc` | Bang On Pro V1.8 (GPL-3.0-only) |

### `rough_cut` (4 skills)

| Skill ID | Title | Tools | Provenance |
|---|---|---|---|
| `lib_rc_cut_all_silences` | Cut all silences and setup delays with word-safe acoustic padding | `bop_revise`, `bop_remove_range`, `bop_project`, `bop_qc` | Bang On Pro V1.8 + vidmoat/skills (Apache-2.0) |
| `lib_rc_natural_pacing_and_beats` | Tighten pacing while preserving meaningful dramatic beats | `bop_revise`, `bop_remove_range`, `bop_project`, `bop_qc` | Bang On Pro V1.8 + vidmoat/skills (Apache-2.0) |
| `lib_rc_filler_word_removal` | Remove verbal fillers ('um', 'uh', 'er') cleanly without word clipping | `bop_transcript`, `bop_remove_range`, `bop_project`, `bop_qc` | Bang On Pro V1.8 + social-media-skills/video-editing-skill (MIT) |
| `lib_rc_linked_j_l_cuts` | Keep A/V strictly linked by default and allow explicit J/L cuts cleanly | `bop_edit`, `bop_project`, `bop_qc` | Bang On Pro V1.8 + vidmoat/skills (Apache-2.0) |

### `audio_engineer` (4 skills)

| Skill ID | Title | Tools | Provenance |
|---|---|---|---|
| `lib_aud_ebu_r128_loudness_calibration` | Normalise dialogue to target EBU R128 loudness calibrated through MLT | `bop_audio`, `bop_edit`, `bop_run_agent`, `bop_qc` | Bang On Pro V1.8 + EBU R128 / ITU-R BS.1770-4 (Public-Standard) |
| `lib_aud_gentle_dialogue_cleanup` | Reduce background noise gently and improve dialogue clarity | `bop_audio`, `bop_edit`, `bop_run_agent`, `bop_qc` | Bang On Pro V1.8 + vidmoat/skills (Apache-2.0) |
| `lib_aud_multimic_level_balance` | Balance microphone loudness across speakers on multi-mic recordings | `bop_audio`, `bop_edit`, `bop_qc` | Bang On Pro V1.8 + EditAtlas/skills (Apache-2.0) |
| `lib_aud_music_bed_ducking` | Place a music bed and duck it cleanly underneath speech | `bop_place_asset`, `bop_edit`, `bop_audio`, `bop_qc` | Bang On Pro V1.8 + vidmoat/skills (Apache-2.0) |

### `colourist` (4 skills)

| Skill ID | Title | Tools | Provenance |
|---|---|---|---|
| `lib_col_natural_exposure_and_wb` | Correct exposure and white balance for natural skin tones | `bop_frames`, `bop_edit`, `bop_run_agent`, `bop_qc` | Bang On Pro V1.8 + vidmoat/skills (Apache-2.0) |
| `lib_col_multicam_shot_matching` | Match exposure, contrast, and white balance across multiple cameras | `bop_frames`, `bop_edit`, `bop_run_agent`, `bop_qc` | Bang On Pro V1.8 + kmilo93sd/agent-video-editor (MIT) |
| `lib_col_reference_look_transfer` | Match brightness, saturation, and warmth from an approved reference style | `bop_frames`, `bop_edit`, `bop_run_agent` | Bang On Pro V1.8 (GPL-3.0-only) |
| `lib_col_lut_application` | Apply an approved 3D LUT non-destructively via native avfilter.lut3d | `bop_media`, `bop_edit`, `bop_frames` | Bang On Pro V1.8 + Kdenlive/MLT (GPL-3.0-only) |

### `captions` (4 skills)

| Skill ID | Title | Tools | Provenance |
|---|---|---|---|
| `lib_cap_word_accurate_generation` | Generate accurate, readable captions locked to measured word edges | `bop_transcript`, `bop_run_agent`, `bop_qc` | Bang On Pro V1.8 + vidmoat/skills (Apache-2.0) |
| `lib_cap_uncertain_word_flagging` | Flag low-confidence words for quick editor review | `bop_transcript`, `bop_project`, `bop_edit` | Bang On Pro V1.8 (GPL-3.0-only) |
| `lib_cap_safe_margin_styling` | Style captions for high contrast inside title-safe margins | `bop_run_agent`, `bop_frames`, `bop_qc` | Bang On Pro V1.8 + AskEditor/ai-video-editing-skills (MIT) |
| `lib_cap_ripple_sync_after_edits` | Keep captions locked in sync after ripple deletes or section moves | `bop_project`, `bop_qc`, `bop_run_agent` | Bang On Pro V1.8 (GPL-3.0-only) |

### `graphics` (4 skills)

| Skill ID | Title | Tools | Provenance |
|---|---|---|---|
| `lib_gfx_animated_opening_title` | Create a concise animated opening title card grounded in the topic | `bop_add_graphic`, `bop_add_title`, `bop_frames`, `bop_qc` | Bang On Pro V1.8 + AskEditor/ai-video-editing-skills (MIT) |
| `lib_gfx_topic_section_headings` | Introduce key sections with concise animated topic cards | `bop_search`, `bop_add_graphic`, `bop_project`, `bop_qc` | Bang On Pro V1.8 + AskEditor/ai-video-editing-skills (MIT) |
| `lib_gfx_factual_callouts_and_stats` | Highlight spoken facts, phrases, or numbers with grounded text callouts | `bop_transcript`, `bop_add_graphic`, `bop_frames`, `bop_qc` | Bang On Pro V1.8 + kmilo93sd/agent-video-editor (MIT) |
| `lib_gfx_spoken_numbered_steps_and_lower_thirds` | Build numbered-step cards from spoken lists and lower thirds for speakers | `bop_transcript`, `bop_add_graphic`, `bop_add_title`, `bop_place_asset` | Bang On Pro V1.8 + AskEditor/ai-video-editing-skills (MIT) |

### `vfx` (4 skills)

| Skill ID | Title | Tools | Provenance |
|---|---|---|---|
| `lib_vfx_jump_cut_punch_ins` | Cover jump cuts and emphasise key lines with subtle face-aware punch-ins | `bop_punch_in`, `bop_search`, `bop_frames`, `bop_qc` | Bang On Pro V1.8 + AskEditor/ai-video-editing-skills (MIT) |
| `lib_vfx_face_tracked_vertical_reframe` | Reframe 16:9 footage into 9:16 vertical clips centred on the speaker's face | `bop_vertical`, `bop_frames`, `bop_qc` | Bang On Pro V1.8 + vidmoat/skills (Apache-2.0) |
| `lib_vfx_subtle_transitions` | Apply restrained transitions only where pacing or graphic cards warrant them | `bop_edit`, `bop_place_asset`, `bop_qc` | Bang On Pro V1.8 + FireRedTeam/FireRed-OpenStoryline (Apache-2.0) |
| `lib_vfx_subject_mask_and_blur` | Segment foreground subject for background blur or selective effects | `bop_run_agent`, `bop_edit`, `bop_frames` | Bang On Pro V1.8 + AskEditor/ai-video-editing-skills (MIT) |

### `quality_control` (4 skills)

| Skill ID | Title | Tools | Provenance |
|---|---|---|---|
| `lib_qc_timeline_integrity_audit` | Audit the real emitted timeline for gaps, empty cuts, A/V desync, and duration mismatch | `bop_qc`, `bop_project`, `bop_status` | Bang On Pro V1.8 + jdjf39/video-creator-skills (MIT) |
| `lib_qc_dead_air_and_clipped_word_audit` | Detect opening silence, residual dead air, and clipped words acoustically | `bop_qc`, `bop_audio`, `bop_transcript` | Bang On Pro V1.8 + EditAtlas/skills (Apache-2.0) |
| `lib_qc_caption_and_graphics_audit` | Check caption timing drift, tail overrun, and graphic/face/caption collisions | `bop_qc`, `bop_frames`, `bop_project` | Bang On Pro V1.8 + jdjf39/video-creator-skills (MIT) |
| `lib_qc_bounded_autofix_loop` | Run a bounded QC auto-fix loop (max 2 passes) and disclose remaining issues | `bop_qc`, `bop_remove_range`, `bop_edit`, `bop_run_agent` | Bang On Pro V1.8 (GPL-3.0-only) |

### `distribution` (4 skills)

| Skill ID | Title | Tools | Provenance |
|---|---|---|---|
| `lib_dist_youtube_native_master` | Export YouTube master at native source resolution, exact fps, and -14 LUFS | `bop_project`, `bop_audio`, `bop_run_agent`, `bop_qc` | Bang On Pro V1.8 + EditAtlas/skills (Apache-2.0) |
| `lib_dist_vertical_shorts_package` | Create 9:16 YouTube Shorts / Reels / TikTok clips from the best moments | `bop_search`, `bop_vertical`, `bop_frames`, `bop_qc` | Bang On Pro V1.8 + Melvynx/video-agent-skills + vidmoat/skills (MIT) |
| `lib_dist_captions_and_podcast_stems` | Deliver frame-accurate .srt captions and podcast audio-only masters | `bop_project`, `bop_audio`, `bop_run_agent` | Bang On Pro V1.8 (GPL-3.0-only) |
| `lib_dist_nle_interchange_otio_xml` | Export editable OpenTimelineIO (.otio) and XML for Premiere Pro / DaVinci Resolve | `bop_project`, `bop_run_agent`, `bop_qc` | Bang On Pro V1.8 + OpenTimelineIO + EditAtlas/skills (Apache-2.0) |

