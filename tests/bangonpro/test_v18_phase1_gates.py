# SPDX-FileCopyrightText: 2026 Bang On Pro Contributors
# SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
"""V1.8 Phase 1 gates that run without the FX3 footage.

* T5 — QC catches seeded faults on a real (synthetic-media) timeline, each with a timecode.
* Timebase — a sequence takes the source's exact rational rate and size; the profile's 25 fps is a fallback.
* Pacing — "cut all the silences" removes every pause and trims the head and tail; natural pauses stay
  natural when asked; word edges come from the audio.
* Rough cut — consecutive same-camera shots with nothing removed between them become one clip.

T1 on the real FX3 clip runs through ``tests/bangonpro/acceptance/run_acceptance.py`` (it needs the
footage and the Whisper model) and its evidence is committed under ``docs/evidence/v1.8``.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from bangonpro.ai_engine.commands import TimelineCommandBuilder
from bangonpro.ai_engine.department.draft_qc import DraftView, check_draft
from bangonpro.ai_engine.project_builder import compile_command_batches
from bangonpro.ai_engine.state import MediaAsset, ProductionIntent, ProjectAnalysisState, SyncResult, TranscriptSegment, snap_fps_rational
from bangonpro.show_profiles.loader import load_show_profile

FFMPEG = shutil.which("ffmpeg")
FPS = (30000, 1001)
WORDS = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel", "india", "juliet", "kilo", "lima"]


def _profile() -> dict:
    return load_show_profile("youtube_talking_head")


def _make_media(path: Path) -> None:
    """24 s of 640x360 @ 29.97 with a speech-like tone everywhere except a 2 s silence at 8-10 s."""
    subprocess.run(
        [FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30000/1001:duration=24",
         "-f", "lavfi", "-i", "sine=frequency=300:sample_rate=48000:duration=24",
         "-f", "lavfi", "-i", "anoisesrc=color=pink:amplitude=0.0005:sample_rate=48000:duration=24",
         "-filter_complex", "[1:a]volume='if(between(t,8,10),0,0.5)':eval=frame[t];[t][2:a]amix=inputs=2:normalize=0[a]",
         "-map", "0:v", "-map", "[a]", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)],
        check=True, timeout=120,
    )


def _state(tmp: Path, media: Path, *, remove_silence: bool = True) -> ProjectAnalysisState:
    intent = ProductionIntent(raw_instruction="cut all the silences")
    intent.remove_silence = remove_silence
    st = ProjectAnalysisState(project_id="p", sequence_id="seq", profile=_profile(), output_dir=str(tmp), instruction="cut all the silences", intent=intent)
    st.media_assets["cam"] = MediaAsset(media_ref="media_cam", camera_id="cam", camera_role="wide", speaker_label="Presenter", file_path=str(media), sha256="0" * 64,
                                        file_size_bytes=media.stat().st_size, duration_sec=24.0, width=640, height=360, fps_num=FPS[0], fps_den=FPS[1],
                                        video_codec="h264", audio_codec="aac", audio_sample_rate=48000, audio_channels=1)
    st.sync_result = SyncResult(reference_camera_id="cam", method="test", sample_rate=16000, common_duration_sec=24.0)
    st.conform_sequence_to_media_assets()
    words = [{"word": w, "start_sec": 12.0 + i * 0.5, "end_sec": 12.0 + i * 0.5 + 0.4} for i, w in enumerate(WORDS)]
    st.transcript_segments = [TranscriptSegment(segment_id="seg_1", start_sec=12.0, end_sec=18.0, speaker_id="Presenter", camera_id="cam", text=" ".join(WORDS),
                                                confidence=0.95, is_low_confidence=False, energy_db=-20.0, backend="faster_whisper", is_neural_inference=True,
                                                transcript_quality="neural_asr", words=words)]
    return st


def _f(sec: float) -> int:
    return int(round(sec * FPS[0] / FPS[1]))


def _measure_lufs(media: Path) -> float:
    res = subprocess.run([FFMPEG, "-hide_banner", "-nostats", "-i", str(media), "-af", "ebur128", "-f", "null", "-"], capture_output=True, text=True, timeout=120)
    import re

    return float(re.findall(r"I:\s+(-?\d+(?:\.\d+)?) LUFS", res.stderr)[-1])


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg is required to build the seeded media")
def test_t5_qc_catches_every_seeded_fault_with_a_timecode(tmp_path: Path) -> None:
    media = tmp_path / "seeded.mp4"
    _make_media(media)
    st = _state(tmp_path, media)
    st.intent.loudness_target_lufs = round(_measure_lufs(media), 1)  # the unprocessed source is on target
    b = TimelineCommandBuilder(project_id="p", sequence_id="seq", expected_revision=0, agent_id="rough_cut", agent_role="rough_cut", transaction_label="seeded",
                               requires_approval=False, fps_num=FPS[0], fps_den=FPS[1])
    b.add_operation("create_sequence", params={"profile_id": "youtube_talking_head", "display_name": "T5", "width": 640, "height": 360, "fps_num": FPS[0], "fps_den": FPS[1]})
    for tid, kind in (("V1", "video"), ("A1", "audio")):
        b.add_operation("create_track", track_id=tid, params={"track_type": kind, "name": tid})
    # clip A: 0-6 s; clip B: 6-12 s (holds the 2 s silence) after a ONE-FRAME gap; clip C: 12-18 s with
    # the dialogue slipped THREE frames late against the picture.
    a_len = _f(6.0)
    b_start = a_len + 1
    c_start = b_start + _f(6.0)
    for tid, stream, slip in (("V1", "video", 0), ("A1", "audio", 3)):
        b.add_operation("place_clip", media_ref="media_cam", clip_id=f"a_{tid}", track_id=tid, in_frame=0, out_frame=a_len - 1, timeline_start=0, params={"stream": stream})
        b.add_operation("place_clip", media_ref="media_cam", clip_id=f"b_{tid}", track_id=tid, in_frame=_f(6.0), out_frame=_f(12.0) - 1, timeline_start=b_start, params={"stream": stream})
        b.add_operation("place_clip", media_ref="media_cam", clip_id=f"c_{tid}", track_id=tid, in_frame=_f(12.0) + slip, out_frame=_f(18.0) - 1 + slip, timeline_start=c_start, params={"stream": stream})
    # caption for "hotel" (spoken at 15.5 s source) shown ONE SECOND late
    hotel_tl = c_start + _f(15.5 - 12.0)
    b.add_operation("add_caption", clip_id="cap_hotel", track_id="V1", in_frame=hotel_tl + _f(1.0), out_frame=hotel_tl + _f(2.0), params={"text": "hotel india"})
    compiled = compile_command_batches([b.build()])
    for c in compiled.a1_clips:  # dialogue 10 dB too quiet
        c.filters.append({"kdenlive_id": "volume", "properties": {"level": -10.0}})
    st.metadata["planned_total_frames"] = [compiled.total_frames + 30, FPS[0], FPS[1]]  # plan and timeline disagree

    defects = check_draft(DraftView(st, compiled))
    by_code: dict[str, list[dict]] = {}
    for d in defects:
        by_code.setdefault(d["code"], []).append(d)
    errors = {c for c, ds in by_code.items() if any(d["severity"] == "error" for d in ds)}
    report = {c: [(d["severity"], d["start"], d["message"]) for d in ds] for c, ds in by_code.items()}

    assert "ACCIDENTAL_GAP" in errors, report
    gap = by_code["ACCIDENTAL_GAP"][0]
    assert abs(gap["start"] - a_len * FPS[1] / FPS[0]) < 0.05

    assert "RESIDUAL_DEAD_AIR" in errors, report
    silence = by_code["RESIDUAL_DEAD_AIR"][0]
    assert 1.8 <= silence["end"] - silence["start"] <= 2.3, silence
    assert abs(silence["start"] - (b_start + _f(2.0)) * FPS[1] / FPS[0]) < 0.15, silence  # 8 s source = 2 s into clip B

    assert "AV_DESYNC" in errors, report
    assert abs(by_code["AV_DESYNC"][0]["start"] - c_start * FPS[1] / FPS[0]) < 0.05

    assert "CAPTION_DRIFT" in errors, report
    import re

    drift = float(re.search(r"appears ([+-]\d+\.\d+)s", by_code["CAPTION_DRIFT"][0]["message"]).group(1))
    assert 0.95 <= drift <= 1.2, report  # 1 s late against the dialogue as heard (that clip is also slipped 3 frames)

    assert "LOUDNESS_MISSED" in errors, report
    assert "DURATION_MISMATCH" in errors, report
    for code in ("ACCIDENTAL_GAP", "RESIDUAL_DEAD_AIR", "AV_DESYNC", "CAPTION_DRIFT", "LOUDNESS_MISSED", "DURATION_MISMATCH"):
        assert all(isinstance(d["start"], float) and d["end"] >= d["start"] for d in by_code[code]), code


def test_a_revision_is_not_blamed_for_pauses_it_was_told_to_keep(tmp_path: Path) -> None:
    """macOS CI: "tighten the opening" kept the rest of the edit as it was, and QC blocked three 1.2 s pauses there
    by judging them against the tightened plan. Outside the revised range (or inside a lock) a pause is the previous
    edit's; inside the range dead air is still an error."""
    media = tmp_path / "seeded.mp4"
    _make_media(media)  # 2 s of silence at 8-10 s
    st = _state(tmp_path, media)
    b = TimelineCommandBuilder(project_id="p", sequence_id="seq", expected_revision=0, agent_id="rough_cut", agent_role="rough_cut", transaction_label="kept",
                               requires_approval=False, fps_num=FPS[0], fps_den=FPS[1])
    b.add_operation("create_sequence", params={"profile_id": "youtube_talking_head", "display_name": "rev", "width": 640, "height": 360, "fps_num": FPS[0], "fps_den": FPS[1]})
    for tid, kind in (("V1", "video"), ("A1", "audio")):
        b.add_operation("create_track", track_id=tid, params={"track_type": kind, "name": tid})
    for tid, stream in (("V1", "video"), ("A1", "audio")):
        b.add_operation("place_clip", media_ref="media_cam", clip_id=f"a_{tid}", track_id=tid, in_frame=0, out_frame=_f(12.0) - 1, timeline_start=0, params={"stream": stream})
    compiled = compile_command_batches([b.build()])
    prev = [{"start": 0.0, "end": 12.0, "camera_id": "cam"}]

    def dead_air(scope: dict) -> tuple[list, list]:
        st.metadata["revision_scope"] = scope
        ds = check_draft(DraftView(st, compiled))
        return [d for d in ds if d["code"] == "RESIDUAL_DEAD_AIR" and d["severity"] == "error"], [d for d in ds if d["code"] == "DELIBERATE_PAUSE"]

    errors, kept = dead_air({"range": [0.0, 5.0], "locks": [], "previous_spans": prev})  # the opening was revised; 8-10 s was kept
    assert not errors and any("before this revision" in d["message"] for d in kept)
    errors, _ = dead_air({"range": None, "locks": [[7.0, 11.0]], "previous_spans": prev})  # locked by the editor
    assert not errors
    errors, _ = dead_air({"range": [6.0, 11.0], "locks": [], "previous_spans": prev})  # inside the revised range it is still dead air
    assert errors and 1.8 <= errors[0]["end"] - errors[0]["start"] <= 2.3


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg is required to build the seeded media")
def test_t5_clean_timeline_passes_and_empty_edit_point_is_caught(tmp_path: Path) -> None:
    media = tmp_path / "clean.mp4"
    _make_media(media)
    st = _state(tmp_path, media)
    b = TimelineCommandBuilder(project_id="p", sequence_id="seq", expected_revision=0, agent_id="rough_cut", agent_role="rough_cut", transaction_label="clean",
                               requires_approval=False, fps_num=FPS[0], fps_den=FPS[1])
    b.add_operation("create_sequence", params={"profile_id": "youtube_talking_head", "display_name": "clean", "width": 640, "height": 360, "fps_num": FPS[0], "fps_den": FPS[1]})
    for tid, kind in (("V1", "video"), ("A1", "audio")):
        b.add_operation("create_track", track_id=tid, params={"track_type": kind, "name": tid})
    # 11.4-15 s then 15-18.5 s of the same source: one continuous take split for no reason. The words run
    # 12.0-17.9 s over a tone that never stops, so the programme starts and ends 0.6 s clear of them (a cut
    # inside the sound attached to a word is CLIPPED_WORD).
    for tid, stream in (("V1", "video"), ("A1", "audio")):
        b.add_operation("place_clip", media_ref="media_cam", clip_id=f"x_{tid}", track_id=tid, in_frame=_f(11.4), out_frame=_f(15.0) - 1, timeline_start=0, params={"stream": stream})
        b.add_operation("place_clip", media_ref="media_cam", clip_id=f"y_{tid}", track_id=tid, in_frame=_f(15.0), out_frame=_f(18.5) - 1, timeline_start=_f(15.0) - _f(11.4), params={"stream": stream})
    compiled = compile_command_batches([b.build()])
    codes = {d["code"]: d for d in check_draft(DraftView(st, compiled)) if d["severity"] == "error"}
    assert set(codes) == {"EMPTY_EDIT_POINT"}, codes
    assert codes["EMPTY_EDIT_POINT"]["fix"]["kind"] == "join"


def test_frame_rate_not_source_is_an_error(tmp_path: Path) -> None:
    st = ProjectAnalysisState(project_id="p", sequence_id="seq", profile=_profile(), output_dir=str(tmp_path))
    st.metadata["sequence_conform"] = {"fps_rational": "60000/1001"}
    b = TimelineCommandBuilder(project_id="p", sequence_id="seq", expected_revision=0, agent_id="rough_cut", agent_role="rough_cut", transaction_label="fps",
                               requires_approval=False, fps_num=25, fps_den=1)
    b.add_operation("create_sequence", params={"profile_id": "x", "display_name": "x", "width": 1920, "height": 1080, "fps_num": 25, "fps_den": 1})
    compiled = compile_command_batches([b.build()])
    codes = {d["code"] for d in check_draft(DraftView(st, compiled))}
    assert "FRAME_RATE_NOT_SOURCE" in codes


# ---------------------------------------------------------------------- timebase
def test_snap_fps_rational_gives_exact_broadcast_rates() -> None:
    assert snap_fps_rational(5994, 100) == (60000, 1001)
    assert snap_fps_rational(2997, 100) == (30000, 1001)
    assert snap_fps_rational(25, 1) == (25, 1)
    assert snap_fps_rational(60000, 1001) == (60000, 1001)
    assert snap_fps_rational(2400, 100) == (24, 1)


def test_sequence_conforms_to_source_rate_and_size(tmp_path: Path) -> None:
    st = ProjectAnalysisState(project_id="p", sequence_id="s", profile=_profile(), output_dir=str(tmp_path))
    assert (st.fps_num, st.fps_den) == (25, 1)  # the profile default before any footage is seen
    rep = st.conform_sequence_to_source([{"camera_id": "cam_main", "fps_num": 60000, "fps_den": 1001, "width": 3840, "height": 2160, "role": "wide"}])
    assert (st.fps_num, st.fps_den) == (60000, 1001)
    assert (st.profile["video_spec"]["width"], st.profile["video_spec"]["height"]) == (3840, 2160)
    assert rep["changed"] and rep["fps_rational"] == "60000/1001"
    assert st.sec_to_frame(14.9) == round(14.9 * 60000 / 1001)
    again = st.conform_sequence_to_source([{"camera_id": "cam_main", "fps_num": 60000, "fps_den": 1001, "width": 3840, "height": 2160}])
    assert not again["changed"]


def test_conform_keeps_a_deliberate_vertical_output_shape(tmp_path: Path) -> None:
    prof = _profile()
    prof["video_spec"]["width"], prof["video_spec"]["height"] = 1080, 1920
    st = ProjectAnalysisState(project_id="p", sequence_id="s", profile=prof, output_dir=str(tmp_path))
    rep = st.conform_sequence_to_source([{"camera_id": "c", "fps_num": 30000, "fps_den": 1001, "width": 1920, "height": 1080}])
    assert (st.fps_num, st.fps_den) == (30000, 1001)
    assert (st.profile["video_spec"]["width"], st.profile["video_spec"]["height"]) == (1080, 1920)
    assert rep["output_shape_kept"]


def test_conform_majority_rate_wins_and_audio_only_is_ignored(tmp_path: Path) -> None:
    st = ProjectAnalysisState(project_id="p", sequence_id="s", profile=_profile(), output_dir=str(tmp_path))
    st.conform_sequence_to_source([
        {"camera_id": "a", "fps_num": 25, "fps_den": 1, "width": 1920, "height": 1080},
        {"camera_id": "b", "fps_num": 2997, "fps_den": 100, "width": 1920, "height": 1080, "role": "wide"},
        {"camera_id": "c", "fps_num": 30000, "fps_den": 1001, "width": 1920, "height": 1080},
        {"camera_id": "rec", "fps_num": 0, "fps_den": 1, "width": 0, "height": 0, "has_video": False},
    ])
    assert (st.fps_num, st.fps_den) == (30000, 1001)


# ---------------------------------------------------------------------- pacing
def test_remove_all_silence_directive() -> None:
    from bangonpro.ai_engine.department.editorial_brief import interpret_brief

    for text in ("cut all the silences", "Remove every pause", "get rid of all the dead air", "no gaps please", "jump cut style"):
        assert interpret_brief(text)["directives"]["remove_all_silence"], text
    for text in ("keep natural pauses", "tighten the pacing", "remove the ums"):
        assert not interpret_brief(text)["directives"]["remove_all_silence"], text


def _make_worded_media(path: Path) -> None:
    """Tone only while a word is spoken: 12 words of 0.4 s every 0.5 s from 12 s, a 2 s pause, 3 more words."""
    on = "(between(t,12,18)*lt(mod(t-12,0.5),0.4))+(between(t,19.9,21.4)*lt(mod(t-19.9,0.5),0.4))"
    subprocess.run(
        [FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30000/1001:duration=24",
         "-f", "lavfi", "-i", "sine=frequency=300:sample_rate=48000:duration=24",
         "-f", "lavfi", "-i", "anoisesrc=color=pink:amplitude=0.0005:sample_rate=48000:duration=24",
         "-filter_complex", f"[1:a]volume='0.5*({on})':eval=frame[t];[t][2:a]amix=inputs=2:normalize=0[a]",
         "-map", "0:v", "-map", "[a]", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)],
        check=True, timeout=120,
    )


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg is required to build the seeded media")
def test_cut_all_silences_trims_head_and_every_pause(tmp_path: Path) -> None:
    from bangonpro.ai_engine.department.editorial_pacing import compute_pacing_plan, refined_words

    media = tmp_path / "pace.mp4"
    _make_worded_media(media)
    st = _state(tmp_path, media)
    extra = [{"word": w, "start_sec": 19.9 + i * 0.5, "end_sec": 19.9 + i * 0.5 + 0.4} for i, w in enumerate(("mike", "november", "oscar"))]
    # ASR edges deliberately 0.12 s late on every word: the plan must still cut on the audio
    seg = st.transcript_segments[0]
    seg.words = [{**w, "start_sec": w["start_sec"] + 0.12, "end_sec": w["end_sec"] + 0.12} for w in seg.words + extra]
    seg.end_sec = 21.6
    rw = refined_words(st)
    assert abs(rw[0][0] - 12.0) <= 0.03, rw[:2]
    assert abs(rw[-1][1] - 21.3) <= 0.05, rw[-2:]
    plan = compute_pacing_plan(st, 24.0)
    assert plan.rules["pause_policy"] == "remove" and plan.rules["keep_padding_sec"] <= 0.1
    assert abs(plan.start_bound - 11.9) <= 0.06, plan.start_bound  # 0.1 s before the first word's sound
    assert abs(plan.end_bound - 21.4) <= 0.06, plan.end_bound
    kept = [(k.start_sec, k.end_sec) for k in plan.kept]
    gaps_between_kept = [b[0] - a[1] for a, b in zip(kept, kept[1:])]
    assert len(kept) == 2, kept  # 0.1 s word gaps stay; only the 2 s pause is cut
    assert 1.6 <= gaps_between_kept[0] <= 1.9, kept  # the 2.0 s pause keeps about 0.2 s
    total = sum(b - a for a, b in kept)
    assert abs(total - 7.7) <= 0.15, kept


def test_natural_pauses_request_does_not_switch_to_remove(tmp_path: Path) -> None:
    from bangonpro.ai_engine.department.editorial_pacing import resolve_pacing_rules

    st = ProjectAnalysisState(project_id="p", sequence_id="s", profile=_profile(), output_dir=str(tmp_path), instruction="cut all the silences but keep natural pauses")
    rules = resolve_pacing_rules(st)
    assert rules["pause_policy"] != "remove"


# ---------------------------------------------------------------------- evidence files are well-formed
def test_committed_t1_evidence_is_complete() -> None:
    root = Path(__file__).resolve().parents[2] / "docs" / "evidence" / "v1.8"
    for label in ("baseline", "phase1"):
        p = root / label / "T1" / "result.json"
        if not p.is_file():
            pytest.skip(f"{p} not generated in this checkout")
        doc = json.loads(p.read_text(encoding="utf-8"))
        assert {c["id"] for c in doc["checks"]} >= {"T1.1", "T1.2", "T1.3", "T1.3b", "T1.3c", "T1.4", "T1.5", "T1.6", "T1.7", "T1.8"}


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg is required to build the seeded media")
def test_clipped_word_is_caught_and_range_edges_snap_out_of_words(tmp_path: Path) -> None:
    """T3 on FX3: "end the video on the line about the gap" cut through "gap." and QC passed it."""
    from bangonpro.ai_engine.department.draft_qc import (
        _clipped_word_defects,
        remove_range_ops,
        snap_out_of_words,
    )

    media = tmp_path / "words.mp4"
    _make_media(media)
    st = _state(tmp_path, media)
    b = TimelineCommandBuilder(project_id="p", sequence_id="seq", expected_revision=0, agent_id="rough_cut", agent_role="rough_cut", transaction_label="cw",
                               requires_approval=False, fps_num=FPS[0], fps_den=FPS[1])
    b.add_operation("create_sequence", params={"profile_id": "youtube_talking_head", "display_name": "cw", "width": 640, "height": 360, "fps_num": FPS[0], "fps_den": FPS[1]})
    for tid, kind in (("V1", "video"), ("A1", "audio")):
        b.add_operation("create_track", track_id=tid, params={"track_type": kind, "name": tid})
    # source 6-10 s (ends in the 8-10 s silence) then 11.4-16.2 s: the programme ends in the middle of "india" (16.0-16.4)
    for tid, stream in (("V1", "video"), ("A1", "audio")):
        b.add_operation("place_clip", media_ref="media_cam", clip_id=f"p_{tid}", track_id=tid, in_frame=_f(6.0), out_frame=_f(10.0) - 1, timeline_start=0, params={"stream": stream})
        b.add_operation("place_clip", media_ref="media_cam", clip_id=f"q_{tid}", track_id=tid, in_frame=_f(11.4), out_frame=_f(16.2) - 1, timeline_start=_f(10.0) - _f(6.0), params={"stream": stream})
    v = DraftView(st, compile_command_batches([b.build()]))
    found = _clipped_word_defects(v)
    assert len(found) == 1 and "'india'" in found[0]["message"] and abs(found[0]["start"] - v.s(v.end_frame)) < 0.05, found
    # a removal whose start lands inside "echo" (14.0-14.4 s source = 6.6-7.0 s on the timeline) moves out of it
    t_echo = 4.0 + (14.2 - 11.4)
    snapped = snap_out_of_words(v, t_echo)
    assert abs(snapped - t_echo) > 0.1
    ops = remove_range_ops(v, t_echo, v.s(v.end_frame))
    assert ops and all(op.get("params", {}).get("split_frame", -1) != v.f(t_echo) for op in ops)


# ---------------------------------------------------------------------- linked edits (defect 2)
def _single_cam_compiled():
    b = TimelineCommandBuilder(project_id="p", sequence_id="seq", expected_revision=0, agent_id="rough_cut", agent_role="rough_cut", transaction_label="link",
                               requires_approval=False, fps_num=FPS[0], fps_den=FPS[1])
    b.add_operation("create_sequence", params={"profile_id": "x", "display_name": "x", "width": 640, "height": 360, "fps_num": FPS[0], "fps_den": FPS[1]})
    for tid, kind in (("V1", "video"), ("A1", "audio")):
        b.add_operation("create_track", track_id=tid, params={"track_type": kind, "name": tid})
    for i, (src, tl) in enumerate(((0, 0), (300, 150), (600, 300))):
        for tid, stream in (("V1", "video"), ("A1", "audio")):
            b.add_operation("place_clip", media_ref="media_cam", clip_id=f"s{i}_{tid}", track_id=tid, in_frame=src, out_frame=src + 149, timeline_start=tl, params={"stream": stream})
    return compile_command_batches([b.build()])


def test_linked_edits_keep_picture_and_sound_together(tmp_path: Path) -> None:
    from bangonpro.ai_engine.department.draft_qc import link_ops

    st = ProjectAnalysisState(project_id="p", sequence_id="seq", profile=_profile(), output_dir=str(tmp_path))
    v = DraftView(st, _single_cam_compiled())
    ops = link_ops(v, [{"type": "delete_clip", "clip_id": "s1_V1"}, {"type": "trim_clip", "clip_id": "s2_A1", "params": {"in_frame": 610, "out_frame": 740}}])
    by = {(o["type"], o["clip_id"]): o for o in ops}
    assert ("delete_clip", "s1_A1") in by and by[("delete_clip", "s1_A1")]["_linked_from"] == "s1_V1"
    assert by[("trim_clip", "s2_V1")]["params"] == {"in_frame": 610, "out_frame": 740}
    # a deliberate split edit stays on one track, and the flag never reaches the timeline
    solo = link_ops(v, [{"type": "trim_clip", "clip_id": "s0_A1", "params": {"out_frame": 160, "unlinked": True}}])
    assert len(solo) == 1 and "unlinked" not in solo[0]["params"]


# ---------------------------------------------------------------------- long-form journey regressions
def _seg(sid: str, speaker: str, s: float, e: float, words: list[tuple[str, float, float]]) -> TranscriptSegment:
    return TranscriptSegment(segment_id=sid, start_sec=s, end_sec=e, speaker_id=speaker, camera_id="cam", text=" ".join(w for w, _, _ in words),
                             confidence=0.9, is_low_confidence=False, energy_db=-20.0, is_neural_inference=True, transcript_quality="neural",
                             words=[{"word": w, "start_sec": a, "end_sec": b, "timing": "asr"} for w, a, b in words])


def test_gap_neighbours_tolerate_acoustic_edges() -> None:
    """A pause inside one speaker's turn stays a turn beat when the gap is measured from the sound.

    ASR started the host's next segment 0.3 s before the sound did; matching edges within 50 ms skipped
    it and took the guest's line after it, so the pause was compressed as a turn change (V1.8 long-form).
    """
    from bangonpro.ai_engine.department.editorial_pacing import (
        SegmentIndex,
        classify_gap,
    )

    segs = [_seg("a", "Host", 7.0, 8.6, [("every", 7.4, 7.8), ("week.", 8.2, 8.6)]),
            _seg("b", "Host", 9.9, 14.0, [("And", 9.9, 10.4), ("then", 10.4, 10.8)]),
            _seg("c", "Guest", 14.5, 20.0, [("Right", 14.5, 15.0)])]
    st = ProjectAnalysisState(project_id="p", sequence_id="seq", profile=_profile(), output_dir="/tmp")
    st.transcript_segments = segs
    st.metadata["editorial_context"] = {"moments": []}
    idx = SegmentIndex(segs)
    prev, nxt = idx.neighbours(8.65, 10.2)  # acoustic gap: after "week." until "And" is heard
    assert prev is segs[0] and nxt is segs[1]
    rules = {"protect_question_pauses": True, "protect_punchline_pauses": True, "protect_reaction_pauses": True}
    assert classify_gap((8.65, 10.2), st, [], rules, idx)[0] == "turn_beat"
    # a gap between two words of one segment is that speaker mid-thought
    assert idx.neighbours(7.8, 8.2) == (segs[0], segs[0])
    assert classify_gap((7.8, 8.2), st, [], rules, idx)[0] == "turn_beat"
    # a real turn change is still one
    assert classify_gap((10.8, 14.5), st, [], rules, idx)[0] == "turn_gap"


def test_punctuation_token_is_not_speech(monkeypatch: pytest.MonkeyPatch) -> None:
    """ASR's "-" after a cut-off question owns the silence after it; it must not hold the pause open."""
    import numpy as np

    from bangonpro.ai_engine.department import editorial_pacing as ep

    win = ep.ENERGY_WINDOW_SEC
    env = np.full(int(12.0 / win), -60.0, dtype=np.float32)
    for s, e in ((1.0, 2.0), (6.0, 7.0), (9.0, 10.0)):  # sound under "how do you", "Honestly", "Let us"
        env[int(s / win):int(e / win)] = -20.0
    monkeypatch.setattr(ep, "_dialogue_envelope", lambda state, cam=None: (env, -40.0, "cam"))
    st = ProjectAnalysisState(project_id="p", sequence_id="seq", profile=_profile(), output_dir="/tmp")
    st.transcript_segments = [
        _seg("a", "Host", 1.0, 2.5, [("how", 1.0, 1.3), ("you", 1.3, 2.0), ("-", 2.0, 2.5)]),
        _seg("b", "Guest", 6.0, 7.0, [("Honestly", 6.0, 7.0)]),
        _seg("c", "Host", 8.9, 10.0, [("-", 8.9, 9.0), ("Let", 9.0, 9.4), ("us", 9.4, 10.0)]),
    ]
    words = ep.refined_words(st)
    raw = [(1.0, 1.3), (1.3, 2.0), (2.0, 2.5), (6.0, 7.0), (8.9, 9.0), (9.0, 9.4), (9.4, 10.0)]
    by = dict(zip(raw, words, strict=True))
    assert by[(2.0, 2.5)] == (by[(1.3, 2.0)][1],) * 2  # cut-off dash collapses onto "you"
    assert by[(8.9, 9.0)] == (by[(9.0, 9.4)][0],) * 2  # leading dash collapses onto "Let", not the guest
    gaps = ep._word_gaps(st, 0.0, 12.0, words)
    assert any(abs(a - 2.0) < 0.02 and abs(b - 6.0) < 0.02 for a, b in gaps), gaps


def test_caption_word_heard_before_a_camera_change_keeps_its_onset() -> None:
    from bangonpro.ai_engine.department.editorial_captions import edited_words

    seg = _seg("a", "Guest", 10.0, 12.0, [("Before", 10.0, 10.6), ("we", 10.6, 10.9)])
    # picture switches camera at master 10.2 with nothing removed: the word's onset plays in the first shot
    shots = [{"master_sync_in_sec": 5.0, "master_sync_out_sec": 10.2, "timeline_in_sec": 0.0, "timeline_out_sec": 5.2},
             {"master_sync_in_sec": 10.2, "master_sync_out_sec": 15.0, "timeline_in_sec": 5.2, "timeline_out_sec": 10.0}]
    w = edited_words([seg], shots)[0]
    assert w["word"] == "Before" and abs(w["start"] - 5.0) < 1e-6
    # a real cut (material removed before the shot) still starts the word on the shot's first frame
    cut = [{"master_sync_in_sec": 5.0, "master_sync_out_sec": 9.0, "timeline_in_sec": 0.0, "timeline_out_sec": 4.0},
           {"master_sync_in_sec": 10.2, "master_sync_out_sec": 15.0, "timeline_in_sec": 4.0, "timeline_out_sec": 8.8}]
    assert abs(edited_words([seg], cut)[0]["start"] - 4.0) < 1e-6


def test_t3_fast_paths_for_shorts_and_punchier_sections() -> None:
    from bangonpro.ai_engine.department.revisions import interpret_revision

    p = interpret_revision("make three vertical shorts", _profile(), duration_sec=97.6)
    assert not p["not_understood"] and p["actions"] == ["3 standalone vertical clip(s)"]
    p = interpret_revision("make this part punchier", _profile(), duration_sec=97.6, selected_range=(20.0, 32.0))
    assert not p["not_understood"] and not p["needs_selection"] and p["actions"] == ["Tighter pacing"]
    assert interpret_revision("make this part punchier", _profile(), duration_sec=97.6)["needs_selection"]
    # free-form editorial requests go to the Director, whole
    for text in ("move the bit about Netflix to the start", "zoom in when I say 'not even close'"):
        p = interpret_revision(text, _profile(), duration_sec=97.6)
        assert p["not_understood"] and p["unsupported_clauses"]


def _apply_agent_ops(base, ops: list[dict], agent: str = "rough_cut"):
    from bangonpro.ai_engine.commands import validate_timeline_command_batch

    out = []
    for i, op in enumerate(ops, 1):
        o = {k: val for k, val in op.items() if k in ("type", "clip_id", "track_id", "media_ref", "frame_range", "params") and val is not None}
        o["op_id"], o["confidence"] = f"{agent}_t_{i:03d}", 1.0
        if "frame_range" in o:
            o["frame_range"] = {**o["frame_range"], "fps_num": FPS[0], "fps_den": FPS[1]}
        o.setdefault("params", {})["agent_id"] = agent
        out.append(o)
    batch = validate_timeline_command_batch({"api_version": "1.0", "request_id": "agent_move", "project_id": "p", "sequence_id": "seq", "expected_revision": 1,
                                             "actor": {"agent_id": agent, "role": agent, "requires_approval": False}, "transaction_label": "move", "dry_run": False, "operations": out})
    return compile_command_batches([base, batch])


def test_move_range_reorders_every_track_without_overlap(tmp_path: Path) -> None:
    """T3 "move the bit about X to the start": a ripple move, picture and sound together, nothing lost."""
    from bangonpro.ai_engine.department.draft_qc import move_range_ops

    b = TimelineCommandBuilder(project_id="p", sequence_id="seq", expected_revision=0, agent_id="rough_cut", agent_role="rough_cut", transaction_label="base",
                               requires_approval=False, fps_num=FPS[0], fps_den=FPS[1])
    b.add_operation("create_sequence", params={"profile_id": "x", "display_name": "x", "width": 640, "height": 360, "fps_num": FPS[0], "fps_den": FPS[1]})
    for tid, kind in (("V1", "video"), ("A1", "audio")):
        b.add_operation("create_track", track_id=tid, params={"track_type": kind, "name": tid})
    for i, (src, tl) in enumerate(((0, 0), (300, 150), (600, 300))):
        for tid, stream in (("V1", "video"), ("A1", "audio")):
            b.add_operation("place_clip", media_ref="media_cam", clip_id=f"s{i}_{tid}", track_id=tid, in_frame=src, out_frame=src + 149, timeline_start=tl, params={"stream": stream})
    base = b.build()
    st = ProjectAnalysisState(project_id="p", sequence_id="seq", profile=_profile(), output_dir=str(tmp_path))
    v = DraftView(st, compile_command_batches([base]))
    fps = FPS[0] / FPS[1]

    def order(compiled, tid):
        return [(c.in_frame, c.timeline_start, c.timeline_end_inclusive + 1) for c in sorted(compiled.track_lists()[tid], key=lambda c: c.timeline_start)]

    # the middle section (source 300-449) to the start
    after = _apply_agent_ops(base, move_range_ops(v, 150 / fps, 300 / fps, 0.0))
    for tid in ("V1", "A1"):
        assert order(after, tid) == [(300, 0, 150), (0, 150, 300), (600, 300, 450)], order(after, tid)
    # part of the first clip (frames 75-149) to the end: split, no gap, same total length
    after = _apply_agent_ops(base, move_range_ops(v, 75 / fps, 150 / fps, 450 / fps))
    v1 = order(after, "V1")
    assert v1 == order(after, "A1")
    assert [x[1] for x in v1] == [0, 75, 225, 375] and v1[-1] == (75, 375, 450), v1
    with pytest.raises(ValueError):
        move_range_ops(v, 150 / fps, 300 / fps, 200 / fps)  # destination inside the section


# ---------------------------------------------------------------------- AI Assistant panel (in-app test on FX3)
def test_ai_assistant_understands_cut_all_the_silences() -> None:
    """In the running app the AI Assistant answered "Could not map 'cut all the silences'" (the rule only knew
    the singular "silence"), so no proposal was made and Accept & apply never became available."""
    from bangonpro.ai_engine.intent import parse_production_instruction

    for text in ("cut all the silences", "remove all the pauses", "get rid of the dead air", "cut out every silence", "remove the silent parts", "jump cut it"):
        i = parse_production_instruction(text)
        assert not i.needs_clarification and i.remove_silence, text
        assert not (i.add_captions or i.add_lower_thirds or i.multicam_switch or i.build_rough_cut), text
    both = parse_production_instruction("cut all the silences and add captions")
    assert both.remove_silence and both.add_captions and not both.needs_clarification
    assert parse_production_instruction("Add captions and put a city montage over the guest").needs_clarification


def test_ai_assistant_uses_an_installed_speech_model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The panel's engine never named a model, so silences were cut from voice activity alone and words were
    clipped at nearly every cut (9 on FX3). It now picks an installed local model, as the department does."""
    from bangonpro.ai_engine import pipeline
    from bangonpro.ai_engine.department import agents

    seen: list[str | None] = []
    monkeypatch.setattr(agents, "select_local_asr_model", lambda model_dir, requested=None: seen.append(model_dir) or "faster-whisper-small")
    snap = tmp_path / "timeline_state.json"
    snap.write_text(json.dumps({"api_version": "1.0", "state": {"clips": [], "media_bin": []}}), encoding="utf-8")
    state, _ = pipeline.run_production_pipeline(instruction="cut all the silences", inputs=None, output_dir=str(tmp_path / "out"), plan_only=True, project_state=snap)
    assert seen and state.metadata.get("asr_model_id") == "faster-whisper-small" and state.metadata.get("asr_model_auto_selected")


def test_word_heard_in_silence_is_not_speech(monkeypatch: pytest.MonkeyPatch) -> None:
    """Whisper tiny wrote "about." over the pause after a cut-off question (macOS CI long-form journey): with no
    sound under it, it must not hold the pause open or count as a word a cut could clip."""
    import numpy as np

    from bangonpro.ai_engine.department import editorial_pacing as ep

    win = ep.ENERGY_WINDOW_SEC
    env = np.full(int(12.0 / win), -60.0, dtype=np.float32)
    for s, e in ((1.0, 2.0), (6.0, 7.0)):
        env[int(s / win):int(e / win)] = -20.0
    monkeypatch.setattr(ep, "_dialogue_envelope", lambda state, cam=None: (env, -40.0, "cam"))
    st = ProjectAnalysisState(project_id="p", sequence_id="seq", profile=_profile(), output_dir="/tmp")
    st.transcript_segments = [_seg("a", "Host", 1.0, 3.2, [("how", 1.0, 1.4), ("you", 1.4, 2.0), ("about.", 2.6, 3.2)]),
                              _seg("b", "Guest", 6.0, 7.0, [("Honestly", 6.0, 7.0)])]
    words = ep.refined_words(st)
    assert words[2] == (words[1][1], words[1][1])  # "about." collapses onto "you"
    gaps = ep._word_gaps(st, 0.0, 12.0, words)
    assert any(abs(a - 2.0) < 0.02 and abs(b - 6.0) < 0.02 for a, b in gaps), gaps
    heard = ep.audible_words(st, [w for s in st.transcript_segments for w in s.words])
    assert [w["word"] for w in heard] == ["how", "you", "Honestly"]
    # the CI case: the fake word starts exactly where the last real word's sound ends (its tail reaches in)
    st.transcript_segments[0] = _seg("a", "Host", 1.0, 2.6, [("how", 1.0, 1.4), ("you", 1.4, 1.98), ("about.", 1.98, 2.6)])
    words = ep.refined_words(st)
    assert words[2][1] - words[2][0] < 1e-6, words
    gaps = ep._word_gaps(st, 0.0, 12.0, words)
    assert any(abs(a - 2.0) < 0.02 and abs(b - 6.0) < 0.02 for a, b in gaps), gaps


def test_footage_time_markers_are_placed_on_the_edit() -> None:
    """Markers the transcription agent makes before the cut show where that moment plays in the cut.

    Seen in the app (FX3 "cut all the silences"): 31 transcription markers sat at their footage times, the last
    at 88 s on a 62 s cut. Kept: 15-30 s and 40-60 s of the footage (edited 0-15 s and 15-35 s), 60 fps.
    """
    from bangonpro.ai_engine.marker_timebase import place_master_markers_on_edit
    from bangonpro.ai_engine.state import TimeInterval

    fps = 60

    def marker(op_id: str, category: str, start_sec: float, end_sec: float | None = None, timebase: str | None = "master") -> dict:
        params = {"category": category, "label": op_id, "frame": round(start_sec * fps)}
        if timebase:
            params["timebase"] = timebase
        return {"op_id": op_id, "type": "add_marker", "params": params,
                "frame_range": {"fps_num": fps, "fps_den": 1, "in_frame": round(start_sec * fps), "out_frame": round((end_sec or start_sec) * fps),
                                "timeline_start": round(start_sec * fps)}}

    transcribe = {"request_id": "t", "operations": [
        marker("setup", "setup_trim", 0.0, 15.0),       # the trimmed head: shown at the start of the cut
        marker("section", "section", 15.0, 60.0),       # the rough cut places its own copy: dropped
        marker("review_kept", "review", 45.0, 47.0),    # in kept material: 45 s -> 20 s
        marker("review_cut", "review", 35.0, 36.0),     # speech the cut removed: nothing to review, dropped
        marker("take", "take_boundary", 32.0),          # an interruption the cut removed: at the edit point (15 s)
    ]}
    rough = {"request_id": "r", "operations": [marker("own", "section", 1.0, timebase=None)]}
    kept = [TimeInterval(15.0, 30.0), TimeInterval(40.0, 60.0)]

    out = place_master_markers_on_edit([transcribe, rough], kept)
    ops = {op["op_id"]: op for b in out for op in b["operations"]}
    assert set(ops) == {"setup", "review_kept", "take", "own"}
    assert ops["setup"]["frame_range"]["timeline_start"] == 0
    assert ops["review_kept"]["frame_range"]["timeline_start"] == 20 * fps
    assert ops["review_kept"]["frame_range"]["out_frame"] == 22 * fps
    assert ops["take"]["frame_range"]["timeline_start"] == 15 * fps
    assert ops["review_kept"]["params"]["timebase"] == "edit" and ops["review_kept"]["params"]["master_sec"] == 45.0
    assert ops["own"] is rough["operations"][0]  # markers already on the edit are untouched
    # the agents' own records stay in footage time, so placing twice gives the same result
    assert transcribe["operations"][2]["frame_range"]["timeline_start"] == 45 * fps
    assert place_master_markers_on_edit([transcribe, rough], kept) == out
    # no cut: the footage is the timeline
    assert place_master_markers_on_edit([transcribe], []) == [transcribe]
    # a batch whose every marker was cut is dropped rather than left empty
    assert place_master_markers_on_edit([{"request_id": "x", "operations": [marker("gone", "review", 35.0)]}], kept) == []


def test_transcription_markers_are_marked_as_footage_time() -> None:
    """Every marker the transcription agent emits says it is on the footage's time (the cut does not exist yet)."""
    import ast

    src = (Path(__file__).resolve().parents[2] / "bangonpro" / "ai_engine" / "agents" / "transcribe_diarise.py").read_text(encoding="utf-8")
    params = [kw.value for node in ast.walk(ast.parse(src)) if isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant)
              and node.args[0].value == "add_marker" for kw in node.keywords if kw.arg == "params"]
    assert params, "no add_marker calls found"
    for p in params:
        keys = {k.value: v.value for k, v in zip(p.keys, p.values, strict=True) if isinstance(k, ast.Constant) and isinstance(v, ast.Constant)}
        assert keys.get("timebase") == "master", f"marker without timebase: {keys.get('category')}"


def test_ai_panel_chooses_the_show_style_from_the_footage(tmp_path: Path) -> None:
    """With no style named, the panel's engine chooses as the department does: one camera is a talking head.

    V1.8 in-app run: the panel's first style, Podcast multicam, was used for a one-camera talking head.
    """
    from bangonpro.ai_engine import pipeline

    assert [pipeline.automatic_profile_id(n) for n in (0, 1, 2, 3)] == ["youtube_talking_head", "youtube_talking_head", "interview_two_camera", "podcast_multicam"]
    assert pipeline.count_video_inputs(["a.MP4", "b.mov", "mic.wav"]) == 2
    assert pipeline.count_video_inputs({"cam_wide": "a.mp4", "mic": "b.WAV"}) == 1
    snap = tmp_path / "timeline_state.json"
    snap.write_text(json.dumps({"api_version": "1.0", "state": {"clips": [], "media_bin": []}}), encoding="utf-8")
    state, _ = pipeline.run_production_pipeline(instruction="cut all the silences", inputs=None, output_dir=str(tmp_path / "out"), plan_only=True, project_state=snap)
    assert state.profile.get("profile_id") == "youtube_talking_head"
    named, _ = pipeline.run_production_pipeline(instruction="cut all the silences", inputs=None, output_dir=str(tmp_path / "out2"), plan_only=True,
                                                project_state=snap, profile_ref="podcast_multicam")
    assert named.profile.get("profile_id") == "podcast_multicam"


def test_kept_shots_keep_their_frames_through_a_revision_at_59_94() -> None:
    """V1.8 (T3 "make this part punchier" on FX3): shot times are stored to 0.1 ms; at 60000/1001 that lands just
    under the frame they came from, and rounding the in-point down moved every kept shot one frame earlier on each
    revision. A time within 1/100 of a frame of a boundary is that boundary."""
    from fractions import Fraction

    from bangonpro.ai_engine.agents.rough_cut_multicam import (
        outward_in_frame,
        outward_out_frame,
    )

    fps = float(Fraction(60000, 1001))
    for frame in (1618, 3853, 5279, 1, 59):
        stored = round(frame / fps, 4)
        assert outward_in_frame(stored, fps) == frame and outward_out_frame(stored, fps) == frame
    # a planned span still never loses a frame: an in-point inside a frame starts that frame, an out-point inside one ends after it
    assert outward_in_frame(26.98, fps) == 1617 and outward_out_frame(26.98, fps) == 1618


def test_a_range_edge_just_after_a_word_gets_the_cut_padding(tmp_path: Path) -> None:
    """T3 on FX3 ("move the bit about Netflix to the start"): the move ended 9 ms after the engine's end of "close."
    and was heard through the word. An edge within the padding of a word moves into the silence beside it."""
    from bangonpro.ai_engine.department.draft_qc import snap_out_of_words

    media = tmp_path / "words.mp4"
    _make_media(media)
    st = _state(tmp_path, media)
    b = TimelineCommandBuilder(project_id="p", sequence_id="seq", expected_revision=0, agent_id="rough_cut", agent_role="rough_cut", transaction_label="pad",
                               requires_approval=False, fps_num=FPS[0], fps_den=FPS[1])
    b.add_operation("create_sequence", params={"profile_id": "youtube_talking_head", "display_name": "pad", "width": 640, "height": 360, "fps_num": FPS[0], "fps_den": FPS[1]})
    for tid, kind in (("V1", "video"), ("A1", "audio")):
        b.add_operation("create_track", track_id=tid, params={"track_type": kind, "name": tid})
    for tid, stream in (("V1", "video"), ("A1", "audio")):
        b.add_operation("place_clip", media_ref="media_cam", clip_id=f"p_{tid}", track_id=tid, in_frame=_f(11.4), out_frame=_f(16.6) - 1, timeline_start=0, params={"stream": stream})
    v = DraftView(st, compile_command_batches([b.build()]))
    # words with real silences between them (master clock): "echo" ends at 14.3, "foxtrot" starts at 14.8
    spans = [(13.5, 14.0, "delta"), (14.0, 14.3, "echo"), (14.8, 15.0, "foxtrot"), (15.06, 15.4, "golf")]
    def tl(m: float) -> float:
        return m - 11.4  # the clip starts at source 11.4 s on timeline 0

    def master(t: float) -> float:
        return v.audio_master_at(v.f(t))

    def clear_of_words(m: float) -> bool:
        return all(not (w[0] + 0.01 < m < w[1] - 0.01) for w in spans)

    # 10 ms after "echo", just before "foxtrot", and in the short silence between "foxtrot" and "golf": each edge
    # moves into the silence beside the word (its quietest moment), never more than 0.4 s from the word
    for t, word in ((14.31, (14.0, 14.3)), (14.79, (14.8, 15.0)), (15.02, (14.8, 15.0))):
        m = master(snap_out_of_words(v, tl(t), spans))
        assert clear_of_words(m) and min(abs(m - word[0]), abs(m - word[1])) <= 0.4 + 1.5 / v.c.fps, (t, m)
    # a time already clear of every word is left where it is
    assert snap_out_of_words(v, tl(14.55), spans) == tl(14.55)


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg is required to measure loudness")
def test_dialogue_lands_on_the_loudness_target_after_the_chain(tmp_path: Path) -> None:
    """T2 on FX3: the chain's one-pass normaliser left the programme at -15.3 LUFS (target -14 ±1) and QC blocked the
    draft. The Audio Engineer measures the assembled dialogue through its chain and adds a final trim after it."""
    from bangonpro.ai_engine.agents import audio_graphics_qc as agq
    from bangonpro.ai_engine.state import AudioFilterSpec

    media = tmp_path / "loud.mp4"
    _make_media(media)
    st = _state(tmp_path, media)
    st.intent.restore_audio = True
    b = TimelineCommandBuilder(project_id="p", sequence_id="seq", expected_revision=0, agent_id="rough_cut", agent_role="rough_cut", transaction_label="cut",
                               requires_approval=False, fps_num=FPS[0], fps_den=FPS[1])
    b.add_operation("create_sequence", params={"profile_id": "youtube_talking_head", "display_name": "loud", "width": 640, "height": 360, "fps_num": FPS[0], "fps_den": FPS[1]})
    for tid, kind in (("V1", "video"), ("A1", "audio")):
        b.add_operation("create_track", track_id=tid, params={"track_type": kind, "name": tid})
    for tid, stream in (("V1", "video"), ("A1", "audio")):
        b.add_operation("place_clip", media_ref="media_cam", clip_id=f"p_{tid}", track_id=tid, in_frame=_f(11.5), out_frame=_f(18.5) - 1, timeline_start=0, params={"stream": stream})
    st.command_batches = [b.build()]
    # a chain that misses the target by a few dB (as the one-pass normaliser did)
    st.audio_filters = [AudioFilterSpec(filter_id="flt_a1_level", mlt_service="volume", mlt_params={"level": -3.0}, ffmpeg_filter="volume=-3dB", track_id="A1")]
    st.ffmpeg_audio_filtergraph = "volume=-3dB"
    out = agq.trim_to_measured_loudness(st)
    assert out is not None and out["measured_lufs"] is not None, out
    if abs(out["target_lufs"] - out["measured_lufs"]) <= 6.0:
        assert abs(out["after_lufs"] - out["target_lufs"]) <= 0.3, out
        assert st.audio_filters[-1].filter_id == "flt_a1_loudness_trim" and st.ffmpeg_audio_filtergraph.endswith(f"volume={out['trim_db']:.2f}dB")
    else:
        assert abs(out["trim_db"]) == 6.0  # never more than 6 dB in one go


def test_uncertain_words_are_flagged_where_they_play(tmp_path: Path) -> None:
    """T2 "Flag uncertain words for review": a word the recogniser was under 50% sure of gets a marker in the cut."""
    from bangonpro.ai_engine.department.agents import _flag_uncertain_words
    from bangonpro.ai_engine.state import TimeInterval

    media = tmp_path / "w.mp4"
    media.write_bytes(b"0")
    st = _state(tmp_path, media)
    words = st.transcript_segments[0].words
    words[2]["confidence"] = 0.31  # "charlie" at 13.0 s on the master clock
    words[4]["confidence"] = 0.92
    st.kept_master_intervals = [TimeInterval(12.0, 12.6), TimeInterval(12.9, 18.0)]  # 12.6-12.9 s cut
    b = TimelineCommandBuilder(project_id="p", sequence_id="seq", expected_revision=0, agent_id="captions", agent_role="captions", transaction_label="c",
                               requires_approval=False, fps_num=FPS[0], fps_den=FPS[1])
    flagged = _flag_uncertain_words(st, b)
    assert flagged == [words[2]["word"]]
    m = st.review_markers[-1]
    assert m.label.startswith("Check word") and abs(m.timeline_sec - (0.6 + (13.0 - 12.9))) < 1e-6
    assert b.operation_count == 1


def test_a_sentence_said_again_loses_its_first_attempt(tmp_path: Path) -> None:
    """T2 "remove obvious false starts" / T3 "make it tighter": FX3 opens with a flubbed take of its first sentence."""
    from bangonpro.ai_engine.department.editorial_pacing import find_retakes

    media = tmp_path / "w.mp4"
    media.write_bytes(b"0")
    st = _state(tmp_path, media)

    def seg(sid: str, t0: float, text: str) -> TranscriptSegment:
        ws = [{"word": w, "start_sec": round(t0 + i * 0.3, 2), "end_sec": round(t0 + i * 0.3 + 0.25, 2), "timing": "asr"} for i, w in enumerate(text.split())]
        return TranscriptSegment(segment_id=sid, start_sec=ws[0]["start_sec"], end_sec=ws[-1]["end_sec"], speaker_id="Presenter", camera_id="cam", text=text, confidence=0.9,
                                 is_low_confidence=False, energy_db=-20.0, backend="faster_whisper", is_neural_inference=True, transcript_quality="neural_asr", words=ws)

    st.transcript_segments = [
        seg("s1", 1.0, "YouTube now gets"), seg("s2", 2.2, "twice as much as of America's TV time as Netflix."),   # the flub, split at a pause
        seg("s3", 8.0, "YouTube now gets us twice as much as America's TV time as Netflix, and almost nobody makes TV for it."),
        seg("s4", 13.0, "No. No."), seg("s5", 14.0, "Think about what that means."), seg("s6", 16.0, "Think about what that really means for television."),
    ]
    takes = find_retakes(st)
    assert [t["text"].split()[0:3] for t in takes] == [["YouTube", "now", "gets"]], takes
    t = takes[0]
    assert t["start_sec"] < 1.0 and abs(t["end_sec"] - (8.0 - 0.03)) < 1e-6 and t["kept_take"].startswith("YouTube now gets us")


def test_punch_in_scales_only_the_range_framed_for_a_talking_head(tmp_path: Path) -> None:
    """T2 "occasional subtle punch-ins": a Transform scale on the picture over the range, split at its edges."""
    from bangonpro.ai_engine.department.draft_qc import punch_in_ops, punch_in_rect

    assert punch_in_rect(3840, 2160, 1.1) == "0=-192 -65 4224 2376 1"  # 10% larger, extra height mostly from the bottom
    media = tmp_path / "w.mp4"
    media.write_bytes(b"0")
    st = _state(tmp_path, media)
    st.transcript_segments = []  # the split mechanics (edges are moved out of words separately: snap_out_of_words)
    v = DraftView(st, _single_cam_compiled())  # three 150-frame clips at 0, 150, 300
    ops = punch_in_ops(v, v.s(200), v.s(260), scale=1.1)
    picture = [o for o in ops if o["type"] == "split_clip" and not o.get("_linked_from")]
    sound = [o for o in ops if o["type"] == "split_clip" and o.get("_linked_from")]
    effect = [o for o in ops if o["type"] == "add_effect"]
    assert [o["params"]["split_frame"] for o in picture] == [200, 260] and all(o["params"].get("unlinked") for o in picture), ops
    # the sound is split at the same frames, piece by piece, so picture and sound stay one clip list (T1.5)
    assert [o["params"]["split_frame"] for o in sound] == [200, 260] and sound[1]["clip_id"] == sound[0]["params"]["new_clip_id"], ops
    assert len(effect) == 1 and effect[0]["clip_id"] == picture[0]["params"]["new_clip_id"] and effect[0]["params"]["properties"]["rect"].startswith("0=")
    with pytest.raises(ValueError):
        punch_in_ops(v, 1.0, 1.1)  # under half a second


def test_ledger_reads_list_numbers_as_numbering_not_facts() -> None:
    """T2 on FX3: a numbered list "1. Sets 2. Multiple cameras 3. Formats" was reported as inventing the numbers 2 and 3."""
    from types import SimpleNamespace

    from bangonpro.ai_engine.department.coverage_ledger import verify

    clip = SimpleNamespace(params={"clip_kind": "kdenlivetitle", "graphic_kind": "stat_card", "title": "1. Sets\n2. Multiple cameras\n3. Formats", "display_name": "Stat Card: x"},
                           timeline_start=600, timeline_end_inclusive=899)
    fake = SimpleNamespace(clip=clip)
    made_up = SimpleNamespace(params={"clip_kind": "kdenlivetitle", "graphic_kind": "callout", "title": "40% of viewers", "display_name": "Callout: 40%"},
                              timeline_start=1000, timeline_end_inclusive=1100)
    compiled = SimpleNamespace(v2_clips=[fake.clip], v1_clips=[], a1_clips=[], captions=[], audio_filters=[], fps=60.0, width=3840, height=2160)
    st = SimpleNamespace(transcript_segments=[SimpleNamespace(text="Sets, multiple cameras, formats you can explain in one sentence.")], metadata={}, review_markers=[],
                         media_assets={}, rough_cut_shots=[], setup_delay_sec=0.0)
    doc = {"draft_qc": {"defects": []}, "artifacts": {}}
    rows = {r["capabilities"][0]: r for r in verify("Use simple diagrams or numbered steps.\nNever invent facts.", compiled, doc, st)}
    assert rows["diagrams"]["status"] == "done" and rows["no_invention"]["status"] == "done", rows
    compiled.v2_clips.append(made_up)
    rows = {r["capabilities"][0]: r for r in verify("Never invent facts.", compiled, doc, st)}
    assert rows["no_invention"]["status"] == "not_done" and "40" in rows["no_invention"]["reason"]


def test_director_graphics_never_show_template_placeholders(tmp_path: Path) -> None:
    """T2 on FX3: callouts read "NOTE YouTube · 15.8%" and a list drawn with the comparison template showed
    "BEFORE — AFTER —". The Director's graphics carry only the text given; comparison/chart need data it cannot give."""
    import defusedxml.ElementTree as DET

    from bangonpro.ai_engine.department.draft_qc import GRAPHIC_KINDS, graphic_ops

    media = tmp_path / "w.mp4"
    media.write_bytes(b"0")
    st = _state(tmp_path, media)
    v = DraftView(st, _single_cam_compiled())

    def texts(ops: list[dict]) -> str:
        xml = ops[0]["params"]["kdenlive_title_xml"]
        return " | ".join((c.text or "") for c in DET.fromstring(xml).iter("content"))

    callout = texts(graphic_ops(v, "callout", "YouTube · 15.8%", start_sec=1.0, duration_sec=3.0))
    assert "YouTube · 15.8%" in callout and "NOTE" not in callout
    stat = texts(graphic_ops(v, "stat_card", "15.8%", start_sec=1.0, duration_sec=3.0))
    assert "15.8%" in stat and "KEY METRIC" not in stat
    steps = texts(graphic_ops(v, "numbered_list", "1. Sets\n2. Multiple cameras\n3. Formats", start_sec=1.0, duration_sec=4.0, subtitle="Proper TV"))
    assert all(x in steps for x in ("1. Sets", "2. Multiple cameras", "3. Formats")) and "BEFORE" not in steps and "AFTER" not in steps
    assert "comparison" not in GRAPHIC_KINDS and "chart" not in GRAPHIC_KINDS
    with pytest.raises(ValueError):
        graphic_ops(v, "comparison", "x", start_sec=1.0, duration_sec=3.0)
    ops = graphic_ops(v, "numbered_list", "1. a\n2. b", start_sec=1.0, duration_sec=4.0)
    assert ops[1]["type"] == "add_effect" and ops[1]["params"]["mlt_service"] == "qtblend"  # animated like every graphic


def test_vertical_clips_get_subject_boxes_when_ingest_did_not_sample(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """T10 "the 9:16 preset keeps the face framed": shorts asked for in a revision were cropped at the centre ("no subject
    evidence") because ingest had not sampled the pictures. Distribution samples them on demand, through the same cache."""
    from types import SimpleNamespace

    from bangonpro.ai_engine.department import agents, media_visual

    media = tmp_path / "w.mp4"
    media.write_bytes(b"0")
    st = _state(tmp_path, media)
    calls: list[str] = []
    sample = {"samples": {"t": [0.0, 2.0], "box": [[0.4, 0.2, 0.6, 0.7], [0.42, 0.2, 0.62, 0.7]]}, "sampling": {"samples": 2}}
    monkeypatch.setattr(media_visual, "analyse_camera", lambda path, **kw: calls.append(path) or sample)
    store: dict[str, object] = {}
    cache = SimpleNamespace(get=lambda kind, ver, key: store.get(str(key)), put=lambda kind, ver, key, val: store.__setitem__(str(key), val))
    ctx = SimpleNamespace(state=st, cache=cache, token=SimpleNamespace(check=lambda _m: None))
    agents._ensure_visual_analysis(ctx)
    boxes = st.metadata["visual_analysis"]["cam"]["samples"]["box"]
    assert calls == [str(media)] and boxes and boxes[0][0] == 0.4
    st.metadata.pop("visual_analysis")
    agents._ensure_visual_analysis(ctx)  # served from the cache the second time
    assert calls == [str(media)] and st.metadata["visual_analysis"]["cam"]["samples"]["box"]
