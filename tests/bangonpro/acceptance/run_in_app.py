# SPDX-FileCopyrightText: 2026 Bang On Pro Contributors
# SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
"""In-app acceptance run of the AI Assistant: Generate -> Accept & apply -> Undo, in a real Bang On Pro build.

The app drives itself through its own acceptance runner (``BANGONPRO_AUTOTEST``): it imports the source clip,
asks the AI Assistant for the brief, waits for the proposal, presses Accept & apply, saves, presses Undo last AI
batch and saves again. Everything runs under an isolated home folder, so the owner's settings, projects and AI
provider sign-ins are never read or changed.

Judged afterwards, from files only:

* ``apply_result.json`` the app writes for every approval (status, each step's result);
* the project files it saved (profile, sequences, tracks, clips) before, after Accept & apply and after Undo;
* the T1 checks (``checks.t1_checks``) on the applied cut, with the harness's own transcription.

Usage (macOS)::

    python -m tests.bangonpro.acceptance.run_in_app --app "/path/Bang On Pro.app" \\
        --source /Volumes/PortableSSD/FX3_20261107_7580.MP4 --model-dir ~/Library/Caches/BangOnPro/models \\
        --work-dir /tmp/bop-in-app --out docs/evidence/v1.8/phase2/T4/run [--engine-from-checkout]
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import time
from pathlib import Path

import defusedxml.ElementTree as ET

REPO_ROOT = Path(__file__).resolve().parents[3]


def steps(work: Path, source: Path, brief: str, pause_ms: int) -> list[dict]:
    shots = work / "shots"
    return [
        {"do": "resize_window", "w": 1470, "h": 956, "after_ms": 800},
        {"do": "import", "paths": [str(source)], "after_ms": 5000},
        {"do": "save_project_as", "path": str(work / "start.kdenlive"), "after_ms": 1500},
        {"do": "raise_dock", "title": "AI Assistant", "after_ms": 800},
        {"do": "set_check", "object": "useBinMediaButton", "checked": True},
        {"do": "set_text", "object": "instructionInput", "text": brief},
        {"do": "screenshot", "path": str(shots / "01_before_generate.png")},
        {"do": "click", "object": "generateProposalButton", "after_ms": 1000},
        {"do": "wait_object", "object": "acceptProposalButton", "enabled": True, "timeout_ms": 900000},
        {"do": "screenshot", "path": str(shots / "02_proposal.png")},
        {"do": "click", "object": "acceptProposalButton", "after_ms": 1000},
        {"do": "wait_ms", "ms": pause_ms},
        {"do": "screenshot", "path": str(shots / "03_after_accept.png")},
        {"do": "save_project_as", "path": str(work / "applied.kdenlive"), "after_ms": 1500},
        {"do": "click", "object": "undoBatchButton", "after_ms": 1000},
        {"do": "wait_ms", "ms": 8000},
        {"do": "screenshot", "path": str(shots / "04_after_undo.png")},
        {"do": "save_project_as", "path": str(work / "undone.kdenlive"), "after_ms": 1500},
        {"do": "quit"},
    ]


def project_summary(path: Path) -> dict:
    """Profile, and each sequence's tracks and clip count, of a saved .kdenlive project."""
    root = ET.parse(path).getroot()
    prof = root.find("profile")
    byid = {e.get("id"): e for e in root.iter() if e.get("id")}

    def props(e):
        return {p.get("name"): (p.text or "") for p in e.findall("property")}

    sequences = []
    for t in root.findall("tractor"):
        pr = props(t)
        if not pr.get("kdenlive:uuid"):
            continue
        tracks, clips = 0, 0
        for tr in t.findall("track"):
            sub = byid.get(tr.get("producer"))
            if sub is None or sub.tag != "tractor":
                continue
            tracks += 1
            for st in sub.findall("track"):
                pl = byid.get(st.get("producer"))
                if pl is not None and pl.tag == "playlist":
                    clips += len(pl.findall("entry"))
        sequences.append({"name": pr.get("kdenlive:clipname") or pr.get("kdenlive:uuid", "")[:8], "tracks": tracks, "clips": clips})
    return {"profile": f"{prof.get('width')}x{prof.get('height')} @ {prof.get('frame_rate_num')}/{prof.get('frame_rate_den')}", "sequences": sequences}


def markers_on_cut(path: Path) -> dict:
    """Timeline markers (guides) of a saved project, and those after the edited sequence's last frame.

    A marker shows a moment of the cut, so none may sit past its end (V1.8: transcription markers left at
    footage times put 31 markers on a 62 s cut, the last at 88 s).
    """
    from tests.bangonpro.acceptance.timeline_inspect import read_kdenlive

    end = read_kdenlive(path).duration_frames
    guides = []
    for t in ET.parse(path).getroot().findall("tractor"):
        for p in t.findall("property"):
            if p.get("name") == "kdenlive:sequenceproperties.guides" and (p.text or "").strip():
                guides += json.loads(p.text)
    outside = [g for g in guides if int(g.get("pos", 0)) >= end]
    return {"count": len(guides), "cut_frames": end, "outside_cut": len(outside),
            "outside_samples": [f"{g.get('comment', '')} @ {g.get('pos')}" for g in outside[:5]]}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--app", required=True, help="path to 'Bang On Pro.app' (never the owner's installed copy's settings: the home is isolated)")
    ap.add_argument("--source", required=True)
    ap.add_argument("--model-dir", required=True)
    ap.add_argument("--work-dir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--brief", default="cut all the silences")
    ap.add_argument("--pause-ms", type=int, default=15000, help="wait after Accept & apply")
    ap.add_argument("--engine-from-checkout", action="store_true", help="run this checkout's Python engine instead of the bundled one")
    ap.add_argument("--timeout-sec", type=int, default=1500)
    a = ap.parse_args(argv)

    app = Path(a.app).expanduser()
    work = Path(a.work_dir).expanduser()
    out = Path(a.out)
    home = work / "home"
    for d in (work / "shots", home, out):
        d.mkdir(parents=True, exist_ok=True)
    for stale in ("start.kdenlive", "applied.kdenlive", "undone.kdenlive", "autotest.json.result.json"):
        (work / stale).unlink(missing_ok=True)
    script = work / "autotest.json"
    script.write_text(json.dumps({"steps": steps(work, Path(a.source).expanduser(), a.brief, a.pause_ms)}, indent=2), encoding="utf-8")

    env = {**os.environ, "HOME": str(home), "CFFIXED_USER_HOME": str(home), "BANGONPRO_MODEL_DIR": str(Path(a.model_dir).expanduser()),
           "BANGONPRO_AUTOTEST": str(script), "BANGONPRO_AUTOTEST_DELAY_MS": "2500"}
    if a.engine_from_checkout:
        env["BANGONPRO_PYTHONPATH"] = str(REPO_ROOT)
    exe = app / "Contents" / "MacOS" / "Bang On Pro"
    t0 = time.monotonic()
    with (work / "app.log").open("w", encoding="utf-8") as log:
        rc = subprocess.run([str(exe)], env=env, stdout=log, stderr=subprocess.STDOUT, timeout=a.timeout_sec, check=False).returncode
    elapsed = round(time.monotonic() - t0, 1)

    runner = json.loads(script.with_name("autotest.json.result.json").read_text(encoding="utf-8")) if script.with_name("autotest.json.result.json").exists() else {}
    runs = sorted((home / "Library" / "Application Support" / "kdenlive" / "bangonpro" / "runs").glob("*/apply_result.json"))
    apply_result = json.loads(runs[-1].read_text(encoding="utf-8")) if runs else None
    projects = {name: project_summary(work / f"{name}.kdenlive") for name in ("start", "applied", "undone") if (work / f"{name}.kdenlive").exists()}

    checks = None
    if (work / "applied.kdenlive").exists() and runs:
        from tests.bangonpro.acceptance.checks import summarise, t1_checks
        from tests.bangonpro.acceptance.measure import (
            decode_audio,
            independent_words,
            probe,
        )
        from tests.bangonpro.acceptance.timeline_inspect import read_kdenlive

        src = Path(a.source).expanduser()
        words = independent_words(src, Path(a.model_dir).expanduser(), "faster-whisper-small", cache_dir=out / "cache")
        result = t1_checks(read_kdenlive(work / "applied.kdenlive"), probe(src), words, decode_audio(src))
        checks = {"summary": summarise(result), "checks": result}

    markers = markers_on_cut(work / "applied.kdenlive") if (work / "applied.kdenlive").exists() else None
    applied_ok = bool(apply_result and apply_result.get("status") == "ok")
    failed_steps = [r for r in (apply_result or {}).get("results", []) if not r.get("applied")]
    doc = {
        "app": app.name, "source": Path(a.source).name, "brief": a.brief, "app_exit": rc, "elapsed_sec": elapsed,
        "runner_ok": runner.get("ok"), "runner_why": runner.get("why"),
        "apply": None if apply_result is None else {
            "status": apply_result.get("status"), "error": apply_result.get("error"),
            "revision": [apply_result.get("previous_revision"), apply_result.get("current_revision")],
            "steps_applied": sum(1 for r in apply_result.get("results", []) if r.get("applied")), "steps": len(apply_result.get("results", [])),
            "failed_steps": [{"op_id": r.get("op_id"), "message": r.get("message")} for r in failed_steps][:5],
            "adopted_current_sequence": any((r.get("metadata") or {}).get("adopted_current_sequence") for r in apply_result.get("results", [])),
        },
        "projects": projects,
        "markers": markers,
        "t1": checks,
        "applied": applied_ok,
    }
    (out / "result.json").write_text(json.dumps(doc, indent=2, default=str), encoding="utf-8")
    lines = [f"# In-app AI Assistant run: \"{a.brief}\"", "", f"- **app:** {app.name}", f"- **source:** {Path(a.source).name}",
             f"- **Accept & apply:** {doc['apply']['status'] if doc['apply'] else 'no apply_result.json'}"
             + (f", revision {doc['apply']['revision'][0]} -> {doc['apply']['revision'][1]}, {doc['apply']['steps_applied']}/{doc['apply']['steps']} steps" if doc["apply"] else ""), ""]
    lines += ["| Project | Profile | Sequences (tracks / clips) |", "|---|---|---|"]
    for name, p in projects.items():
        lines.append(f"| {name} | {p['profile']} | " + "; ".join(f"{s['name']}: {s['tracks']} / {s['clips']}" for s in p["sequences"]) + " |")
    if markers:
        lines += ["", f"**Markers on the applied cut: {'PASS' if not markers['outside_cut'] else 'FAIL'}** ({markers['count']} markers, "
                  f"{markers['outside_cut']} after the cut's last frame {markers['cut_frames']})"
                  + (f": {'; '.join(markers['outside_samples'])}" if markers["outside_cut"] else "")]
    if checks:
        lines += ["", f"**T1 on the applied cut: {'PASS' if checks['summary']['passed'] else 'FAIL'}** (failed: {', '.join(checks['summary']['failed']) or 'none'})", "",
                  "| Check | Result | Measured | Limit |", "|---|---|---|---|"]
        for c in checks["checks"]:
            res = "n/a" if c["passed"] is None else ("PASS" if c["passed"] else "FAIL")
            lines.append(f"| {c['id']} {c['name']} | {res} | {c['value']} | {c['threshold']} |")
    (out / "result.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0 if applied_ok and checks and checks["summary"]["passed"] and markers and not markers["outside_cut"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
