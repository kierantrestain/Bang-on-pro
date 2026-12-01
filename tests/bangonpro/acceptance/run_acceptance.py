#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Bang On Pro Contributors
# SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
"""Run Liban's acceptance gates against a real job and write evidence.

Examples::

    # Run the department pipeline on the FX3 clip, then judge T1 from its native timeline
    python -m tests.bangonpro.acceptance.run_acceptance t1 --run \
        --source /Volumes/PortableSSD/FX3_20261107_7580.MP4 --model-dir ~/Library/Caches/BangOnPro/models \
        --job-root /tmp/bop-acceptance --out docs/evidence/v1.8/T1

    # Judge an existing job directory (any version) without re-running it
    python -m tests.bangonpro.acceptance.run_acceptance t1 --job-dir <job> --source <clip> --model-dir <models>
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tests.bangonpro.acceptance.checks import planned_frames_from_commands, summarise, t1_checks  # noqa: E402
from tests.bangonpro.acceptance.measure import decode_audio, independent_words, probe  # noqa: E402
from tests.bangonpro.acceptance.timeline_inspect import read_kdenlive  # noqa: E402

T1_BRIEF = "cut all the silences"


def run_department(brief: str, source: Path, job_root: Path, job_id: str, model_dir: Path, profile: str, asr_model: str) -> Path:
    job_root.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, "-m", "bangonpro.ai_engine.department", "run", brief, "--inputs", str(source), "--profile", profile, "--mode", "assisted",
           "--job-root", str(job_root), "--job-id", job_id, "--model-dir", str(model_dir), "--asr-model", asr_model]
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT) + os.pathsep + os.environ.get("PYTHONPATH", "")}
    # Test runs learn into their own store: the editor's learned skills and preferences are never read or changed
    # (V1.8: a skill learned from one draft replayed on a test request and cut through a word).
    env.setdefault("BANGONPRO_INTEL_DIR", str(Path(os.environ.get("BANGONPRO_TEST_LEARNING_DIR", "/tmp/bop-acceptance-learning")) / "intelligence"))
    env.setdefault("BANGONPRO_PREFS_DIR", str(Path(os.environ.get("BANGONPRO_TEST_LEARNING_DIR", "/tmp/bop-acceptance-learning")) / "prefs"))
    t0 = time.monotonic()
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=str(REPO_ROOT), timeout=7200)
    (job_root / f"{job_id}.log").write_text(proc.stdout + "\n--- stderr ---\n" + proc.stderr, encoding="utf-8")
    if proc.returncode != 0:
        raise RuntimeError(f"department run failed ({proc.returncode}); see {job_root / (job_id + '.log')}")
    print(f"department run finished in {time.monotonic() - t0:.0f}s", file=sys.stderr)
    return job_root / job_id


def pick_project(job_dir: Path) -> Path:
    draft = job_dir / "draft"
    # "._name" files are macOS resource forks written on ExFAT/FAT drives, not projects.
    real = [p for p in sorted(draft.glob("*.kdenlive")) if not p.name.startswith("._")]
    cands = [p for p in real if p.name.endswith("_draft.kdenlive")] or real
    if not cands:
        raise FileNotFoundError(f"no .kdenlive in {draft}")
    return cands[0]


def write_evidence(out: Path, title: str, meta: dict, checks: list[dict]) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    summary = summarise(checks)
    doc = {"title": title, **meta, "summary": summary, "checks": checks}
    (out / "result.json").write_text(json.dumps(doc, indent=2), encoding="utf-8")
    rows = ["| Check | Result | Measured | Limit | Detail |", "|---|---|---|---|---|"]
    for c in checks:
        res = "n/a" if c["passed"] is None else ("PASS" if c["passed"] else "FAIL")
        rows.append(f"| {c['id']} {c['name']} | {res} | {c['value']} | {c['threshold']} | {c['detail'].replace('|', '/')} |")
    md = [f"# {title}", "", *[f"- **{k}:** {v}" for k, v in meta.items()], "", f"**Gate: {'PASS' if summary['passed'] else 'FAIL'}** ({summary['applicable']} applicable checks; failed: {', '.join(summary['failed']) or 'none'})", "", *rows, ""]
    (out / "result.md").write_text("\n".join(md), encoding="utf-8")
    return doc


def cmd_t1(a: argparse.Namespace) -> int:
    source = Path(a.source).expanduser()
    model_dir = Path(a.model_dir).expanduser()
    if a.run:
        job_dir = run_department(a.brief, source, Path(a.job_root).expanduser(), a.job_id, model_dir, a.profile, a.asr_model)
    else:
        job_dir = Path(a.job_dir).expanduser()
    project = Path(a.kdenlive).expanduser() if a.kdenlive else pick_project(job_dir)
    tl = read_kdenlive(project)
    info = probe(source)
    words = independent_words(source, model_dir, a.asr_model, cache_dir=Path(a.cache_dir).expanduser() if a.cache_dir else Path(a.out) / "cache")
    pcm = decode_audio(source)
    srt = job_dir / "draft" / "captions.srt"
    cmds = job_dir / "draft" / "timeline_commands.json"
    planned = planned_frames_from_commands(cmds) if cmds.is_file() else None
    checks = t1_checks(tl, info, words, pcm, captions_srt=srt if srt.is_file() else None, planned_frames=planned)
    git = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=str(REPO_ROOT)).stdout.strip()
    # File names only: evidence is committed to a public repository, so no local paths or user names.
    meta = {"brief": a.brief, "source": source.name, "project": project.name, "job": job_dir.name, "commit": git, "independent_words": len(words),
            "timeline": f"{tl.width}x{tl.height} @ {tl.fps_num}/{tl.fps_den}, {tl.sec(tl.duration_frames):.3f}s", "label": a.label}
    doc = write_evidence(Path(a.out), f"T1 — {a.brief} ({a.label})", meta, checks)
    print(Path(a.out) / "result.md")
    for c in checks:
        res = "n/a " if c["passed"] is None else ("PASS" if c["passed"] else "FAIL")
        print(f"{res}  {c['id']:6} {c['name']}: {c['value']} (limit {c['threshold']}) {c['detail']}")
    print("GATE", "PASS" if doc["summary"]["passed"] else "FAIL")
    return 0 if doc["summary"]["passed"] else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    t1 = sub.add_parser("t1", help="T1: cut all the silences on clip 1")
    t1.add_argument("--source", required=True)
    t1.add_argument("--model-dir", required=True)
    t1.add_argument("--asr-model", default="faster-whisper-small")
    t1.add_argument("--profile", default="youtube_talking_head")
    t1.add_argument("--brief", default=T1_BRIEF)
    t1.add_argument("--run", action="store_true", help="run the department pipeline first")
    t1.add_argument("--job-root", default="/tmp/bop-acceptance")
    t1.add_argument("--job-id", default="t1")
    t1.add_argument("--job-dir", default=None)
    t1.add_argument("--kdenlive", default=None, help="judge this project file instead of the job's draft")
    t1.add_argument("--cache-dir", default=None)
    t1.add_argument("--label", default="")
    t1.add_argument("--out", required=True)
    a = p.parse_args(argv)
    if a.cmd == "t1":
        if not a.run and not a.job_dir:
            p.error("t1 needs --run or --job-dir")
        return cmd_t1(a)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
