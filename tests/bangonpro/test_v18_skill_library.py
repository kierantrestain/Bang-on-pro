# SPDX-FileCopyrightText: 2026 Bang On Pro Contributors
# SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
"""Tests for the V1.8 56-skill library, extended SKILL_TOOLS, and contextual retrieval."""

from __future__ import annotations

import pytest
from bangonpro.ai_engine.department import skills as sk
from bangonpro.ai_engine.department.registry import AGENT_ORDER
from bangonpro.ai_engine.department.skill_library import (
    GPL3_COMPATIBLE_LICENSES,
    SKILL_LIBRARY,
    validate_skill_library,
)


def test_skill_library_inventory_and_gpl_compliance() -> None:
    report = validate_skill_library()
    assert report["ok"], report["errors"]
    assert 50 <= report["total_skills"] <= 60
    assert report["agents_covered"] == len(AGENT_ORDER) == 14
    for agent_id in AGENT_ORDER:
        assert report["by_agent"][agent_id] >= 3, f"{agent_id} has too few skills"
    for s in SKILL_LIBRARY:
        assert s.provenance["license"] in GPL3_COMPATIBLE_LICENSES
        assert "remotion" not in s.provenance["source"].lower(), "unlicensed remotion repo must not be copied"


def test_skill_library_tools_match_real_mcp_catalog(tmp_path) -> None:
    from types import SimpleNamespace

    from bangonpro.ai_engine.mcp.tools import BopTools

    # Verify every tool named in the library matches the real registered MCP tool names.
    registered = {t.name for t in BopTools(SimpleNamespace(job_dir=tmp_path)).tool_list()}
    for s in SKILL_LIBRARY:
        assert set(s.tools) <= registered, f"{s.id} references unknown tool: {set(s.tools) - registered}"
    assert set(sk.SKILL_TOOLS) <= registered


@pytest.mark.parametrize(
    ("query", "ctx", "expected_ids"),
    [
        ("strip out all the awkward dead air and gaps", {"format": "youtube_talking_head", "cameras": 1}, {"lib_rc_cut_all_silences"}),
        ("zoom in across jump cuts to emphasise key statements", {"format": "youtube_talking_head", "cameras": 1}, {"lib_vfx_jump_cut_punch_ins"}),
        ("make three vertical shorts for TikTok and Reels", {"format": "youtube_talking_head", "cameras": 1}, {"lib_dist_vertical_shorts_package", "lib_vfx_face_tracked_vertical_reframe"}),
        ("switch to the wide shot when hosts talk over each other", {"format": "podcast_multicam", "cameras": 3, "has_wide": True}, {"lib_mc_crosstalk_wide_reset", "lib_mc_active_speaker_switching"}),
        ("normalise dialogue volume to -14 LUFS for YouTube", {"format": "youtube_talking_head", "cameras": 1}, {"lib_aud_ebu_r128_loudness_calibration"}),
        ("turn the spoken list into a numbered steps graphic", {"format": "youtube_talking_head", "cameras": 1}, {"lib_gfx_spoken_numbered_steps_and_lower_thirds"}),
        ("match cam 2 exposure and colour to cam 1", {"format": "interview", "cameras": 2}, {"lib_col_multicam_shot_matching", "lib_col_natural_exposure_and_wb"}),
        ("export editable OTIO timeline for Premiere and Resolve", {"format": "youtube_talking_head", "cameras": 1}, {"lib_dist_nle_interchange_otio_xml"}),
        ("duck the background music bed under speech", {"format": "youtube_talking_head", "cameras": 1}, {"lib_aud_music_bed_ducking"}),
        ("flag low confidence words in captions for review", {"format": "youtube_talking_head", "cameras": 1}, {"lib_cap_uncertain_word_flagging"}),
    ],
)
def test_contextual_skill_retrieval_relevance(query: str, ctx: dict, expected_ids: set[str]) -> None:
    hits = sk.retrieve_skills(query, ctx, top_k=3)
    assert hits, f"no skills retrieved for {query!r}"
    top_ids = {h["id"] for h in hits}
    assert top_ids & expected_ids, f"for {query!r}, expected one of {expected_ids}, got {[h['id'] for h in hits]}"


def test_contextual_retrieval_filters_by_applicability() -> None:
    # Single-camera project must not retrieve multi-camera-only skills.
    hits = sk.retrieve_skills("cut to active speaker and add reaction shots", {"format": "youtube_talking_head", "cameras": 1}, top_k=5)
    for h in hits:
        assert h["agent"] != "multicam_director"


def test_extended_skill_tools_validate_and_reject_unsafe_values() -> None:
    for tool_name in ("bop_move_range", "bop_punch_in", "bop_add_graphic", "bop_lock", "bop_vertical", "bop_revise"):
        assert tool_name in sk.SKILL_TOOLS

    valid_spec = {
        "name": "hook_and_numbered_card",
        "instruction": "move the best line to the opening and add numbered steps",
        "agent": "graphics",
        "steps": [
            {
                "tool": "bop_move_range",
                "args": {
                    "agent": "rough_cut",
                    "start": {"$at": "turn", "speaker_role": "host", "rank": "longest", "point": "start", "offset": 0.0},
                    "end": {"$rel": "start", "offset": 5.0},
                    "to": {"$at": "program", "point": "start", "offset": 0.0},
                },
            },
            {
                "tool": "bop_punch_in",
                "args": {
                    "agent": "vfx",
                    "start": {"$at": "program", "point": "start", "offset": 0.0},
                    "end": {"$rel": "start", "offset": 4.0},
                    "scale": 1.12,
                },
            },
            {
                "tool": "bop_add_graphic",
                "args": {
                    "agent": "graphics",
                    "kind": "numbered_list",
                    "title": "Key Steps",
                    "items": ["Sets", "Multiple cameras", "Formats"],
                    "start": {"$at": "program", "point": "start", "offset": 5.0},
                    "duration": 4.0,
                },
            },
        ],
        "expect": [{"check": "words_at", "start": {"$at": "program", "point": "start", "offset": 0.0}}],
    }
    sk.validate_spec(valid_spec)

    bad_items = {
        **valid_spec,
        "steps": [
            {
                "tool": "bop_add_graphic",
                "args": {
                    "agent": "graphics",
                    "kind": "numbered_list",
                    "items": ["../../etc/passwd"],
                    "start": {"$at": "program", "point": "start", "offset": 0.0},
                    "duration": 3.0,
                },
            }
        ],
    }
    with pytest.raises(sk.SkillError):
        sk.validate_spec(bad_items)
