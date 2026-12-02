"""Built-in validated editing skill library across all 14 Bang On Pro production agents.

Each skill is strictly declarative data (never executable code) capturing editorial craft,
tool routing, hard safety constraints, measurable validation checks, and GPL-3.0-compatible
provenance (see ``docs/v1.8/SKILL_LIBRARY_RESEARCH.md``).

SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from bangonpro.ai_engine.department.registry import AGENT_ORDER

GPL3_COMPATIBLE_LICENSES: frozenset[str] = frozenset({
    "GPL-3.0-only",
    "LGPL-2.1-or-later",
    "MIT",
    "Apache-2.0",
    "BSD-2-Clause",
    "BSD-3-Clause",
    "CC0-1.0",
    "Public-Standard",
})

ALLOWED_LIBRARY_TOOLS: frozenset[str] = frozenset({
    "bop_status",
    "bop_project",
    "bop_media",
    "bop_transcript",
    "bop_search",
    "bop_frames",
    "bop_audio",
    "bop_ops",
    "bop_agents",
    "bop_qc",
    "bop_edit",
    "bop_switch_camera",
    "bop_remove_range",
    "bop_move_range",
    "bop_place_asset",
    "bop_add_title",
    "bop_punch_in",
    "bop_add_graphic",
    "bop_history",
    "bop_lock",
    "bop_run_agent",
    "bop_revise",
    "bop_task",
    "bop_preview",
    "bop_learn",
    "bop_live",
    "bop_vertical",
})


@dataclass(frozen=True)
class LibrarySkill:
    id: str
    name: str
    agent: str
    title: str
    summary: str
    triggers: tuple[str, ...]
    applicability: dict[str, Any]
    inputs: tuple[str, ...]
    decision_logic: tuple[str, ...]
    tools: tuple[str, ...]
    constraints: tuple[str, ...]
    validation: tuple[str, ...]
    provenance: dict[str, str]

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        for k in ("triggers", "inputs", "decision_logic", "tools", "constraints", "validation"):
            d[k] = list(d[k])
        return d


def _prov(source: str, spdx: str, notes: str) -> dict[str, str]:
    return {"source": source, "license": spdx, "notes": notes}


# 56 validated skills: 4 specialist skills for each of the 14 production agents.
SKILL_LIBRARY: tuple[LibrarySkill, ...] = (
    # ================================================================== 1. executive (4)
    LibrarySkill(
        id="lib_exec_brief_decomposition",
        name="brief_decomposition_and_routing",
        agent="executive",
        title="Decompose plain-language or structured briefs into verified agent steps",
        summary="Parse long creative briefs into whole instructions (treating capitalised headings as context) and route each instruction to the owning specialist agent.",
        triggers=("brief", "full edit", "polished", "youtube video", "instructions", "plan", "story", "director"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("brief", "transcript", "media_inventory", "effective_profile"),
        decision_logic=(
            "Split structured briefs by sentences and bullets; never turn section headings like STORY AND PACING into executable instructions.",
            "Run deterministic specialists first, then inspect the emitted timeline ledger and send every remaining creative instruction verbatim to the Director.",
            "When an instruction is truly ambiguous with no safe default, ask exactly one concise question with a recommended default.",
        ),
        tools=("bop_status", "bop_agents", "bop_project", "bop_transcript", "bop_task", "bop_revise"),
        constraints=(
            "Never mark an instruction done unless the emitted timeline proves it with timecodes.",
            "Never partially execute an instruction containing clauses the deterministic rules do not understand.",
        ),
        validation=("coverage_ledger_matches_timeline", "no_unverified_done_claims", "qc_zero_blocking_defects"),
        provenance=_prov("Bang On Pro V1.8 + FireRedTeam/FireRed-OpenStoryline", "Apache-2.0", "Clean-room adaptation of structured editing workflow orchestration"),
    ),
    LibrarySkill(
        id="lib_exec_strongest_hook_opening",
        name="strongest_hook_opening_reorder",
        agent="executive",
        title="Open on the strongest clear statement or hook",
        summary="Locate the highest-impact statement in the transcript and ripple-move it to 0:00 as a cold open while preserving sentence boundaries.",
        triggers=("open", "hook", "strongest line", "strongest statement", "move", "start", "beginning", "cold open", "intro"),
        applicability={"formats": ["youtube_talking_head", "interview", "podcast_multicam", "video_essay"], "min_cameras": 1},
        inputs=("transcript", "highlights", "rough_cut_shots"),
        decision_logic=(
            "Score candidate statements for contrast, concrete stakes, or direct viewer relevance using transcript turns and highlight markers.",
            "Select full sentence boundaries with >=0.08 s acoustic quiet padding at both edges before calling bop_move_range to timeline start 0.0.",
            "Verify the remaining body still flows coherently without orphaned lead-in phrases.",
        ),
        tools=("bop_transcript", "bop_search", "bop_move_range", "bop_project", "bop_qc"),
        constraints=(
            "Never cut mid-word or leave a clipped onset at 0:00.",
            "Move picture, dialogue, and captions together as a linked ripple operation.",
        ),
        validation=("first_clip_starts_within_0_15s_of_speech", "no_clipped_word", "no_gaps_after_move"),
        provenance=_prov("Bang On Pro V1.8 + AskEditor/ai-video-editing-skills", "MIT", "Clean-room hook selection and timeline reorder workflow"),
    ),
    LibrarySkill(
        id="lib_exec_strong_ending_trim",
        name="strong_concluding_thought_ending",
        agent="executive",
        title="End cleanly on the strongest concluding thought",
        summary="Trim rambling sign-offs or trailing false starts so the programme ends cleanly on a requested or high-impact concluding line.",
        triggers=("end", "ending", "outro", "concluding", "finish on", "stop on", "close on", "last line"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("transcript", "rough_cut_shots"),
        decision_logic=(
            "Locate the target concluding sentence in bop_transcript using acoustic word boundaries.",
            "Remove trailing material after the final word's acoustic decay plus 0.12 s natural tail padding using bop_remove_range.",
            "Confirm no trailing captions or orphan graphics extend past the new programme end.",
        ),
        tools=("bop_transcript", "bop_search", "bop_remove_range", "bop_project", "bop_qc"),
        constraints=(
            "Never clip the final consonant or decay of the last spoken word.",
            "Never leave captions extending beyond the programme end.",
        ),
        validation=("no_clipped_word", "no_captions_after_programme", "words_at_end_matches_target"),
        provenance=_prov("Bang On Pro V1.8 + kmilo93sd/agent-video-editor", "MIT", "Clean-room editorial judgment for clean programme endings"),
    ),
    LibrarySkill(
        id="lib_exec_selection_scoped_revision",
        name="selection_scoped_revision_fencing",
        agent="executive",
        title="Scope edits strictly to the editor's selected range",
        summary="Fence revisions to a user-selected timeline range using temporary locks so clips outside the selection remain byte-identical.",
        triggers=("this part", "selected range", "selection", "between", "from", "punchier", "only change", "fence"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("selection_range", "timeline_state", "instruction"),
        decision_logic=(
            "When a selection [start, end) is active, temporarily lock [0, start) and [end, duration) before executing edits.",
            "Apply the requested pacing, framing, or graphic changes strictly inside [start, end) and record the scope on the job.",
            "Release temporary locks after verification while preserving any user-created locks.",
        ),
        tools=("bop_project", "bop_lock", "bop_revise", "bop_remove_range", "bop_punch_in", "bop_qc"),
        constraints=(
            "Zero edits may alter source in/out or timeline placement outside the selected range.",
            "User-placed manual locks must never be removed by agents.",
        ),
        validation=("outside_selection_unchanged", "inside_selection_modified", "qc_excuses_kept_pauses_outside_scope"),
        provenance=_prov("Bang On Pro V1.8 + vidmoat/skills", "Apache-2.0", "Clean-room targeted-tweak range isolation"),
    ),

    # ================================================================== 2. learning (4)
    LibrarySkill(
        id="lib_learn_recurring_pacing_preference",
        name="learn_recurring_pacing_preference",
        agent="learning",
        title="Detect recurring shot-length and pacing corrections across episodes",
        summary="Compare agent drafts with the editor's final projects across >=2 productions to propose versioned, rollback-safe profile updates.",
        triggers=("learn", "preference", "remember", "my style", "longer shots", "shorter shots", "recurring", "habit"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("draft_history", "editor_final_projects", "effective_profile"),
        decision_logic=(
            "Diff agent draft shot durations and cutaway rates against the editor's final saved sequence across at least two separate jobs.",
            "Only propose a preference update when the same directional adjustment recurs consistently (>=2 productions).",
            "Store approved preferences as versioned profile overlays with instant rollback to the prior version.",
        ),
        tools=("bop_learn", "bop_project", "bop_history"),
        constraints=(
            "Never modify code, neural weights, or QC blocking thresholds.",
            "Never activate a learned preference without explicit editor approval; acceptance runs must isolate their learning store.",
        ),
        validation=("held_out_episode_improves_metric", "no_qc_regressions", "rollback_restores_exact_prior_edit"),
        provenance=_prov("Bang On Pro V1.8", "GPL-3.0-only", "Native Bang On Pro T14 learning & versioned preference architecture"),
    ),
    LibrarySkill(
        id="lib_learn_reference_style_extraction",
        name="reference_style_profile_extraction",
        agent="learning",
        title="Extract editing rhythm, framing, colour, and card cadence from a reference video",
        summary="Analyse an approved reference video across its full duration (cuts at transitions, presenter-only colour, card share, loudness) into a reusable show style.",
        triggers=("reference", "style", "edit like", "match style", "kallaway", "template", "look like", "vibe"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("reference_video", "media_inventory"),
        decision_logic=(
            "Measure transitions and punch-ins directly at detected cuts net of camera motion rather than fixed intervals.",
            "Sample presenter frames across the full video for colour (brightness, saturation, warmth) so full-screen graphics never skew skin tones.",
            "Measure full-screen card share, median shot duration, and EBU R128 loudness to populate a reusable learned style profile.",
        ),
        tools=("bop_learn", "bop_frames", "bop_audio", "bop_run_agent"),
        constraints=(
            "Never copy copyrighted footage, logos, or text from reference videos.",
            "Skip macOS ._ resource-fork files when scanning profile directories on external drives.",
        ),
        validation=("styled_edit_moves_closer_to_reference_metrics", "zero_dimensions_regress", "qc_zero_blocking_defects"),
        provenance=_prov("Bang On Pro V1.8 + FireRedTeam/FireRed-OpenStoryline", "Apache-2.0", "Clean-room style profile extraction validated on T15"),
    ),
    LibrarySkill(
        id="lib_learn_protect_manual_edits",
        name="protect_manual_editor_trims",
        agent="learning",
        title="Detect and lock the editor's manual timeline edits before revising",
        summary="Diff the current timeline against the previous agent draft to automatically lock manually trimmed or rearranged ranges.",
        triggers=("manual edit", "my trim", "don't touch", "keep my edits", "protect", "lock", "hand trim"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("previous_draft", "current_timeline_state"),
        decision_logic=(
            "Compare clip source in/out points and positions against the last saved agent snapshot before applying any revision.",
            "Save a backup copy of the editor's version beside the draft and apply a protection lock over every manually modified range.",
            "Route revision edits around locked ranges so manual trims survive follow-up pacing passes.",
        ),
        tools=("bop_status", "bop_project", "bop_lock", "bop_learn"),
        constraints=(
            "Never overwrite or silently discard an editor's manual trim without explicit instruction.",
            "Only the editor may unlock a manually locked track or range.",
        ),
        validation=("manual_trim_survives_pacing_revision", "editor_backup_preserved", "locked_range_untouched"),
        provenance=_prov("Bang On Pro V1.8 + EditAtlas/skills", "Apache-2.0", "Clean-room non-destructive preservation of user edits (T7)"),
    ),
    LibrarySkill(
        id="lib_learn_skill_lifecycle_governance",
        name="learned_skill_validation_and_retirement",
        agent="learning",
        title="Validate acquired skills on a second production and retire brittle ones",
        summary="Promote learned skills only after QC verification on a different production and automatically retire skills that fail repeatedly.",
        triggers=("skill", "retire", "validate", "workflow", "reuse", "failover", "rollback skill"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("intelligence_store", "qc_report"),
        decision_logic=(
            "Keep newly acquired skills in candidate state until verified by QC on a second distinct production.",
            "Undo all edits immediately if a matched learned skill fails QC verification and fall back to the Director.",
            "Retire any skill whose failures reach >=2 and exceed successes, or immediately on editor request.",
        ),
        tools=("bop_learn", "bop_qc", "bop_history"),
        constraints=(
            "Never replay fixed clip cuts from one video onto a different video when deterministic rules handle the intent.",
            "Never allow executable code inside skill records.",
        ),
        validation=("failed_skill_fully_undone", "retired_skill_never_matched"),
        provenance=_prov("Bang On Pro V1.8", "GPL-3.0-only", "Native AWM-style skill lifecycle governance"),
    ),

    # ================================================================== 3. media_ingest (4)
    LibrarySkill(
        id="lib_ingest_native_timebase_conform",
        name="native_resolution_and_rational_fps_conform",
        agent="media_ingest",
        title="Conform sequence settings to source native resolution and exact rational frame rate",
        summary="Probe source clips first and lock sequence width, height, and exact rational fps (e.g. 60000/1001) before writing any frame numbers.",
        triggers=("frame rate", "fps", "4k", "resolution", "59.94", "conform", "settings", "profile", "ingest"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("input_media",),
        decision_logic=(
            "Probe every input with ffprobe to extract exact r_frame_rate / avg_frame_rate rational pairs and coded dimensions.",
            "Snap standard broadcast rates (e.g. 59.94 -> 60000/1001, 29.97 -> 30000/1001, 23.976 -> 24000/1001) and adopt the primary camera's native size.",
            "Never downscale to 1080p or coerce to 25 fps unless the editor explicitly asks for a different output format.",
        ),
        tools=("bop_media", "bop_project", "bop_run_agent"),
        constraints=(
            "All edit decisions must stay in seconds or exact rational time until timeline emission.",
            "Mixed-frame-rate inputs must be flagged clearly in media_inventory.",
        ),
        validation=("sequence_matches_source_resolution", "sequence_matches_exact_rational_fps"),
        provenance=_prov("Bang On Pro V1.8 + Kdenlive/MLT", "GPL-3.0-only", "Exact rational timebase conformance (T1.1 / Defect 1)"),
    ),
    LibrarySkill(
        id="lib_ingest_auto_format_detection",
        name="automatic_show_format_detection",
        agent="media_ingest",
        title="Select the right show format automatically from camera and speaker count",
        summary="Infer talking head, interview, or multicam podcast from the supplied footage rather than defaulting to a 4-camera preset.",
        triggers=("format", "profile", "talking head", "interview", "podcast", "auto detect", "camera count"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("input_media", "media_inventory"),
        decision_logic=(
            "Count distinct video camera inputs (ignoring audio-only stems and macOS ._ resource forks).",
            "Map 1 camera -> youtube_talking_head, 2 cameras -> interview, 3+ cameras -> podcast_multicam unless the editor chose an explicit profile.",
            "Compute content SHA-256 once per media file so downstream agents reuse cached probes and transcripts.",
        ),
        tools=("bop_media", "bop_status", "bop_run_agent"),
        constraints=(
            "Never re-hash or re-transcribe unchanged media across panels or follow-up revisions.",
            "Skip hidden ._ resource-fork files on ExFAT external drives.",
        ),
        validation=("profile_matches_camera_count", "analysis_cache_reused"),
        provenance=_prov("Bang On Pro V1.8 + EditAtlas/skills", "Apache-2.0", "Automatic media classification & single shared analysis cache (Defect 10)"),
    ),
    LibrarySkill(
        id="lib_ingest_proxy_and_storage_guard",
        name="4k_proxy_and_disk_space_guard",
        agent="media_ingest",
        title="Guard storage headroom and prepare safe edit proxies for 4K footage",
        summary="Verify free disk space before heavy renders and trigger background proxy generation for 4K+ media without altering master source links.",
        triggers=("4k", "proxy", "slow", "playback", "disk space", "storage", "decode", "smooth"),
        applicability={"formats": ["any"], "min_cameras": 1, "min_height": 2160},
        inputs=("media_inventory", "storage_root"),
        decision_logic=(
            "Check available free space on the project/render volume before starting long 4K renders; warn early when headroom is low.",
            "Generate edit proxies in the background for 4K media while keeping master exports bound to full-resolution source files.",
            "Validate decode integrity of every input stream before passing assets to Synchronisation.",
        ),
        tools=("bop_media", "bop_status", "bop_preview"),
        constraints=(
            "Never overwrite, transcode in place, or mutate original source files.",
            "Never allow a proxy file to be rendered as the final master export.",
        ),
        validation=("source_files_untouched", "master_export_uses_full_res_source"),
        provenance=_prov("Bang On Pro V1.8 + Kdenlive/MLT", "GPL-3.0-only", "Non-destructive 4K proxy and storage safety check"),
    ),
    LibrarySkill(
        id="lib_ingest_camera_role_classification",
        name="visual_camera_role_classification",
        agent="media_ingest",
        title="Classify unnamed camera angles from face framing rather than defaulting to wide",
        summary="Sample representative frames with YuNet face detection to infer close-up, two-shot, or wide camera roles automatically.",
        triggers=("camera role", "wide", "closeup", "angles", "framing", "seats", "faces", "unnamed cameras"),
        applicability={"formats": ["interview", "podcast_multicam", "panel"], "min_cameras": 2},
        inputs=("input_media", "face_detections"),
        decision_logic=(
            "Run YuNet face detection across sampled frames of each camera angle and ignore static poster/screen faces with zero motion.",
            "Assign camera roles (close-up, two-shot, wide) based on active face count and relative face area instead of labelling every unnamed camera 'wide'.",
            "Store persistent seat coordinates per camera so the Multicam Director can pair voices to moving mouths.",
        ),
        tools=("bop_media", "bop_frames", "bop_run_agent"),
        constraints=(
            "Filter out static background faces (posters, TV screens) so they are never treated as speakers.",
            "Never commit face frames or identifiable snapshots to public evidence.",
        ),
        validation=("camera_roles_assigned_accurately", "static_faces_excluded"),
        provenance=_prov("Bang On Pro V1.8", "GPL-3.0-only", "YuNet (MIT) face-seat camera classification validated on T8"),
    ),

    # ================================================================== 4. synchronisation (4)
    LibrarySkill(
        id="lib_sync_gcc_phat_multicam",
        name="audio_waveform_gcc_phat_sync",
        agent="synchronisation",
        title="Sync multi-camera angles and external recorders to sub-frame accuracy",
        summary="Use GCC-PHAT cross-correlation on decoded audio streams to align cameras and separate microphones within 1 frame.",
        triggers=("sync", "synchronise", "align", "multicam", "audio offset", "external mic", "drift", "clap"),
        applicability={"formats": ["interview", "podcast_multicam", "panel"], "min_cameras": 2},
        inputs=("media_inventory",),
        decision_logic=(
            "Compute GCC-PHAT delay estimates across multiple windows between the reference camera and every secondary camera or recorder.",
            "Verify peak correlation confidence and convert offsets into exact rational frame positions in the conformed sequence.",
            "Emit aligned import and sync metadata before Editorial Intelligence maps speech onto master time.",
        ),
        tools=("bop_media", "bop_audio", "bop_run_agent", "bop_qc"),
        constraints=(
            "Never guess sync offsets when correlation confidence is below threshold; report the low-confidence camera explicitly.",
            "Align to <=1 frame error across all cut boundaries.",
        ),
        validation=("sync_offset_within_1_frame", "no_av_desync_defect"),
        provenance=_prov("Bang On Pro V1.8 + jdjf39/video-creator-skills", "MIT", "GCC-PHAT multi-camera sync validated to 0 frames on T8"),
    ),
    LibrarySkill(
        id="lib_sync_clock_drift_compensation",
        name="long_recording_clock_drift_fit",
        agent="synchronisation",
        title="Detect and compensate clock drift on long multi-device recordings",
        summary="Fit multi-window audio lag across the full timeline to catch sample-clock drift and late camera starts.",
        triggers=("clock drift", "out of sync later", "long podcast", "drifts", "late start", "dropout"),
        applicability={"formats": ["interview", "podcast_multicam"], "min_cameras": 2},
        inputs=("media_inventory", "sync_result"),
        decision_logic=(
            "Sample correlation windows near the start, middle, and end of each camera stream to measure linear drift in ppm.",
            "Handle late-starting or mid-recording-stopped cameras cleanly by recording exact active coverage spans.",
            "Flag drift exceeding 1 frame across the programme so segmented resync or drift trim is applied.",
        ),
        tools=("bop_media", "bop_audio", "bop_run_agent", "bop_qc"),
        constraints=(
            "Never silently stretch dialogue pitch when compensating for camera drift.",
            "Keep A/V desync under 1 frame at start, middle, and end of the sequence.",
        ),
        validation=("multi_point_av_sync_passes", "coverage_spans_recorded"),
        provenance=_prov("Bang On Pro V1.8", "GPL-3.0-only", "Multi-window drift and late-start sync model"),
    ),
    LibrarySkill(
        id="lib_sync_shared_audio_mix_detection",
        name="shared_sound_mix_detection_and_pinning",
        agent="synchronisation",
        title="Detect when all cameras carry one shared audio mix and pin dialogue to one source",
        summary="Measure inter-camera level spread to detect identical shared mixes and keep dialogue on a single continuous audio source across angle cuts.",
        triggers=("shared audio", "same mix", "identical audio", "podcast mix", "audio glitch at cut", "clipped word at switch"),
        applicability={"formats": ["interview", "podcast_multicam"], "min_cameras": 2},
        inputs=("media_inventory", "sync_result"),
        decision_logic=(
            "Measure the level-difference spread between cameras; ~0 dB spread indicates one shared sound mix rather than separate mics.",
            "Pin the master dialogue track to one primary audio source across all picture angle switches to prevent splice clicks or word clipping.",
            "Signal Editorial Intelligence to use voice+face active-speaker attribution instead of mic-loudness diarisation.",
        ),
        tools=("bop_audio", "bop_media", "bop_run_agent"),
        constraints=(
            "Never switch audio sources mid-word when cameras share an identical mix.",
        ),
        validation=("single_continuous_dialogue_source", "zero_clipped_words_at_angle_switches"),
        provenance=_prov("Bang On Pro V1.8", "GPL-3.0-only", "Shared-mix detection validated on T8 podcast"),
    ),
    LibrarySkill(
        id="lib_sync_marker_timebase_mapping",
        name="footage_to_edit_marker_mapping",
        agent="synchronisation",
        title="Map footage-time markers accurately onto the edited timeline",
        summary="Keep source-time markers tagged with timebase=master and project them through the rough cut's edit map so no marker sits past the cut end.",
        triggers=("markers", "guides", "marker wrong time", "timebase", "footage time", "markers past end"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("transcript", "rough_cut_shots", "markers"),
        decision_logic=(
            "Store pre-cut analysis markers in master footage time so re-running rough cut never double-maps coordinates.",
            "Project markers into edited sequence time using marker_timebase; drop review markers on deleted speech and drop duplicate section markers.",
            "Clamp or place cut-moment setup/take markers at the edit point that replaced them.",
        ),
        tools=("bop_project", "bop_qc"),
        constraints=(
            "Zero timeline markers may sit at or beyond the edited sequence's last frame.",
            "Never emit single-speaker 'Review Diarisation' noise markers.",
        ),
        validation=("zero_markers_outside_cut", "no_single_speaker_diarisation_spam"),
        provenance=_prov("Bang On Pro V1.8", "GPL-3.0-only", "Native marker_timebase projection (T4 screenshot fix)"),
    ),

    # ================================================================== 5. editorial_intelligence (4)
    LibrarySkill(
        id="lib_ei_acoustic_word_refinement",
        name="whisper_plus_acoustic_word_edge_refinement",
        agent="editorial_intelligence",
        title="Refine Whisper word boundaries against actual acoustic sound energy",
        summary="Snap neural transcript word starts/ends to measured room-tone +6 dB acoustic onsets and suppress ghost words hallucinated over silence.",
        triggers=("transcribe", "transcript", "word timing", "whisper", "hallucination", "word boundaries", "speech"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("input_media", "model_dir"),
        decision_logic=(
            "Run the best installed local faster-whisper model (never silent VAD fallback when Whisper is installed).",
            "Collapse punctuation-only tokens and words with zero sustained acoustic energy (>6 dB over room floor) so Whisper hallucinations cannot hold pauses open.",
            "Prevent any single word token from spanning >0.6 s of internal silence.",
        ),
        tools=("bop_transcript", "bop_audio", "bop_run_agent"),
        constraints=(
            "Never publish placeholder captions or cut words using loudness-only VAD when a Whisper model is available.",
            "Always write fresh transcript.json even when loaded from cache.",
        ),
        validation=("zero_hallucinated_words_blocking_cuts", "caption_timing_within_2_frames"),
        provenance=_prov("Bang On Pro V1.8 + EditAtlas/skills", "Apache-2.0", "Acoustic word-edge refinement validated on T1/T1.7"),
    ),
    LibrarySkill(
        id="lib_ei_voice_face_active_speaker",
        name="voice_and_face_active_speaker_attribution",
        agent="editorial_intelligence",
        title="Attribute speakers from voice embeddings and mouth motion on shared-mix multicam",
        summary="Cluster voices with WeSpeaker ResNet34 and match each voice to the moving mouth in YuNet face tracks when cameras share one mix.",
        triggers=("speaker", "who is talking", "diarise", "diarisation", "voices", "four people", "shared mix"),
        applicability={"formats": ["interview", "podcast_multicam", "panel"], "min_cameras": 2},
        inputs=("transcript", "media_inventory", "sync_result"),
        decision_logic=(
            "When cameras share one sound mix, extract WeSpeaker ResNet34 voice embeddings and cluster with spectral eigengap (sampling 2,000 windows on long shows).",
            "Correlate each voice cluster with per-seat YuNet mouth motion across cameras, preferring closer angles over wides.",
            "Relabel the transcript word-by-word and emit active_speakers.json for the Multicam Director.",
        ),
        tools=("bop_transcript", "bop_frames", "bop_run_agent"),
        constraints=(
            "Verify WeSpeaker (CC BY 4.0) and YuNet (MIT) model SHA-256 checksums via the Model Manager catalogue.",
        ),
        validation=("speaker_turns_open_on_speaker", "speech_on_speaker_camera_gte_75pct"),
        provenance=_prov("Bang On Pro V1.8", "GPL-3.0-only", "WeSpeaker (CC BY 4.0) + YuNet (MIT) active speaker pipeline (T8)"),
    ),
    LibrarySkill(
        id="lib_ei_retake_and_false_start_detection",
        name="retake_and_false_start_detection",
        agent="editorial_intelligence",
        title="Detect flubbed takes, repeated sentences, and false starts",
        summary="Identify obvious retakes (>=6 words, >=70% in-order lexical match followed by a pause) so Rough Cut keeps the clean final take.",
        triggers=("retake", "false start", "flub", "repeated", "repetition", "second take", "stumble", "mistake"),
        applicability={"formats": ["youtube_talking_head", "course", "explainer", "interview"], "min_cameras": 1},
        inputs=("transcript",),
        decision_logic=(
            "Compare neighbouring utterances separated by pauses for >=6 words with >=70% ordered lexical overlap.",
            "Mark the aborted earlier attempt as a retake candidate while preserving the cleaner subsequent delivery.",
            "Flag low-confidence words (<50% ASR probability) with plain 'Check word' markers for editor review.",
        ),
        tools=("bop_transcript", "bop_search", "bop_remove_range"),
        constraints=(
            "Never delete intentional rhetorical repetition for emphasis; only remove clear aborted takes when asked by the brief or pacing rules.",
        ),
        validation=("flubbed_opening_removed", "no_meaning_lost", "uncertain_words_flagged"),
        provenance=_prov("Bang On Pro V1.8 + social-media-skills/video-editing-skill", "MIT", "Clean-room retake and false-start detection (T2)"),
    ),
    LibrarySkill(
        id="lib_ei_spoken_structure_and_highlights",
        name="spoken_structure_lists_and_highlights",
        agent="editorial_intelligence",
        title="Extract topic sections, quotable stats, and spoken numbered lists",
        summary="Index spoken facts, numbers, comparisons, and enumerated lists in timeline time so Graphics and Distribution never invent content.",
        triggers=("topics", "chapters", "highlights", "facts", "numbers", "stats", "list", "steps", "sections"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("transcript",),
        decision_logic=(
            "Segment the transcript into coherent topic sections with exact timeline start/end ranges.",
            "Extract verbatim spoken numbers, comparisons, and multi-item lists (filtering conversational filler like 'yeah, yeah, yeah').",
            "Score self-contained 15–60 s high-energy arcs as vertical-short candidates in the project search index.",
        ),
        tools=("bop_transcript", "bop_search", "bop_agents"),
        constraints=(
            "Never invent statistics, names, or quotations that do not appear verbatim in the transcript.",
        ),
        validation=("callouts_match_spoken_transcript", "spoken_list_verified_not_filler"),
        provenance=_prov("Bang On Pro V1.8 + EditAtlas/skills", "Apache-2.0", "Clean-room video-breakdown and factual indexing (T2/T11)"),
    ),

    # ================================================================== 6. multicam_director (4)
    LibrarySkill(
        id="lib_mc_active_speaker_switching",
        name="active_speaker_camera_switching",
        agent="multicam_director",
        title="Cut cleanly to the active speaker at the start of every turn",
        summary="Switch picture to the speaking participant's camera at turn onsets while respecting minimum shot duration and clean audio continuity.",
        triggers=("multicam", "active speaker", "switch camera", "cut to speaker", "podcast", "interview", "angle"),
        applicability={"formats": ["interview", "podcast_multicam", "panel"], "min_cameras": 2},
        inputs=("transcript", "active_speakers", "media_inventory", "effective_profile"),
        decision_logic=(
            "Cut to the incoming speaker's close/medium camera at the onset of each non-overlapping speaker turn.",
            "Enforce minimum shot duration (avoiding flash shots) while keeping >=75% of dialogue on the active speaker's angle.",
            "When switching to cover a rough-cut jump cut, place the angle switch exactly at the splice frame rather than straddling it.",
        ),
        tools=("bop_switch_camera", "bop_project", "bop_transcript", "bop_qc"),
        constraints=(
            "Never mirror picture-only camera switches onto the dialogue track.",
            "Never place a cutaway over the first moments of someone beginning to speak.",
        ),
        validation=("speaker_turns_open_on_speaker", "zero_flash_shots", "zero_empty_edit_points"),
        provenance=_prov("Bang On Pro V1.8 + vidmoat/skills", "Apache-2.0", "Clean-room podcast/interview active-speaker direction (T8)"),
    ),
    LibrarySkill(
        id="lib_mc_crosstalk_wide_reset",
        name="crosstalk_wide_shot_reset",
        agent="multicam_director",
        title="Cut to the wide shot during crosstalk and overlapping banter",
        summary="Detect multi-speaker overlaps and switch to the wide angle (when available) so viewers see all participants reacting together.",
        triggers=("crosstalk", "overlap", "wide shot", "talking over", "banter", "both speaking", "group shot"),
        applicability={"formats": ["interview", "podcast_multicam", "panel"], "min_cameras": 2, "requires_wide": True},
        inputs=("transcript", "media_inventory", "camera_plan"),
        decision_logic=(
            "Identify overlap intervals where >=2 speakers talk simultaneously in the diarised transcript.",
            "Route overlapping ranges to the wide camera when a wide angle exists; without a real wide, hold on whoever owns the floor rather than ping-ponging.",
            "Return cleanly to the solo speaker's angle once the overlap resolves.",
        ),
        tools=("bop_switch_camera", "bop_transcript", "bop_media", "bop_qc"),
        constraints=(
            "Never ping-pong rapidly between close-ups during <1 s backchannel overlaps.",
        ),
        validation=("crosstalk_covered_by_wide_when_available", "no_flash_shots"),
        provenance=_prov("Bang On Pro V1.8 + vidmoat/skills", "Apache-2.0", "Crosstalk wide-shot discipline validated on T8"),
    ),
    LibrarySkill(
        id="lib_mc_reaction_cutaways",
        name="listener_reaction_cutaway_pacing",
        agent="multicam_director",
        title="Add natural listener reaction shots without interrupting turn openings",
        summary="Insert timed listener reaction cutaways during long monologues and increase cutaway density when the editor asks for 'more reaction shots'.",
        triggers=("reaction", "reactions", "reaction shots", "cutaways", "more reactions", "listener", "nodding"),
        applicability={"formats": ["interview", "podcast_multicam", "panel"], "min_cameras": 2},
        inputs=("transcript", "camera_plan", "effective_profile"),
        decision_logic=(
            "On long single-speaker runs, insert 1.5–3.0 s cutaways to a listening angle at natural clause boundaries well after the speaker's turn onset.",
            "When revising for 'more reaction shots', shorten both maximum uninterrupted shot length and cutaway interval, and prevent the quality loop from overriding the requested rhythm.",
            "Return to the speaker before their next punchline or topic shift.",
        ),
        tools=("bop_switch_camera", "bop_revise", "bop_project", "bop_qc"),
        constraints=(
            "Never cover the opening of a new speaker turn with a reaction cutaway.",
            "Undo of a reaction-shot revision must restore the prior angle plan exactly.",
        ),
        validation=("reaction_cutaways_increased", "turns_still_open_on_speaker", "undo_exact"),
        provenance=_prov("Bang On Pro V1.8 + AskEditor/ai-video-editing-skills", "MIT", "Reaction cutaway pacing validated on T8"),
    ),
    LibrarySkill(
        id="lib_mc_host_intro_hold",
        name="hold_camera_during_section",
        agent="multicam_director",
        title="Hold a requested camera angle for a specific section (e.g. intro or outro)",
        summary="Override automatic angle switching over a named range such as 'stay on the host during the intro'.",
        triggers=("stay on", "hold on", "keep on host", "intro camera", "don't cut away", "lock angle"),
        applicability={"formats": ["interview", "podcast_multicam", "panel"], "min_cameras": 2},
        inputs=("transcript", "camera_plan", "instruction"),
        decision_logic=(
            "Resolve the requested section range (e.g. intro = first topic section or first N seconds) and target camera role.",
            "Apply bop_switch_camera across that range and optionally lock it against automated cutaway overrides.",
            "Confirm dialogue audio remains continuous and the target camera's colour grade travels with the clip.",
        ),
        tools=("bop_switch_camera", "bop_search", "bop_lock", "bop_qc"),
        constraints=(
            "Preserve camera-specific colour grade on the switched angle.",
        ),
        validation=("camera_at_range_matches_target", "no_av_desync"),
        provenance=_prov("Bang On Pro V1.8", "GPL-3.0-only", "Native targeted camera hold over named sections"),
    ),

    # ================================================================== 7. rough_cut (4)
    LibrarySkill(
        id="lib_rc_cut_all_silences",
        name="word_safe_silence_removal",
        agent="rough_cut",
        title="Cut all silences and setup delays with word-safe acoustic padding",
        summary="Trim head/tail dead air and remove pauses above threshold using acoustically refined word edges (~0.10 s padding) while keeping A/V identical.",
        triggers=("cut all the silences", "remove silence", "dead air", "jump cut", "silence", "setup delay", "trim pauses"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("transcript", "silence_intervals", "media_inventory"),
        decision_logic=(
            "Switch pause policy to remove (0.10 s padding around acoustically refined word edges) and trim head/tail to within 0.15 s of the first/last word.",
            "Merge contiguous same-source segments when nothing is removed so zero empty edit points are emitted.",
            "Apply identical source in/out ranges to linked picture and dialogue tracks and verify planned == actual frames ±1.",
        ),
        tools=("bop_revise", "bop_remove_range", "bop_project", "bop_qc"),
        constraints=(
            "Never clip any word's measured acoustic onset or decay.",
            "Never emit empty edit points, gaps, or mismatched A/V clip lists.",
        ),
        validation=("no_pause_over_0_35s", "zero_clipped_words", "av_clip_lists_identical", "every_edit_removes_time", "planned_equals_actual_duration"),
        provenance=_prov("Bang On Pro V1.8 + vidmoat/skills", "Apache-2.0", "Clean-room dead-air-cleanup validated on T1"),
    ),
    LibrarySkill(
        id="lib_rc_natural_pacing_and_beats",
        name="tighten_pacing_keep_natural_pauses",
        agent="rough_cut",
        title="Tighten pacing while preserving meaningful dramatic beats",
        summary="Compress long dead air and hesitant gaps while protecting deliberate pauses after questions or before punchlines.",
        triggers=("tighter", "punchier", "pacing", "natural pauses", "breathe", "tight youtube edit", "compress pauses"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("transcript", "effective_profile", "rough_cut_shots"),
        decision_logic=(
            "Classify each acoustic word gap against bounding transcript segments: protect short deliberate beats after questions or before punchlines.",
            "Compress dead air inside segments down to natural conversational spacing rather than jarring zero-gap jump cuts.",
            "Snap every cut point to the quietest acoustic frame beside the word boundary.",
        ),
        tools=("bop_revise", "bop_remove_range", "bop_project", "bop_qc"),
        constraints=(
            "Respect any manually locked ranges or user trims.",
            "Never report a deliberate pause as dead air while it plays within +0.15 s of plan.",
        ),
        validation=("no_clipped_words", "no_gaps", "deliberate_pauses_preserved"),
        provenance=_prov("Bang On Pro V1.8 + vidmoat/skills", "Apache-2.0", "Clean-room pacing & beat preservation"),
    ),
    LibrarySkill(
        id="lib_rc_filler_word_removal",
        name="disfluency_and_filler_removal",
        agent="rough_cut",
        title="Remove verbal fillers ('um', 'uh', 'er') cleanly without word clipping",
        summary="Locate isolated verbal disfluencies in the word-level transcript and ripple-delete only those with clean acoustic separation.",
        triggers=("remove the ums", "ums", "uhs", "fillers", "filler words", "disfluencies", "clean up speech"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("transcript", "rough_cut_shots"),
        decision_logic=(
            "Scan word-level transcript for standalone filler tokens ('um', 'uh', 'erm', 'uhh') using acoustic word boundaries.",
            "Ripple-remove fillers that have safe non-overlapping boundaries with adjacent words, keeping A/V linked and captions updated.",
            "Skip fillers fused acoustically into the next word rather than clipping a real word; note skipped instances honestly.",
        ),
        tools=("bop_transcript", "bop_remove_range", "bop_project", "bop_qc"),
        constraints=(
            "Never clip an adjacent spoken word to force a filler cut.",
            "Undo must restore the exact pre-removal cut in one step.",
        ),
        validation=("filler_count_reduced", "zero_clipped_words", "av_sync_intact"),
        provenance=_prov("Bang On Pro V1.8 + social-media-skills/video-editing-skill", "MIT", "Clean-room disfluency cleanup validated on T3"),
    ),
    LibrarySkill(
        id="lib_rc_linked_j_l_cuts",
        name="linked_edits_and_intentional_j_l_cuts",
        agent="rough_cut",
        title="Keep A/V strictly linked by default and allow explicit J/L cuts cleanly",
        summary="Mirror trims, moves, splits, and deletes across linked A/V tracks unless unlinked J/L overlap is explicitly planned.",
        triggers=("j cut", "l cut", "audio lead", "overlap audio", "linked edit", "dialogue bridge", "smooth cut"),
        applicability={"formats": ["interview", "podcast_multicam", "documentary", "youtube_talking_head"], "min_cameras": 1},
        inputs=("rough_cut_shots", "transcript"),
        decision_logic=(
            "Default every rough-cut mutation to linked picture+dialogue operations so A/V clip lists stay locked in sync.",
            "When applying an intentional J-cut or L-cut across a scene or camera boundary, mark the picture trim explicitly unlinked while keeping master audio continuous.",
            "Verify with QC that no accidental A/V offset or empty edit point was introduced.",
        ),
        tools=("bop_edit", "bop_project", "bop_qc"),
        constraints=(
            "Never split picture from its own dialogue unintentionally.",
            "Every unlinked picture overlap must land on continuous valid media with zero black frames.",
        ),
        validation=("no_accidental_av_desync", "no_picture_gaps"),
        provenance=_prov("Bang On Pro V1.8 + vidmoat/skills", "Apache-2.0", "Clean-room J/L cut discipline with linked-edit safety"),
    ),

    # ================================================================== 8. audio_engineer (4)
    LibrarySkill(
        id="lib_aud_ebu_r128_loudness_calibration",
        name="ebu_r128_mlt_calibrated_loudness",
        agent="audio_engineer",
        title="Normalise dialogue to target EBU R128 loudness calibrated through MLT",
        summary="Measure dialogue loudness through MLT's actual dynamic_loudness render chain and trim gain so YouTube masters land at -14 LUFS ±1 (peaks <= -1 dBTP).",
        triggers=("loudness", "lufs", "volume", "too quiet", "too loud", "normalise", "normalize", "audio levels", "-14"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("rough_cut_shots", "effective_profile"),
        decision_logic=(
            "Stage pre-normalisation gain for quiet dialogue (e.g. -32 dBFS) before dynamic loudness so speech reaches target without pumping.",
            "Render the draft's audio-only stream through MLT to measure actual integrated LUFS and true peak, then apply the exact residual trim.",
            "Target -14.0 LUFS ±1.0 for YouTube/social and -16.0 LUFS ±1.0 for stereo podcasts, keeping true peaks <= -1.0 dBTP.",
        ),
        tools=("bop_audio", "bop_edit", "bop_run_agent", "bop_qc"),
        constraints=(
            "Never rely solely on ffmpeg loudnorm as a proxy for MLT dynamic_loudness without calibration.",
            "Never clip true peaks above -1.0 dBTP.",
        ),
        validation=("integrated_lufs_within_1_db_of_target", "true_peak_lte_minus_1_dbtp"),
        provenance=_prov("Bang On Pro V1.8 + EBU R128 / ITU-R BS.1770-4", "Public-Standard", "MLT-calibrated loudness chain validated on T2/T10/T15"),
    ),
    LibrarySkill(
        id="lib_aud_gentle_dialogue_cleanup",
        name="gentle_denoise_and_speech_clarity",
        agent="audio_engineer",
        title="Reduce background noise gently and improve dialogue clarity",
        summary="Apply measured noise reduction, high-pass rumble removal, and light speech EQ/compression without robotic artifacts.",
        triggers=("denoise", "background noise", "hiss", "hum", "clean audio", "speech clarity", "crisp voice", "room noise"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("rough_cut_shots", "audio_metrics"),
        decision_logic=(
            "Measure room-tone noise floor from non-speech gaps before choosing denoise strength.",
            "Apply gentle high-pass filtering (~80 Hz) and moderate afftdn/RNNoise suppression only when noise floor warrants it.",
            "Verify post-chain speech loudness and clarity via bop_audio.",
        ),
        tools=("bop_audio", "bop_edit", "bop_run_agent", "bop_qc"),
        constraints=(
            "Never over-denoise clean studio dialogue into underwater or metallic artifacts.",
        ),
        validation=("noise_floor_reduced_without_clipping", "loudness_within_target"),
        provenance=_prov("Bang On Pro V1.8 + vidmoat/skills", "Apache-2.0", "Clean-room audio-cleanup chain"),
    ),
    LibrarySkill(
        id="lib_aud_multimic_level_balance",
        name="per_speaker_microphone_balancing",
        agent="audio_engineer",
        title="Balance microphone loudness across speakers on multi-mic recordings",
        summary="Compute per-camera/per-speaker dialogue LUFS and apply clip/track gain trims to eliminate jarring volume jumps at cuts.",
        triggers=("balance mics", "level jump", "speaker quieter", "guest too quiet", "host too loud", "match audio"),
        applicability={"formats": ["interview", "podcast_multicam", "panel"], "min_cameras": 2},
        inputs=("rough_cut_shots", "per_camera_gain_trim_db"),
        decision_logic=(
            "Skip per-camera re-balancing when all cameras carry a single shared sound mix.",
            "For separate microphones, measure each speaker's integrated dialogue level and apply per-source gain trim before the master bus.",
            "Confirm QC reports zero level-jump defects across cuts.",
        ),
        tools=("bop_audio", "bop_edit", "bop_qc"),
        constraints=(
            "Never boost an idle background mic during another speaker's turn.",
        ),
        validation=("zero_level_jump_defects", "balanced_speaker_lufs"),
        provenance=_prov("Bang On Pro V1.8 + EditAtlas/skills", "Apache-2.0", "Multi-mic dialogue level matching"),
    ),
    LibrarySkill(
        id="lib_aud_music_bed_ducking",
        name="dialogue_aware_music_bed_ducking",
        agent="audio_engineer",
        title="Place a music bed and duck it cleanly underneath speech",
        summary="Set background music levels well beneath dialogue (-22 to -28 LUFS under speech) with smooth fade ramps around pauses and endings.",
        triggers=("music", "music bed", "background music", "duck", "ducking", "soundtrack", "lower music"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("transcript", "music_asset", "rough_cut_shots"),
        decision_logic=(
            "Place approved music asset on a dedicated audio bed track with smooth fade-in/out.",
            "Attenuate music by 14–20 dB beneath spoken dialogue turns so speech intelligibility stays dominant.",
            "Re-measure combined master loudness to confirm target LUFS and peak headroom hold.",
        ),
        tools=("bop_place_asset", "bop_edit", "bop_audio", "bop_qc"),
        constraints=(
            "Never place unapproved or unverified music files; only use assets in approved project folders.",
            "Music must never mask dialogue clarity or push true peak above -1.0 dBTP.",
        ),
        validation=("dialogue_dominates_music_bed", "master_loudness_on_target"),
        provenance=_prov("Bang On Pro V1.8 + vidmoat/skills", "Apache-2.0", "Clean-room audio-ducking & music-bed skill"),
    ),

    # ================================================================== 9. colourist (4)
    LibrarySkill(
        id="lib_col_natural_exposure_and_wb",
        name="natural_exposure_and_white_balance",
        agent="colourist",
        title="Correct exposure and white balance for natural skin tones",
        summary="Analyse sampled presenter frames and apply native lift_gamma_gain adjustments for balanced contrast and natural skin tones.",
        triggers=("colour", "color", "exposure", "white balance", "skin tones", "brighten", "dark", "natural colour", "grade"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("media_inventory", "rough_cut_shots", "colour_rules"),
        decision_logic=(
            "Sample presenter video frames (excluding title cards and black transitions) to measure luminance, RGB channel balance, and saturation.",
            "Compute conservative lift/gamma/gain corrections so midtones and skin tones sit naturally without clipping highlights or crushing shadows.",
            "Attach native Kdenlive lift_gamma_gain filters so the editor can fine-tune every parameter afterwards.",
        ),
        tools=("bop_frames", "bop_edit", "bop_run_agent", "bop_qc"),
        constraints=(
            "Never apply destructive baked-in colour transforms; keep grades as editable native MLT filters.",
            "Never push unnatural orange/magenta skin cast.",
        ),
        validation=("natural_skin_tones_preserved", "no_clipped_highlights_or_crushed_blacks"),
        provenance=_prov("Bang On Pro V1.8 + vidmoat/skills", "Apache-2.0", "Clean-room primary colour correction (T2)"),
    ),
    LibrarySkill(
        id="lib_col_multicam_shot_matching",
        name="multicam_camera_colour_matching",
        agent="colourist",
        title="Match exposure, contrast, and white balance across multiple cameras",
        summary="Compute per-camera frame statistics and align secondary camera grades to the primary hero camera so cuts feel seamless.",
        triggers=("match cameras", "match colour", "cam 2 looks different", "shot match", "colour consistency", "multicam grade"),
        applicability={"formats": ["interview", "podcast_multicam", "panel"], "min_cameras": 2},
        inputs=("media_inventory", "rough_cut_shots"),
        decision_logic=(
            "Designate the primary well-exposed camera as the colour reference.",
            "Compute luminance and white-balance deltas for every other camera and emit per-camera lift_gamma_gain filters.",
            "Ensure any subsequent camera switch carries that camera's matched grade automatically.",
        ),
        tools=("bop_frames", "bop_edit", "bop_run_agent", "bop_qc"),
        constraints=(
            "Never mirror colour effects onto dialogue audio tracks.",
        ),
        validation=("zero_colour_consistency_defects", "camera_grades_preserved_on_switches"),
        provenance=_prov("Bang On Pro V1.8 + kmilo93sd/agent-video-editor", "MIT", "Clean-room multi-camera shot matching"),
    ),
    LibrarySkill(
        id="lib_col_reference_look_transfer",
        name="reference_style_colour_grade",
        agent="colourist",
        title="Match brightness, saturation, and warmth from an approved reference style",
        summary="Apply subtle primary colour adjustments derived from a reference video's presenter frames without distorting skin tones.",
        triggers=("reference colour", "look", "warmth", "saturation", "moody", "cinematic", "match grade"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("effective_profile", "rough_cut_shots"),
        decision_logic=(
            "Read target brightness, saturation, and warmth measured from presenter-only frames of the learned reference style.",
            "Apply bounded native lift_gamma_gain and saturation adjustments toward the reference targets.",
            "Verify on rendered frames via bop_frames that brightness, saturation, and warmth moved closer to the reference.",
        ),
        tools=("bop_frames", "bop_edit", "bop_run_agent"),
        constraints=(
            "Only sample presenter frames from references; ignore full-screen graphic cards when computing colour targets.",
        ),
        validation=("colour_metrics_closer_to_reference", "editable_mlt_filters_present"),
        provenance=_prov("Bang On Pro V1.8", "GPL-3.0-only", "Reference-style colour matching validated on T15"),
    ),
    LibrarySkill(
        id="lib_col_lut_application",
        name="non_destructive_lut_application",
        agent="colourist",
        title="Apply an approved 3D LUT non-destructively via native avfilter.lut3d",
        summary="Attach a user-supplied .cube/.3dl LUT from approved folders with controllable intensity as an editable native filter.",
        triggers=("lut", "cube", "log", "slog", "rec709", "film look", "apply lut"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("lut_asset", "rough_cut_shots"),
        decision_logic=(
            "Verify the LUT file exists inside an approved project folder and has a supported extension (.cube, .3dl).",
            "Attach avfilter.lut3d to target video clips before secondary/trim adjustments.",
            "Inspect rendered sample frames via bop_frames to verify exposure stays within legal range.",
        ),
        tools=("bop_media", "bop_edit", "bop_frames"),
        constraints=(
            "Never load LUT paths outside approved folders.",
            "Never bake LUTs into source footage.",
        ),
        validation=("lut_filter_attached_cleanly", "frames_render_without_error"),
        provenance=_prov("Bang On Pro V1.8 + Kdenlive/MLT", "GPL-3.0-only", "Native MLT avfilter.lut3d workflow"),
    ),

    # ================================================================== 10. captions (4)
    LibrarySkill(
        id="lib_cap_word_accurate_generation",
        name="word_accurate_caption_generation",
        agent="captions",
        title="Generate accurate, readable captions locked to measured word edges",
        summary="Build short 1–2 line caption cues timed to acoustically refined word starts/ends with zero cue overlaps and exact .srt export.",
        triggers=("captions", "subtitles", "add captions", "srt", "timed text", "transcribe captions"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("transcript", "rough_cut_shots", "caption_style"),
        decision_logic=(
            "Require a neural Whisper word-level transcript (refuse to publish placeholder VAD captions).",
            "Map word starts continuously across camera switches and break cues into short readable phrases within safe margins.",
            "Clamp cue end times so adjacent cues never overlap, even during rapid crosstalk.",
        ),
        tools=("bop_transcript", "bop_run_agent", "bop_qc"),
        constraints=(
            "Every cue must start within ±2 frames of ground-truth word onset and never overlap the next cue.",
            "Exported .srt must match timeline captions frame for frame.",
        ),
        validation=("caption_timing_within_2_frames", "zero_overlapping_cues", "srt_matches_timeline_frame_for_frame"),
        provenance=_prov("Bang On Pro V1.8 + vidmoat/skills", "Apache-2.0", "Clean-room caption-styling & acoustic timing (T1.7/T10)"),
    ),
    LibrarySkill(
        id="lib_cap_uncertain_word_flagging",
        name="flag_uncertain_words_for_review",
        agent="captions",
        title="Flag low-confidence words for quick editor review",
        summary="Mark transcript words with ASR confidence below 50% using plain 'Check word' markers so editors can fix proper nouns in seconds.",
        triggers=("uncertain words", "flag words", "check spelling", "proper nouns", "confidence", "review captions"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("transcript", "rough_cut_shots"),
        decision_logic=(
            "Inspect per-word ASR probability from faster-whisper on every word surviving into the edited sequence.",
            "Emit concise plain-English 'Check word: <word>' timeline markers for words below 0.50 confidence (no raw JSON or internal codes).",
            "Drop markers for words that were cut out during Rough Cut.",
        ),
        tools=("bop_transcript", "bop_project", "bop_edit"),
        constraints=(
            "Never emit raw confidence jargon like 'Review Diarisation (0.67)' in user-facing markers.",
        ),
        validation=("low_confidence_words_flagged", "no_markers_outside_cut"),
        provenance=_prov("Bang On Pro V1.8", "GPL-3.0-only", "Plain-language uncertain-word review markers (T2 / Defect 11)"),
    ),
    LibrarySkill(
        id="lib_cap_safe_margin_styling",
        name="high_contrast_safe_margin_captions",
        agent="captions",
        title="Style captions for high contrast inside title-safe margins",
        summary="Configure readable typography, strong backdrop/stroke contrast, and bottom safe-zone placement clear of faces and social UI chrome.",
        triggers=("caption style", "font", "safe margins", "contrast", "readable captions", "tiktok captions", "shorts captions"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("caption_style", "aspect_ratio"),
        decision_logic=(
            "Place 16:9 captions in the lower safe band (<=2 lines, <=42 chars/line) with high-contrast outline/shadow.",
            "For 9:16 vertical shorts, raise captions into the upper-lower third above platform UI buttons and below the speaker's chin.",
            "Ensure captions remain editable timeline subtitle entries rather than permanently burned-in pixels unless requested at export.",
        ),
        tools=("bop_run_agent", "bop_frames", "bop_qc"),
        constraints=(
            "Captions must never overlap faces or graphics cards.",
        ),
        validation=("captions_within_safe_margins", "no_graphic_caption_overlap"),
        provenance=_prov("Bang On Pro V1.8 + AskEditor/ai-video-editing-skills", "MIT", "Clean-room high-contrast safe-margin caption layout"),
    ),
    LibrarySkill(
        id="lib_cap_ripple_sync_after_edits",
        name="ripple_sync_captions_after_cuts",
        agent="captions",
        title="Keep captions locked in sync after ripple deletes or section moves",
        summary="Update and re-verify every caption cue whenever bop_remove_range or bop_move_range reshapes the timeline.",
        triggers=("captions out of sync", "resync captions", "caption drift", "fix captions", "shifted captions"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("timeline_state", "transcript"),
        decision_logic=(
            "Whenever dialogue ranges are removed or reordered, ripple-shift all downstream captions by the exact rational delta.",
            "Trim or drop cues belonging to removed ranges and re-run QC caption-drift checks across the entire sequence.",
        ),
        tools=("bop_project", "bop_qc", "bop_run_agent"),
        constraints=(
            "No caption cue may drift past ±2 frames or extend past programme duration after any edit.",
        ),
        validation=("zero_caption_drift_defects", "zero_captions_after_programme"),
        provenance=_prov("Bang On Pro V1.8", "GPL-3.0-only", "Linked caption ripple sync"),
    ),

    # ================================================================== 11. graphics (4)
    LibrarySkill(
        id="lib_gfx_animated_opening_title",
        name="animated_opening_title_card",
        agent="graphics",
        title="Create a concise animated opening title card grounded in the topic",
        summary="Generate an editable native Kdenlive title card on V2 at the start of the edit with clean bold typography and smooth entrance/exit.",
        triggers=("title", "title card", "opening title", "add a title", "headline", "intro title"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("brief", "transcript", "graphics_rules"),
        decision_logic=(
            "Use the editor's requested title text verbatim when given, or distil a crisp 3–7 word headline from the opening speech.",
            "Place via bop_add_graphic (kind=title_card) or bop_add_title on V2 near 0:00 for 3.0–5.0 s with smooth fade/slide entrance and exit.",
            "Verify the title is rendered on V2 and clear of the speaker's eyes/mouth.",
        ),
        tools=("bop_add_graphic", "bop_add_title", "bop_frames", "bop_qc"),
        constraints=(
            "Never leave template placeholder text (e.g. 'Title Here', 'Lorem Ipsum') on the timeline.",
            "Title must be a native editable kdenlivetitle clip.",
        ),
        validation=("title_at_opening_verified", "no_template_placeholders", "no_face_or_caption_overlap"),
        provenance=_prov("Bang On Pro V1.8 + AskEditor/ai-video-editing-skills", "MIT", "Clean-room opening headline & title card workflow (T2/T3)"),
    ),
    LibrarySkill(
        id="lib_gfx_topic_section_headings",
        name="animated_topic_section_headings",
        agent="graphics",
        title="Introduce key sections with concise animated topic cards",
        summary="Place consistent animated section headings on V2 at major topic shifts identified from the transcript.",
        triggers=("topic cards", "section headings", "chapters", "chapter cards", "headings", "key sections"),
        applicability={"formats": ["youtube_talking_head", "explainer", "course", "interview"], "min_cameras": 1},
        inputs=("story_sections", "transcript", "graphics_rules"),
        decision_logic=(
            "Identify >=2 distinct topic shifts in the edited timeline using story_sections and transcript phrasing.",
            "Emit concise 2–5 word topic_card graphics via bop_add_graphic positioned consistently clear of face and captions.",
            "Space headings cleanly so no two graphics collide on V2.",
        ),
        tools=("bop_search", "bop_add_graphic", "bop_project", "bop_qc"),
        constraints=(
            "Use consistent typography, colour palette, and safe positioning across all headings.",
            "Never overlap captions or cover the speaker's face.",
        ),
        validation=("at_least_2_topic_headings_on_timeline", "no_overlapping_graphics"),
        provenance=_prov("Bang On Pro V1.8 + AskEditor/ai-video-editing-skills", "MIT", "Clean-room chapter/topic card placement (T2)"),
    ),
    LibrarySkill(
        id="lib_gfx_factual_callouts_and_stats",
        name="spoken_fact_callouts_and_stat_cards",
        agent="graphics",
        title="Highlight spoken facts, phrases, or numbers with grounded text callouts",
        summary="Build callout and stat cards strictly from numbers or phrases actually spoken in the transcript, timed to the moment they are said.",
        triggers=("callout", "callouts", "stat card", "numbers", "highlight phrase", "quote card", "motion graphics"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("transcript", "highlights", "graphics_rules"),
        decision_logic=(
            "Extract verbatim phrases, figures, or comparisons directly from bop_transcript with their exact timeline timestamps.",
            "Place callout or stat_card graphics via bop_add_graphic aligned to when the speaker states the fact, lasting 2.5–4.5 s.",
            "Position in the open frame quadrant opposite the speaker's face and above captions.",
        ),
        tools=("bop_transcript", "bop_add_graphic", "bop_frames", "bop_qc"),
        constraints=(
            "NEVER invent facts, statistics, names, or quotations not spoken in the recording.",
            "Keep graphics clear of the speaker's face and captions.",
        ),
        validation=("every_callout_grounded_in_transcript", "zero_face_or_caption_overlap"),
        provenance=_prov("Bang On Pro V1.8 + kmilo93sd/agent-video-editor", "MIT", "Grounded factual callouts validated on T2"),
    ),
    LibrarySkill(
        id="lib_gfx_spoken_numbered_steps_and_lower_thirds",
        name="numbered_steps_and_speaker_lower_thirds",
        agent="graphics",
        title="Build numbered-step cards from spoken lists and lower thirds for speakers",
        summary="Detect real spoken enumerations to create numbered-step graphics, and place lower thirds only when speaker names are known (asking once if unknown).",
        triggers=("numbered steps", "checklist", "diagram", "list", "lower third", "name tag", "speaker name", "b-roll"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("transcript", "speaker_names", "graphics_rules"),
        decision_logic=(
            "Detect genuine multi-item spoken lists (filtering filler repetitions) and render them as a numbered_list graphic at the exact timestamp they are spoken.",
            "When nothing in the speech is an actual list, leave an honest note for the editor rather than fabricating steps.",
            "For lower thirds, use known speaker names; if names are unknown, ask the editor once rather than printing 'SPEAKER_00'.",
        ),
        tools=("bop_transcript", "bop_add_graphic", "bop_add_title", "bop_place_asset"),
        constraints=(
            "Never print raw speaker IDs ('SPEAKER_00') on a lower third.",
            "A numbered steps graphic must contain >=2 real spoken items.",
        ),
        validation=("numbered_list_matches_spoken_items", "no_raw_speaker_ids_on_screen"),
        provenance=_prov("Bang On Pro V1.8 + AskEditor/ai-video-editing-skills", "MIT", "Spoken numbered steps & lower thirds validated on T11"),
    ),

    # ================================================================== 12. vfx (4)
    LibrarySkill(
        id="lib_vfx_jump_cut_punch_ins",
        name="face_aware_jump_cut_punch_ins",
        agent="vfx",
        title="Cover jump cuts and emphasise key lines with subtle face-aware punch-ins",
        summary="Apply subtle 1.08x–1.15x transform punch-ins centred on the speaker's face to disguise jump cuts and emphasise key statements.",
        triggers=("punch in", "punch-in", "zoom in", "zoom", "jump cut", "emphasise", "emphasize", "framing", "scale"),
        applicability={"formats": ["youtube_talking_head", "explainer", "interview"], "min_cameras": 1},
        inputs=("rough_cut_shots", "face_detections", "transcript"),
        decision_logic=(
            "Identify jump cuts and key emphasis lines requested by the brief or editor (e.g. \"zoom in when I say 'not even close'\").",
            "Compute face-safe transform framing via department/reframe.py at 1.08x–1.15x scale so headroom stays comfortable and eyes remain near the upper third.",
            "Apply via bop_punch_in with clean audio continuity (sound untouched) and vary framing deliberately across alternating shots.",
        ),
        tools=("bop_punch_in", "bop_search", "bop_frames", "bop_qc"),
        constraints=(
            "Never crop the top of the speaker's head or push the face out of frame.",
            "Never disturb dialogue sync when splitting picture for a punch-in.",
        ),
        validation=("jump_cuts_covered_by_punch_ins", "face_comfortably_composed", "audio_untouched"),
        provenance=_prov("Bang On Pro V1.8 + AskEditor/ai-video-editing-skills", "MIT", "Face-aware punch-ins validated on T2/T3"),
    ),
    LibrarySkill(
        id="lib_vfx_face_tracked_vertical_reframe",
        name="face_centred_9_16_reframe",
        agent="vfx",
        title="Reframe 16:9 footage into 9:16 vertical clips centred on the speaker's face",
        summary="Track active face/head coordinates across each highlight segment so 9:16 vertical shorts never clip the speaker at the frame edge.",
        triggers=("reframe", "9:16", "vertical", "shorts", "reels", "tiktok", "portrait", "face centered"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("rough_cut_shots", "face_detections", "highlights"),
        decision_logic=(
            "Detect the active speaker's face/head bounding box across the clip using YuNet and smooth horizontal pan keyframes.",
            "Crop 9:16 window around the smoothed head centre with safe headroom rather than a blind centre crop.",
            "Inspect rendered sample frames via bop_frames to confirm the face is cleanly framed.",
        ),
        tools=("bop_vertical", "bop_frames", "bop_qc"),
        constraints=(
            "Never cut off the speaker's face at the left or right frame edge.",
        ),
        validation=("face_framed_in_9_16_render", "vertical_aspect_exact_9_16"),
        provenance=_prov("Bang On Pro V1.8 + vidmoat/skills", "Apache-2.0", "Face-centred 9:16 reframing validated on T10"),
    ),
    LibrarySkill(
        id="lib_vfx_subtle_transitions",
        name="restrained_editorial_transitions",
        agent="vfx",
        title="Apply restrained transitions only where pacing or graphic cards warrant them",
        summary="Keep dialogue cuts clean hard cuts by default and use smooth fades/dissolves only for graphic overlays, topic changes, or explicit requests.",
        triggers=("transition", "dissolve", "fade", "fade in", "fade out", "crossfade", "smooth entrance"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("rough_cut_shots", "graphics_rules"),
        decision_logic=(
            "Use clean frame-accurate hard cuts between talking-head dialogue shots unless the style profile or editor asks for dissolves.",
            "Apply 0.25–0.50 s fades on graphic entrances/exits and B-roll overlays.",
            "Avoid gimmicky transitions that break dialogue clarity or create black flashes.",
        ),
        tools=("bop_edit", "bop_place_asset", "bop_qc"),
        constraints=(
            "Never create black frames or flash frames at transition boundaries.",
        ),
        validation=("no_black_frames", "transition_at_verified"),
        provenance=_prov("Bang On Pro V1.8 + FireRedTeam/FireRed-OpenStoryline", "Apache-2.0", "Clean-room restrained transition discipline"),
    ),
    LibrarySkill(
        id="lib_vfx_subject_mask_and_blur",
        name="subject_segmentation_and_selective_blur",
        agent="vfx",
        title="Segment foreground subject for background blur or selective effects",
        summary="Run local subject segmentation when explicitly requested to isolate a speaker for background blur or behind-subject graphics.",
        triggers=("blur background", "mask", "roto", "cutout", "isolate subject", "depth of field", "words behind"),
        applicability={"formats": ["youtube_talking_head", "explainer", "social_short"], "min_cameras": 1},
        inputs=("rough_cut_shots", "vfx_rules"),
        decision_logic=(
            "Run local SAM2/MobileSAM segmentation on a representative frame (or report clearly if only labelled fallback is installed).",
            "Commit the generated matte as a native non-destructive Kdenlive shape/luma mask so the editor can refine it in Roto Studio.",
            "State explicitly when a static matte is used vs tracked temporal propagation.",
        ),
        tools=("bop_run_agent", "bop_edit", "bop_frames"),
        constraints=(
            "Never claim tracked temporal masking when a static representative-frame matte was applied.",
        ),
        validation=("matte_committed_non_destructively", "limitations_disclosed_honestly"),
        provenance=_prov("Bang On Pro V1.8 + AskEditor/ai-video-editing-skills", "MIT", "Non-destructive subject masking & Roto Studio handoff"),
    ),

    # ================================================================== 13. quality_control (4)
    LibrarySkill(
        id="lib_qc_timeline_integrity_audit",
        name="live_timeline_integrity_and_sync_audit",
        agent="quality_control",
        title="Audit the real emitted timeline for gaps, empty cuts, A/V desync, and duration mismatch",
        summary="Inspect the emitted .kdenlive timeline directly to block completion on gaps, empty edit points, A/V desync, wrong fps, or duration drift >1 frame.",
        triggers=("qc", "quality check", "check timeline", "gaps", "black frames", "desync", "empty cuts", "verify"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("kdenlive_project", "media_inventory", "planned_program_clips"),
        decision_logic=(
            "Verify sequence width, height, and exact rational fps against the source media.",
            "Scan every track for picture gaps, accidental gaps, empty edit points (ignoring linked multicam splits), and per-shot A/V sync offset.",
            "Compare planned vs actual frame count (±1 frame tolerance); set status to completed_with_errors (qc_blocked) on any blocking defect.",
        ),
        tools=("bop_qc", "bop_project", "bop_status"),
        constraints=(
            "Never pass an edit with any blocking defect (gap, desync, wrong fps, duration mismatch, residual dead air when silence removal was asked).",
            "Judge only from real emitted files, never from agent self-reports.",
        ),
        validation=("all_t5_seeded_faults_caught", "zero_false_passes"),
        provenance=_prov("Bang On Pro V1.8 + jdjf39/video-creator-skills", "MIT", "Independent timeline forensics validated on T5"),
    ),
    LibrarySkill(
        id="lib_qc_dead_air_and_clipped_word_audit",
        name="acoustic_dead_air_and_clipped_word_audit",
        agent="quality_control",
        title="Detect opening silence, residual dead air, and clipped words acoustically",
        summary="Measure assembled dialogue audio against word boundaries to catch opening silence >0.5 s, dead air >1.0 s, and any cut inside a spoken word.",
        triggers=("dead air", "clipped word", "opening silence", "word cut off", "audio check", "pause check"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("kdenlive_project", "transcript", "revision_scope"),
        decision_logic=(
            "Flag opening silence >0.5 s and residual silence >1.0 s (blocking when silence removal was requested; excused outside a scoped revision's range).",
            "Check every clip in/out edge and programme start/end against measured word sound to detect CLIPPED_WORD.",
            "Provide exact timecodes and actionable plain-English Fix suggestions for every finding.",
        ),
        tools=("bop_qc", "bop_audio", "bop_transcript"),
        constraints=(
            "Never excuse dead air inside a revision's active editable range.",
        ),
        validation=("detects_2s_silence_with_timecode", "detects_clipped_word_at_edges"),
        provenance=_prov("Bang On Pro V1.8 + EditAtlas/skills", "Apache-2.0", "Acoustic dead-air & clipped-word QC validated on T1/T5/CI"),
    ),
    LibrarySkill(
        id="lib_qc_caption_and_graphics_audit",
        name="caption_drift_and_graphic_collision_audit",
        agent="quality_control",
        title="Check caption timing drift, tail overrun, and graphic/face/caption collisions",
        summary="Verify every caption cue stays within sync tolerance and programme bounds, and flag graphics that overlap faces or captions.",
        triggers=("check captions", "caption drift", "overlapping graphics", "graphic over face", "subtitle sync"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("kdenlive_project", "captions_srt", "face_detections"),
        decision_logic=(
            "Compare caption cue timestamps against mapped edited word positions to catch drift (>1 s blocking fault, ±2 frames acceptance target) and cues past programme end.",
            "Check V2 graphic bounding boxes against caption safe regions and detected face positions.",
            "Report every collision with exact timecode and plain-English fix action.",
        ),
        tools=("bop_qc", "bop_frames", "bop_project"),
        constraints=(
            "Never ignore captions extending past the end of the timeline.",
        ),
        validation=("catches_1s_late_caption", "catches_graphic_overlaps"),
        provenance=_prov("Bang On Pro V1.8 + jdjf39/video-creator-skills", "MIT", "Caption & visual collision verifier (T5)"),
    ),
    LibrarySkill(
        id="lib_qc_bounded_autofix_loop",
        name="bounded_qc_autofix_loop",
        agent="quality_control",
        title="Run a bounded QC auto-fix loop (max 2 passes) and disclose remaining issues",
        summary="Route detected QC defects back to the owning specialist agent for up to 2 verification loops, blocking 'complete' if any error persists.",
        triggers=("auto fix", "fix issues", "repair edit", "qc loop", "fix problems", "clean up errors"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("qc_report", "kdenlive_project"),
        decision_logic=(
            "Map each blocking QC code to its owning agent (dead air/clipped word -> rough_cut, loudness -> audio_engineer, captions -> captions, graphics -> graphics).",
            "Execute targeted fixes and re-run full QC, stopping immediately once zero blocking defects remain or after 2 loops.",
            "If any blocking defect still remains, set status to completed_with_errors and present plain-English findings with Jump to and Fix actions.",
        ),
        tools=("bop_qc", "bop_remove_range", "bop_edit", "bop_run_agent"),
        constraints=(
            "Never exceed 2 auto-fix loops per task.",
            "Never hide an unresolved blocking defect or label the job 'complete'.",
        ),
        validation=("autofix_bounded_max_2_loops", "unresolved_errors_block_complete"),
        provenance=_prov("Bang On Pro V1.8", "GPL-3.0-only", "Bounded QC auto-fix contract (Master Prompt §6.9)"),
    ),

    # ================================================================== 14. distribution (4)
    LibrarySkill(
        id="lib_dist_youtube_native_master",
        name="youtube_native_resolution_master_export",
        agent="distribution",
        title="Export YouTube master at native source resolution, exact fps, and -14 LUFS",
        summary="Render an archival-quality YouTube master matching source resolution/fps (68 Mbit/s for 4K60) with watchdog protection and EBU R128 verification.",
        triggers=("export", "render", "youtube export", "master", "4k export", "deliver", "mp4"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("kdenlive_project", "output_path", "distribution_rules"),
        decision_logic=(
            "Ask for explicit user approval before exporting; never include export_sequence inside a timeline-edit approval batch.",
            "Render at the project's native size and exact rational frame rate (avoiding MLT resize flags that trigger stalls) under run_melt_watched.",
            "Verify output file resolution, fps, duration, bitrate, and integrated loudness (-14 LUFS ±1).",
        ),
        tools=("bop_project", "bop_audio", "bop_run_agent", "bop_qc"),
        constraints=(
            "Export must never run without explicit user confirmation and a valid output path.",
            "Every melt render must run under the stall watchdog (120 s no-progress cutoff).",
        ),
        validation=("master_matches_source_res_and_fps", "master_loudness_minus_14_lufs", "export_never_in_edit_batch"),
        provenance=_prov("Bang On Pro V1.8 + EditAtlas/skills", "Apache-2.0", "Native YouTube master delivery validated on T10"),
    ),
    LibrarySkill(
        id="lib_dist_vertical_shorts_package",
        name="vertical_shorts_extraction_and_export",
        agent="distribution",
        title="Create 9:16 YouTube Shorts / Reels / TikTok clips from the best moments",
        summary="Select top self-contained arcs, build editable 9:16 projects with face-aware framing and captions, and verify each derivative clip.",
        triggers=("shorts", "vertical shorts", "three vertical shorts", "reels", "tiktok", "clips", "long to shorts", "9:16"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("transcript", "highlights", "kdenlive_project"),
        decision_logic=(
            "Select N distinct, self-contained 15–60 s highlight arcs that open on a hook and resolve cleanly.",
            "Generate each 9:16 derivative via bop_vertical with face-centred reframing, safe-margin captions, and editable .kdenlive project.",
            "Verify every derivative renders cleanly with the speaker's face kept inside the frame.",
        ),
        tools=("bop_search", "bop_vertical", "bop_frames", "bop_qc"),
        constraints=(
            "Never crop the speaker's face at the edge of a 9:16 short.",
            "Never publish or upload automatically.",
        ),
        validation=("requested_number_of_shorts_created", "faces_framed_in_all_shorts"),
        provenance=_prov("Bang On Pro V1.8 + Melvynx/video-agent-skills + vidmoat/skills", "MIT", "Clean-room long-to-shorts workflow validated on T3/T10"),
    ),
    LibrarySkill(
        id="lib_dist_captions_and_podcast_stems",
        name="srt_captions_and_audio_only_delivery",
        agent="distribution",
        title="Deliver frame-accurate .srt captions and podcast audio-only masters",
        summary="Export frame-accurate SubRip (.srt) matching timeline captions and broadcast-level audio-only exports (-16 LUFS) on request.",
        triggers=("srt", "export captions", "subtitle file", "podcast audio", "audio only", "mp3", "wav"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("kdenlive_project", "captions_srt", "output_path"),
        decision_logic=(
            "Verify every cue in captions.srt matches the timeline's caption track in both text and exact start/end timing (never 1-frame cues).",
            "For podcast audio-only delivery, render stereo WAV/MP3 normalised to -16 LUFS ±1 with true peak <= -1 dBTP.",
            "Record checksums and file metadata in the delivery manifest.",
        ),
        tools=("bop_project", "bop_audio", "bop_run_agent"),
        constraints=(
            "Never emit 1-frame stub caption cues in .srt exports.",
        ),
        validation=("srt_matches_timeline_captions_exact", "audio_only_lufs_on_target"),
        provenance=_prov("Bang On Pro V1.8", "GPL-3.0-only", "Frame-accurate .srt and audio-only delivery validated on T10"),
    ),
    LibrarySkill(
        id="lib_dist_nle_interchange_otio_xml",
        name="editable_otio_and_xml_nle_interchange",
        agent="distribution",
        title="Export editable OpenTimelineIO (.otio) and XML for Premiere Pro / DaVinci Resolve",
        summary="Emit non-destructive .kdenlive + .otio interchange timelines preserving cuts, track layout, source paths, markers, and exact rational frame rates.",
        triggers=("otio", "xml", "premiere", "resolve", "davinci", "editable project", "roundtrip", "interchange"),
        applicability={"formats": ["any"], "min_cameras": 1},
        inputs=("kdenlive_project", "output_path"),
        decision_logic=(
            "Emit OpenTimelineIO (.otio) alongside the native .kdenlive project from the verified sequence state.",
            "Verify every clip's source reference, in/out range, timeline position, and rational frame rate matches the emitted .kdenlive sequence.",
            "Include delivery manifest listing all editable project files and checksums.",
        ),
        tools=("bop_project", "bop_run_agent", "bop_qc"),
        constraints=(
            "Always preserve an editable .kdenlive and .otio project; never force burned-in-only output.",
        ),
        validation=("otio_cuts_match_kdenlive_project", "rational_fps_preserved_in_otio"),
        provenance=_prov("Bang On Pro V1.8 + OpenTimelineIO + EditAtlas/skills", "Apache-2.0", "Non-destructive NLE interchange validated on T10"),
    ),
)

SKILLS_BY_ID: dict[str, LibrarySkill] = {s.id: s for s in SKILL_LIBRARY}


def validate_library_skill(skill: LibrarySkill) -> list[str]:
    """Return a list of validation errors for a built-in skill (empty list means valid)."""
    errs: list[str] = []
    if not skill.id or not skill.id.startswith("lib_"):
        errs.append(f"{skill.id}: id must start with 'lib_'")
    if skill.agent not in AGENT_ORDER:
        errs.append(f"{skill.id}: unknown agent {skill.agent!r}")
    if not skill.title.strip() or not skill.summary.strip():
        errs.append(f"{skill.id}: title and summary are required")
    if not skill.triggers:
        errs.append(f"{skill.id}: triggers must be non-empty")
    if not isinstance(skill.applicability, dict) or not skill.applicability:
        errs.append(f"{skill.id}: applicability must be a non-empty dict")
    for field_name in ("inputs", "decision_logic", "tools", "constraints", "validation"):
        if not getattr(skill, field_name):
            errs.append(f"{skill.id}: {field_name} must be non-empty")
    unknown_tools = [t for t in skill.tools if t not in ALLOWED_LIBRARY_TOOLS]
    if unknown_tools:
        errs.append(f"{skill.id}: unknown tools {unknown_tools}")
    prov = skill.provenance
    if not isinstance(prov, dict) or not prov.get("source") or not prov.get("license"):
        errs.append(f"{skill.id}: provenance requires source and license")
    elif prov["license"] not in GPL3_COMPATIBLE_LICENSES:
        errs.append(f"{skill.id}: licence {prov['license']!r} is not GPL-3.0 compatible")
    return errs


def validate_skill_library() -> dict[str, Any]:
    """Validate the entire built-in skill library and return coverage and error counts."""
    errors: list[str] = []
    seen_ids: set[str] = set()
    by_agent: dict[str, int] = {a: 0 for a in AGENT_ORDER}
    for s in SKILL_LIBRARY:
        if s.id in seen_ids:
            errors.append(f"duplicate skill id: {s.id}")
        seen_ids.add(s.id)
        errors.extend(validate_library_skill(s))
        if s.agent in by_agent:
            by_agent[s.agent] += 1
    missing_agents = [a for a, n in by_agent.items() if n == 0]
    if missing_agents:
        errors.append(f"agents with zero skills: {missing_agents}")
    return {
        "ok": not errors,
        "total_skills": len(SKILL_LIBRARY),
        "agents_covered": sum(1 for n in by_agent.values() if n > 0),
        "by_agent": by_agent,
        "errors": errors,
    }


def skills_for_agent(agent_id: str) -> list[LibrarySkill]:
    return [s for s in SKILL_LIBRARY if s.agent == agent_id]


__all__ = [
    "ALLOWED_LIBRARY_TOOLS",
    "GPL3_COMPATIBLE_LICENSES",
    "SKILLS_BY_ID",
    "SKILL_LIBRARY",
    "LibrarySkill",
    "skills_for_agent",
    "validate_library_skill",
    "validate_skill_library",
]
