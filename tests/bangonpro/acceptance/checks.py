# SPDX-FileCopyrightText: 2026 Bang On Pro Contributors
# SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
"""Gate checks for Liban's acceptance tests, judged from the native timeline and independent measurements.

Every check returns ``{"id", "name", "passed", "value", "threshold", "detail"}``; ``passed`` is
``None`` only when a check cannot apply to this run (for example captions on a job that made none),
and the reason is in ``detail``.
"""

from __future__ import annotations

import re
from fractions import Fraction
from pathlib import Path
from typing import Any

import numpy as np

from .measure import SAMPLE_RATE, WINDOW_SEC, SourceInfo, acoustic_words, normal_word, sound_mask, window_db
from .timeline_inspect import Clip, Gap, Timeline

PAUSE_LIMIT_SEC = 0.35
FIRST_WORD_LIMIT_SEC = 0.15
CAPTION_LIMIT_FRAMES = 2
CAPTION_MIN_MATCHED = 0.90


def _check(cid: str, name: str, passed: bool | None, value: Any, threshold: Any, detail: str = "") -> dict[str, Any]:
    return {"id": cid, "name": name, "passed": passed, "value": value, "threshold": threshold, "detail": detail}


def tc(sec: float) -> str:
    m, s = divmod(max(0.0, sec), 60.0)
    return f"{int(m)}:{s:05.2f}"


def clip_map(tl: Timeline, clips: list[Clip]) -> list[tuple[float, float, float]]:
    """(timeline_start_sec, source_start_sec, duration_sec) for each clip, exact to the timeline's rate."""
    fps = tl.fps
    return [(float(Fraction(c.tl_start) / fps), float(Fraction(c.src_in) / fps), float(Fraction(c.frames) / fps)) for c in clips]


def source_to_timeline(cmap: list[tuple[float, float, float]], t_src: float) -> float | None:
    for tl0, s0, d in cmap:
        if s0 - 1e-6 <= t_src <= s0 + d + 1e-6:
            return tl0 + (t_src - s0)
    return None


def timeline_to_source(cmap: list[tuple[float, float, float]], t_tl: float) -> float | None:
    for tl0, s0, d in cmap:
        if tl0 - 1e-6 <= t_tl < tl0 + d + 1e-6:
            return s0 + (t_tl - tl0)
    return None


def parse_srt(path: str | Path) -> list[dict[str, Any]]:
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    cues = []
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = [ln for ln in block.splitlines() if ln.strip()]
        m = next((re.match(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)", ln) for ln in lines if "-->" in ln), None)
        if not m:
            continue
        g = [int(x) for x in m.groups()]
        start = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000.0
        end = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000.0
        idx = next(i for i, ln in enumerate(lines) if "-->" in ln)
        cues.append({"start": start, "end": end, "text": " ".join(lines[idx + 1:])})
    return cues


def t1_checks(
    tl: Timeline,
    source: SourceInfo,
    words: list[dict[str, Any]],
    pcm: np.ndarray | None,
    *,
    captions_srt: str | Path | None = None,
    planned_frames: tuple[int, int, int] | None = None,
) -> list[dict[str, Any]]:
    """T1 — "cut all the silences" on clip 1. ``planned_frames`` is (frames, fps_num, fps_den) the job planned."""
    out: list[dict[str, Any]] = []
    v1, a1 = tl.primary("video"), tl.primary("audio")
    fps = tl.fps
    frame = float(Fraction(1) / fps)

    # 1. Native timebase and size
    same_rate = fps == source.fps
    out.append(_check("T1.1", "Sequence matches the source's resolution and exact frame rate", same_rate and (tl.width, tl.height) == (source.width, source.height),
                      f"{tl.width}x{tl.height} @ {tl.fps_num}/{tl.fps_den}", f"{source.width}x{source.height} @ {source.fps_num}/{source.fps_den}"))

    if v1 is None or not v1.clips:
        out.append(_check("T1.x", "Timeline has a picture track with clips", False, 0, ">0", "no video clips found"))
        return out
    ref = a1 if (a1 is not None and a1.clips) else v1
    clips = ref.clips
    cmap = clip_map(tl, clips)
    db = window_db(pcm) if pcm is not None and len(pcm) else None
    if db is not None:
        # ASR edges are only accurate to about ±0.2 s; judge pauses and clipping on the words' acoustic edges.
        words = acoustic_words(words, db)
    kept_words = []
    for w in sorted(words, key=lambda x: x["start"]):
        a = source_to_timeline(cmap, w["start"])
        b = source_to_timeline(cmap, w["end"])
        if a is not None and b is not None and b >= a:
            kept_words.append({**w, "tl_start": a, "tl_end": b})

    sound = sound_mask(db)[0] if db is not None else None

    def silent_in(src_a: float, src_b: float) -> float:
        """Longest silent run (s) inside a source span; the whole span when there is no audio."""
        if sound is None or src_b <= src_a:
            return max(0.0, src_b - src_a)
        a, b = int(round(src_a / WINDOW_SEC)), int(round(src_b / WINDOW_SEC))
        run = best = 0
        for v in sound[max(0, a):max(0, b)]:
            run = 0 if v else run + 1
            best = max(best, run)
        return best * WINDOW_SEC

    # 2. First clip starts within 0.15 s of the first kept spoken word (its measured acoustic onset)
    if kept_words:
        lead = kept_words[0]["tl_start"]
        out.append(_check("T1.2", "First clip starts within 0.15 s of the first spoken word", -frame <= lead <= FIRST_WORD_LIMIT_SEC + frame,
                          round(lead, 3), f"0..{FIRST_WORD_LIMIT_SEC}", f"first word '{kept_words[0]['word']}' starts {lead:.3f}s into the edit"))
    else:
        out.append(_check("T1.2", "First clip starts within 0.15 s of the first spoken word", False, None, FIRST_WORD_LIMIT_SEC, "no spoken word survives in the edit"))

    # 3a. No pause longer than 0.35 s between words. A pause is silence: the silent part of each gap between
    # consecutive kept words (and before the first / after the last), measured in the assembled order.
    # Gaps filled with audible non-speech sound (a laugh, an exhale) are listed but are not silence.
    gaps: list[tuple[float, float, str, float]] = []
    if kept_words:
        edges = [(0.0, kept_words[0]["tl_start"], "start")]
        edges += [(p["tl_end"], n["tl_start"], f"after '{p['word']}'") for p, n in zip(kept_words, kept_words[1:])]
        edges.append((kept_words[-1]["tl_end"], tl.sec(ref.end_frame), "end"))
        for g0, g1, label in edges:
            silent = 0.0
            for tl0, s0, d in cmap:  # the gap may span a cut: measure each piece in its own source
                a, b = max(g0, tl0), min(g1, tl0 + d)
                if b > a:
                    silent = max(silent, silent_in(s0 + (a - tl0), s0 + (b - tl0)))
            gaps.append((g0, g1, label, silent))
    long_gaps = sorted([g for g in gaps if g[3] > PAUSE_LIMIT_SEC + frame], key=lambda g: -g[3])
    audible = [g for g in gaps if g[1] - g[0] > PAUSE_LIMIT_SEC + frame and g[3] <= PAUSE_LIMIT_SEC + frame]
    worst = max((g[3] for g in gaps), default=0.0)
    out.append(_check("T1.3", "No pause longer than 0.35 s remains (silence between words)", not long_gaps and bool(kept_words), round(worst, 3), PAUSE_LIMIT_SEC,
                      f"{len(long_gaps)} silent pause(s) over the limit" + ("; longest: " + ", ".join(f"{g[3]:.2f}s at {tc(g[0])} ({g[2]})" for g in long_gaps[:5]) if long_gaps else "")
                      + (f"; {len(audible)} gap(s) over 0.35 s hold audible non-speech sound: " + ", ".join(f"{g[1] - g[0]:.2f}s at {tc(g[0])} ({g[2]})" for g in audible[:5]) if audible else "")))

    # 3b. Acoustic corroboration: longest silent run in the assembled dialogue
    if db is not None:
        _, thr = sound_mask(db)
        silent = ~sound
        assembled = []
        for c in clips:
            a = int(round(float(Fraction(c.src_in) / fps) / WINDOW_SEC))
            b = int(round(float(Fraction(c.src_out + 1) / fps) / WINDOW_SEC))
            assembled.append(silent[max(0, a):max(0, b)])
        mask = np.concatenate(assembled) if assembled else np.zeros(0, dtype=bool)
        run = best = 0
        best_end = 0
        for i, s in enumerate(mask):
            run = run + 1 if s else 0
            if run > best:
                best, best_end = run, i
        longest = best * WINDOW_SEC
        out.append(_check("T1.3b", "No silent stretch longer than 0.35 s in the assembled dialogue (acoustic)", longest <= PAUSE_LIMIT_SEC + frame, round(longest, 3), PAUSE_LIMIT_SEC,
                          f"threshold {thr:.1f} dBFS; longest silent run ends at {tc((best_end + 1) * WINDOW_SEC)}"))

    # 3c. No word is clipped at a cut (a word straddling a clip boundary by more than a frame)
    bounds = []
    for c in clips:
        bounds.append(float(Fraction(c.src_in) / fps))
        bounds.append(float(Fraction(c.src_out + 1) / fps))
    def through_sound(t_src: float) -> bool:
        if sound is None:
            return True
        i = int(round(t_src / WINDOW_SEC))
        k = max(1, int(round(frame / WINDOW_SEC)))
        return bool(sound[max(0, i - k):i + k].any())

    # A word is clipped only when the cut goes through its sound (a cut in silence inside an ASR span is not).
    clipped = [w for w in words if any(w["start"] + frame < b < w["end"] - frame and through_sound(b) for b in bounds)]
    pads = []
    for c in clips:
        s0, s1 = float(Fraction(c.src_in) / fps), float(Fraction(c.src_out + 1) / fps)
        inside = [w for w in words if w["start"] >= s0 - 1e-6 and w["end"] <= s1 + 1e-6]
        if inside:
            pads += [inside[0]["start"] - s0, s1 - inside[-1]["end"]]
    out.append(_check("T1.3c", "No word clipped at a cut", not clipped, len(clipped), 0,
                      ("clipped: " + ", ".join(f"'{w['word']}' @{tc(w['start'])}" for w in clipped[:6]) + "; " if clipped else "") + (f"padding at cuts min {min(pads):.3f}s, median {float(np.median(pads)):.3f}s" if pads else "")))

    # 4. No gaps or black frames between clips on the primary tracks
    gap_items = []
    for t in (v1, a1):
        if t is None:
            continue
        last = t.end_frame
        gap_items += [g for g in t.items if isinstance(g, Gap) and g.tl_start < last]
    ends_equal = a1 is None or v1.end_frame == a1.end_frame
    out.append(_check("T1.4", "No gaps or black frames between clips", not gap_items and ends_equal, len(gap_items), 0,
                      ("; ".join(f"{g.track} gap {g.frames}f at {tc(tl.sec(g.tl_start))}" for g in gap_items[:6]) + "; " if gap_items else "") + ("" if ends_equal else f"V1 ends at {tl.sec(v1.end_frame):.3f}s, A1 at {tl.sec(a1.end_frame):.3f}s")))

    # 5. Picture and dialogue clip lists are identical
    if a1 is not None and a1.clips:
        sig_v = [(c.resource, c.src_in, c.src_out, c.tl_start) for c in v1.clips]
        sig_a = [(c.resource, c.src_in, c.src_out, c.tl_start) for c in a1.clips]
        same = sig_v == sig_a
        out.append(_check("T1.5", "Audio and video clip lists are identical", same, f"V {len(sig_v)} / A {len(sig_a)}", "identical", "" if same else "first difference at clip " + str(next((i for i, (x, y) in enumerate(zip(sig_v, sig_a)) if x != y), min(len(sig_v), len(sig_a))))))
    else:
        out.append(_check("T1.5", "Audio and video clip lists are identical", False, "no audio track", "identical"))

    # 6. Every edit point removes time
    empty_cuts = [(p, n) for p, n in zip(clips, clips[1:]) if p.resource == n.resource and n.src_in <= p.src_out + 1]
    out.append(_check("T1.6", "Every edit point removes time", not empty_cuts, len(empty_cuts), 0,
                      f"{len(clips) - 1} edit point(s); " + (", ".join(f"split at {tc(tl.sec(n.tl_start))}" for p, n in empty_cuts[:6]) if empty_cuts else "all remove time")))

    # 7. Captions line up with the words within ±2 frames
    if captions_srt and Path(captions_srt).is_file():
        cues = parse_srt(captions_srt)
        deltas, unmatched = [], 0
        for cue in cues:
            first = next((normal_word(t) for t in cue["text"].split() if normal_word(t)), "")
            src = timeline_to_source(cmap, cue["start"])
            if not first or src is None:
                unmatched += 1
                continue
            cands = [w for w in words if normal_word(w["word"]) == first and abs(w["start"] - src) <= 1.0]
            if not cands:
                unmatched += 1
                continue
            best_w = min(cands, key=lambda w: abs(w["start"] - src))
            deltas.append(abs(best_w["start"] - src) / frame)
        matched = len(deltas) / max(1, len(cues))
        worst_f = max(deltas, default=0.0)
        ok = bool(cues) and matched >= CAPTION_MIN_MATCHED and worst_f <= CAPTION_LIMIT_FRAMES + 1e-6
        out.append(_check("T1.7", "Captions line up with the words within ±2 frames", ok, round(worst_f, 2), CAPTION_LIMIT_FRAMES,
                          f"{len(cues)} cue(s), {len(deltas)} matched ({matched:.0%}), {unmatched} unmatched"))
    else:
        out.append(_check("T1.7", "Captions line up with the words within ±2 frames", None, None, CAPTION_LIMIT_FRAMES, "no captions in this job"))

    # 8. Planned duration equals the actual timeline duration ± 1 frame
    if planned_frames:
        pf, pn, pd = planned_frames
        planned_sec = float(Fraction(pf) * Fraction(pd, pn))
        actual_sec = tl.sec(ref.end_frame)
        out.append(_check("T1.8", "Planned duration = actual duration ± 1 frame", abs(planned_sec - actual_sec) <= frame + 1e-9, round(actual_sec, 3), round(planned_sec, 3),
                          f"planned {pf} frames at {pn}/{pd}; timeline {ref.end_frame} frames at {tl.fps_num}/{tl.fps_den}"))
    else:
        out.append(_check("T1.8", "Planned duration = actual duration ± 1 frame", None, None, None, "no plan supplied"))
    return out


def planned_frames_from_commands(commands_json: str | Path) -> tuple[int, int, int] | None:
    import json

    data = json.loads(Path(commands_json).read_text(encoding="utf-8"))
    for b in data.get("batches", []):
        for op in b.get("operations", []):
            if op.get("type") == "create_sequence":
                p = op.get("params", {})
                if "total_frames" in p:
                    return int(p["total_frames"]), int(p.get("fps_num", 25)), int(p.get("fps_den", 1))
    return None


def summarise(checks: list[dict[str, Any]]) -> dict[str, Any]:
    applicable = [c for c in checks if c["passed"] is not None]
    return {"passed": all(c["passed"] for c in applicable) and bool(applicable), "applicable": len(applicable), "failed": [c["id"] for c in applicable if not c["passed"]]}


__all__ = ["clip_map", "parse_srt", "planned_frames_from_commands", "source_to_timeline", "summarise", "t1_checks", "tc", "timeline_to_source"]

_ = SAMPLE_RATE  # re-exported constant kept for callers
