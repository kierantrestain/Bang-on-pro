# SPDX-FileCopyrightText: 2026 Bang On Pro Contributors
# SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
"""T4 forced mid-batch failure rollback test in the real Bang On Pro app.

Launches the real macOS app under an isolated HOME (never touching the owner's settings or projects), imports
real footage, commits a valid baseline batch through the live ``TimelineCommandServer`` socket, then sends a
multi-step batch designed to fail halfway through (after creating a track, placing a clip, and adding a marker).

Judged from the live Kdenlive timeline engine:
1. The failed batch returns ``rolled_back`` with zero rollback errors.
2. The revision counter is unchanged.
3. The live timeline state (sequences, tracks, clips) is identical to before the failed batch — zero partial
   changes remain.
4. One undo reverts the baseline batch cleanly, proving the failed batch left nothing on the undo stack.

Usage (macOS)::

    python -m tests.bangonpro.acceptance.run_t4_rollback --app "/path/Bang On Pro.app" \\
        --source /Volumes/PortableSSD/FX3_20261107_7580.MP4 \\
        --work-dir /tmp/bop-t4-rollback --out docs/evidence/v1.8/phase2/T4/forced-failure
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

from bangonpro.ai_engine.commands import TimelineCommandBuilder
from bangonpro.ai_engine.mcp.live import LiveClient, LiveError

REPO_ROOT = Path(__file__).resolve().parents[3]


def _wait_for_socket(candidates: list[Path], timeout_sec: float = 90.0) -> LiveClient:
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        for sock in candidates:
            if sock.exists():
                client = LiveClient(socket_path=sock, timeout=60.0)
                st = client.status()
                if st.get("running"):
                    return client
        time.sleep(0.5)
    raise RuntimeError(f"Bang On Pro timeline socket did not become ready at {[str(c) for c in candidates]}")


def _find_source_media(state: dict, source_name: str) -> dict | None:
    for item in state.get("media") or []:
        sp = str(item.get("source_path") or "")
        nm = str(item.get("name") or "")
        dur = int(item.get("duration_frames") or 0)
        if dur > 0 and (source_name in sp or source_name in nm):
            return item
    return None


def _wait_for_media(client: LiveClient, source_name: str, timeout_sec: float = 60.0) -> tuple[dict, dict]:
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        st = client.state()
        match = _find_source_media(st, source_name)
        if match is not None:
            # Give Kdenlive's clip-load & thumbnail tasks time to settle before live timeline edits.
            time.sleep(3.5)
            st = client.state()
            match = _find_source_media(st, source_name) or match
            return st, match
        time.sleep(0.5)
    raise RuntimeError(f"Imported media '{source_name}' never finished loading in live timeline state")


def _state_signature(state: dict) -> dict:
    return {
        "revision": state.get("revision"),
        "can_undo": state.get("can_undo"),
        "sequences": state.get("sequences", []),
        "tracks": state.get("tracks", []),
        "clips": state.get("clips", []),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--app", required=True, help="path to 'Bang On Pro.app'")
    ap.add_argument("--source", required=True, help="source clip to import")
    ap.add_argument("--work-dir", required=True, help="isolated temp directory on internal disk (Unix socket)")
    ap.add_argument("--out", required=True, help="evidence output directory")
    ap.add_argument("--timeout-sec", type=int, default=180)
    a = ap.parse_args(argv)

    app = Path(a.app).expanduser()
    source = Path(a.source).expanduser()
    work = Path(a.work_dir).expanduser()
    out = Path(a.out)
    home = work / "home"
    tmpdir = work / "tmp"
    shutil.rmtree(home, ignore_errors=True)
    shutil.rmtree(tmpdir, ignore_errors=True)
    for d in (work, home, tmpdir, out):
        d.mkdir(parents=True, exist_ok=True)

    sock_candidates = [
        home / "Library" / "Application Support" / "bangonpro-timeline-v1.sock",
        Path.home() / "Library" / "Application Support" / "bangonpro-timeline-v1.sock",
    ]
    for s in sock_candidates:
        s.unlink(missing_ok=True)
    script = work / "autotest.json"
    script.write_text(
        json.dumps(
            {
                "steps": [
                    {"do": "resize_window", "w": 1470, "h": 956, "after_ms": 500},
                    {"do": "import", "paths": [str(source)], "after_ms": 5000},
                    {"do": "wait_ms", "ms": 90000},
                    {"do": "quit"},
                ]
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    env = {
        **os.environ,
        "HOME": str(home),
        "CFFIXED_USER_HOME": str(home),
        "TMPDIR": str(tmpdir),
        "BANGONPRO_AUTOTEST": str(script),
        "BANGONPRO_AUTOTEST_DELAY_MS": "2000",
    }
    exe = app / "Contents" / "MacOS" / "Bang On Pro"
    log_file = (work / "app.log").open("w", encoding="utf-8")
    proc = subprocess.Popen([str(exe)], env=env, stdout=log_file, stderr=subprocess.STDOUT)

    checks: list[dict] = []
    details: dict = {}
    try:
        client = _wait_for_socket(sock_candidates, timeout_sec=min(90.0, float(a.timeout_sec)))
        init_state, media_item = _wait_for_media(client, source.name, timeout_sec=60.0)
        media_ref = media_item.get("media_ref") or media_item.get("id")
        proj_id = init_state.get("project_id") or "live"
        seq_id = init_state.get("sequence_id") or (init_state.get("sequences") or [{}])[0].get("sequence_id") or "seq-main"
        video_tracks = [t for t in init_state.get("tracks", []) if t.get("kind") == "video"]
        v1_id = video_tracks[0]["track_id"] if video_tracks else "V1"

        # 1. Commit a valid baseline batch so timeline, revision, and undo stack are non-empty.
        rev0 = int(init_state["revision"])
        base_builder = TimelineCommandBuilder(
            project_id=proj_id,
            sequence_id=seq_id,
            expected_revision=rev0,
            agent_id="t4_harness",
            agent_role="rough_cut_editor",
            transaction_label="T4 Baseline Edit",
            requires_approval=False,
            dry_run=False,
            fps_num=60000,
            fps_den=1001,
            request_id="t4-baseline",
        )
        base_builder.add_operation(
            "place_clip",
            op_id="t4-base-place",
            track_id=v1_id,
            media_ref=media_ref,
            clip_id="clip-t4-baseline",
            in_frame=0,
            out_frame=120,
            timeline_start=0,
            params={"stream": "video"},
            confidence=1.0,
            rationale="T4 baseline clip",
        )
        base_builder.add_operation(
            "add_marker",
            op_id="t4-base-marker",
            timeline_start=60,
            params={"label": "T4 Baseline Marker", "category": "t4"},
            confidence=1.0,
            rationale="T4 baseline marker",
        )
        baseline_batch = base_builder.build()
        print("[T4] Sending baseline_batch...", flush=True)
        base_resp = client.execute(baseline_batch)
        print(f"[T4] baseline_batch -> {base_resp.get('status')}", flush=True)
        state_before = client.state()
        sig_before = _state_signature(state_before)
        rev_before = int(state_before["revision"])
        checks.append({
            "id": "T4.F0",
            "name": "Baseline batch commits cleanly on live timeline",
            "passed": base_resp.get("status") == "ok" and rev_before == rev0 + 1 and len(state_before.get("clips", [])) >= 1,
            "value": f"status={base_resp.get('status')}, rev={rev0}->{rev_before}, clips={len(state_before.get('clips', []))}",
            "limit": "status=ok, rev+1, >=1 clip",
        })

        # 2. Send a multi-step batch forced to fail halfway through after mutating tracks, clips, and markers.
        fail_builder = TimelineCommandBuilder(
            project_id=proj_id,
            sequence_id=seq_id,
            expected_revision=rev_before,
            agent_id="t4_harness",
            agent_role="rough_cut_editor",
            transaction_label="T4 Forced Failure Batch",
            requires_approval=False,
            dry_run=False,
            fps_num=60000,
            fps_den=1001,
            request_id="t4-forced-mid-batch-failure",
        )
        fail_builder.add_operation(
            "create_track",
            op_id="t4-fail-1-track",
            track_id="V_t4_temp",
            params={"kind": "video", "name": "T4 Temp Track"},
            confidence=1.0,
            rationale="Should be rolled back",
        )
        fail_builder.add_operation(
            "place_clip",
            op_id="t4-fail-2-clip",
            track_id="V_t4_temp",
            media_ref=media_ref,
            clip_id="clip-t4-temp",
            in_frame=120,
            out_frame=240,
            timeline_start=300,
            params={"stream": "video"},
            confidence=1.0,
            rationale="Should be rolled back",
        )
        fail_builder.add_operation(
            "add_marker",
            op_id="t4-fail-3-marker",
            timeline_start=90,
            params={"label": "T4 Temp Marker", "category": "t4"},
            confidence=1.0,
            rationale="Should be rolled back",
        )
        fail_builder.add_operation(
            "trim_clip",
            op_id="t4-fail-4-boom",
            clip_id="clip-does-not-exist-t4",
            in_frame=10,
            out_frame=50,
            timeline_start=0,
            confidence=1.0,
            rationale="Intentional mid-batch failure",
        )
        fail_builder.add_operation(
            "add_marker",
            op_id="t4-fail-5-unreached",
            timeline_start=120,
            params={"label": "T4 Unreached", "category": "t4"},
            confidence=1.0,
            rationale="Must not execute after failure",
        )
        failing_batch = fail_builder.build()
        print("[T4] Sending failing_batch...", flush=True)
        fail_resp = client.execute(failing_batch)
        print(f"[T4] failing_batch -> {fail_resp.get('status')} ({len(fail_resp.get('results') or [])} results)", flush=True)
        state_after_fail = client.state()
        sig_after_fail = _state_signature(state_after_fail)

        results = fail_resp.get("results") or []
        earlier_rolled_back = len(results) == 4 and all(
            (not r.get("applied")) and bool((r.get("metadata") or {}).get("rolled_back"))
            for r in results[:3]
        )
        checks.append({
            "id": "T4.F1",
            "name": "Mid-batch failure rolls back cleanly without rollback error",
            "passed": fail_resp.get("status") == "rolled_back" and earlier_rolled_back,
            "value": f"status={fail_resp.get('status')}, results={len(results)}, earlier_rolled_back={earlier_rolled_back}",
            "limit": "status=rolled_back, 3 earlier ops rolled back, 5th op unreached",
        })
        checks.append({
            "id": "T4.F2",
            "name": "Revision counter is unchanged after failed batch",
            "passed": int(fail_resp.get("current_revision", -1)) == rev_before and int(state_after_fail["revision"]) == rev_before,
            "value": f"resp_rev={fail_resp.get('current_revision')}, live_rev={state_after_fail['revision']}",
            "limit": str(rev_before),
        })
        checks.append({
            "id": "T4.F3",
            "name": "Live timeline state (sequences, tracks, clips) is identical after rollback",
            "passed": sig_after_fail == sig_before,
            "value": f"tracks {len(sig_before['tracks'])}->{len(sig_after_fail['tracks'])}, clips {len(sig_before['clips'])}->{len(sig_after_fail['clips'])}, identical={sig_after_fail == sig_before}",
            "limit": "exact match with pre-failure state",
        })

        # 3. Verify undo stack integrity: 1 undo reverts the baseline batch, not a remnant of the failed batch.
        undo_resp = client.undo(actor="t4_harness")
        state_after_undo = client.state()
        checks.append({
            "id": "T4.F4",
            "name": "One undo reverts the baseline batch cleanly (undo stack unpolluted)",
            "passed": undo_resp.get("status") == "ok" and len(state_after_undo.get("clips", [])) == len(init_state.get("clips", [])),
            "value": f"undo_status={undo_resp.get('status')}, clips={len(state_after_undo.get('clips', []))} (initial {len(init_state.get('clips', []))})",
            "limit": "undo ok and clips restored to initial count",
        })
        details = {
            "baseline_response": base_resp,
            "failed_batch_response": fail_resp,
            "undo_response": undo_resp,
        }
    except (LiveError, RuntimeError) as exc:
        checks.append({"id": "T4.ERR", "name": "Live app rollback run", "passed": False, "value": str(exc), "limit": "no runtime error"})
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        log_file.close()

    git = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=str(REPO_ROOT), check=False).stdout.strip()
    passed = bool(checks) and all(c["passed"] for c in checks)
    doc = {
        "title": "T4 — Forced mid-batch failure rollback (in-app)",
        "commit": git,
        "app": app.name,
        "source": source.name,
        "passed": passed,
        "checks": checks,
        "details": details,
    }
    (out / "result.json").write_text(json.dumps(doc, indent=2, default=str), encoding="utf-8")
    md = [
        f"# {doc['title']}",
        "",
        f"- **commit:** {git}; **app:** {app.name}; **source:** {source.name}; **gate:** {'PASS' if passed else 'FAIL'}",
        "",
        "| Check | Result | Measured | Limit |",
        "|---|---|---|---|",
    ]
    for c in checks:
        md.append(f"| {c['id']} {c['name']} | {'PASS' if c['passed'] else 'FAIL'} | {c['value']} | {c['limit']} |")
    (out / "result.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
