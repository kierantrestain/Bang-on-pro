# SPDX-FileCopyrightText: 2026 Bang On Pro Contributors
# SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
"""T10 — export, judged on the delivered files of a job run with export.

* T10.1 the master renders at the source's resolution and exact frame rate, at -14 LUFS (±1), probed and measured;
* T10.2 every 9:16 short keeps the subject framed: the reframer had subject evidence for its pieces, and on frames
  sampled from the rendered short the subject's box centre sits in the middle half of the frame;
* T10.3 the .srt matches the captions on the timeline (same cues, text, and times to the frame);
* T10.4 the OTIO timeline has the same cuts as the Kdenlive project (source range and position of every picture
  clip). Opening it in Premiere or Resolve is not automated here and is reported as such.

Usage (macOS)::

    python -m tests.bangonpro.acceptance.run_t10 --job-dir <job run with --export> --source FX3_20261107_7580.MP4 --out <dir>
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from fractions import Fraction
from pathlib import Path

import numpy as np

from tests.bangonpro.acceptance.checks import parse_srt
from tests.bangonpro.acceptance.measure import probe
from tests.bangonpro.acceptance.run_acceptance import pick_project
from tests.bangonpro.acceptance.timeline_inspect import read_kdenlive

REPO_ROOT = Path(__file__).resolve().parents[3]


def _check(cid: str, name: str, passed: bool | None, value, limit, detail: str = "") -> dict:
    return {"id": cid, "name": name, "passed": passed, "value": value, "threshold": limit, "detail": detail}


def lufs(path: Path) -> float | None:
    res = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-i", str(path), "-af", "ebur128", "-f", "null", "-"], capture_output=True, text=True, timeout=900, check=False)
    m = re.findall(r"I:\s+(-?\d+(?:\.\d+)?) LUFS", res.stderr)
    return float(m[-1]) if m else None


def video_info(path: Path) -> dict:
    res = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,avg_frame_rate,r_frame_rate:format=duration",
                          "-of", "json", str(path)], capture_output=True, text=True, check=True)
    d = json.loads(res.stdout)
    s = d["streams"][0]
    return {"width": s["width"], "height": s["height"], "rate": s.get("r_frame_rate") or s.get("avg_frame_rate"), "duration": float(d["format"]["duration"])}


def subject_centre_x(path: Path, t: float) -> float | None:
    """Horizontal centre (0..1) of the subject box the harness finds on one rendered frame (skin, else none)."""
    from bangonpro.ai_engine.department.media_visual import frame_stats

    res = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{t:.3f}", "-i", str(path), "-frames:v", "1", "-vf", "scale=180:320", "-f", "rawvideo",
                          "-pix_fmt", "rgb24", "-"], capture_output=True, timeout=120, check=False)
    if res.returncode != 0 or len(res.stdout) < 180 * 320 * 3:
        return None
    rgb = np.frombuffer(res.stdout[: 180 * 320 * 3], dtype=np.uint8).reshape(320, 180, 3).astype(np.float32) / 255.0
    box = frame_stats(rgb, None).get("box")
    return None if box is None else (float(box[0]) + float(box[2])) / 2.0


def otio_cuts(path: Path) -> list[tuple[int, int, int]] | None:
    """(source in frame, frames, record start frame) of every clip on the first video track of an OTIO file."""
    import opentimelineio as otio

    tl = otio.adapters.read_from_file(str(path))
    vids = [t for t in tl.tracks if t.kind == otio.schema.TrackKind.Video]
    if not vids:
        return None
    out = []
    pos = 0
    for item in vids[0]:
        dur = round(item.source_range.duration.value) if item.source_range else round(item.duration().value)
        if isinstance(item, otio.schema.Clip):
            out.append((round(item.source_range.start_time.value), dur, pos))
        pos += dur
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--job-dir", required=True)
    ap.add_argument("--source", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    job, src, out = Path(a.job_dir).expanduser(), Path(a.source).expanduser(), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    draft = job / "draft"
    man = json.loads((draft / "delivery_manifest.json").read_text(encoding="utf-8"))
    dels = man.get("deliverables", [])
    info = probe(src)
    checks: list[dict] = []

    master = next((d for d in dels if d.get("kind") == "master"), None)
    if master and Path(master["path"]).is_file():
        vi = video_info(Path(master["path"]))
        lv = lufs(Path(master["path"]))
        same = (vi["width"], vi["height"]) == (info.width, info.height) and Fraction(vi["rate"]) == info.fps
        checks.append(_check("T10.1", "Master at the source's resolution and frame rate, -14 LUFS ±1", same and lv is not None and abs(lv + 14.0) <= 1.0,
                             {"size": f"{vi['width']}x{vi['height']}", "rate": vi["rate"], "lufs": lv, "duration": round(vi["duration"], 3)},
                             f"{info.width}x{info.height} @ {info.fps_num}/{info.fps_den}; -14 ±1", f"first pass {master.get('first_pass_lufs')} LUFS, corrected={master.get('loudness_corrected')}"))
    else:
        checks.append(_check("T10.1", "Master at the source's resolution and frame rate, -14 LUFS ±1", False, None, "rendered master", "no master in the delivery manifest"))

    shorts = [d for d in dels if d.get("kind") == "vertical_clip"]
    rows, ok_all = [], bool(shorts)
    for d in shorts:
        rp = Path(((d.get("render") or {}).get("path")) or "")
        vi = video_info(rp) if rp.is_file() else None
        xs = [subject_centre_x(rp, t) for t in np.linspace(0.5, max(0.6, (vi or {}).get("duration", 1.0) - 0.5), 5)] if vi else []
        xs = [x for x in xs if x is not None]
        uncertain = float(d.get("uncertain_framing_sec") or 0.0) / max(0.1, float(d.get("duration_sec") or 0.1))
        framed = bool(xs) and all(0.25 <= x <= 0.75 for x in xs)
        nine16 = vi is not None and abs(vi["width"] / vi["height"] - 9 / 16) < 0.01
        ok = nine16 and uncertain <= 0.1 and framed and not (d.get("render") or {}).get("issues")
        ok_all = ok_all and ok
        rows.append({"index": d.get("index"), "size": f"{vi['width']}x{vi['height']}" if vi else None, "framing": d.get("framing"), "uncertain_share": round(uncertain, 3),
                     "subject_centres": [round(x, 2) for x in xs], "issues": (d.get("render") or {}).get("issues"), "ok": ok})
    checks.append(_check("T10.2", "Every 9:16 short keeps the subject framed", ok_all, rows, "9:16, subject evidence for >= 90%, subject centre in the middle half on rendered frames"))

    srt = draft / "captions.srt"
    cmds = json.loads((draft / "timeline_commands.json").read_text(encoding="utf-8"))
    fps = None
    caps = []
    for b in cmds.get("batches", []):
        for op in b.get("operations", []):
            if op.get("type") == "add_caption":
                fr = op.get("frame_range") or {}
                fps = Fraction(int(fr.get("fps_num", 25)), int(fr.get("fps_den", 1)))
                caps.append((float(Fraction(int(fr["timeline_start"])) / fps), float(Fraction(int(fr["timeline_start"]) + int(fr["out_frame"]) - int(fr["in_frame"]) + 1) / fps),
                             " ".join(str((op.get("params") or {}).get("text", "")).split())))
    cues = [(c["start"], c["end"], " ".join(c["text"].split())) for c in parse_srt(srt)] if srt.is_file() else []
    frame = float(1 / fps) if fps else 0.04
    mism = [i for i, (x, y) in enumerate(zip(cues, caps, strict=False)) if abs(x[0] - y[0]) > frame + 0.002 or abs(x[1] - y[1]) > frame + 0.002 or x[2] != y[2]]
    checks.append(_check("T10.3", "The .srt matches the captions on the timeline", bool(cues) and len(cues) == len(caps) and not mism, {"srt_cues": len(cues), "timeline_captions": len(caps), "mismatched": len(mism)},
                         "same cues, text and times (±1 frame)", f"first mismatch: srt {cues[mism[0]]} vs timeline {caps[mism[0]]}" if mism else ""))

    proj = pick_project(job)
    tl = read_kdenlive(proj)
    otio_file = next((p for p in sorted(draft.glob("*.otio")) if not p.name.startswith("._")), None)
    k_cuts = [(c.src_in, c.frames, c.tl_start) for c in (tl.primary("video").clips if tl.primary("video") else [])]
    o_cuts = otio_cuts(otio_file) if otio_file else None
    checks.append(_check("T10.4", "OTIO has the same cuts as the Kdenlive project", o_cuts is not None and o_cuts == k_cuts, {"kdenlive_clips": len(k_cuts), "otio_clips": len(o_cuts or [])},
                         "identical (source in, length, position) for every picture clip",
                         ("first difference at clip " + str(next((i for i, (x, y) in enumerate(zip(k_cuts, o_cuts, strict=False)) if x != y), min(len(k_cuts), len(o_cuts))))) if o_cuts and o_cuts != k_cuts else
                         "opening the file in Premiere or Resolve is not automated here"))

    git = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=str(REPO_ROOT), check=False).stdout.strip()
    result = {"title": "T10 — export", "job": job.name, "commit": git, "checks": checks, "passed": all(c["passed"] for c in checks)}
    (out / "result.json").write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    md = [f"# {result['title']}", "", f"- **job:** {job.name}; **commit:** {git}; **gate:** {'PASS' if result['passed'] else 'FAIL'}", "",
          "| Check | Result | Measured | Limit | Detail |", "|---|---|---|---|---|"]
    for c in checks:
        md.append(f"| {c['id']} {c['name']} | {'PASS' if c['passed'] else 'FAIL'} | {json.dumps(c['value'], default=str)[:300]} | {c['threshold']} | {str(c['detail'])[:200]} |")
    (out / "result.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
