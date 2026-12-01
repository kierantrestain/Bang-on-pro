# SPDX-FileCopyrightText: 2026 Bang On Pro Contributors
# SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
"""T2 — the Appendix A brief on clip 1, judged on the emitted project and a render of it.

Judged independently of the job's own report: the project file the department wrote, the harness's own
transcription (``independent_words``), and a melt render of the draft (loudness, colour). The three editorial
judgements in T2 (a strong opening, a coherent order, a strong ending) cannot be measured; they are reported
with the programme's first and last sentences for a person to judge, and never counted as passed.

Usage (macOS)::

    python -m tests.bangonpro.acceptance.run_t2 --job-dir <job> --source FX3_20261107_7580.MP4 \\
        --model-dir ~/Library/Caches/BangOnPro/models --brief appendix_a.txt --out docs/evidence/v1.8/phase2/T2/run
"""

from __future__ import annotations

import argparse
import itertools
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import defusedxml.ElementTree as ET
import numpy as np

from tests.bangonpro.acceptance.checks import clip_map
from tests.bangonpro.acceptance.measure import (
    acoustic_words,
    decode_audio,
    independent_words,
    normal_word,
    window_db,
)
from tests.bangonpro.acceptance.run_acceptance import pick_project
from tests.bangonpro.acceptance.run_t3 import programme_words
from tests.bangonpro.acceptance.timeline_inspect import read_kdenlive

REPO_ROOT = Path(__file__).resolve().parents[3]
TARGET_LUFS, LUFS_TOL = -14.0, 1.0


def _check(cid: str, name: str, passed: bool | None, value, limit, detail: str = "") -> dict:
    return {"id": cid, "name": name, "passed": passed, "value": value, "threshold": limit, "detail": detail}


def graphics(project: Path, fps: float, frame_w: int) -> list[dict]:
    """Every title clip on a track: kind (from its name), text, start/end seconds, animated?"""
    root = ET.parse(project).getroot()
    prods = {}
    for p in root.iter("producer"):
        props = {x.get("name"): (x.text or "") for x in p.findall("property")}
        if props.get("mlt_service") == "kdenlivetitle":
            try:
                title_xml = ET.fromstring(props.get("xmldata", "") or "<kdenlivetitle/>")
                text = " ".join((c.text or "") for c in title_xml.iter("content"))
            except ET.ParseError:
                text = ""
            prods[p.get("id")] = {"name": props.get("kdenlive:clipname", ""), "text": " ".join(text.split())}
    out = []
    for pl in root.iter("playlist"):
        if pl.get("id") == "main_bin":  # the project bin lists every clip; it is not a track
            continue
        pos = 0
        for item in pl:
            if item.tag == "blank":
                pos += int(item.get("length", 0))
                continue
            if item.tag != "entry":
                continue
            n = int(item.get("out", 0)) - int(item.get("in", 0)) + 1
            if item.get("producer") in prods:
                pr = prods[item.get("producer")]
                animated = any(re.search(r"\d+[~|]?=.*;", (x.text or "")) for f in item.iter("filter") for x in f.findall("property"))
                name = pr["name"].lower()
                kind = "title" if name.startswith("title") else "heading" if name.startswith("topic") else "lower_third" if name.startswith("lower third") else "callout"
                out.append({"kind": kind, "name": pr["name"], "text": pr["text"], "start": pos / fps, "end": (pos + n) / fps, "animated": animated})
            pos += n
    return sorted(out, key=lambda g: g["start"])


def picture_scales(project: Path, tl, fps: float) -> list[tuple[float, float, float]]:
    """(start, end, scale) of each V1 picture clip; scale > 1 is a punch-in (keyframed Transform rectangle)."""
    root = ET.parse(project).getroot()
    v1 = tl.primary("video")
    out = []
    for pl in root.iter("playlist"):
        if v1 is None or pl.get("id") != v1.playlist_id:
            continue
        pos = 0
        for item in pl:
            if item.tag == "blank":
                pos += int(item.get("length", 0))
                continue
            if item.tag != "entry":
                continue
            n = int(item.get("out", 0)) - int(item.get("in", 0)) + 1
            scale = 1.0
            for f in item.iter("filter"):
                for x in f.findall("property"):
                    for m in re.finditer(r"(-?\d+)[~|]?=([-\d.%\s]+)", x.text or ""):
                        nums = re.findall(r"-?\d+(?:\.\d+)?%?", m.group(2))
                        if len(nums) >= 4:
                            w = nums[2]
                            scale = max(scale, float(w.rstrip("%")) / 100.0 if w.endswith("%") else float(w) / tl.width)
            out.append((pos / fps, (pos + n) / fps, round(scale, 3)))
            pos += n
    return out


def _melt(project: Path, out: Path, *extra: str) -> Path | None:
    if not shutil.which("melt"):
        return None
    env = dict(os.environ, SDL_AUDIODRIVER="dummy", QT_QPA_PLATFORM="offscreen")
    res = subprocess.run(["melt", str(project), *extra[:2], "-consumer", f"avformat:{out}", *extra[2:], "real_time=-1"], env=env, capture_output=True, text=True,
                         timeout=3600, check=False)
    return out if res.returncode == 0 and out.is_file() and out.stat().st_size > 1000 else None


def render_audio(project: Path, out: Path) -> Path | None:
    """The draft's sound through MLT's own chain (what the app plays), without decoding the 4K picture: a full
    4K render was killed by the system (out of memory) on a 16 GB Mac half way through."""
    return _melt(project, out, "", "", "video_off=1", "acodec=pcm_s16le", "ar=48000")


def render_frame(project: Path, frame: int, out: Path) -> Path | None:
    """One frame of the draft (picture, effects and grade as the app renders them)."""
    return _melt(project, out, f"in={frame}", f"out={frame}", "vcodec=libx264", "preset=ultrafast", "crf=18", "an=1", "s=1280x720", "pix_fmt=yuv420p")


def lufs(path: Path) -> float | None:
    res = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-i", str(path), "-af", "ebur128", "-f", "null", "-"], capture_output=True, text=True, timeout=600, check=False)
    m = re.findall(r"I:\s+(-?\d+(?:\.\d+)?) LUFS", res.stderr)
    return float(m[-1]) if m else None


def frame_stats(path: Path, t: float) -> tuple[float, float] | None:
    """Mean luma (0-255) and mean saturation (0-1) of one frame."""
    res = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{t:.3f}", "-i", str(path), "-frames:v", "1", "-vf", "scale=320:-2", "-f", "rawvideo",
                          "-pix_fmt", "rgb24", "-"], capture_output=True, timeout=120, check=False)
    if res.returncode != 0 or not res.stdout:
        return None
    a = np.frombuffer(res.stdout, dtype=np.uint8).astype(np.float32)
    a = a[: (a.size // 3) * 3].reshape(-1, 3) / 255.0
    mx, mn = a.max(1), a.min(1)
    sat = np.where(mx > 1e-6, (mx - mn) / np.maximum(mx, 1e-6), 0.0)
    luma = 0.2126 * a[:, 0] + 0.7152 * a[:, 1] + 0.0722 * a[:, 2]
    return float(luma.mean() * 255.0), float(sat.mean())


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--job-dir", required=True)
    ap.add_argument("--source", required=True)
    ap.add_argument("--model-dir", required=True)
    ap.add_argument("--brief", required=True, help="the Appendix A brief, word for word")
    ap.add_argument("--asr-model", default="faster-whisper-small")
    ap.add_argument("--cache-dir", default=None)
    ap.add_argument("--out", required=True)
    ap.add_argument("--no-render", action="store_true")
    a = ap.parse_args(argv)

    job, src, out = Path(a.job_dir).expanduser(), Path(a.source).expanduser(), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    proj = pick_project(job)
    tl = read_kdenlive(proj)
    fps = float(tl.fps)
    raw = independent_words(src, Path(a.model_dir).expanduser(), a.asr_model, cache_dir=Path(a.cache_dir).expanduser() if a.cache_dir else out / "cache")
    pcm = decode_audio(src)
    words = acoustic_words(raw, window_db(pcm))
    pw = programme_words(tl, words)
    spoken = " ".join(normal_word(w["word"]) for w in words)
    spoken_numbers = " ".join(w["word"] for w in words).replace(" .", ".").replace(",", "")
    gfx = graphics(proj, fps, tl.width)
    checks: list[dict] = []

    title = [g for g in gfx if g["kind"] == "title" and g["start"] < 5.0]
    checks.append(_check("T2.3", "An animated title card", bool(title) and all(g["animated"] for g in title), [g["text"][:40] for g in title], "title at the start, animated",
                         "; ".join(f"'{g['text'][:40]}' {g['start']:.1f}-{g['end']:.1f}s animated={g['animated']}" for g in title)))
    heads = [g for g in gfx if g["kind"] == "heading"]
    checks.append(_check("T2.4", "At least 2 topic headings", len(heads) >= 2, len(heads), ">= 2", "; ".join(f"'{g['text'][:30]}' {g['start']:.1f}s" for g in heads)))
    calls = [g for g in gfx if g["kind"] == "callout"]
    unspoken = []
    for g in calls:
        body = re.sub(r"(?m)(?:^|\s)\d{1,2}[.)](?=\s)", " ", g["text"])
        for num in re.findall(r"\d+(?:\.\d+)?", body):
            if num not in spoken_numbers:
                unspoken.append(f"'{g['text'][:40]}': {num}")
        content = [normal_word(t) for t in body.split() if len(normal_word(t)) > 3 and not normal_word(t).isdigit()]
        if content and sum(1 for t in content if t in spoken) / len(content) < 0.5:
            unspoken.append(f"'{g['text'][:40]}': words not said")
    checks.append(_check("T2.5", "Callouts only for facts actually spoken", bool(calls) and not unspoken, {"callouts": len(calls), "not_spoken": len(unspoken)}, ">= 1, all spoken",
                         "; ".join(unspoken) or "; ".join(f"'{g['text'][:30]}'" for g in calls)))
    # Jump cuts: consecutive dialogue clips from the same source with time removed between them
    a1 = tl.primary("audio")
    cmap = clip_map(tl, a1.clips) if a1 else []
    jumps = [round(t1, 2) for (t0, s0, d0), (t1, s1, _d1) in itertools.pairwise(cmap) if s1 - (s0 + d0) > 1.5 / fps]
    scales = picture_scales(proj, tl, fps)
    covered = [j for j in jumps if any(abs(sc[0] - j) < 0.05 and sc[2] > 1.02 for sc in scales) or any(abs(sc[1] - j) < 0.05 and sc[2] > 1.02 for sc in scales)]
    # Punch-ins: runs of scaled picture clips (a punch-in split across clips counts once)
    punch_ins: list[list[float]] = []
    for st_, en_, sc_ in scales:
        if sc_ <= 1.02:
            continue
        if punch_ins and abs(punch_ins[-1][1] - st_) < 1.5 / fps:
            punch_ins[-1][1] = en_
        else:
            punch_ins.append([st_, en_])
    # The spec's "punch-ins covering at least 2 jump cuts", as the owner decided on 1 December 2026 for clips whose edit
    # has fewer than two jump cuts (FX3 with natural pauses has one): every jump cut covered, and at least 2 punch-ins.
    checks.append(_check("T2.6", "Punch-ins cover every jump cut (at least 2 punch-ins)", len(covered) == len(jumps) and len(punch_ins) >= 2,
                         {"jump_cuts": len(jumps), "covered": len(covered), "punch_ins": len(punch_ins)}, "all jump cuts covered; >= 2 punch-ins",
                         "jump cuts covered at " + (", ".join(f"{c:.2f}s" for c in covered[:8]) or "none") + "; punch-ins at "
                         + (", ".join(f"{a:.2f}-{b:.2f}s" for a, b in punch_ins[:8]) or "none")))
    srt = job / "draft" / "captions.srt"
    cues = len(re.findall(r"-->", srt.read_text(encoding="utf-8", errors="replace"))) if srt.is_file() else 0
    checks.append(_check("T2.7", "Captions", cues >= 5, cues, ">= 5 cues", srt.name if srt.is_file() else "no captions.srt"))

    audio = None if a.no_render else render_audio(proj, out / "t2_audio.wav")
    lv = lufs(audio) if audio else None
    checks.append(_check("T2.8", "Cleaned audio at -14 LUFS ±1 (rendered draft)", None if lv is None else abs(lv - TARGET_LUFS) <= LUFS_TOL, lv, f"{TARGET_LUFS} ±{LUFS_TOL}",
                         "measured on the draft's sound rendered by melt (the app's own audio chain)" if lv is not None else "not rendered"))
    colour = []
    if not a.no_render and pw:
        for k, t in enumerate((pw[len(pw) // 4]["tl_start"], pw[len(pw) // 2]["tl_start"], pw[3 * len(pw) // 4]["tl_start"])):
            src_t = next((s0 + (t - t0) for t0, s0, d in cmap if t0 <= t < t0 + d), None)
            frame = render_frame(proj, round(t * fps), out / f"t2_frame_{k}.mp4")
            r, s = (frame_stats(frame, 0.0) if frame else None), (frame_stats(src, src_t) if src_t is not None else None)
            if r and s:
                colour.append({"t": round(t, 2), "luma": [round(s[0], 1), round(r[0], 1)], "saturation": [round(s[1], 3), round(r[1], 3)]})
    natural = bool(colour) and all(abs(c["luma"][1] - c["luma"][0]) <= 0.25 * max(30.0, c["luma"][0]) + 20 and 0.75 <= (c["saturation"][1] + 1e-3) / (c["saturation"][0] + 1e-3) <= 1.35 for c in colour)
    checks.append(_check("T2.9", "Natural colour (corrected, not pushed)", natural if colour else None, colour, "luma within ±25% (+20), saturation x0.75-1.35 of the source",
                         "source frame vs rendered frame at the same moment"))

    from bangonpro.ai_engine.department.coverage_ledger import instructions

    brief = Path(a.brief).read_text(encoding="utf-8")
    items, heads_ctx = instructions(brief)
    doc = json.loads((job / "job.json").read_text(encoding="utf-8"))
    ledger = (doc.get("brief_coverage") or {}).get("ledger") or []
    texts = [r["text"] for r in ledger]
    missing = [i for i in items if i not in texts]
    no_reason = [r["text"] for r in ledger if (r["status"] == "done" and not r.get("evidence")) or (r["status"] != "done" and not r.get("reason"))]
    claims = {"title_card": bool(title), "topic_cards": len(heads) >= 2, "callouts": bool(calls) and not unspoken, "punch_ins": len(covered) >= 1}
    false_done = [r["text"] for r in ledger if r["status"] == "done" and any(not claims.get(c, True) for c in r.get("capabilities") or [])]
    headings_listed = [h for h in heads_ctx if h in texts]
    checks.append(_check("T2.11", "Coverage report: every instruction, done-with-evidence or not-done-with-reason, verifiable on the timeline",
                         not missing and not no_reason and not false_done and not headings_listed,
                         {"instructions": len(items), "listed": len(ledger), "done": sum(r["status"] == "done" for r in ledger), "not_done": sum(r["status"] == "not_done" for r in ledger),
                          "for_the_editor": sum(r["status"] == "unchecked" for r in ledger)},
                         "all listed, none claimed without the timeline showing it",
                         "; ".join([f"missing: {m[:40]}" for m in missing[:3]] + [f"no evidence/reason: {m[:40]}" for m in no_reason[:3]]
                                   + [f"claimed but not on the timeline: {m[:40]}" for m in false_done[:3]] + [f"heading listed: {h}" for h in headings_listed[:3]])))
    first = " ".join(w["word"] for w in pw[:18])
    last = " ".join(w["word"] for w in pw[-18:])
    for cid, name, detail in (("T2.1", "An opening on a strong statement", f"opens: “{first}…”"), ("T2.2", "A coherent order", f"{len(pw)} words in {tl.sec(tl.duration_frames):.1f}s"),
                              ("T2.10", "An ending on a strong thought", f"ends: “…{last}”")):
        checks.append(_check(cid, name, None, None, "editorial judgement", detail))
    checks.sort(key=lambda c: float(c["id"].split(".")[1]))
    measured = [c for c in checks if c["passed"] is not None]
    result = {"title": "T2 — the Appendix A brief on clip 1", "job": job.name, "project": proj.name, "duration_sec": round(tl.sec(tl.duration_frames), 3),
              "commit": subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=str(REPO_ROOT), check=False).stdout.strip(),
              "director_pass": {k: (doc.get("director_pass") or {}).get(k) for k in ("status", "edits", "reasoner")}, "graphics": gfx, "checks": checks,
              "measured_passed": all(c["passed"] for c in measured), "for_a_person": [c["id"] for c in checks if c["passed"] is None]}
    (out / "result.json").write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    md = [f"# {result['title']}", "", f"- **job:** {job.name}; **project:** {proj.name}; **length:** {result['duration_sec']} s; **commit:** {result['commit']}",
          f"- **Director pass:** {result['director_pass']}",
          (f"- **measured checks:** {'PASS' if result['measured_passed'] else 'FAIL'} ({sum(1 for c in measured if c['passed'])}/{len(measured)}); "
           f"**for a person to judge:** {', '.join(result['for_a_person'])}"), "", "| Check | Result | Measured | Limit | Detail |", "|---|---|---|---|---|"]
    for c in checks:
        res = "judge" if c["passed"] is None else ("PASS" if c["passed"] else "FAIL")
        md.append(f"| {c['id']} {c['name']} | {res} | {json.dumps(c['value'], default=str)[:80]} | {c['threshold']} | {str(c['detail'])[:160]} |")
    (out / "result.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))
    return 0 if result["measured_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
