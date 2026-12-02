# SPDX-FileCopyrightText: 2026 Bang On Pro Contributors
# SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
"""V1.8 T15: a reference's cuts, fades, punch-ins and captions are measured where they happen.

V1.6 compared 18 frames sampled ~10 s apart from the first three minutes: a 20-minute reference with hard cuts read
as 85% dissolves, its graphics cards as centred captions, and content changes as punch-ins.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from bangonpro.ai_engine.department import reference_style as rs

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is required")


def _ff(*args: str) -> None:
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", *args], check=True)


def test_hard_cuts_and_dissolves_are_told_apart(tmp_path: Path) -> None:
    # red | hard cut at 2.0 | blue, dissolving into green from 3.4 to 4.0 (xfade)
    v = tmp_path / "cuts.mp4"
    _ff("-f", "lavfi", "-i", "color=red:s=320x180:r=25:d=2", "-f", "lavfi", "-i", "color=blue:s=320x180:r=25:d=2", "-f", "lavfi", "-i", "color=green:s=320x180:r=25:d=2",
        "-filter_complex", "[1][2]xfade=transition=fade:duration=0.6:offset=1.4,settb=AVTB,fps=25,format=yuv420p[bg];[0]settb=AVTB,fps=25,format=yuv420p[r];"
        "[r][bg]concat=n=2:v=1:a=0", "-c:v", "libx264", str(v))
    r = rs.measure_cuts(v, [2.0, 3.7], 320, 180)
    assert r["hard_cuts"] == 1 and r["dissolves"] == 1 and r["dissolve_ratio"] == 0.5


def test_a_punch_in_is_the_same_picture_closer(tmp_path: Path) -> None:
    v = tmp_path / "punch.mp4"
    _ff("-f", "lavfi", "-i", "testsrc2=s=320x180:r=25:d=2", "-filter_complex",
        "[0]split[a][b];[b]crop=iw/1.25:ih/1.25,scale=320:180[z];[a][z]concat=n=2:v=1:a=0,format=yuv420p", "-c:v", "libx264", str(v))
    r = rs.measure_cuts(v, [2.0], 320, 180)
    assert r["punch_ins"] == 1 and r["punch_in_share"] == 1.0
    w = tmp_path / "other.mp4"  # a cut to a different picture is not a punch-in
    _ff("-f", "lavfi", "-i", "testsrc2=s=320x180:r=25:d=2", "-f", "lavfi", "-i", "smptebars=s=320x180:r=25:d=2", "-filter_complex", "[0][1]concat=n=2:v=1:a=0,format=yuv420p",
        "-c:v", "libx264", str(w))
    assert rs.measure_cuts(w, [2.0], 320, 180)["punch_ins"] == 0


def test_fades_are_read_at_the_start_and_end(tmp_path: Path) -> None:
    v = tmp_path / "fade.mp4"
    _ff("-f", "lavfi", "-i", "color=gray:s=160x90:r=25:d=6", "-vf", "fade=t=in:st=0:d=1,fade=t=out:st=5:d=1,format=yuv420p", "-c:v", "libx264", str(v))
    f = rs.measure_fades(v, 6.0, 160, 90)
    assert 0.5 <= f["fade_in_sec"] <= 1.2 and 0.5 <= f["fade_out_sec"] <= 1.2
    w = tmp_path / "nofade.mp4"
    _ff("-f", "lavfi", "-i", "color=gray:s=160x90:r=25:d=6", "-vf", "format=yuv420p", "-c:v", "libx264", str(w))
    assert rs.measure_fades(w, 6.0, 160, 90) == {"fade_in_sec": 0.0, "fade_out_sec": 0.0}


def test_text_on_a_full_screen_card_is_graphics_not_captions(tmp_path: Path) -> None:
    """A presenter (skin tones) with no caption, alternating with full-screen text cards."""
    v = tmp_path / "cards.mp4"
    presenter = "color=c=0xC68E6A:s=320x180:r=25:d=10"  # a skin-toned frame stands in for the presenter
    # a dark card with a row of thin white strokes in the middle (letters; ffmpeg builds may lack drawtext)
    card = "color=c=0x101830:s=320x180:r=25:d=10," + ",".join(f"drawbox=x={60 + 14 * i}:y=78:w=3:h=24:color=white:t=fill" for i in range(14))
    _ff("-f", "lavfi", "-i", presenter, "-f", "lavfi", "-i", card, "-filter_complex", "[0][1]concat=n=2:v=1:a=0,format=yuv420p", "-c:v", "libx264", str(v))
    o = rs._sample_overlay_and_colour_frames(v, 20.0, 320, 180, max_frames=20)
    assert o["caption_detected"] is False
    assert 0.3 <= o["fullscreen_graphics_share"] <= 0.7 and 0.3 <= o["presenter_share"] <= 0.7
    assert o["frames_sampled"] == 4  # one frame every 5 s across the whole video, not just its start
    assert np.isfinite(o["median_luma"])


def test_a_resource_fork_beside_a_learned_style_is_not_a_profile(tmp_path: Path) -> None:
    """macOS writes ``._name.json`` beside files on ExFAT drives; one stopped a job loading a learned style."""
    import json

    from bangonpro.show_profiles.loader import (
        list_show_profiles,
        resolve_show_profile_path,
    )

    (tmp_path / "ref_style.json").write_text(json.dumps({"profile_id": "ref-style"}), encoding="utf-8")
    (tmp_path / "._ref_style.json").write_bytes(b"\x00\x05\x16\x07\x00\x02\x00\x00Mac OS X        \xb0\xff")
    assert resolve_show_profile_path("ref-style", custom_dirs=[tmp_path]) == (tmp_path / "ref_style.json").resolve()
    assert resolve_show_profile_path("ref_style", custom_dirs=[tmp_path]) == (tmp_path / "ref_style.json").resolve()  # the saved slug
    assert "ref-style" in list_show_profiles(custom_dirs=[tmp_path])
    assert all(not str(x.get("path", "")).endswith("._ref_style.json") for x in rs.list_reference_styles(tmp_path))


def test_a_style_that_cuts_to_cards_gets_full_screen_cards() -> None:
    from bangonpro.ai_engine.agents.audio_graphics_qc import (
        generate_kdenlive_fullscreen_card_xml,
    )
    from bangonpro.ai_engine.department import editorial_graphics as eg
    from bangonpro.ai_engine.state import ProjectAnalysisState, TranscriptSegment

    st = ProjectAnalysisState(project_id="p", sequence_id="s", profile={"graphics_rules": {"fullscreen_card_share": 0.2}}, output_dir="/tmp")
    segs, t = [], 0.0
    for i in range(20):  # a 100 s talk: one five-second sentence after another
        words = [{"word": w, "start_sec": round(t + k * 0.6, 2), "end_sec": round(t + k * 0.6 + 0.5, 2)} for k, w in enumerate(f"point {i} is that the gap is real today.".split())]
        segs.append(TranscriptSegment(segment_id=f"s{i}", start_sec=t, end_sec=t + 5.0, speaker_id="Host", camera_id="cam", text=" ".join(w["word"] for w in words),
                                      confidence=0.9, is_low_confidence=False, energy_db=-20.0, is_neural_inference=True, words=words))
        t += 5.0
    st.transcript_segments = segs
    occupied = [(0.0, 4.0), (48.0, 53.0)]  # a title card and something else already on screen
    cards = eg.plan_fullscreen_cards(st, occupied)
    covered = sum(c["duration_sec"] for c in cards)
    assert 0.15 * 100 <= covered <= 0.25 * 100, cards
    assert all(eg._free((c["start_sec"], c["start_sec"] + c["duration_sec"]), [(0.0, 4.0), (48.0, 53.0)], gap=1.0) for c in cards)
    assert all(abs(c["start_sec"] % 5.0) < 1e-6 for c in cards)  # on a sentence start
    assert cards[0]["title"].startswith("point") and cards[-1]["start_sec"] > 60.0  # spread over the programme
    assert eg.plan_fullscreen_cards(ProjectAnalysisState(project_id="p", sequence_id="s", profile={}, output_dir="/tmp"), []) == []  # no style, no cards
    xml = generate_kdenlive_fullscreen_card_xml(title="The gap is real", width=1920, height=1080, accent_hex="#183868")
    assert 'rect="0,0,1920,1080"' in xml and ",255\" pencolor" in xml  # an opaque full-frame card


def test_a_render_that_stops_making_progress_is_stopped(tmp_path: Path) -> None:
    """MLT froze for good half way through a draft; the export must not wait forever."""
    import sys
    import time

    from bangonpro.ai_engine.project_builder import run_melt_watched

    frozen = tmp_path / "frozen_melt.py"
    frozen.write_text("import sys, time\nfor f in range(3):\n    sys.stderr.write(f'Current Frame: {f}, percentage: 1\\r'); sys.stderr.flush(); time.sleep(0.2)\ntime.sleep(60)\n")
    t0 = time.monotonic()
    rc, text = run_melt_watched([sys.executable, str(frozen)], env=dict(os.environ), stall_sec=2.0)
    assert rc == -9 and "at frame 2" in text and time.monotonic() - t0 < 20
    working = tmp_path / "working_melt.py"
    working.write_text("import sys, time\nfor f in range(5):\n    sys.stderr.write(f'Current Frame: {f}, percentage: 1\\r'); sys.stderr.flush(); time.sleep(0.5)\n")
    assert run_melt_watched([sys.executable, str(working)], env=dict(os.environ), stall_sec=2.0)[0] == 0


def test_the_trim_is_corrected_by_what_the_render_measures() -> None:
    """Both T15 renders and T10's master landed ~1.3 dB under target: the trim was set on an ffmpeg stand-in."""
    from bangonpro.ai_engine.department.jobs import _with_render_trim

    trim = {"op_id": "a6", "type": "add_audio_filter", "track_id": "A1", "params": {"filter_id": "flt_a1_loudness_trim", "mlt_service": "volume",
                                                                                     "mlt_params": {"level": 1.4, "gain": "1.40dB"}, "ffmpeg_filter": "volume=1.40dB"}}
    chain = {"op_id": "a5", "type": "add_audio_filter", "track_id": "A1", "params": {"filter_id": "flt_a1_loudnorm", "mlt_service": "dynamic_loudness"}}
    batches = [{"request_id": "r", "operations": [chain, trim]}]
    out = _with_render_trim(batches, 1.3)
    assert out[0]["operations"][1]["params"]["mlt_params"] == {"level": 2.7, "gain": "2.70dB"} and out[0]["operations"][1]["params"]["ffmpeg_filter"] == "volume=2.70dB"
    assert batches[0]["operations"][1]["params"]["mlt_params"]["level"] == 1.4  # the agents' own batches are untouched
    added = _with_render_trim([{"request_id": "r", "operations": [chain]}], -0.8)[0]["operations"]
    assert [op["params"]["filter_id"] for op in added] == ["flt_a1_loudnorm", "flt_a1_loudness_trim"] and added[1]["params"]["mlt_params"]["level"] == -0.8
    assert _with_render_trim(batches, 0.0) is batches


def test_a_spoken_list_becomes_numbered_steps_when_the_brief_asks() -> None:
    """T2/T11: "Use simple diagrams or numbered steps where the spoken content supports them" was left undone though
    FX3 says "Proper TV is different. Sets, multiple cameras, formats, you can explain in one sentence…"."""
    from bangonpro.ai_engine.department import editorial_graphics as eg
    from bangonpro.ai_engine.state import ProjectAnalysisState, TranscriptSegment

    def seg(i: int, t: float, text: str) -> TranscriptSegment:
        words = [{"word": w, "start_sec": round(t + k * 0.4, 2), "end_sec": round(t + k * 0.4 + 0.35, 2)} for k, w in enumerate(text.split())]
        return TranscriptSegment(segment_id=f"s{i}", start_sec=t, end_sec=words[-1]["end_sec"], speaker_id="Host", camera_id="cam", text=text, confidence=0.9,
                                 is_low_confidence=False, energy_db=-20.0, is_neural_inference=True, words=words)

    st = ProjectAnalysisState(project_id="p", sequence_id="s", profile={}, output_dir="/tmp")
    st.transcript_segments = [seg(0, 0.0, "Proper TV is different."), seg(1, 2.0, "Sets, multiple cameras, formats, you can explain in one sentence."),
                              seg(2, 8.0, "Yeah, yeah, yeah, okay."), seg(3, 11.0, "So, um, like, I think so.")]
    lists = eg.spoken_lists(st)
    assert [x["items"] for x in lists] == [["Sets", "Multiple cameras", "Formats"]] and lists[0]["lead"] == "Proper TV is different"
    st.instruction = "Use simple diagrams or numbered steps where the spoken content supports them."
    cards = eg.plan_spoken_lists(st, [])
    assert cards and cards[0]["title"] == "1. Sets\n2. Multiple cameras\n3. Formats" and abs(cards[0]["start_sec"] - 1.8) < 0.01
    st.instruction = "Cut the pauses."
    assert eg.plan_spoken_lists(st, []) == []  # only when the brief asks for steps, lists or diagrams
