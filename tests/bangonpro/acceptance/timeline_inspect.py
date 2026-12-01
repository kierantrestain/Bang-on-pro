# SPDX-FileCopyrightText: 2026 Bang On Pro Contributors
# SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
"""Read a native Kdenlive/MLT project back into plain data: profile, tracks, clips and gaps.

Frame numbers in MLT XML are in the project's own timebase and ``out`` is inclusive. Everything
here is reported both in frames and in exact seconds (``Fraction``), so a check never re-derives
time with a rounded frame rate.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

import defusedxml.ElementTree as ET


@dataclass(frozen=True)
class Clip:
    track: str
    producer: str
    resource: str
    src_in: int  # inclusive, project frames
    src_out: int  # inclusive, project frames
    tl_start: int  # project frames

    @property
    def frames(self) -> int:
        return self.src_out - self.src_in + 1

    @property
    def tl_end(self) -> int:  # exclusive
        return self.tl_start + self.frames


@dataclass(frozen=True)
class Gap:
    track: str
    tl_start: int
    frames: int


@dataclass
class Track:
    name: str
    kind: str  # "video" | "audio"
    playlist_id: str
    items: list[Clip | Gap] = field(default_factory=list)

    @property
    def clips(self) -> list[Clip]:
        return [i for i in self.items if isinstance(i, Clip)]

    @property
    def end_frame(self) -> int:
        clips = self.clips
        return clips[-1].tl_end if clips else 0


@dataclass
class Timeline:
    path: str
    fps_num: int
    fps_den: int
    width: int
    height: int
    tracks: list[Track]

    @property
    def fps(self) -> Fraction:
        return Fraction(self.fps_num, self.fps_den)

    def sec(self, frames: int) -> float:
        return float(Fraction(frames) / self.fps)

    def track(self, name: str) -> Track | None:
        return next((t for t in self.tracks if t.name == name), None)

    @property
    def duration_frames(self) -> int:
        return max((t.end_frame for t in self.tracks), default=0)

    def primary(self, kind: str) -> Track | None:
        """The first track of a kind that holds clips (V1 / A1 in an agent-built sequence)."""
        cands = [t for t in self.tracks if t.kind == kind and t.clips]
        named = [t for t in cands if t.name.upper() in ("V1", "A1")]
        return (named or cands or [None])[0]


def _props(el) -> dict[str, str]:
    return {p.get("name"): (p.text or "") for p in el.findall("property")}


def read_kdenlive(path: str | Path) -> Timeline:
    root = ET.parse(str(path)).getroot()
    prof = root.find("profile")
    if prof is None:
        raise ValueError(f"{path}: no <profile>")
    resources: dict[str, str] = {}
    for el in list(root.findall("producer")) + list(root.findall("chain")):
        resources[el.get("id")] = _props(el).get("resource", "")
    playlists = {pl.get("id"): pl for pl in root.findall("playlist")}
    tractors = {tr.get("id"): tr for tr in root.findall("tractor")}

    # The sequence tractor lists one sub-tractor per timeline track (Kdenlive 23+ layout); a project
    # tractor may wrap it. Pick the tractor whose tracks are track-tractors built from playlists.
    def _track_tractors(tr) -> int:
        n = 0
        for t in tr.findall("track"):
            sub = tractors.get(t.get("producer"))
            if sub is not None and any(st.get("producer") in playlists for st in sub.findall("track")):
                n += 1
        return n

    seq = max(tractors.values(), key=_track_tractors, default=None)
    if seq is not None and _track_tractors(seq) == 0:
        seq = tractors.get("sequence_tractor") or seq
    tracks: list[Track] = []
    if seq is None:
        return Timeline(str(path), int(prof.get("frame_rate_num")), int(prof.get("frame_rate_den")), int(prof.get("width")), int(prof.get("height")), tracks)

    v_count = a_count = 0
    pending: list[tuple[str, str, str]] = []
    for tr_el in seq.findall("track"):
        pid = tr_el.get("producer")
        if pid in tractors:
            sub = tractors[pid]
            subtracks = sub.findall("track")
            if not subtracks:
                continue
            first = subtracks[0]
            kind = "audio" if first.get("hide") == "video" else "video"
            pl_id = first.get("producer")
            name = _props(sub).get("kdenlive:track_name") or _props(playlists.get(pl_id, sub)).get("kdenlive:track_name") or pl_id
            pending.append((kind, pl_id, name))
        elif pid in playlists and resources.get(pid) != "black" and pid != "black_track":
            kind = "audio" if tr_el.get("hide") == "video" else "video"
            pending.append((kind, pid, pid))
    # Kdenlive stacks audio first (bottom) then video; number them like the UI: A1 is nearest V1.
    audio = [p for p in pending if p[0] == "audio"]
    video = [p for p in pending if p[0] == "video"]
    for i, (kind, pl_id, label) in enumerate(reversed(audio), start=1):
        tracks.append(Track(f"A{i}", "audio", pl_id))
        a_count = i
    for i, (kind, pl_id, label) in enumerate(video, start=1):
        tracks.append(Track(f"V{i}", "video", pl_id))
        v_count = i
    del a_count, v_count

    fps = Fraction(int(prof.get("frame_rate_num")), int(prof.get("frame_rate_den")))

    def frames(value: str | None) -> int:
        """An MLT time: frames ("900"), clock ("00:00:15.000", as Kdenlive saves) or SMPTE ("00:00:15:00")."""
        v = (value or "0").strip()
        if re.fullmatch(r"-?\d+", v):
            return int(v)
        m = re.fullmatch(r"(\d+):(\d+):(\d+(?:\.\d+)?)", v)
        if m:
            secs = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + Fraction(m.group(3))
            return round(secs * fps)
        m = re.fullmatch(r"(\d+):(\d+):(\d+)[:;](\d+)", v)
        if m:
            return round((int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))) * fps) + int(m.group(4))
        raise ValueError(f"unrecognised MLT time {value!r}")

    for t in tracks:
        pl = playlists.get(t.playlist_id)
        if pl is None:
            continue
        pos = 0
        for item in pl:
            if item.tag == "blank":
                n = frames(item.get("length"))
                t.items.append(Gap(t.name, pos, n))
                pos += n
            elif item.tag == "entry":
                prod = item.get("producer")
                inn, out = frames(item.get("in")), frames(item.get("out"))
                t.items.append(Clip(t.name, prod, resources.get(prod, ""), inn, out, pos))
                pos += out - inn + 1
    return Timeline(str(path), int(prof.get("frame_rate_num")), int(prof.get("frame_rate_den")), int(prof.get("width")), int(prof.get("height")), tracks)


__all__ = ["Clip", "Gap", "Timeline", "Track", "read_kdenlive"]
