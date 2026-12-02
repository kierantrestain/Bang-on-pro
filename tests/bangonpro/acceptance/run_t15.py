# SPDX-FileCopyrightText: 2026 Bang On Pro Contributors
# SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
"""T15 — reference-style editing, judged like for like.

The same footage is edited twice with the same brief: once with the default profile and once with the style the
product learned from a professionally edited reference (``department style analyze``). Each draft is rendered to a
small proxy through MLT (what the app plays) and measured with the very analyser that measured the reference, so the
three sets of numbers are comparable. For every style dimension the styled edit must be at least as close to the
reference as the default edit (a small tolerance absorbs measurement noise), and most of the dimensions where the
default edit differs from the reference must move towards it.

Dimensions: cuts per minute, median shot length, dissolve share, burned-in captions, full-screen graphics share,
brightness, saturation, warmth, loudness, median pause, punch-in style.

Usage (macOS)::

    python -m tests.bangonpro.acceptance.run_t15 --reference kallaway_ref.mp4 --base-job <job> --styled-job <job> \\
        --cache-dir <dir> --out <dir>
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
from pathlib import Path

from tests.bangonpro.acceptance.run_acceptance import pick_project

REPO_ROOT = Path(__file__).resolve().parents[3]

# (name, path in the observations, kind, tolerance): "abs" distance, "rel" = |log ratio|, "bool" = 0/1
DIMENSIONS: list[tuple[str, tuple[str, str], str, float]] = [
    ("Cuts per minute", ("pacing", "cuts_per_minute"), "rel", 0.15),
    ("Median shot (s)", ("pacing", "median_shot_sec"), "rel", 0.15),
    ("Dissolve share", ("transitions", "dissolve_ratio"), "abs", 0.05),
    ("Burned-in captions", ("captions", "detected"), "bool", 0.0),
    ("Full-screen graphics share", ("graphics", "fullscreen_share"), "abs", 0.03),
    ("Brightness (median luma)", ("colour", "median_luma"), "abs", 0.02),
    ("Saturation", ("colour", "mean_saturation"), "abs", 0.02),
    ("Warmth (R-B balance)", ("colour", "warmth_rb"), "abs", 0.03),
    ("Loudness (LUFS)", ("audio", "integrated_lufs"), "abs", 0.5),
    ("Median pause (s)", ("audio", "median_pause_sec"), "abs", 0.05),
    ("Punch-in style", ("camera_framing", "dynamic_zoom_style"), "bool", 0.0),
]


def _value(obs: dict, path: tuple[str, str]):
    return (obs.get(path[0]) or {}).get(path[1])


def _dist(kind: str, a, b) -> float | None:
    if a is None or b is None:
        return None
    if kind == "bool":
        return 0.0 if bool(a) == bool(b) else 1.0
    if kind == "rel":
        return abs(math.log(max(float(a), 1e-3) / max(float(b), 1e-3)))
    return abs(float(a) - float(b))


def render_proxy(project: Path, out: Path, chunk_frames: int = 900) -> Path | None:
    """The draft through MLT with its sound (picture, graphics, grade and mix as the app renders them), shrunk to
    640x360 by ffmpeg afterwards.

    Rendered in pieces at the project's own size and joined: a 4K draft in one melt run was killed half way on a Mac
    with little free disk for swap, and asking melt for an output size stalled it on the FX3 draft (see the tracker)."""
    from tests.bangonpro.acceptance.timeline_inspect import read_kdenlive

    tl = read_kdenlive(project)
    total = tl.duration_frames
    if out.is_file() and out.stat().st_mtime > project.stat().st_mtime:
        got = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out)], capture_output=True, text=True, check=False).stdout.strip()
        if got and abs(float(got) - tl.sec(total)) < 0.5:
            return out  # already rendered, whole, from this version of the draft
    if not shutil.which("melt"):
        return None
    env = dict(os.environ, SDL_AUDIODRIVER="dummy", QT_QPA_PLATFORM="offscreen")
    parts = []
    for k, start in enumerate(range(0, total, chunk_frames)):
        part = out.with_name(f"{out.stem}_part{k:03d}.mov")
        # at the project's own size: asking MLT for any output size (even 3840x2160) stalled it on this draft
        res = subprocess.run(["melt", str(project), f"in={start}", f"out={min(total, start + chunk_frames) - 1}", "-consumer", f"avformat:{part}",
                              "vcodec=libx264", "preset=ultrafast", "crf=26", "acodec=pcm_s16le", "pix_fmt=yuv420p"],
                             env=env, capture_output=True, text=True, timeout=3600, check=False)
        if res.returncode != 0 or not part.is_file():
            print(f"render failed at frame {start}: {res.stderr[-300:]}")
            return None
        parts.append(part)
    # the sound in one continuous pass: MLT's loudness normaliser adapts over seconds and would restart cold at each
    # piece, reading a piecewise render ~0.5 dB quiet
    sound = out.with_name(f"{out.stem}_sound.wav")
    res = subprocess.run(["melt", str(project), "-consumer", f"avformat:{sound}", "video_off=1", "acodec=pcm_s16le", "ar=48000", "ac=2"],
                         env=env, capture_output=True, text=True, timeout=3600, check=False)
    if res.returncode != 0 or not sound.is_file():
        print(f"sound render failed: {res.stderr[-300:]}")
        return None
    listing = out.with_suffix(".txt")
    listing.write_text("".join(f"file '{p.name}'\n" for p in parts), encoding="utf-8")
    res = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-i", str(sound), "-map", "0:v", "-map", "1:a",
                          "-vf", "scale=640:360:flags=area", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "256k",
                          "-shortest", str(out)], capture_output=True, text=True, timeout=1800, check=False)
    for p in [*parts, sound]:
        p.unlink(missing_ok=True)
    listing.unlink(missing_ok=True)
    return out if res.returncode == 0 and out.is_file() and out.stat().st_size > 10000 else None


def observe(video: Path, cache_dir: Path) -> dict:
    from bangonpro.ai_engine.department.cache import AnalysisCache
    from bangonpro.ai_engine.department.reference_style import analyse_reference_video

    return analyse_reference_video(video, cache=AnalysisCache(root=cache_dir))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--reference", required=True)
    ap.add_argument("--base-job", required=True)
    ap.add_argument("--styled-job", required=True)
    ap.add_argument("--cache-dir", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    cache = Path(a.cache_dir).expanduser()
    ref = observe(Path(a.reference).expanduser(), cache)
    obs, renders = {}, {}
    for label, job in (("default", Path(a.base_job).expanduser()), ("styled", Path(a.styled_job).expanduser())):
        proxy = render_proxy(pick_project(job), cache / f"{job.name}_proxy.mp4")
        if proxy is None:
            print(f"{label}: the draft could not be rendered")
            return 2
        renders[label] = job.name
        obs[label] = observe(proxy, cache)

    rows, closer, needed, worse = [], 0, 0, []
    for name, path, kind, tol in DIMENSIONS:
        r, b, s = _value(ref, path), _value(obs["default"], path), _value(obs["styled"], path)
        db, ds = _dist(kind, b, r), _dist(kind, s, r)
        row = {"dimension": name, "reference": r, "default": b, "styled": s, "default_distance": None if db is None else round(db, 4),
               "styled_distance": None if ds is None else round(ds, 4), "tolerance": tol}
        if db is None or ds is None:
            row["verdict"] = "not measured"
        elif ds > db + tol:
            row["verdict"] = "further from the reference"
            worse.append(name)
        elif db > tol and ds < db - tol / 2:
            row["verdict"] = "closer to the reference"
        elif db <= tol and ds <= tol:
            row["verdict"] = "matches (both)"
        else:
            row["verdict"] = "no closer" if db > tol else "matches (both)"
        if db is not None and db > tol:
            needed += 1
            closer += row["verdict"] == "closer to the reference"
        rows.append(row)
    passed = not worse and needed > 0 and closer * 2 > needed
    git = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=str(REPO_ROOT), check=False).stdout.strip()
    result = {"title": "T15 — reference-style editing", "reference": Path(a.reference).name, "jobs": renders, "commit": git,
              "summary": {"dimensions_where_default_differs": needed, "moved_closer": closer, "moved_further": worse},
              "dimensions": rows, "passed": passed,
              "reference_observations": {k: ref.get(k) for k in ("pacing", "transitions", "captions", "graphics", "colour", "audio", "camera_framing")}}
    (out / "result.json").write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    md = [f"# {result['title']}", "", f"- **reference:** {result['reference']}; **jobs:** default `{renders['default']}`, styled `{renders['styled']}`; **commit:** {git}",
          (f"- **gate:** {'PASS' if passed else 'FAIL'}: {closer} of {needed} dimensions where the default edit differs from the reference moved closer; "
           f"{'none' if not worse else ', '.join(worse)} moved further away"), "",
          "| Dimension | Reference | Default edit | Styled edit | Verdict |", "|---|---|---|---|---|"]
    md += [f"| {r['dimension']} | {r['reference']} | {r['default']} | {r['styled']} | {r['verdict']} |" for r in rows]
    (out / "result.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
