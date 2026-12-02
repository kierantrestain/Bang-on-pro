# SPDX-FileCopyrightText: 2026 Bang On Pro Contributors
# SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
"""V1.8 T8: speakers from voices and faces when the cameras share one recording, and the multicam rules around it."""

from __future__ import annotations

import shutil
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from bangonpro.ai_engine.department import active_speaker as asd
from bangonpro.ai_engine.state import ProjectAnalysisState, TranscriptSegment
from bangonpro.show_profiles.loader import load_show_profile


def _seg(sid: str, speaker: str, s: float, e: float, words: list[tuple[str, float, float]], **kw) -> TranscriptSegment:
    return TranscriptSegment(segment_id=sid, start_sec=s, end_sec=e, speaker_id=speaker, camera_id="cam_1", text=" ".join(w for w, _, _ in words),
                             confidence=0.9, is_low_confidence=False, energy_db=-20.0, is_neural_inference=True, transcript_quality="neural",
                             words=[{"word": w, "start_sec": a, "end_sec": b} for w, a, b in words], **kw)


def _voices(groups: int, per: int, seed: int = 0) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    centres = rng.normal(size=(groups, 256))
    x = np.concatenate([c + 0.35 * rng.normal(size=(per, 256)) for c in centres])
    x /= np.linalg.norm(x, axis=1, keepdims=True)
    return x.astype(np.float32), np.repeat(np.arange(groups), per)


@pytest.mark.parametrize("groups", [2, 3, 4])
def test_voices_are_counted_and_separated(groups: int) -> None:
    emb, truth = _voices(groups, 30, seed=groups)
    labels, info = asd.cluster_voices(emb, max_voices=6)
    assert info["voices"] == groups
    for g in range(groups):  # every true voice lands in one cluster
        assert len(set(labels[truth == g].tolist())) == 1


def test_a_long_programme_is_clustered_on_a_sample(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(asd, "MAX_CLUSTER_WINDOWS", 60)
    emb, truth = _voices(3, 100, seed=7)
    labels, info = asd.cluster_voices(emb)
    assert info["voices"] == 3 and info["clustered_on"] == 60 and len(labels) == 300
    for g in range(3):
        assert len(set(labels[truth == g].tolist())) == 1


def test_one_voice_stays_one() -> None:
    emb, _ = _voices(1, 40)
    labels, info = asd.cluster_voices(emb)
    assert info["voices"] == 1 and set(labels.tolist()) == {0}


def test_the_wide_is_the_angle_with_most_people() -> None:
    assert asd.wide_cameras({"a": 4, "b": 2, "c": 2}) == {"a"}
    assert asd.wide_cameras({"a": 2, "b": 2}) == set()  # two two-shots: no wide
    assert asd.wide_cameras({"a": 3, "b": 3}) == set()
    assert asd.camera_roles_from_faces({"a": 4, "b": 1, "c": 2}, ["a", "b", "c", "d"]) == {"a": "wide", "b": "close", "c": "two_shot"}


def test_pictures_of_faces_are_not_people() -> None:
    seats = [{"presence": 1.0, "moves": 0.03, "x": 0.6}, {"presence": 0.95, "moves": 0.4, "x": 0.2}, {"presence": 0.1, "moves": 0.9, "x": 0.9}]
    keep, drop = asd.people(seats)
    assert [s["x"] for s in keep] == [0.2]
    assert [s["x"] for s in drop] == [0.6] and "picture" in drop[0]["reason"]


def test_voices_go_to_the_mouth_that_moves() -> None:
    windows = [(float(t), float(t) + 1.5) for t in range(0, 60, 1)]
    labels = np.array([(t // 10) % 2 for t in range(60)])  # voice 0 then 1, every 10 s
    t = np.arange(0, 61, 0.1)
    talking = ((t // 10) % 2).astype(int)
    seat = lambda who: {"t": t.tolist(), "motion": np.where(talking == who, 0.5, 0.2).tolist()}
    still = {"t": t.tolist(), "motion": [0.2] * len(t)}
    mapping, score = asd.match_voices(windows, labels, [still, seat(1), seat(0)])
    assert mapping == {0: 2, 1: 1}
    assert score[0, 2] > 0 and score[0, 0] <= 0.05


def test_a_one_word_flicker_follows_its_neighbours() -> None:
    segs = [_seg("s", "x", 0.0, 6.0, [(w, i * 0.5, i * 0.5 + 0.4) for i, w in enumerate(["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"])])]
    windows = [(i * 0.5 - 0.5, i * 0.5 + 1.0) for i in range(10)]
    labels = np.array([0, 0, 0, 0, 1, 0, 0, 0, 0, 0])  # a single window of voice 1 in voice 0's sentence
    per_word = asd.word_labels(segs, windows, labels)
    assert per_word == [[0] * 10]


def test_segments_split_at_a_voice_change_and_crosstalk_is_flagged() -> None:
    st = ProjectAnalysisState(project_id="p", sequence_id="s", profile={}, output_dir="/tmp")
    words = [("so", 0.0, 0.3), ("what", 0.3, 0.6), ("no", 0.62, 0.9), ("they", 1.6, 1.9), ("do", 1.9, 2.2), ("now", 2.2, 2.5)]
    st.transcript_segments = [_seg("a", "cam_1", 0.0, 2.5, words, is_overlap=True, overlap_speakers=["cam_1", "cam_2"])]
    asd.relabel_segments(st, [[0, 0, 1, 0, 0, 0]], {0: "Speaker 1", 1: "Speaker 2"}, {0: "cam_1", 1: "cam_2"}, "cam_1")
    segs = st.transcript_segments
    assert [(s.speaker_id, s.camera_id, s.text) for s in segs] == [("Speaker 1", "cam_1", "so what"), ("Speaker 2", "cam_2", "no"), ("Speaker 1", "cam_1", "they do now")]
    assert [s.segment_id for s in segs] == ["seg_0001", "seg_0002", "seg_0003"]
    # "no" cuts in with no pause for under a second: crosstalk; the microphones' overlap flags are dropped
    assert segs[1].is_overlap and segs[1].overlap_speakers == ["Speaker 1"]
    assert segs[0].is_overlap  # "what" -> "no": no pause either
    assert not segs[2].is_overlap  # after a 0.7 s pause it is a turn, not crosstalk


def _wav(path: Path, sig: np.ndarray, sr: int = 16000) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((np.clip(sig, -1, 1) * 32767).astype(np.int16).tobytes())


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is required")
def test_shared_sound_is_told_from_separate_microphones(tmp_path: Path) -> None:
    sr = 16000
    rng = np.random.default_rng(1)
    t = np.arange(20 * sr)
    a_talks = (t // (2 * sr)) % 2 == 0  # two people taking 2 s turns
    voice_a, voice_b = rng.normal(size=t.size) * 0.2 * a_talks, rng.normal(size=t.size) * 0.2 * ~a_talks
    mix = voice_a + voice_b
    for name, sig in (("mix1.wav", mix), ("mix2.wav", mix * 0.7), ("lav_a.wav", voice_a + 0.1 * voice_b), ("lav_b.wav", voice_b + 0.1 * voice_a)):
        _wav(tmp_path / name, sig)

    def state(f1: str, f2: str) -> SimpleNamespace:
        cam = lambda f: SimpleNamespace(has_video=True, has_audio=True, camera_role="camera", file_path=str(tmp_path / f), duration_sec=20.0)
        return SimpleNamespace(media_assets={"cam_1": cam(f1), "cam_2": cam(f2)}, sync_result=None, profile={}, metadata={},
                               transcript_segments=[_seg("a", "cam_1", 0.0, 20.0, [("x", 0.0, 20.0)])])

    shared = state("mix1.wav", "mix2.wav")
    need, why = asd.needed(shared)
    assert need and "same sound" in why
    assert shared.metadata["camera_level_spread_db"]["cam_2"] < 0.5  # a gain difference is not a different microphone
    separate = state("lav_a.wav", "lav_b.wav")
    need, why = asd.needed(separate)
    assert not need and "separate microphones" in why
    assert separate.metadata["camera_level_spread_db"]["cam_2"] > 5.0


def test_a_word_never_holds_a_long_silence(monkeypatch: pytest.MonkeyPatch) -> None:
    """T8 podcast: ASR stretched "the" over a 1.15 s hesitation; the pause must be reachable by the pacing cuts."""
    from bangonpro.ai_engine.department import editorial_pacing as ep

    win = ep.ENERGY_WINDOW_SEC
    env = np.full(int(6.0 / win), -60.0, dtype=np.float32)
    for s, e in ((0.5, 1.2), (1.6, 2.05), (3.2, 3.9)):  # "soft", "on (the)", "younger"
        env[int(s / win):int(e / win)] = -20.0
    monkeypatch.setattr(ep, "_dialogue_envelope", lambda state, cam=None: (env, -40.0, "cam"))
    st = ProjectAnalysisState(project_id="p", sequence_id="seq", profile={}, output_dir="/tmp")
    st.transcript_segments = [_seg("a", "Host", 0.5, 3.9, [("soft", 0.5, 1.2), ("on", 1.2, 1.9), ("the", 1.9, 3.4), ("younger", 3.4, 3.9)])]
    by = dict(zip([(0.5, 1.2), (1.2, 1.9), (1.9, 3.4), (3.4, 3.9)], ep.refined_words(st), strict=True))
    on, the, younger = by[(1.2, 1.9)], by[(1.9, 3.4)], by[(3.4, 3.9)]
    # no word holds more than INNER_SILENCE_SEC of silence, and no sound is left outside every word
    for a, b in (on, the, younger):
        quiet = env[int(a / win):int(b / win)] < -40.0
        runs = np.diff(np.flatnonzero(np.diff(np.concatenate([[0], quiet.astype(int), [0]]))))[::2] if quiet.any() else [0]
        assert max(runs) * win < ep.INNER_SILENCE_SEC
    assert on[1] >= 2.04  # the sound straddling "on"/"the" stays with a word
    gaps = ep._word_gaps(st, 0.0, 6.0, list(by.values()))
    assert any(b - a > 1.0 for a, b in gaps), gaps  # the hesitation is now a pause the plan can compress


def test_more_reaction_shots_cuts_away_more_often() -> None:
    from bangonpro.ai_engine.department.revisions import (
        interpret_revision as plan_revision,
    )

    prof = load_show_profile("podcast_multicam")
    prof.pop("reaction_shot_frequency", None)  # the format's value applies: the request must still raise it
    from bangonpro.show_profiles.loader import get_effective_profile_settings

    eff = get_effective_profile_settings(prof)
    more = plan_revision("more reaction shots", prof)["overlay"]
    assert more["reaction_shot_frequency"] > float(eff["reaction_shot_frequency"])
    assert more["max_shot_duration_sec"] < float(eff["max_shot_duration_sec"])
    assert more["editing_rules"]["reaction_cut_interval_sec"] < float(eff["max_shot_duration_sec"]) * 0.6
    fewer = plan_revision("fewer reaction shots", prof)["overlay"]
    assert fewer["reaction_shot_frequency"] < float(eff["reaction_shot_frequency"]) and fewer["max_shot_duration_sec"] > float(eff["max_shot_duration_sec"])


def test_a_jump_inside_a_stand_in_wide_is_hidden_by_changing_angle_at_the_splice() -> None:
    from bangonpro.ai_engine.department import editorial_director as ed

    st = SimpleNamespace(media_assets={"cam_1": None, "cam_2": None}, metadata={"wide_stand_in": {"camera_id": "cam_1"}})
    shots = [{"start": 0.0, "end": 10.0, "camera_id": "cam_1", "speaker_id": "Speaker 1", "reason": "active_speaker", "confidence": 0.9},
             {"start": 11.0, "end": 20.0, "camera_id": "cam_1", "speaker_id": "Speaker 1", "reason": "active_speaker", "confidence": 0.9}]
    ctx = {"speaker_talk": {"Speaker 1": 30.0, "Speaker 2": 10.0}}
    out = ed.cover_jump_splices(shots, state=st, wide_cam="cam_1", speaker_to_cam={"Speaker 1": "cam_1", "Speaker 2": "cam_2"}, ctx=ctx, min_shot=2.0, ok=lambda c, s, e: True)
    # the angle changes exactly at the splice (11.0 on the master clock), so no cut inside one angle removes time
    assert [(s["start"], s["end"], s["camera_id"]) for s in out] == [(0.0, 10.0, "cam_1"), (11.0, 13.0, "cam_2"), (13.0, 20.0, "cam_1")]
    st.metadata = {}  # a real wide: the jump inside it is left alone
    assert [s["camera_id"] for s in ed.cover_jump_splices(shots, state=st, wide_cam="cam_1", speaker_to_cam={}, ctx=ctx, min_shot=2.0, ok=lambda c, s, e: True)] == ["cam_1", "cam_1"]


def test_speaker_models_are_catalogued_with_checksums() -> None:
    from bangonpro.ai_engine.model_manager import MODEL_CATALOG

    by = {e.model_id: e for e in MODEL_CATALOG}
    for mid, fname in ((asd.FACE_MODEL_ID, asd.FACE_MODEL_FILE), (asd.VOICE_MODEL_ID, asd.VOICE_MODEL_FILE)):
        assert by[mid].artifact_filename == fname and len(by[mid].sha256 or "") == 64 and by[mid].license_spdx


def test_missing_models_leave_the_transcript_alone(tmp_path: Path) -> None:
    st = ProjectAnalysisState(project_id="p", sequence_id="s", profile={}, output_dir=str(tmp_path))
    st.transcript_segments = [_seg("a", "cam_1", 0.0, 1.0, [("hi", 0.0, 1.0)])]
    rep = asd.detect(st, model_dir=tmp_path / "no-models")
    assert not rep["applied"] and "not installed" in rep["reason"]
    asd.apply(st, rep)
    assert st.transcript_segments[0].speaker_id == "cam_1" and "detected_speaker_camera_map" not in st.metadata



def test_a_cutaway_never_hides_someone_starting_to_talk() -> None:
    from bangonpro.ai_engine.department import editorial_director as ed

    segs = [_seg("a", "Speaker 1", 0.0, 9.0, [("x", 0.0, 9.0)]), _seg("b", "Speaker 4", 9.6, 16.0, [("y", 9.6, 16.0)]),
            _seg("c", "Speaker 1", 16.2, 20.0, [("z", 16.2, 20.0)])]
    cams = {"Speaker 1": "cam_1", "Speaker 4": "cam_1"}
    shots = [{"start": 0.0, "end": 8.0, "camera_id": "cam_1", "reason": "active", "confidence": 0.9},
             {"start": 8.0, "end": 11.0, "camera_id": "cam_2", "reason": "periodic_cutaway", "confidence": 0.9},  # covers 9.6
             {"start": 11.0, "end": 15.0, "camera_id": "cam_1", "reason": "active", "confidence": 0.9},
             {"start": 15.0, "end": 20.0, "camera_id": "cam_2", "reason": "periodic_cutaway", "confidence": 0.9}]  # covers 16.2
    out = ed.keep_turn_openings(shots, segs=segs, speaker_to_cam=cams, wide_cam=None, min_shot=2.0)
    on = lambda t: next(s["camera_id"] for s in out if s["start"] <= t < s["end"])  # noqa: E731
    assert on(9.7) == "cam_1" and on(16.3) == "cam_1"
    # a real wide may hold the opening
    assert ed.keep_turn_openings(shots, segs=segs, speaker_to_cam=cams, wide_cam="cam_2", min_shot=2.0)[1]["camera_id"] == "cam_2"
