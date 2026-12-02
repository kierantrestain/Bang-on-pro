"""V1.4 draft inspection, defect checks and corrective edits on the *actual* draft timeline.

The V1.3 QC checks read the planner's shot list. Once agents edit the draft directly, the truth is
the compiled draft itself, so everything here works on :class:`DraftView`: the replayed timeline
(V1 program picture including dissolve lanes, A1 dialogue, V2 graphics, captions) joined with the
shared analysis (sync, transcript, speaker-camera map, camera roles).

``check_draft`` returns defects with an owning agent, timeline times, evidence and a confidence.
High-confidence defects that have a deterministic repair carry ``fix``; :func:`fix_ops` turns it into
native operations that the owning agent applies through the edit layer (and QC re-verifies). The
compound builders (:func:`switch_camera_ops`, :func:`remove_range_ops`, :func:`place_asset_ops`)
expand editor actions into validated native operations.

SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bangonpro.ai_engine.department.agent_roles import COLOUR_EFFECTS
from bangonpro.ai_engine.project_builder import CompiledClip, CompiledTimeline

FLASH_SHOT_SEC = 0.5
INTENTIONAL_CUTAWAY = re.compile(r"react|listen|cut[- ]?away|insert|response|noddy", re.IGNORECASE)
HIGH_CONFIDENCE = 0.85


@dataclass
class Shot:
    clip_id: str
    lane: str
    start: int  # timeline frame, inclusive
    end: int  # timeline frame, exclusive
    camera_id: str
    media_ref: str


class DraftView:
    def __init__(self, st: Any, compiled: CompiledTimeline) -> None:
        self.st, self.c = st, compiled
        self.fps = compiled.fps
        self.cam_of_media = {a.media_ref: a.camera_id for a in st.media_assets.values()}
        self.media_of_cam = {a.camera_id: a.media_ref for a in st.media_assets.values()}
        self.role_of_cam = {a.camera_id: a.camera_role for a in st.media_assets.values()}
        plan = st.metadata.get("camera_plan") or {}
        spk_map = dict(plan.get("speaker_camera_map") or st.profile.get("speaker_camera_map") or {})
        for a in st.media_assets.values():
            if a.speaker_label and a.has_video and a.speaker_label not in spk_map:
                spk_map[a.speaker_label] = a.camera_id
        self.speaker_camera = spk_map
        self.camera_owner: dict[str, str] = {}
        for spk, cam in spk_map.items():
            self.camera_owner.setdefault(cam, spk)

    # ------------------------------------------------------------ time
    def f(self, sec: float) -> int:
        return max(0, round(float(sec) * self.fps))

    def s(self, frame: int) -> float:
        return round(frame / self.fps, 3)

    @property
    def end_frame(self) -> int:
        return self.c.total_frames

    def program_shots(self) -> list[Shot]:
        """Visible picture spans on V1 (a dissolve lane clip is on top of V1 while it plays)."""
        spans: list[Shot] = []
        top = sorted(self.c.v1b_clips, key=lambda c: c.timeline_start)
        for c in sorted(self.c.v1_clips, key=lambda c: c.timeline_start):
            a, b = c.timeline_start, c.timeline_end_inclusive + 1
            for t in top:
                ta, tb = t.timeline_start, t.timeline_end_inclusive + 1
                if tb <= a or ta >= b:
                    continue
                if ta > a:
                    spans.append(Shot(c.clip_id, "V1", a, ta, self.cam_of_media.get(c.media_ref or "", ""), c.media_ref or ""))
                a = max(a, tb)
            if b > a:
                spans.append(Shot(c.clip_id, "V1", a, b, self.cam_of_media.get(c.media_ref or "", ""), c.media_ref or ""))
        for t in top:
            spans.append(Shot(t.clip_id, "V1b", t.timeline_start, t.timeline_end_inclusive + 1, self.cam_of_media.get(t.media_ref or "", ""), t.media_ref or ""))
        return sorted(spans, key=lambda x: x.start)

    def clip(self, clip_id: str) -> CompiledClip | None:
        found = self.c.find(clip_id)
        return found[1] if found else None

    def _master_of(self, clip: CompiledClip, frame: int) -> float | None:
        cam = self.cam_of_media.get(clip.media_ref or "")
        if cam is None or self.st.sync_result is None:
            return None
        return self.st.sync_result.master_time(cam, (clip.in_frame + (frame - clip.timeline_start)) / self.fps)

    def picture_master_at(self, frame: int) -> tuple[float | None, CompiledClip | None]:
        for sh in self.program_shots():
            if sh.start <= frame < sh.end:
                cl = self.clip(sh.clip_id)
                return (self._master_of(cl, frame) if cl else None), cl
        return None, None

    def audio_master_at(self, frame: int) -> float | None:
        for c in self.c.a1_clips:
            if c.timeline_start <= frame <= c.timeline_end_inclusive:
                return self._master_of(c, frame)
        return None

    def camera_at(self, frame: int) -> str | None:
        for sh in self.program_shots():
            if sh.start <= frame < sh.end:
                return sh.camera_id
        return None

    def timeline_of_master(self, m: float) -> float | None:
        """Where a master-clock moment plays on the draft (via the dialogue track), or None if cut."""
        for c in self.c.a1_clips:
            m0 = self._master_of(c, c.timeline_start)
            if m0 is None:
                continue
            m1 = m0 + c.duration_frames / self.fps
            if m0 <= m < m1:
                return round((c.timeline_start + (m - m0) * self.fps) / self.fps, 3)
        return None

    def speech(self) -> list[dict[str, Any]]:
        """Transcript segments as heard on the draft (timeline seconds); cut material is omitted."""
        out = []
        for seg in self.st.transcript_segments:
            if getattr(seg, "deleted", False):
                continue
            a, b = self.timeline_of_master(seg.start_sec), self.timeline_of_master(max(seg.start_sec, seg.end_sec - 1e-3))
            if a is None or b is None or b <= a:
                continue
            out.append({"speaker_id": seg.speaker_id, "start": a, "end": round(b, 3), "overlap": bool(seg.is_overlap), "confidence": float(seg.confidence),
                        "text": seg.text if seg.is_neural_inference else None, "neural": bool(seg.is_neural_inference)})
        return out

    def summary(self) -> dict[str, Any]:
        def row(c: CompiledClip, tid: str) -> dict[str, Any]:
            r: dict[str, Any] = {"id": c.clip_id, "track": tid, "start": self.s(c.timeline_start), "end": self.s(c.timeline_end_inclusive + 1),
                                 "src_in": self.s(c.in_frame), "src_out": self.s(c.out_frame + 1)}
            if c.media_ref:
                r["media"] = c.media_ref
                cam = self.cam_of_media.get(c.media_ref)
                if cam:
                    r["camera"] = cam
            if c.params.get("clip_kind") == "kdenlivetitle":
                r["title"] = c.params.get("title")
            if c.filters:
                r["effects"] = [f.get("kdenlive_id") for f in c.filters]
            return r

        return {"tracks": {tid: [row(c, tid) for c in lst] for tid, lst in self.c.track_lists().items() if lst},
                "captions": [{"id": c.get("caption_id"), "start": self.s(c["in_frame"]), "end": self.s(c["out_frame"] + 1), "text": c.get("text", "")[:80]} for c in self.c.captions],
                "transitions": [{**t, "start": self.s(t["in_frame"]), "end": self.s(t["out_frame"] + 1)} for t in self.c.transitions],
                "markers": [{"time": self.s(m["frame"]), "label": m["label"], "category": m["category"]} for m in self.c.markers],
                "duration_sec": self.s(self.end_frame), "fps": self.fps, "width": self.c.width, "height": self.c.height}


# ====================================================================== checks
def _defect(code: str, severity: str, agent: str, conf: float, start: float, end: float, message: str, evidence: str, fix: dict[str, Any] | None = None, **extra: Any) -> dict[str, Any]:
    d = {"code": code, "severity": severity, "agent": agent, "confidence": round(conf, 3), "start": round(start, 3), "end": round(end, 3), "message": message, "evidence": evidence, **extra}
    if fix:
        d["fix"] = fix
    return d


def check_draft(v: DraftView) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    shots = v.program_shots()
    a1_end = max((c.timeline_end_inclusive + 1 for c in v.c.a1_clips), default=0)
    # Picture gaps while dialogue plays
    cursor = 0
    for sh in shots:
        if sh.start > cursor and cursor < a1_end:
            out.append(_defect("PICTURE_GAP", "error", "rough_cut", 0.97, v.s(cursor), v.s(min(sh.start, a1_end)), "No picture while dialogue plays", "timeline structure",
                               {"kind": "fill_gap", "start": cursor, "end": sh.start}))
        cursor = max(cursor, sh.end)
    if shots and cursor < a1_end:
        out.append(_defect("PICTURE_GAP", "error", "rough_cut", 0.97, v.s(cursor), v.s(a1_end), "Picture ends before the dialogue", "timeline structure", {"kind": "fill_gap", "start": cursor, "end": a1_end}))
    # Flash shots
    for i, sh in enumerate(shots):
        if (sh.end - sh.start) / v.fps < FLASH_SHOT_SEC and sh.lane == "V1":
            out.append(_defect("FLASH_SHOT", "error", "multicam_director", 0.95, v.s(sh.start), v.s(sh.end), f"{sh.camera_id} on screen for {(sh.end - sh.start) / v.fps:.2f}s", "timeline structure",
                               {"kind": "absorb_shot", "clip_id": sh.clip_id, "prev": shots[i - 1].clip_id if i else None}))
    # Picture/sound sync: see timeline_integrity_defects (V1.8 samples several points per shot)
    # Camera choice vs who is speaking
    # Deliberate cutaways (an editor's or agent's stated reaction / listening shot) are not wrong-camera shots.
    reaction_ids = {c.clip_id for c in v.c.v1_clips + v.c.v1b_clips if INTENTIONAL_CUTAWAY.search(str(c.params.get("reason", ""))) or c.params.get("reaction")}
    for seg in v.speech():
        if seg["overlap"] or seg["confidence"] < 0.6 or seg["end"] - seg["start"] < 2.0:
            continue
        want = v.speaker_camera.get(seg["speaker_id"])
        if not want:
            continue
        f0, f1 = v.f(seg["start"]), v.f(seg["end"])
        wrong = 0
        first_wrong = None
        for sh in shots:
            ov = min(sh.end, f1) - max(sh.start, f0)
            if ov <= 0 or sh.clip_id in reaction_ids:
                continue
            owner = v.camera_owner.get(sh.camera_id)
            if owner and owner != seg["speaker_id"]:
                wrong += ov
                first_wrong = first_wrong if first_wrong is not None else max(sh.start, f0)
        if wrong / v.fps >= 1.5 and first_wrong is not None:
            conf = 0.9 if seg["neural"] else 0.86
            out.append(_defect("WRONG_CAMERA", "warning", "multicam_director", conf, v.s(f0), v.s(f1), f"{seg['speaker_id']} speaks but another speaker's close-up is on screen for {wrong / v.fps:.1f}s",
                               "transcript speaker + speaker-camera map", {"kind": "switch", "start": v.s(f0), "end": v.s(f1), "camera_id": want}))
    # Graphics
    spk_names = {k: (val.get("name") or k) for k, val in ((v.st.metadata.get("editorial_context") or {}).get("speakers") or {}).items()} if isinstance((v.st.metadata.get("editorial_context") or {}).get("speakers"), dict) else {}
    name_to_spk = {n: k for k, n in spk_names.items()}
    speech = v.speech()
    for g in v.c.v2_clips:
        if g.params.get("clip_kind") != "kdenlivetitle":
            continue
        dur = g.duration_frames / v.fps
        if dur < 2.0:
            out.append(_defect("GRAPHIC_TOO_SHORT", "warning", "graphics", 0.9, v.s(g.timeline_start), v.s(g.timeline_end_inclusive + 1), f"'{g.params.get('title')}' is on screen {dur:.1f}s", "timeline structure",
                               {"kind": "lengthen", "clip_id": g.clip_id, "frames": v.f(4.0)}))
        spk = name_to_spk.get(str(g.params.get("title")), str(g.params.get("title")))
        cam = v.speaker_camera.get(spk)
        if not cam:
            continue
        on = sum(max(0, min(sh.end, g.timeline_end_inclusive + 1) - max(sh.start, g.timeline_start)) for sh in shots if sh.camera_id == cam)
        if on < 0.5 * g.duration_frames:
            target = next((sp["start"] for sp in speech if sp["speaker_id"] == spk and not sp["overlap"] and sp["end"] - sp["start"] >= dur
                           and all(v.camera_at(v.f(sp["start"] + k * 0.5)) == cam for k in range(int(dur * 2)))), None)
            out.append(_defect("GRAPHIC_WRONG_SPEAKER", "warning", "graphics", 0.88 if target is not None else 0.6, v.s(g.timeline_start), v.s(g.timeline_end_inclusive + 1),
                               f"Lower third '{g.params.get('title')}' while {spk}'s camera is not on screen", "speaker-camera map + timeline",
                               {"kind": "move", "clip_id": g.clip_id, "to": target} if target is not None else None))
    # Colour consistency per camera
    by_cam: dict[str, dict[str, list[str]]] = {}
    for c in v.c.v1_clips + v.c.v1b_clips:
        cam = v.cam_of_media.get(c.media_ref or "")
        if not cam:
            continue
        sig = json.dumps(sorted([(f.get("kdenlive_id"), json.dumps(f.get("properties") or {}, sort_keys=True, default=str)) for f in c.filters if f.get("kdenlive_id") in COLOUR_EFFECTS or f.get("mlt_service") in COLOUR_EFFECTS]))
        by_cam.setdefault(cam, {}).setdefault(sig, []).append(c.clip_id)
    for cam, sigs in by_cam.items():
        if len(sigs) < 2:
            continue
        major = max(sigs, key=lambda k: len(sigs[k]))
        for sig, ids in sigs.items():
            if sig == major:
                continue
            for cid in ids:
                cl = v.clip(cid)
                out.append(_defect("INCONSISTENT_COLOUR", "warning", "colourist", 0.9, v.s(cl.timeline_start), v.s(cl.timeline_end_inclusive + 1), f"{cid} has a different grade from the other {cam} shots",
                                   "effect parameters", {"kind": "match_colour", "clip_id": cid, "like": sigs[major][0]}))
    # Dialogue level jumps on A1 (same mic)
    a1 = sorted(v.c.a1_clips, key=lambda c: c.timeline_start)
    for prev, cur in zip(a1, a1[1:], strict=False):
        g0, g1 = _gain(prev), _gain(cur)
        if prev.media_ref == cur.media_ref and g0 is not None and g1 is not None and abs(g0 - g1) > 3.0:
            out.append(_defect("AUDIO_LEVEL_JUMP", "warning", "audio_engineer", 0.85, v.s(cur.timeline_start), v.s(cur.timeline_end_inclusive + 1), f"Dialogue level jumps {g1 - g0:+.1f} dB at the cut",
                               "clip gain", {"kind": "level", "clip_id": cur.clip_id, "gain_db": g0}))
    # Captions
    for cap in v.c.captions:
        dur = (cap["out_frame"] - cap["in_frame"] + 1) / v.fps
        if cap["in_frame"] >= v.end_frame:
            out.append(_defect("CAPTION_OUTSIDE_PROGRAM", "error", "captions", 0.95, v.s(cap["in_frame"]), v.s(cap["out_frame"] + 1), "Caption after the end of the program", "timeline structure",
                               {"kind": "delete_caption", "caption_id": cap.get("caption_id")}))
        elif dur < 0.7 and len(str(cap.get("text", "")).split()) >= 3:
            out.append(_defect("CAPTION_UNREADABLE", "warning", "captions", 0.8, v.s(cap["in_frame"]), v.s(cap["out_frame"] + 1), f"{len(str(cap.get('text', '')).split())} words in {dur:.2f}s", "caption timing"))
    out += timeline_integrity_defects(v)
    return sorted(out, key=lambda d: (d["start"], d["code"]))


# ---------------------------------------------------------------------- V1.8 linked edits
LINKED_STRUCTURAL_OPS = ("delete_clip", "trim_clip", "move_clip", "split_clip")


def linked_partner(v: DraftView, clip: CompiledClip) -> CompiledClip | None:
    """The clip's own sound (or picture): same source file, same place on the other primary track."""
    other = v.c.a1_clips if clip.track_id == "V1" else v.c.v1_clips if clip.track_id == "A1" else []
    return next((c for c in other if c.media_ref and c.media_ref == clip.media_ref and c.timeline_start == clip.timeline_start
                 and c.timeline_end_inclusive == clip.timeline_end_inclusive), None)


PICTURE_ONLY_AGENTS = frozenset({"multicam_director", "colourist", "vfx"})


def link_ops(v: DraftView, ops: list[dict[str, Any]], *, agent_id: str = "") -> list[dict[str, Any]]:
    """V1.8: picture and its own sound are edited together.

    A trim, move, split or delete on a V1/A1 clip whose partner on the other track comes from the same
    source file over the same span is mirrored onto the partner (trims as the same change of in/out), so an
    agent can no longer leave the two tracks holding different clips (the V1.7 draft with 14 audio and 12
    video clips). Picture-only edits over separate dialogue (a camera switch over a recorder) involve
    different files and are untouched. ``params.unlinked: true`` keeps a deliberate split edit (J/L cut).
    Mirrored operations carry ``_linked_from`` so the caller can grant them the original's permission.

    On a multi-camera project, camera-choice agents (multicam director, colourist, VFX) make picture-only
    changes over continuous dialogue by design, so their edits are not mirrored. On a single-camera project
    there is no other angle: a picture-only cut there always breaks sync, so every agent's edit is mirrored.
    """
    cameras = {a.camera_id for a in v.st.media_assets.values() if a.has_video}
    if agent_id in PICTURE_ONLY_AGENTS and len(cameras) > 1:
        return [{**op, "params": {k: val for k, val in (op.get("params") or {}).items() if k != "unlinked"}} for op in ops]
    named = {op.get("clip_id") for op in ops if op.get("clip_id")}
    out: list[dict[str, Any]] = []
    for op in ops:
        params = dict(op.get("params") or {})
        unlinked = bool(params.pop("unlinked", False))
        op = {**op, "params": params}
        out.append(op)
        if unlinked or op.get("type") not in LINKED_STRUCTURAL_OPS:
            continue
        clip = v.clip(op.get("clip_id"))
        mate = linked_partner(v, clip) if clip is not None else None
        if mate is None or mate.clip_id in named:
            continue
        mp = dict(params)
        if op["type"] == "trim_clip":
            if "in_frame" in params:
                mp["in_frame"] = mate.in_frame + (int(params["in_frame"]) - clip.in_frame)
            if "out_frame" in params:
                mp["out_frame"] = mate.out_frame + (int(params["out_frame"]) - clip.out_frame)
        if op["type"] == "split_clip" and mp.get("new_clip_id"):
            mp["new_clip_id"] = f"{mp['new_clip_id']}_{mate.track_id.lower()}"  # each track's right half has its own id
        mirrored = {**op, "clip_id": mate.clip_id, "params": mp, "_linked_from": clip.clip_id}
        if "track_id" in mirrored:
            mirrored["track_id"] = mate.track_id
        out.append(mirrored)
        named.add(mate.clip_id)
    return out


# ---------------------------------------------------------------------- V1.8 timeline integrity
# Errors that stop a job being reported complete (the master specification's QC errors). Other errors
# keep their severity and appear in the review list, as before V1.8.
BLOCKING_CODES: frozenset[str] = frozenset({
    "FRAME_RATE_NOT_SOURCE", "PICTURE_GAP", "ACCIDENTAL_GAP", "EMPTY_EDIT_POINT", "AV_DESYNC", "DURATION_MISMATCH",
    "OPENING_DEAD_AIR", "RESIDUAL_DEAD_AIR", "CAPTION_DRIFT", "CAPTION_OUTSIDE_PROGRAM", "LOUDNESS_MISSED",
})
ACCIDENTAL_GAP_MAX_SEC = 0.5  # a gap shorter than this between clips is a mistake, never a choice
SILENCE_ERROR_SEC = 1.0  # dead air longer than this in an edit that removes silence is a defect
OPENING_SILENCE_SEC = 0.35  # an edit that removes silence must not open on dead air
CAPTION_DRIFT_FRAMES = 2


def _norm(text: str) -> str:
    return "".join(ch for ch in str(text).casefold() if ch.isalnum())


def timeline_integrity_defects(v: DraftView) -> list[dict[str, Any]]:
    """Structural and acoustic defects of the emitted timeline (V1.8 Phase 1).

    Everything is measured on the compiled draft itself: accidental gaps, edit points that remove
    nothing, picture/dialogue sync sampled at several points per shot, the sequence timebase against
    the probed source, residual dead air in the assembled dialogue (acoustically, not from ASR), and
    caption drift against the words they show.
    """
    out: list[dict[str, Any]] = []
    st, fps = v.st, v.fps
    # Dead air is a defect when the job was asked to remove silence; in a first cut that keeps the
    # conversation natural it is reported as a warning (it still appears in the review list).
    removing_silence = bool(getattr(st.intent, "remove_silence", False))

    # Sequence timebase follows the footage (the 25 fps default that broke every cut in V1.7)
    conform = st.metadata.get("sequence_conform") or {}
    if conform.get("fps_rational"):
        n, d = (int(x) for x in str(conform["fps_rational"]).split("/"))
        if v.c.fps_num * d != n * v.c.fps_den:
            out.append(_defect("FRAME_RATE_NOT_SOURCE", "error", "media_ingest", 0.99, 0.0, v.s(v.end_frame),
                               f"The sequence runs at {v.c.fps_num}/{v.c.fps_den} fps but the footage is {n}/{d}", "sequence settings vs probed source"))

    def source_changes_at(lst: list[CompiledClip], frame: int) -> bool:
        """True when this track switches source (or source time) at ``frame``: a real cut on that track."""
        before = next((c for c in lst if c.timeline_start <= frame - 1 <= c.timeline_end_inclusive), None)
        after = next((c for c in lst if c.timeline_start <= frame <= c.timeline_end_inclusive), None)
        if before is None or after is None:
            return before is not after
        return before.media_ref != after.media_ref or after.in_frame != before.in_frame + (frame - before.timeline_start)

    def framing_changes_at(lst: list[Any], frame: int) -> bool:
        """The linked track changes its effects at ``frame`` (a punch-in starts or ends there)."""
        before = next((c for c in lst if c.timeline_end_inclusive + 1 == frame), None)
        after = next((c for c in lst if c.timeline_start == frame), None)
        return before is not None and after is not None and json.dumps(before.filters, sort_keys=True, default=str) != json.dumps(after.filters, sort_keys=True, default=str)

    for tid, lst in (("V1", v.c.v1_clips), ("A1", v.c.a1_clips)):
        other = v.c.a1_clips if tid == "V1" else v.c.v1_clips
        clips = sorted(lst, key=lambda c: c.timeline_start)
        for prev, cur in zip(clips, clips[1:], strict=False):
            gap = cur.timeline_start - (prev.timeline_end_inclusive + 1)
            if 0 < gap and gap / fps < ACCIDENTAL_GAP_MAX_SEC:
                out.append(_defect("ACCIDENTAL_GAP", "error", "rough_cut", 0.97, v.s(prev.timeline_end_inclusive + 1), v.s(cur.timeline_start),
                                   f"{gap}-frame gap between clips on {tid}", "timeline structure", {"kind": "close_gap", "track": tid, "start": prev.timeline_end_inclusive + 1, "end": cur.timeline_start}))
            same_source = prev.media_ref and prev.media_ref == cur.media_ref and gap == 0
            # A split that follows a real cut on the linked track (a camera switch over continuous dialogue,
            # or a mic switch over a held shot) is a linked edit, not a meaningless one.
            linked_cut = source_changes_at(other, cur.timeline_start) or framing_changes_at(other, cur.timeline_start)
            if same_source and not linked_cut and cur.in_frame == prev.out_frame + 1 and json.dumps(prev.filters, sort_keys=True, default=str) == json.dumps(cur.filters, sort_keys=True, default=str):
                out.append(_defect("EMPTY_EDIT_POINT", "error", "rough_cut", 0.98, v.s(cur.timeline_start), v.s(cur.timeline_start + 1),
                                   f"Cut on {tid} at {v.s(cur.timeline_start):.2f}s removes nothing (the next clip continues the same source)", "timeline structure",
                                   {"kind": "join", "track": tid, "clip_id": prev.clip_id, "next": cur.clip_id}))

    # Picture/dialogue sync, sampled near each end and in the middle of every shot
    for sh in v.program_shots():
        if sh.end - sh.start < 3:
            continue
        for frame in (sh.start + 1, (sh.start + sh.end) // 2, sh.end - 2):
            pm, _ = v.picture_master_at(frame)
            am = v.audio_master_at(frame)
            if pm is None or am is None:
                continue
            delta = pm - am
            if abs(delta) * fps > 1.5:
                out.append(_defect("AV_DESYNC", "error", "synchronisation", 0.92, v.s(sh.start), v.s(sh.end), f"Picture is {delta:+.2f}s from the dialogue at {v.s(frame):.2f}s",
                                   "sync map (master clock), sampled per shot", {"kind": "slip", "clip_id": sh.clip_id, "frames": -round(delta * fps)}))
                break

    # Planned programme length = emitted length, while the programme is still the rough cut's (an agent
    # edit, a revision or a simulation may change the cut and its length legitimately). Graphics and
    # music that run past the programme are not part of its length.
    planned = st.metadata.get("planned_total_frames")
    plan_clips = st.metadata.get("planned_program_clips")
    unchanged = (sorted(c.clip_id for c in v.c.v1_clips) == sorted(plan_clips)) if plan_clips else not st.metadata.get("draft_has_agent_edits")
    if planned and unchanged:
        pf, pn, pd = (int(x) for x in planned)
        planned_sec = pf * pd / pn
        program_end = max((c.timeline_end_inclusive + 1 for c in v.c.v1_clips + v.c.a1_clips), default=0)
        actual_sec = program_end / fps
        if abs(planned_sec - actual_sec) > 1.0 / fps + 1e-9:
            out.append(_defect("DURATION_MISMATCH", "error", "rough_cut", 0.97, 0.0, round(actual_sec, 3),
                               f"The plan was {planned_sec:.3f}s but the timeline is {actual_sec:.3f}s", "planned frames vs emitted timeline"))

    out += _dead_air_defects(v, removing_silence)
    out += _caption_drift_defects(v)
    out += _clipped_word_defects(v)
    out += _loudness_defects(v)
    return out


LOUDNESS_TOLERANCE_LU = 1.0
_AUDIO_GAIN_EFFECTS = frozenset({"volume", "gain", "audiolevel"})


def _dialogue_lufs(v: DraftView) -> tuple[float | None, str]:
    """Integrated loudness (EBU R128) of the dialogue track as assembled, clip gain included.

    Measured with ffmpeg's ebur128 on the A1 source ranges in timeline order. Returns ``(None, why)``
    when the clips carry processing other than gain (that case is measured on the rendered draft).
    """
    import shutil
    import subprocess

    clips = sorted(v.c.a1_clips, key=lambda c: c.timeline_start)
    if not clips or not shutil.which("ffmpeg"):
        return None, "no dialogue clips or no ffmpeg"
    paths: list[str] = []
    parts: list[str] = []
    labels: list[str] = []
    for k, c in enumerate(clips):
        asset = next((a for a in v.st.media_assets.values() if a.media_ref == c.media_ref), None)
        if asset is None or asset.audio_codec is None:
            return None, f"no audio source for {c.clip_id}"
        if any((f.get("kdenlive_id") or f.get("mlt_service")) not in _AUDIO_GAIN_EFFECTS for f in c.filters):
            return None, "dialogue has processing beyond clip gain (measured on the rendered draft)"
        if asset.file_path not in paths:
            paths.append(asset.file_path)
        idx = paths.index(asset.file_path)
        gain = _gain(c) or 0.0
        t0, t1 = c.in_frame / v.fps, (c.out_frame + 1) / v.fps
        parts.append(f"[{idx}:a]atrim=start={t0:.6f}:end={t1:.6f},asetpts=PTS-STARTPTS,volume={gain:.3f}dB[a{k}]")
        labels.append(f"[a{k}]")
    # The audio engineer's dialogue chain runs on the track (``compiled.audio_filters``); its ffmpeg twin is
    # ``state.ffmpeg_audio_filtergraph``. Measure through it, or not at all: the raw dialogue is not what plays.
    chain = str(getattr(v.st, "ffmpeg_audio_filtergraph", "") or "").strip()
    if v.c.audio_filters and (not chain or ";" in chain):
        return None, "dialogue processing could not be reproduced for measurement (measured on the rendered draft)"
    post = f"{chain}," if chain else ""
    graph = ";".join(parts) + ";" + "".join(labels) + f"concat=n={len(labels)}:v=0:a=1,{post}ebur128=peak=true[out]"
    cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-nostats"]
    for p in paths:
        cmd += ["-i", p]
    cmd += ["-filter_complex", graph, "-map", "[out]", "-f", "null", "-"]
    try:
        res = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=1800, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, f"ffmpeg failed: {exc}"
    m = re.findall(r"I:\s+(-?\d+(?:\.\d+)?) LUFS", res.stderr)
    how = "ebur128 on the assembled dialogue" + (" through the audio engineer's chain" if chain else "")
    return (float(m[-1]), how) if m else (None, "ebur128 printed no integrated loudness")


def _loudness_defects(v: DraftView) -> list[dict[str, Any]]:
    """Dialogue loudness against the profile target; an error when the job included audio finishing."""
    from bangonpro.show_profiles.loader import get_effective_profile_settings

    finishing = bool(v.st.audio_filters) or bool(getattr(v.st.intent, "restore_audio", False)) or getattr(v.st.intent, "loudness_target_lufs", None) is not None
    try:
        eff = get_effective_profile_settings(v.st.profile)
    except (KeyError, TypeError, ValueError):
        eff = {}
    # The target the audio engineer actually normalised to (its loudnorm I=) wins over profile defaults
    chain_target = re.search(r"loudnorm=I=(-?\d+(?:\.\d+)?)", str(getattr(v.st, "ffmpeg_audio_filtergraph", "") or ""))
    target = getattr(v.st.intent, "loudness_target_lufs", None)
    if target is None and chain_target:
        target = float(chain_target.group(1))
    if target is None:
        target = float((eff.get("audio_rules") or {}).get("target_lufs", eff.get("target_lufs", -14.0)) or -14.0)
    lufs, how = _dialogue_lufs(v)
    v.st.metadata["dialogue_loudness"] = {"lufs": lufs, "target_lufs": target, "method": how}
    # V1.8: the stand-in chain is calibrated against the draft's MLT render (what the app plays) when measured
    cal = v.st.metadata.get("render_loudness") or {}
    offset = cal.get("stand_in_minus_render_db")
    if lufs is not None and offset is not None:
        # the stand-in measures the chain without the render correction; the draft carries it
        lufs = round(lufs - float(offset) + float(cal.get("correction_db") or 0.0), 2)
        how = f"{how}; calibrated to the MLT render ({-float(offset):+.1f} dB, trim corrected {float(cal.get('correction_db') or 0.0):+.1f} dB)"
        v.st.metadata["dialogue_loudness"]["as_rendered_lufs"] = lufs
    if lufs is None or abs(lufs - target) <= LOUDNESS_TOLERANCE_LU:
        return []
    sev = "error" if finishing else "info"
    return [_defect("LOUDNESS_MISSED", sev, "audio_engineer", 0.9, 0.0, v.s(v.end_frame), f"Dialogue measures {lufs:.1f} LUFS; the target is {target:.1f} LUFS (±{LOUDNESS_TOLERANCE_LU:g})",
                    how, {"kind": "level_all", "gain_db": round(target - lufs, 1)})]


def _word_spans(v: DraftView) -> list[tuple[float, float, str]]:
    """Spoken words on the master clock at their measured (acoustic) edges; empty without media."""
    if not v.st.media_assets:
        return []
    from bangonpro.ai_engine.department import editorial_text as et

    try:
        from bangonpro.ai_engine.department.editorial_pacing import acoustic_word_map

        amap = acoustic_word_map(v.st)
    except (OSError, RuntimeError, ValueError):
        return []
    out = []
    for s in v.st.transcript_segments:
        if getattr(s, "deleted", False):
            continue
        for w in et.segment_words(s):
            if not et.is_speech_token(w.get("word")):
                continue
            ms, me = amap.get((float(w["start_sec"]), float(w["end_sec"])), (float(w["start_sec"]), float(w["end_sec"])))
            if me - ms > 0.04:
                out.append((float(ms), float(me), str(w["word"])))
    return sorted(out)


def _word_at(spans: list[tuple[float, float, str]], m: float, guard: float = 0.03) -> tuple[float, float, str] | None:
    return next((w for w in spans if w[0] + guard < m < w[1] - guard), None)


def _clipped_word_defects(v: DraftView) -> list[dict[str, Any]]:
    """V1.8: a cut on the dialogue track that passes through a word's sound (programme start and end included).

    The pacing plan never cuts inside a word, but an agent's edit can (T3 on FX3: "end the video on the line
    about the gap" cut through "gap."). A cut between two clips that continue the same source is not a cut.
    """
    clips = sorted(v.c.a1_clips, key=lambda c: c.timeline_start)
    spans = _word_spans(v) if clips else []
    if not spans:
        return []
    out: list[dict[str, Any]] = []
    for k, c in enumerate(clips):
        first, last = v._master_of(c, c.timeline_start), v._master_of(c, c.timeline_end_inclusive)
        if first is None or last is None:
            continue
        prev = clips[k - 1] if k else None
        nxt = clips[k + 1] if k + 1 < len(clips) else None
        prev_end = v._master_of(prev, prev.timeline_end_inclusive) if prev is not None and prev.media_ref == c.media_ref and prev.timeline_end_inclusive + 1 == c.timeline_start else None
        next_start = v._master_of(nxt, nxt.timeline_start) if nxt is not None and nxt.media_ref == c.media_ref and c.timeline_end_inclusive + 1 == nxt.timeline_start else None
        edges = []
        if prev_end is None or abs(first - (prev_end + 1.0 / v.fps)) > 1.5 / v.fps:
            edges.append((c.timeline_start, first, "starts"))
        if next_start is None or abs(next_start - (last + 1.0 / v.fps)) > 1.5 / v.fps:
            edges.append((c.timeline_end_inclusive + 1, last + 1.0 / v.fps, "ends"))
        for frame, m, how in edges:
            w = _word_at(spans, m)
            if w is not None:
                out.append(_defect("CLIPPED_WORD", "error", "rough_cut", 0.9, v.s(frame), v.s(frame),
                                   f"The cut where a clip {how} at {v.s(frame):.2f}s passes through the word '{w[2]}'", "word edges measured on the dialogue audio"))
    return out


def _dead_air_defects(v: DraftView, removing_silence: bool) -> list[dict[str, Any]]:
    """Silent runs in the assembled dialogue (A1 as played, gaps count as silence), measured acoustically."""
    import numpy as np

    from bangonpro.ai_engine.department.editorial_pacing import ENERGY_WINDOW_SEC, SOUND_SUSTAIN_WINDOWS, _dialogue_envelope

    clips = sorted(v.c.a1_clips, key=lambda c: c.timeline_start)
    if not clips:
        return []
    pieces: list[Any] = []
    cursor = 0
    for c in clips:
        cam = v.cam_of_media.get(c.media_ref or "")
        info = _dialogue_envelope(v.st, cam) if cam else None
        if info is None or info[2] != cam:
            return []  # no audio to measure for this source: never guess
        env, thr, _ = info
        if c.timeline_start > cursor:
            pieces.append(np.zeros(int(round((c.timeline_start - cursor) / v.fps / ENERGY_WINDOW_SEC)), dtype=bool))
        a = int(round(c.in_frame / v.fps / ENERGY_WINDOW_SEC))
        b = int(round((c.out_frame + 1) / v.fps / ENERGY_WINDOW_SEC))
        pieces.append(env[max(0, a):max(0, b)] >= thr)
        cursor = c.timeline_end_inclusive + 1
    loud = np.concatenate(pieces) if pieces else np.zeros(0, dtype=bool)
    sound = np.zeros_like(loud)
    start = None
    for i, val in enumerate(np.append(loud, False)):
        if val and start is None:
            start = i
        elif not val and start is not None:
            if i - start >= SOUND_SUSTAIN_WINDOWS:
                sound[start:i] = True
            start = None
    out: list[dict[str, Any]] = []
    runs: list[tuple[int, int]] = []
    start = None
    for i, val in enumerate(np.append(sound, True)):
        if not val and start is None:
            start = i
        elif val and start is not None:
            runs.append((start, i))
            start = None
    sev = "error" if removing_silence else "warning"
    # Pauses the pacing plan kept on purpose are editorial choices, reported with their reason rather than
    # treated as accidental dead air: a protected beat (after a question, before a punchline), or a pause
    # compressed to the conversation's natural length. Only the planned length is excused (plus 0.15 s of
    # measurement slack): a pause that plays longer than planned is dead air the plan did not intend.
    # Under "cut all the silences" a pause keeps only ~0.2 s, so a silence over 1 s is never excused there.
    rd = v.st.metadata.get("rough_cut_decisions") or {}
    kept_pauses = [p for p in (rd.get("pauses") or []) if p.get("protected") or (rd.get("rules") or {}).get("pause_policy") == "compress"]

    # V1.8: a revision keeps the previous edit outside its range and inside locks; a pause there is the previous
    # edit's (which QC passed then), not something this revision left (macOS CI: three 1.2 s pauses after
    # "tighten the opening" were judged against the tightened plan they were never part of)
    scope = v.st.metadata.get("revision_scope") or {}

    def kept_from_previous(m: float) -> bool:
        if not scope.get("previous_spans"):
            return False
        rng = scope.get("range")
        outside = rng is not None and not (float(rng[0]) <= m <= float(rng[1]))
        locked = any(float(a) <= m <= float(b) for a, b in (scope.get("locks") or []))
        return outside or locked

    def deliberate(t0: float, t1: float, dur: float) -> dict[str, Any] | None:
        m = v.audio_master_at(int(round((t0 + t1) / 2 * v.fps)))
        if m is not None and kept_from_previous(m):
            return {"kind": "previous_edit", "protected": True}
        if not kept_pauses:
            return None
        if m is None:
            return None
        for p in kept_pauses:
            if float(p["start_sec"]) - 0.05 <= m <= float(p["end_sec"]) + 0.05 and float(p.get("kept_sec", 0.0)) + 0.15 >= dur:
                return p
        return None

    for a, b in runs:
        dur = (b - a) * ENERGY_WINDOW_SEC
        t0, t1 = a * ENERGY_WINDOW_SEC, b * ENERGY_WINDOW_SEC
        if a != 0 and dur > SILENCE_ERROR_SEC:
            kept_on_purpose = deliberate(t0, t1, dur)
            if kept_on_purpose is not None:
                if kept_on_purpose.get("kind") == "previous_edit":
                    out.append(_defect("DELIBERATE_PAUSE", "info", "rough_cut", 0.9, round(t0, 3), round(t1, 3),
                                       f"{dur:.2f}s pause kept from the edit before this revision (outside the revised range or locked)", "revision scope + dialogue energy"))
                    continue
                why = "protected" if kept_on_purpose.get("protected") else f"compressed to {float(kept_on_purpose.get('kept_sec', 0)):.2f}s"
                out.append(_defect("DELIBERATE_PAUSE", "info", "rough_cut", 0.9, round(t0, 3), round(t1, 3),
                                   f"{dur:.2f}s pause kept on purpose ({str(kept_on_purpose.get('kind', 'pause')).replace('_', ' ')}, {why})", "pacing plan + dialogue energy"))
                continue
        if a == 0 and dur > OPENING_SILENCE_SEC:
            out.append(_defect("OPENING_DEAD_AIR", sev, "rough_cut", 0.95, round(t0, 3), round(t1, 3), f"The edit opens on {dur:.2f}s of silence", "dialogue energy (acoustic)",
                               {"kind": "trim_head", "end": round(t1 - 0.1, 3)}))
        elif dur > SILENCE_ERROR_SEC:
            out.append(_defect("RESIDUAL_DEAD_AIR", sev, "rough_cut", 0.93, round(t0, 3), round(t1, 3), f"{dur:.2f}s of silence remains in the edit", "dialogue energy (acoustic)",
                               {"kind": "remove_range", "start": round(t0 + 0.1, 3), "end": round(t1 - 0.1, 3)}))
    return out


def _caption_drift_defects(v: DraftView) -> list[dict[str, Any]]:
    """A caption must appear when its first word is spoken (within ±2 frames, on the edited timeline)."""
    if not v.c.captions:
        return []
    from bangonpro.ai_engine.department import editorial_text as et

    # Captions are timed from the words' measured (acoustic) edges; drift is judged against the same edges,
    # so this catches timing lost through the edit, not ASR's own ±0.3 s slack (the acceptance harness
    # checks the edges themselves against an independent transcription).
    try:
        from bangonpro.ai_engine.department.editorial_pacing import acoustic_word_map

        amap = acoustic_word_map(v.st) if v.st.media_assets else {}
    except (OSError, RuntimeError, ValueError):
        amap = {}
    words = []
    for s in v.st.transcript_segments:
        if getattr(s, "deleted", False):
            continue
        for w in et.segment_words(s):
            text = _norm(w.get("word") or w.get("text") or "")
            if text:
                key = (float(w["start_sec"]), float(w["end_sec"]))
                words.append((text, float(amap.get(key, key)[0])))
    out: list[dict[str, Any]] = []
    for cap in v.c.captions:
        first = next((_norm(t) for t in str(cap.get("text", "")).split() if _norm(t)), "")
        if not first:
            continue
        t_cap = cap["in_frame"] / v.fps
        best = None
        for text, m in words:
            if text != first:
                continue
            t = v.timeline_of_master(m)
            if t is not None and abs(t - t_cap) <= 3.0 and (best is None or abs(t - t_cap) < abs(best - t_cap)):
                best = t
        if best is not None and abs(best - t_cap) * v.fps > CAPTION_DRIFT_FRAMES + 1e-6:
            out.append(_defect("CAPTION_DRIFT", "error", "captions", 0.9, round(t_cap, 3), v.s(cap["out_frame"] + 1),
                               f"Caption '{str(cap.get('text', ''))[:40]}' appears {t_cap - best:+.2f}s from its first word", "transcript word timing on the edited timeline",
                               {"kind": "retime_caption", "caption_id": cap.get("caption_id"), "frames": -round((t_cap - best) * v.fps)}))
    return out


def _gain(c: CompiledClip) -> float | None:
    for f in c.filters:
        if f.get("kdenlive_id") == "volume":
            try:
                return float(f["properties"].get("level"))
            except (TypeError, ValueError):
                return None
    return 0.0


# ====================================================================== compound edits
def _uid(v: DraftView, base: str) -> str:
    cid, n = base, 1
    while v.c.find(cid) is not None:
        n += 1
        cid = f"{base}_{n}"
    return cid


def switch_camera_ops(v: DraftView, start_sec: float, end_sec: float, camera_id: str, *, reason: str = "") -> list[dict[str, Any]]:
    """Show ``camera_id`` on V1 over [start, end) at the same moment in time; dialogue is untouched."""
    media = v.media_of_cam.get(camera_id)
    if not media:
        raise ValueError(f"Unknown camera '{camera_id}' (cameras: {', '.join(sorted(v.media_of_cam))})")
    f0, f1 = v.f(start_sec), v.f(end_sec)
    if f1 - f0 < 1:
        raise ValueError("The range is empty")
    if any(t.timeline_start < f1 and t.timeline_end_inclusive + 1 > f0 for t in v.c.v1b_clips):
        raise ValueError("The range touches a dissolve; switch outside it or remove the dissolve first")
    asset = next(a for a in v.st.media_assets.values() if a.camera_id == camera_id)
    ops: list[dict[str, Any]] = []
    covered = []
    for c in sorted(v.c.v1_clips, key=lambda c: c.timeline_start):
        a, b = c.timeline_start, c.timeline_end_inclusive + 1
        lo, hi = max(a, f0), min(b, f1)
        if hi <= lo:
            continue
        if v.cam_of_media.get(c.media_ref or "") == camera_id:
            continue
        mid = c.clip_id
        if lo > a:
            mid = _uid(v, f"{c.clip_id}_m{lo}")
            ops.append({"type": "split_clip", "clip_id": c.clip_id, "params": {"split_frame": lo, "new_clip_id": mid}})
        if hi < b:
            ops.append({"type": "split_clip", "clip_id": mid, "params": {"split_frame": hi, "new_clip_id": _uid(v, f"{c.clip_id}_t{hi}")}})
        ops.append({"type": "delete_clip", "clip_id": mid})
        covered.append((lo, hi, c))
    if not covered:
        return []
    # The grade belongs to the camera: the new shot carries the colour treatment of that camera's other shots.
    graded = next((c for c in v.c.v1_clips + v.c.v1b_clips if c.media_ref == media and any(f.get("kdenlive_id") in COLOUR_EFFECTS for f in c.filters)), None)
    for lo, hi, c in covered:
        m = v._master_of(c, lo)
        if m is None:
            raise ValueError("No sync information for this camera")
        src = v.st.sync_result.source_time(camera_id, m)
        in_f = round(src * v.fps)
        if in_f < 0 or (in_f + (hi - lo)) / v.fps > asset.duration_sec + 1e-6:
            raise ValueError(f"{camera_id} has no footage for {v.s(lo)}-{v.s(hi)}s")
        new_id = _uid(v, f"cam_{camera_id}_{lo}")
        ops.append({"type": "place_clip", "clip_id": new_id, "track_id": "V1", "media_ref": media,
                    "frame_range": {"in_frame": in_f, "out_frame": in_f + (hi - lo) - 1, "timeline_start": lo},
                    "params": {"camera_id": camera_id, "stream": "video", "reason": reason or "camera_switch", **({"reaction": True} if "reaction" in reason else {})}})
        if graded is not None:
            for f in graded.filters:
                if f.get("kdenlive_id") in COLOUR_EFFECTS:
                    ops.append({"type": "add_effect", "clip_id": new_id,
                                "params": {"mlt_service": f["mlt_service"], "kdenlive_id": f.get("kdenlive_id"), "properties": dict(f.get("properties") or {})}})
    return ops


def _quietest(v: DraftView, lo: float, hi: float, edge: float = 0.04) -> float | None:
    """Master time of the quietest 30 ms in [lo + edge, hi - edge] of the dialogue, or None without audio."""
    if hi - lo < 2 * edge + 0.03 or v.st.sync_result is None:
        return None
    import numpy as np

    from bangonpro.ai_engine.department.editorial_pacing import (
        ENERGY_WINDOW_SEC,
        _dialogue_envelope,
    )

    env = _dialogue_envelope(v.st)
    if env is None:
        return None
    db, _thr, cam = env
    a = v.st.sync_result.source_time(cam, lo + edge)
    b = v.st.sync_result.source_time(cam, hi - edge)
    i0, i1 = max(0, int(a / ENERGY_WINDOW_SEC)), min(len(db), int(b / ENERGY_WINDOW_SEC) + 1)
    if i1 - i0 < 3:
        return None
    seg = np.convolve(np.asarray(db[i0:i1], dtype=np.float64), np.ones(3) / 3.0, mode="valid")
    k = int(np.argmin(seg)) + 1  # centre of the quietest 3-window run
    return lo + edge + (i0 + k) * ENERGY_WINDOW_SEC - a + ENERGY_WINDOW_SEC / 2.0


def snap_out_of_words(v: DraftView, t_sec: float, spans: list[tuple[float, float, str]] | None = None, pad_sec: float = 0.1) -> float:
    """A timeline time moved clear of every word's sound, with the same padding the silence cuts keep.

    Agents give range edges from transcript timing, which is only accurate to about ±0.3 s; a cut there can
    land inside a word, or just after it where the word's sound still tails off (V1.8, T3 on FX3: a move ended
    9 ms after the engine's end of "close." and the cut was heard through the word). The edge moves into the
    silence before or after the nearest word, ``pad_sec`` from the word (the middle of a gap too short to pad),
    staying inside the dialogue clip at that point.
    """
    spans = _word_spans(v) if spans is None else spans
    f = v.f(t_sec)
    clip = next((c for c in v.c.a1_clips if c.timeline_start <= f <= c.timeline_end_inclusive), None)
    m = v.audio_master_at(f) if clip is not None else None
    if m is None:
        return t_sec
    i = next((k for k, w in enumerate(spans) if w[0] - pad_sec < m < w[1] + pad_sec), None)
    if i is None:
        return t_sec
    w = spans[i]
    prev_end = max((x[1] for x in spans[:i] if x[1] <= w[0] + 1e-6), default=float("-inf"))
    next_start = min((x[0] for x in spans[i + 1:] if x[0] >= w[1] - 1e-6), default=float("inf"))

    def in_gap(lo: float, hi: float, aim: float) -> float:
        return min(max(aim, lo + pad_sec), hi - pad_sec) if hi - lo >= 2 * pad_sec else (lo + hi) / 2.0

    # The quietest moment of the silence beside the word, within 0.4 s of it (V1.8, T3 on FX3: the tail of "close."
    # ran 0.15 s past the measured word end; a fixed pad still cut through it, the quietest point did not).
    before = _quietest(v, max(prev_end, w[0] - 0.4), w[0]) or in_gap(prev_end, w[0], w[0] - pad_sec)
    after = _quietest(v, w[1], min(next_start, w[1] + 0.4)) or in_gap(w[1], next_start, w[1] + pad_sec)
    # The side follows where the edge sits in the word (past its middle: after it); the other side only when this one
    # has no silence at all (the word runs straight into the next).
    gap_before, gap_after = w[0] - prev_end, next_start - w[1]
    want_after = m >= (w[0] + w[1]) / 2.0
    if want_after and gap_after < 0.03 <= gap_before:
        want_after = False
    elif not want_after and gap_before < 0.03 <= gap_after:
        want_after = True
    target = after if want_after else before
    t2 = t_sec + (target - m)
    lo, hi = v.s(clip.timeline_start), v.s(clip.timeline_end_inclusive + 1)
    return min(max(t2, lo), hi)


def remove_range_ops(v: DraftView, start_sec: float, end_sec: float) -> list[dict[str, Any]]:
    """Remove [start, end) from every track and close the gap (picture, sound, graphics, captions).

    V1.8: an edge that falls inside a word moves to the nearer edge of that word (``snap_out_of_words``).
    """
    spans = _word_spans(v)
    if spans:
        end_prog = v.s(v.end_frame)
        start_sec = snap_out_of_words(v, start_sec, spans)
        end_sec = end_sec if end_sec >= end_prog - 1e-6 else snap_out_of_words(v, end_sec, spans)
    f0, f1 = v.f(start_sec), v.f(end_sec)
    d = f1 - f0
    if d < 1:
        raise ValueError("The range is empty")
    if any(t.timeline_end_inclusive + 1 > f0 for t in v.c.v1b_clips):
        raise ValueError("Remove the dissolves after this point first (they would need re-timing)")
    ops: list[dict[str, Any]] = []
    moves: list[tuple[int, dict[str, Any]]] = []
    for tid in ("V1", "A1", "V2", "A2"):
        for c in sorted(v.c.track_lists()[tid], key=lambda c: c.timeline_start):
            a, b = c.timeline_start, c.timeline_end_inclusive + 1
            if b <= f0:
                continue
            if a >= f1:
                moves.append((a, {"type": "move_clip", "clip_id": c.clip_id, "params": {"timeline_start": a - d}}))
                continue
            cur = c.clip_id
            if a < f0:
                right = _uid(v, f"{c.clip_id}_x{f0}")
                ops.append({"type": "split_clip", "clip_id": cur, "params": {"split_frame": f0, "new_clip_id": right}})
                cur = right
            if b > f1:
                tail = _uid(v, f"{c.clip_id}_y{f1}")
                ops.append({"type": "split_clip", "clip_id": cur, "params": {"split_frame": f1, "new_clip_id": tail}})
                moves.append((f1, {"type": "move_clip", "clip_id": tail, "params": {"timeline_start": f0}}))
            ops.append({"type": "delete_clip", "clip_id": cur})
    ops.extend(m for _, m in sorted(moves, key=lambda x: x[0]))
    for cap in v.c.captions:
        if cap["out_frame"] < f0:
            continue
        if cap["in_frame"] >= f1:
            ops.append({"type": "update_caption", "clip_id": cap["caption_id"], "frame_range": {"in_frame": cap["in_frame"] - d, "out_frame": cap["out_frame"] - d}})
        else:
            ops.append({"type": "delete_caption", "clip_id": cap["caption_id"]})
    return ops


def move_range_ops(v: DraftView, start_sec: float, end_sec: float, to_sec: float) -> list[dict[str, Any]]:
    """Move the programme section [start, end) to ``to`` on every track (a ripple move, nothing removed).

    ``to`` is a timeline time outside the section, measured on the programme before the move: 0 opens the
    edit with the section, the programme's end closes on it. Picture, dialogue, graphics and captions move
    together; the material in between closes up or makes room. Clips are split at the three boundaries,
    parked past the end of the programme, then placed in the new order, so no step overlaps another clip.
    """
    spans = _word_spans(v)
    if spans:  # V1.8: no boundary inside a word (the section, and the point it is inserted at)
        end_prog = v.s(v.end_frame)
        start_sec, end_sec = snap_out_of_words(v, start_sec, spans), (end_sec if end_sec >= end_prog - 1e-6 else snap_out_of_words(v, end_sec, spans))
        to_sec = to_sec if to_sec <= 1e-6 or to_sec >= end_prog - 1e-6 else snap_out_of_words(v, to_sec, spans)
    f0, f1, ft = v.f(start_sec), v.f(end_sec), v.f(to_sec)
    d = f1 - f0
    if d < 1:
        raise ValueError("The range is empty")
    if f0 < ft < f1:
        raise ValueError("The destination is inside the section being moved")
    if ft in (f0, f1):
        raise ValueError("The section is already there")
    lo = min(f0, ft)
    if any(t.timeline_end_inclusive + 1 > lo for t in v.c.v1b_clips):
        raise ValueError("Remove the dissolves after this point first (they would need re-timing)")

    def shift(x: int) -> int:  # how far material that starts at frame x moves
        if ft < f0:
            return d if ft <= x < f0 else (ft - f0 if f0 <= x < f1 else 0)
        return -d if f1 <= x < ft else (ft - f1 if f0 <= x < f1 else 0)

    tracks = v.c.track_lists()
    end_all = max((c.timeline_end_inclusive + 1 for tid in ("V1", "A1", "V2", "A2") for c in tracks[tid]), default=0)
    park = end_all + d + abs(ft - f0) + 1000
    used: set[str] = set()
    ops: list[dict[str, Any]] = []
    pieces: list[tuple[str, int]] = []  # (clip id, start frame) of every piece that moves
    for tid in ("V1", "A1", "V2", "A2"):
        for c in sorted(tracks[tid], key=lambda c: c.timeline_start):
            a, b = c.timeline_start, c.timeline_end_inclusive + 1
            cur, cur_a = c.clip_id, a
            for cut in sorted({f0, f1, ft}):
                if cur_a < cut < b:
                    right = _uid(v, f"{c.clip_id}_m{cut}")
                    while right in used:
                        right += "_"
                    used.add(right)
                    ops.append({"type": "split_clip", "clip_id": cur, "params": {"split_frame": cut, "new_clip_id": right}})
                    if shift(cur_a):
                        pieces.append((cur, cur_a))
                    cur, cur_a = right, cut
            if shift(cur_a):
                pieces.append((cur, cur_a))
    ops += [{"type": "move_clip", "clip_id": cid, "params": {"timeline_start": park + x + shift(x)}} for cid, x in pieces]
    ops += [{"type": "move_clip", "clip_id": cid, "params": {"timeline_start": x + shift(x)}} for cid, x in pieces]
    for cap in v.c.captions:
        a, b = cap["in_frame"], cap["out_frame"] + 1
        k = shift(a)
        if not k:
            if a < lo < b:  # ends where moved material now plays: it stops at the boundary
                ops.append({"type": "update_caption", "clip_id": cap["caption_id"], "frame_range": {"in_frame": a, "out_frame": lo - 1}})
            continue
        region_end = f0 if ft <= a < f0 else (f1 if f0 <= a < f1 else ft)  # a caption stays inside the region it starts in
        ops.append({"type": "update_caption", "clip_id": cap["caption_id"], "frame_range": {"in_frame": a + k, "out_frame": min(b, region_end) + k - 1}})
    return ops


def place_asset_ops(v: DraftView, media_ref: str, file_path: str | None, start_sec: float, duration_sec: float, *, source_in_sec: float = 0.0, is_image: bool = False,
                    rect: str | None = None, fade_sec: float = 0.0, media_duration_sec: float | None = None, name: str = "") -> list[dict[str, Any]]:
    """Place supplied B-roll or a still graphic on V2 (optionally positioned and faded)."""
    ops: list[dict[str, Any]] = []
    if media_ref not in v.c.media_registry:
        if not file_path:
            raise ValueError(f"'{media_ref}' is not in the project; give its file")
        meta = {"file_path": file_path, "duration_sec": 3600.0 if is_image else float(media_duration_sec or duration_sec + source_in_sec), "is_image": is_image, "name": name or media_ref,
                "camera_id": name or media_ref, "video_codec": "image" if is_image else "h264"}
        ops.append({"type": "import_media", "media_ref": media_ref, "params": meta})
    f0, n = v.f(start_sec), max(1, v.f(duration_sec))
    in_f = v.f(source_in_sec)
    cid = _uid(v, f"asset_{media_ref}_{f0}")
    ops.append({"type": "place_clip", "clip_id": cid, "track_id": "V2", "media_ref": media_ref, "frame_range": {"in_frame": in_f, "out_frame": in_f + n - 1, "timeline_start": f0},
                "params": {"stream": "video", "asset": True}})
    if rect:
        ops.append({"type": "add_effect", "clip_id": cid, "params": {"mlt_service": "qtblend", "kdenlive_id": "qtblend", "properties": {"rect": rect, "compositing": 0, "distort": 0}}})
    if fade_sec > 0 and v.f(fade_sec) * 2 < n:
        ops.append({"type": "add_transition", "clip_id": cid, "params": {"kind": "fade_in", "duration_frames": v.f(fade_sec)}})
        ops.append({"type": "add_transition", "clip_id": cid, "params": {"kind": "fade_out", "duration_frames": v.f(fade_sec)}})
    return ops


def punch_in_rect(width: int, height: int, scale: float, *, head_bias: float = 0.3) -> str:
    """A native Transform (qtblend) rectangle that scales the picture by ``scale`` around the upper middle.

    A talking head sits above the frame's centre: the extra height is taken mostly from the bottom (``head_bias``
    of it from the top), so a punch-in keeps the face composed. Keyframe 0, so the effect reads as a framing change.
    """
    w, h = round(width * scale), round(height * scale)
    x = -round((w - width) / 2)
    y = -round((h - height) * head_bias)
    return f"0={x} {y} {w} {h} 1"


def punch_in_ops(v: DraftView, start_sec: float, end_sec: float, *, scale: float = 1.1) -> list[dict[str, Any]]:
    """Punch in on the picture over [start, end): the V1 clips there are split at the edges and scaled (sound untouched).

    V1.8 (T2 "use occasional subtle punch-ins to emphasise important statements and help cover cuts").
    """
    if not 1.02 <= scale <= 1.5:
        raise ValueError("A punch-in scales the picture by 1.02-1.5")
    # Framing changes in the pause beside a word, never in the middle of one (as an editor punches in on a phrase)
    spans = _word_spans(v)
    if spans:
        start_sec, end_sec = snap_out_of_words(v, start_sec, spans), snap_out_of_words(v, end_sec, spans)
    f0, f1 = v.f(start_sec), v.f(end_sec)
    if f1 - f0 < max(2, round(0.5 * v.fps)):
        raise ValueError("A punch-in needs at least half a second")
    rect = punch_in_rect(int(v.c.width), int(v.c.height), scale)
    ops: list[dict[str, Any]] = []
    # Picture and sound stay one clip list (T1.5): the dialogue is split at the same frames (and nothing else), following
    # the pieces each split creates. Marked as linked so they carry the picture edit's permission.
    sound = [[c.clip_id, c.timeline_start, c.timeline_end_inclusive + 1] for c in sorted(v.c.a1_clips, key=lambda c: c.timeline_start)]

    def split_sound(frame: int, picture_id: str) -> None:
        for piece in sound:
            if piece[1] < frame < piece[2]:
                new_id = _uid(v, f"{piece[0]}_p{frame}")
                ops.append({"type": "split_clip", "clip_id": piece[0], "params": {"split_frame": frame, "new_clip_id": new_id}, "_linked_from": picture_id})
                sound.append([new_id, frame, piece[2]])
                piece[2] = frame
                return

    for c in sorted(v.c.v1_clips, key=lambda c: c.timeline_start):
        a, b = c.timeline_start, c.timeline_end_inclusive + 1
        lo, hi = max(a, f0), min(b, f1)
        if hi <= lo:
            continue
        mid = c.clip_id
        if lo > a:
            mid = _uid(v, f"{c.clip_id}_p{lo}")
            ops.append({"type": "split_clip", "clip_id": c.clip_id, "params": {"split_frame": lo, "new_clip_id": mid, "unlinked": True}})
            split_sound(lo, c.clip_id)
        if hi < b:
            ops.append({"type": "split_clip", "clip_id": mid, "params": {"split_frame": hi, "new_clip_id": _uid(v, f"{c.clip_id}_q{hi}"), "unlinked": True}})
            split_sound(hi, c.clip_id)
        ops.append({"type": "add_effect", "clip_id": mid, "track_id": "V1",
                    "params": {"mlt_service": "qtblend", "kdenlive_id": "qtblend", "properties": {"rect": rect, "compositing": 0, "distort": 0}, "punch_in": scale}})
    return ops


# Kinds that need nothing but text. Comparison and chart templates need paired values the Director's tool does not
# take (without them they drew "BEFORE — AFTER —" placeholders and invented bars).
GRAPHIC_KINDS = ("title_card", "topic_card", "callout", "stat_card", "numbered_list", "lower_third")


def graphic_ops(v: DraftView, kind: str, title: str, *, start_sec: float, duration_sec: float, subtitle: str = "", position: str | None = None,
                data: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """An animated graphic on V2, the same native title clip and Transform (qtblend) keyframes the Graphics agent makes.

    V1.8 (T2): the Director could only add a plain lower third, so a brief's opening title, section headings and
    callouts had no tool. ``kind`` is a Graphics template: title_card, topic_card (a section heading), callout (a spoken
    phrase, fact or number), stat_card (a spoken number with its label), numbered_list (one item per line) or lower_third.
    """
    from bangonpro.ai_engine.agents import audio_graphics_qc as agq
    from bangonpro.ai_engine.department import editorial_graphics as eg
    from bangonpro.ai_engine.department import motion_graphics as mg

    if kind not in GRAPHIC_KINDS:
        raise ValueError(f"Unknown graphic kind '{kind}'; use one of {', '.join(GRAPHIC_KINDS)}")
    st = v.st
    rules = st.profile.get("graphics_rules", {}) or {}
    templates = st.profile.get("graphics_templates", {}) or {}
    accent = str(rules.get("brand_accent_hex", templates.get("accent_hex", "#FF5A1F")))
    font = str(templates.get("font_family", "DejaVu Sans"))
    w, h = int(v.c.width), int(v.c.height)
    n = max(4, v.f(duration_sec))
    f0 = v.f(start_sec)
    cid = _uid(v, f"gfx_{kind}_{f0}")
    gfx_dir = (Path(st.output_dir) / "graphics") if getattr(st, "output_dir", None) else None
    use_pro_gfx = bool(gfx_dir is not None and gfx_dir.is_dir())
    if kind == "topic_card":
        tname, spec, _ = eg.get_template("topic_card", "topic_card")
        pos = position or str(spec["position"])
        if use_pro_gfx:
            from bangonpro.ai_engine.department import pro_graphics as pg

            png = pg.render_glass_callout_png(
                title=title,
                badge=subtitle or "TOPIC",
                position=pos,
                accent_hex=accent,
                out_path=gfx_dir / f"{cid}.png",
            )
            xml = pg.wrap_png_as_kdenlivetitle(png, width=w, height=h, duration_frames=n)
        else:
            xml = agq.generate_kdenlive_lower_third_xml(title=title, subtitle=subtitle, width=w, height=h, accent_hex=accent, duration_frames=n, position=pos, font_family=font,
                                                        box_w_frac=float(spec["box_w"]), box_h_frac=float(spec["box_h"]), title_px_frac=float(spec["title_px"]), sub_px_frac=float(spec["sub_px"]))
        anim, display = "slide_down", f"Topic: {title}"
    else:
        tmpl = mg.MOTION_TEMPLATES[kind]
        tname = kind
        caption_align = str((st.profile.get("caption_style") or {}).get("alignment", "bottom_center"))
        pos = mg.choose_non_colliding_position(kind, position or str(tmpl["position"]), w, h, captions_active=bool(v.c.captions), caption_alignment=caption_align)
        given = {"badge": subtitle} if kind == "callout" else {"label": subtitle} if kind == "stat_card" else {}  # never a template placeholder
        if use_pro_gfx:
            from bangonpro.ai_engine.department import pro_graphics as pg

            if kind == "title_card":
                png = pg.render_opening_title_png(title=title, subtitle=subtitle, accent_hex=accent, out_path=gfx_dir / f"{cid}.png")
            elif kind == "numbered_list":
                raw_items = (data or {}).get("items") or [ln.strip() for ln in str(subtitle or title).splitlines() if ln.strip()]
                png = pg.render_split_list_png(header=title if "\n" not in str(title) else (subtitle or "KEY POINTS"), items=[str(x) for x in raw_items], accent_hex=accent, out_path=gfx_dir / f"{cid}.png")
            else:
                badge = "STAT" if kind == "stat_card" else (subtitle or ("PRESENTER" if kind == "lower_third" else "KEY POINT"))
                sub_line = subtitle if kind == "stat_card" else ""
                png = pg.render_glass_callout_png(title=title, badge=badge, subtitle=sub_line, position=pos, accent_hex=accent, out_path=gfx_dir / f"{cid}.png")
            xml = pg.wrap_png_as_kdenlivetitle(png, width=w, height=h, duration_frames=n)
        else:
            xml, _bbox, _val = mg.render_motion_graphic_xml(kind=kind, data={"title": title, "subtitle": subtitle, **given, **(data or {})}, width=w, height=h, duration_frames=n,
                                                          accent_hex=accent, font_family=font, position=pos)
        anim = str(tmpl.get("animation") or "slide_left")
        display = f"{'Title' if kind == 'title_card' else kind.replace('_', ' ').title()}: {title}"
    rect = mg.build_qtblend_animation_rect(animation=anim, width=w, height=h, duration_frames=n, fps=v.fps)
    return [
        {"type": "place_clip", "clip_id": cid, "track_id": "V2", "frame_range": {"in_frame": 0, "out_frame": n - 1, "timeline_start": f0},
         "params": {"clip_kind": "kdenlivetitle", "graphic_kind": kind, "display_name": display, "title": title, "subtitle": subtitle, "template": tname,
                    "position": pos, "accent_hex": accent, "kdenlive_title_xml": xml}},
        {"type": "add_effect", "clip_id": cid, "track_id": "V2",
         "params": {"mlt_service": "qtblend", "kdenlive_id": "qtblend", "properties": {"rect": rect, "compositing": 0, "distort": 0}}},
    ]


def fix_ops(v: DraftView, defect: dict[str, Any]) -> list[dict[str, Any]]:
    """Native operations that repair a defect with a deterministic fix (empty if none applies)."""
    fx = defect.get("fix") or {}
    kind = fx.get("kind")
    if kind == "switch":
        return switch_camera_ops(v, fx["start"], fx["end"], fx["camera_id"], reason="qc_correction")
    if kind == "slip":
        c = v.clip(fx["clip_id"])
        if c is None or c.in_frame + fx["frames"] < 0:
            return []
        return [{"type": "trim_clip", "clip_id": c.clip_id, "params": {"in_frame": c.in_frame + fx["frames"], "out_frame": c.out_frame + fx["frames"]}}]
    if kind == "absorb_shot":
        c, prev = v.clip(fx["clip_id"]), v.clip(fx["prev"]) if fx.get("prev") else None
        if c is None or prev is None or prev.track_id != "V1" or prev.timeline_end_inclusive + 1 != c.timeline_start:
            return []
        return [{"type": "delete_clip", "clip_id": c.clip_id}, {"type": "trim_clip", "clip_id": prev.clip_id, "params": {"out_frame": prev.out_frame + c.duration_frames}}]
    if kind in ("remove_range", "trim_head"):
        # V1.8: linked removal on every track (the compound tool keeps picture, dialogue and captions together)
        start = 0.0 if kind == "trim_head" else float(fx["start"])
        end = float(fx["end"])
        return remove_range_ops(v, start, end) if end - start >= 1.0 / v.fps else []
    if kind == "join":
        prev, nxt = v.clip(fx["clip_id"]), v.clip(fx["next"])
        if prev is None or nxt is None or prev.media_ref != nxt.media_ref or nxt.in_frame != prev.out_frame + 1:
            return []
        return [{"type": "delete_clip", "clip_id": nxt.clip_id}, {"type": "trim_clip", "clip_id": prev.clip_id, "params": {"out_frame": nxt.out_frame}}]
    if kind == "fill_gap":
        prev = max((c for c in v.c.v1_clips if c.timeline_end_inclusive + 1 <= fx["start"]), key=lambda c: c.timeline_start, default=None)
        if prev is None or prev.timeline_end_inclusive + 1 != fx["start"]:
            return []
        return [{"type": "trim_clip", "clip_id": prev.clip_id, "params": {"out_frame": prev.out_frame + (fx["end"] - fx["start"])}}]
    if kind == "move" and fx.get("to") is not None:
        return [{"type": "move_clip", "clip_id": fx["clip_id"], "params": {"timeline_start": v.f(fx["to"])}}]
    if kind == "lengthen":
        c = v.clip(fx["clip_id"])
        if c is None:
            return []
        nxt = min((o.timeline_start for o in v.c.track_lists()[c.track_id] if o.timeline_start > c.timeline_start), default=10**9)
        frames = min(fx["frames"], nxt - c.timeline_start)  # into the free space only, never over the next graphic
        if frames <= c.duration_frames or frames < v.f(2.0):
            return []
        return [{"type": "trim_clip", "clip_id": c.clip_id, "params": {"in_frame": c.in_frame, "out_frame": c.in_frame + frames - 1, "allow_extend": True}}]
    if kind == "level":
        return [{"type": "set_audio_level", "clip_id": fx["clip_id"], "params": {"gain_db": fx["gain_db"]}}]
    if kind == "delete_caption":
        return [{"type": "delete_caption", "clip_id": fx["caption_id"]}]
    if kind == "match_colour":
        c, like = v.clip(fx["clip_id"]), v.clip(fx["like"])
        if c is None or like is None:
            return []
        ops: list[dict[str, Any]] = []
        mine = {f.get("kdenlive_id"): f for f in c.filters}
        for f in like.filters:
            if f.get("kdenlive_id") not in COLOUR_EFFECTS and f.get("mlt_service") not in COLOUR_EFFECTS:
                continue
            have = mine.get(f.get("kdenlive_id"))
            if have is None:
                ops.append({"type": "add_effect", "clip_id": c.clip_id, "params": {"mlt_service": f["mlt_service"], "kdenlive_id": f.get("kdenlive_id"), "properties": dict(f.get("properties") or {})}})
            else:
                for k, val in (f.get("properties") or {}).items():
                    if (have.get("properties") or {}).get(k) != val:
                        ops.append({"type": "set_effect_param", "clip_id": c.clip_id, "params": {"kdenlive_id": f.get("kdenlive_id"), "property": k, "value": val}})
        return ops
    return []


__all__ = ["BLOCKING_CODES", "DraftView", "check_draft", "fix_ops", "link_ops", "linked_partner", "place_asset_ops", "remove_range_ops", "switch_camera_ops"]
