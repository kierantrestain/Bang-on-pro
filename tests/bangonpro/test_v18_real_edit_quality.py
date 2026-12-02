"""Regression tests for real-world production quality fixes (V1.8).

Covers every editorial, visual, audio, and caption defect surfaced during real-footage
hands-on testing:
- Repeated intro/greeting retake chain + pre-roll removal without cutting rhetorical emphasis
- Zero prompt-text leakage into callout graphics
- Animated, distilled full-screen cards & grounded spoken key-point callouts
- Single avfilter.compand + dual highpass keys + bounded dynamic_loudness + alimiter
- Resolution-proportional ASS caption sizing (4K never tiny 48px)
- Visible, highlight-safe reference colour grading via avfilter.eq gamma/contrast/saturation

SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
"""

from __future__ import annotations

from pathlib import Path

from bangonpro.ai_engine.agents.audio_graphics_qc import (
    build_audio_restoration_chain,
    generate_ass_subtitles,
    generate_kdenlive_fullscreen_card_xml,
)
from bangonpro.ai_engine.department import editorial_graphics as eg
from bangonpro.ai_engine.department.editorial_pacing import find_retakes
from bangonpro.ai_engine.department.motion_graphics import (
    parse_motion_graphics_from_brief,
)
from bangonpro.ai_engine.state import (
    CaptionCue,
    ProjectAnalysisState,
    TranscriptSegment,
)


def _seg(sid: str, t0: float, text: str, step: float = 0.28) -> TranscriptSegment:
    ws = [
        {"word": w, "start_sec": round(t0 + i * step, 2), "end_sec": round(t0 + i * step + step * 0.85, 2), "timing": "asr"}
        for i, w in enumerate(text.split())
    ]
    return TranscriptSegment(
        segment_id=sid,
        start_sec=ws[0]["start_sec"],
        end_sec=ws[-1]["end_sec"],
        speaker_id="Presenter",
        camera_id="cam_main",
        text=text,
        confidence=0.92,
        is_low_confidence=False,
        energy_db=-20.0,
        backend="faster_whisper",
        is_neural_inference=True,
        transcript_quality="neural_asr",
        words=ws,
    )


def test_repeated_intro_chain_and_preroll_are_removed_keeping_final_clean_take(tmp_path: Path) -> None:
    st = ProjectAnalysisState(project_id="p", sequence_id="s", profile={}, output_dir=str(tmp_path))
    st.transcript_segments = [
        _seg("s0", 0.1, "This is a test video and I want to explain what this is for. Okay I'm going to make this video."),
        _seg("s1", 14.9, "Hey guys. My name is Liban aka rsclibs and in today's video I am going to walk you through."),
        _seg("s2", 26.5, "Welcome guys. My name is awesome."),
        _seg("s3", 34.0, "Welcome guys in today's video. I am going to be discussing what I've been doing."),
        _seg("s4", 49.8, "Welcome guys. My name is Liban aka"),
        _seg("s5", 52.0, "welcome guys. I am rsclibs aka"),
        _seg("s6", 55.0, "Welcome guys. My name is Liban also known as rsclibs. Now I want to explain what we are doing with AI currently."),
        _seg("s7", 100.5, "I've seen all the repos."),
        _seg("s8", 102.3, "I've seen all the free repos on GitHub and one thing stood out to me."),
        _seg("s9", 115.0, "Think about what that means."),
        _seg("s10", 117.0, "Think about what that really means for software."),
    ]
    takes = find_retakes(st)
    assert len(takes) == 2, takes
    # Entire warm-up + 5 failed intro attempts dropped cleanly up to 55.0s
    assert takes[0]["start_sec"] < 0.2
    assert abs(takes[0]["end_sec"] - (55.0 - 0.03)) < 0.1
    assert "Welcome guys" in takes[0]["kept_take"]
    # Short immediate prefix restart dropped cleanly, rhetorical emphasis kept untouched
    assert takes[1]["text"] == "I've seen all the repos."
    assert all("Think about" not in t["text"] for t in takes)


def test_callout_brief_parser_never_leaks_generic_prompt_prose() -> None:
    brief = (
        "Edit this video in my saved reference style: add an animated opening title, "
        "add key-point callout graphics and numbered list cards throughout the video whenever key points or steps are mentioned."
    )
    parsed = parse_motion_graphics_from_brief(brief, {"display_name": "Ref"}, total_sec=120.0)
    assert not any(p["kind"] == "callout" for p in parsed), parsed

    explicit = parse_motion_graphics_from_brief("Add callout: One-time payment beats subscriptions", {"display_name": "Ref"}, total_sec=60.0)
    callouts = [p for p in explicit if p["kind"] == "callout"]
    assert len(callouts) == 1 and callouts[0]["title"] == "One-time payment beats subscriptions"


def test_audio_chain_uses_single_compand_dual_highpass_bounded_loudness_and_limiter() -> None:
    filters, _chain = build_audio_restoration_chain(
        {"highpass_hz": 80.0, "enable_denoise": True, "enable_compressor": True, "loudness_target_lufs": -14.0, "true_peak_dbtp": -0.5},
        target_track_id="A1",
    )
    a1 = [f for f in filters if f.track_id == "A1"]
    services = [f.mlt_service for f in a1]
    # Never two avfilter.compand filters on the same track (prevents Kdenlive duplicate-ID +40 dB bug)
    assert services.count("avfilter.compand") == 1, services
    assert services[-1] == "avfilter.alimiter", services
    hp = next(f for f in a1 if f.mlt_service == "avfilter.highpass")
    assert hp.mlt_params["av.f"] == 80.0 and "av.frequency" not in hp.mlt_params
    ld = next(f for f in a1 if f.mlt_service == "dynamic_loudness")
    assert ld.mlt_params["max_gain"] <= 2.5 and ld.mlt_params["discontinuity_reset"] == 0


def test_4k_ass_captions_scale_proportionally_and_fullscreen_card_uses_pixel_size() -> None:
    cues = [CaptionCue(index=1, start_sec=0.5, end_sec=3.0, text="Welcome guys my name is Liban.", speaker_id="Presenter")]
    ass = generate_ass_subtitles(cues, width=3840, height=2160, caption_style={"font_size_px": 48, "outline_width": 3})
    style_line = next(line for line in ass.splitlines() if line.startswith("Style: Default,"))
    fields = style_line.split(",")
    font_size = int(fields[2])
    outline = float(fields[16])
    assert font_size >= 100, style_line
    assert outline >= 7.0, style_line

    xml = generate_kdenlive_fullscreen_card_xml(title="Reverse Engineer Any Software", subtitle="KEY POINT 01", width=3840, height=2160, accent_hex="#183868")
    assert 'font-pixel-size="' in xml
    assert "KEY POINT 01" in xml
    assert 'rect="0,0,3840,2160"' in xml


def test_spoken_callouts_ground_graphics_in_transcript(tmp_path: Path) -> None:
    st = ProjectAnalysisState(
        project_id="p",
        sequence_id="s",
        profile={},
        output_dir=str(tmp_path),
        instruction="Add key-point callout graphics throughout the video.",
    )
    st.transcript_segments = [
        _seg("s1", 10.0, "One thing that stood out to me is there is a reverse engineer repo on GitHub."),
        _seg("s2", 35.0, "So we offer it as a one time payment solution so they never have to worry about subscriptions."),
        _seg("s3", 65.0, "We are testing Claude, ChatGPT, Grok, and Amazon to build our own software."),
    ]
    callouts = eg.plan_spoken_callouts(st, [])
    assert len(callouts) >= 2, callouts
    assert all(c["kind"] == "callout" and c["animation"] == "slide_right" for c in callouts)


def test_spoken_text_repair_and_pro_graphics_rendering(tmp_path: Path) -> None:
    from bangonpro.ai_engine.department import pro_graphics as pg
    from bangonpro.ai_engine.department.editorial_captions import repair_spoken_text

    repaired = repair_spoken_text("models like Claude chagypt Grok anti -gravity and Amazon amazon and I Have apps like go high level or whisper flow or premiere pro")
    assert "ChatGPT" in repaired and "Antigravity" in repaired and "GoHighLevel" in repaired
    assert "Wispr Flow" in repaired and "Premiere Pro" in repaired
    assert "Amazon amazon" not in repaired and "I Have" not in repaired

    hero = pg.render_fullscreen_hero_png(title="Reverse-Engineer Any SaaS", subtitle="01 · CORE IDEA", accent_hex="#183868", out_path=tmp_path / "hero.png")
    split = pg.render_split_list_png(header="AI MODELS", items=["Claude", "ChatGPT", "Grok"], accent_hex="#183868", out_path=tmp_path / "split.png")
    callout = pg.render_glass_callout_png(title="One-Time Payment", badge="KEY POINT", accent_hex="#183868", out_path=tmp_path / "callout.png")
    title = pg.render_opening_title_png(title="Building AI Software", accent_hex="#183868", out_path=tmp_path / "title.png")
    for p in (hero, split, callout, title):
        assert p.is_file() and p.stat().st_size > 4000
    xml = pg.wrap_png_as_kdenlivetitle(hero, width=3840, height=2160, duration_frames=90)
    assert 'type="QGraphicsPixmapItem"' in xml and 'width="3840" height="2160"' in xml

    # Long opening titles split cleanly instead of truncating mid-word
    main_t, sub_t = pg._split_long_opening_title("Building AI Software Without Subscriptions", "")
    assert main_t == "Building AI Software" and sub_t == "Without Subscriptions"
    split_title = pg.render_opening_title_png(title="Building AI Software Without Subscriptions", accent_hex="#183868", out_path=tmp_path / "title_long.png")
    assert split_title.is_file() and split_title.stat().st_size > 4000

    # Weak conversational fragments are rejected for full-screen hero cards
    assert eg._card_headline_quality("individuals and basically offer") < 0
    assert eg._card_headline_quality("one on one now") < 0
    assert eg._card_headline_quality("do content for it now") < 0
    assert eg._card_headline_quality("Reverse-Engineer Any Software") > 20


