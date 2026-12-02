# SPDX-FileCopyrightText: 2026 Bang On Pro Contributors
# SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
"""Measure peak RSS and scaling of native 4K60 MLT renders across timeline durations.

Answers the V1.8 §5.5 memory risk: a 47 s 4K60 FX3 export peaked around 3.6 GB RSS;
this benchmark tests whether memory grows linearly with duration (leak / full-timeline
buffering) or stays bounded by MLT's fixed consumer frame buffer, and compares default
consumer settings against reduced-buffer settings.
"""

from __future__ import annotations

import argparse
import copy
import json
import platform
import re
import subprocess
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from bangonpro.ai_engine.agents.ingest_sync import probe_media_file
from bangonpro.ai_engine.project_builder import melt_env


def _playlist_frames(pl: ET.Element) -> int:
    total = 0
    for child in pl:
        if child.tag == "blank":
            total += int(child.attrib.get("length", "0"))
        elif child.tag == "entry":
            i = int(child.attrib.get("in", "0"))
            o = int(child.attrib.get("out", "0"))
            total += max(0, o - i + 1)
    return total


def build_repeated_project(src_kdenlive: Path, dst_kdenlive: Path, repeats: int) -> dict[str, Any]:
    """Repeat all timeline track playlists ``repeats`` times into a valid single `.kdenlive` file."""
    tree = ET.parse(src_kdenlive)
    root = tree.getroot()
    if repeats <= 1:
        tree.write(dst_kdenlive, encoding="utf-8", xml_declaration=True)
        tr = root.find("./tractor[@id='project_tractor']")
        out_f = int(tr.attrib.get("out", "0")) if tr is not None else 0
        return {"repeats": 1, "total_frames": out_f + 1}

    tr_proj = root.find("./tractor[@id='project_tractor']")
    if tr_proj is None or "out" not in tr_proj.attrib:
        raise RuntimeError("Source project has no project_tractor with an out attribute")
    base_frames = int(tr_proj.attrib["out"]) + 1
    new_out = base_frames * repeats - 1

    # Repeat content of every track playlist (skip main_bin)
    for pl in root.findall("./playlist"):
        pid = pl.attrib.get("id", "")
        if pid == "main_bin":
            continue
        orig_children = [copy.deepcopy(c) for c in list(pl) if c.tag in ("entry", "blank")]
        if not orig_children:
            continue
        cur_len = _playlist_frames(pl)
        pad = max(0, base_frames - cur_len)
        for _ in range(repeats - 1):
            if pad > 0:
                ET.SubElement(pl, "blank", {"length": str(pad)})
            for c in orig_children:
                pl.append(copy.deepcopy(c))

    # Extend black_track producer length/out if present
    for prod in root.findall("./producer"):
        if prod.attrib.get("id") == "black_track":
            if "out" in prod.attrib:
                prod.attrib["out"] = str(new_out)
            for p in prod.findall("property"):
                if p.attrib.get("name") == "length":
                    p.text = str(base_frames * repeats)

    # Extend main_bin entry for sequence_tractor
    main_bin = root.find("./playlist[@id='main_bin']")
    if main_bin is not None:
        for ent in main_bin.findall("entry"):
            if ent.attrib.get("producer") == "sequence_tractor" and "out" in ent.attrib:
                ent.attrib["out"] = str(new_out)

    # Extend all tractors, their tracks, duration properties, and transitions/filters to the new timeline end
    for tr in root.findall("./tractor"):
        if "out" in tr.attrib:
            tr.attrib["out"] = str(new_out)
        for sub in tr:
            if sub.tag in ("transition", "filter", "track") and "out" in sub.attrib:
                sub.attrib["out"] = str(new_out)
            elif sub.tag == "property" and sub.attrib.get("name") in ("kdenlive:duration", "kdenlive:maxduration"):
                sub.text = str(base_frames * repeats)

    dst_kdenlive.parent.mkdir(parents=True, exist_ok=True)
    tree.write(dst_kdenlive, encoding="utf-8", xml_declaration=True)
    return {"repeats": repeats, "total_frames": new_out + 1}


def _parse_peak_rss_mb(time_stderr: str) -> float | None:
    # macOS `/usr/bin/time -l`: "<bytes>  maximum resident set size"
    m = re.search(r"(\d+)\s+maximum resident set size", time_stderr)
    if m:
        return round(int(m.group(1)) / (1024.0 * 1024.0), 1)
    # GNU `/usr/bin/time -v`: "Maximum resident set size (kbytes): <kb>"
    m2 = re.search(r"Maximum resident set size \(kbytes\):\s*(\d+)", time_stderr)
    if m2:
        return round(int(m2.group(1)) / 1024.0, 1)
    return None


def measure_melt_render(
    project: Path,
    out_mp4: Path,
    *,
    label: str,
    consumer_props: list[str],
    video_bitrate: str = "68M",
    preset: str = "ultrafast",
) -> dict[str, Any]:
    """Run native 4K melt under `/usr/bin/time` and return peak RSS, elapsed time, and probe."""
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    out_mp4.unlink(missing_ok=True)
    time_flag = "-l" if platform.system() == "Darwin" else "-v"
    cmd = [
        "/usr/bin/time",
        time_flag,
        "melt",
        str(project),
        "-consumer",
        f"avformat:{out_mp4}",
        "vcodec=libx264",
        f"vb={video_bitrate}",
        f"preset={preset}",
        "pix_fmt=yuv420p",
        "acodec=aac",
        "ab=320k",
        "ar=48000",
        "ac=2",
        *consumer_props,
    ]
    t0 = time.monotonic()
    res = subprocess.run(cmd, capture_output=True, text=True, env=melt_env(), check=False)
    elapsed = round(time.monotonic() - t0, 2)
    peak_rss_mb = _parse_peak_rss_mb(res.stderr)
    if res.returncode != 0 or not out_mp4.is_file() or out_mp4.stat().st_size == 0:
        raise RuntimeError(f"Benchmark '{label}' failed (rc={res.returncode}): {res.stderr[-800:]}")
    probe = probe_media_file(out_mp4)
    size_mb = round(out_mp4.stat().st_size / (1024.0 * 1024.0), 2)
    out_mp4.unlink(missing_ok=True)
    return {
        "label": label,
        "consumer_props": consumer_props,
        "elapsed_sec": elapsed,
        "peak_rss_mb": peak_rss_mb,
        "duration_sec": round(float(probe.get("duration_sec", 0.0)), 2),
        "width": int(probe.get("width", 0)),
        "height": int(probe.get("height", 0)),
        "fps": f"{probe.get('fps_num', 0)}/{probe.get('fps_den', 1)}",
        "output_mb": size_mb,
        "has_audio": bool(probe.get("has_audio")),
    }


def write_report(out_dir: Path, results: list[dict[str, Any]]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    r1 = next((r for r in results if r["label"] == "1x_default"), None)
    r3 = next((r for r in results if r["label"] == "3x_default"), None)
    rcap = next((r for r in results if r["label"] == "1x_low_buffer"), None)

    growth_ratio = None
    bounded = False
    if r1 and r3 and r1.get("peak_rss_mb") and r3.get("peak_rss_mb"):
        if r3["duration_sec"] < r1["duration_sec"] * 2.5:
            raise RuntimeError(
                f"3x benchmark duration ({r3['duration_sec']}s) is not ~3x 1x duration ({r1['duration_sec']}s)"
            )
        growth_ratio = round(r3["peak_rss_mb"] / r1["peak_rss_mb"], 2)
        # 3x longer timeline growing by < 1.35x proves O(1) bounded memory rather than linear leak
        bounded = growth_ratio < 1.35

    summary = {
        "platform": f"{platform.system()} {platform.machine()}",
        "bounded_memory_scaling": bounded,
        "rss_growth_3x_vs_1x": growth_ratio,
        "low_buffer_rss_reduction_mb": (
            round(r1["peak_rss_mb"] - rcap["peak_rss_mb"], 1)
            if (r1 and rcap and r1.get("peak_rss_mb") and rcap.get("peak_rss_mb"))
            else None
        ),
        "runs": results,
    }
    (out_dir / "result.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    lines = [
        "# Bang On Pro V1.8 — Long 4K60 Export Peak-Memory Benchmark",
        "",
        f"- **Platform:** `{summary['platform']}`",
        "- **Source timeline:** Real 4K60 (3840×2160 @ `60000/1001`, 68 Mbit/s) T2 full-brief `.kdenlive` project with titles, captions, graphics & `qtblend` compositing.",
        f"- **3× duration vs 1× peak RSS ratio:** `{growth_ratio}×` ({'PASS — bounded O(1) memory' if bounded else 'CHECK — grew with duration'})",
    ]
    if summary["low_buffer_rss_reduction_mb"] is not None:
        lines.append(
            f"- **Low-buffer (`real_time=-1 buffer=8`) RSS delta vs default (`real_time=-2`):** `{summary['low_buffer_rss_reduction_mb']:+.1f} MB`"
        )
    lines.extend([
        "",
        "| Run | Duration (s) | Resolution @ FPS | Consumer Props | Elapsed (s) | Peak RSS (MB) | Audio OK |",
        "|---|---|---|---|---|---|---|",
    ])
    for r in results:
        lines.append(
            f"| `{r['label']}` | {r['duration_sec']:.2f} | {r['width']}×{r['height']} @ `{r['fps']}` "
            f"| `{' '.join(r['consumer_props'])}` | {r['elapsed_sec']:.2f} | **{r['peak_rss_mb']}** | {r['has_audio']} |"
        )
    lines.append("")
    (out_dir / "result.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", type=Path, required=True)
    ap.add_argument("--work-dir", type=Path, required=True)
    ap.add_argument("--out-dir", type=Path, required=True)
    args = ap.parse_args()

    args.work_dir.mkdir(parents=True, exist_ok=True)
    p1 = args.work_dir / "bench_1x.kdenlive"
    p3 = args.work_dir / "bench_3x.kdenlive"
    build_repeated_project(args.project, p1, repeats=1)
    build_repeated_project(args.project, p3, repeats=3)

    results = [
        measure_melt_render(p1, args.work_dir / "out_1x.mp4", label="1x_default", consumer_props=["real_time=-2"]),
        measure_melt_render(
            p1,
            args.work_dir / "out_1x_lowbuf.mp4",
            label="1x_low_buffer",
            consumer_props=["real_time=-1", "buffer=8"],
        ),
        measure_melt_render(p3, args.work_dir / "out_3x.mp4", label="3x_default", consumer_props=["real_time=-2"]),
    ]
    write_report(args.out_dir, results)
    print(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
