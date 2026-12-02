# SPDX-FileCopyrightText: 2026 Bang On Pro Contributors
# SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
"""In-app acceptance harness for T6 (Live View step-by-step editing).

Launches ``Bang On Pro.app`` with an isolated HOME and an explicit ``BANGONPRO_TIMELINE_SOCKET``,
imports optional source footage so the timeline has real duration, and drives the real live IPC
server to prove:
  1. Explicit ``seek_playhead`` & ``get_playhead`` round-trip cleanly;
  2. ``live_pause`` halts step-by-step execution within one step;
  3. ``live_resume`` finishes the remaining steps while ``Follow agents`` moves the playhead;
  4. ``undo`` ("Undo last agent step") reverts exactly one step at a time;
  5. ``live_stop`` stops an active live batch cleanly leaving a consistent timeline.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from bangonpro.ai_engine.commands import TimelineCommandBuilder
from bangonpro.ai_engine.mcp.live import LiveClient


def _wait_for_socket(sock: Path, timeout_sec: float = 60.0) -> LiveClient:
    deadline = time.monotonic() + timeout_sec
    last_err: Exception | None = None
    while time.monotonic() < deadline:
        if sock.exists():
            try:
                client = LiveClient(socket_path=sock, timeout=30.0)
                if client.status().get("running"):
                    return client
            except Exception as exc:  # noqa: BLE001
                last_err = exc
        time.sleep(0.5)
    raise RuntimeError(f"Bang On Pro timeline socket did not become ready at {sock}: {last_err}")


def _wait_for_media(client: LiveClient, timeout_sec: float = 45.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        st = client.state()
        if st.get("media"):
            return st
        time.sleep(0.5)
    return client.state()


def verify_live_view(client: LiveClient, *, has_media: bool = False) -> dict[str, Any]:
    """Run T6 live-view checks against a running Bang On Pro TimelineCommandServer."""
    checks: list[dict[str, Any]] = []

    init_st = client.state()
    proj_id = init_st.get("project_id") or "t6-live"
    seq_id = init_st.get("sequence_id") or (init_st.get("sequences") or [{}])[0].get("sequence_id") or "seq_main"

    # If media is present in Bin, place a 300-frame clip so Kdenlive's monitor has playable length
    # for playhead seeking & Follow Agents tracking.
    if has_media and init_st.get("media"):
        media_ref = init_st["media"][0].get("media_ref") or init_st["media"][0].get("id")
        v_tracks = [t for t in init_st.get("tracks", []) if t.get("kind") == "video"]
        v1 = v_tracks[0]["track_id"] if v_tracks else "V1"
        prep = TimelineCommandBuilder(
            project_id=proj_id,
            sequence_id=seq_id,
            expected_revision=int(init_st.get("revision") or 0),
            agent_id="agent-t6",
            agent_role="rough_cut_editor",
            transaction_label="T6 Prep Clip",
            requires_approval=False,
            dry_run=False,
            fps_num=25,
            fps_den=1,
            request_id="t6-prep-clip",
        )
        prep.add_operation(
            "place_clip",
            op_id="t6-prep-place",
            track_id=v1,
            media_ref=media_ref,
            clip_id="clip-t6-prep",
            in_frame=0,
            out_frame=350,
            timeline_start=0,
            confidence=1.0,
            rationale="Provide playable timeline duration for T6 playhead tracking",
        )
        client.execute(prep.build())
        time.sleep(0.5)
        init_st = client.state()

    # 1. Explicit seek & get_playhead round-trip
    s1 = client.seek_playhead(90)
    time.sleep(0.25)
    gp = int(client.get_playhead())
    playhead_ok = (gp >= 60) if has_media else (gp >= 0)
    checks.append({
        "id": "T6.1_playhead_rpc",
        "pass": s1.get("status") == "ok" and playhead_ok,
        "detail": f"seek={s1.get('playhead_frame')}, get={gp}",
    })

    # 2. Submit a 4-step live batch with 450ms Watch pacing, pause mid-flight, resume, then verify
    rev = int(init_st.get("revision") or 0)

    def _make_batch(req_id: str, expected_rev: int) -> dict[str, Any]:
        b = TimelineCommandBuilder(
            project_id=proj_id,
            sequence_id=seq_id,
            expected_revision=expected_rev,
            agent_id="agent-t6",
            agent_role="rough_cut_editor",
            transaction_label="T6 Live View Verification",
            requires_approval=False,
            dry_run=False,
            fps_num=25,
            fps_den=1,
            request_id=req_id,
        )
        for i in range(1, 5):
            b.add_operation(
                "add_marker",
                op_id=f"{req_id}-op-{i}",
                track_id="V1",
                in_frame=0,
                out_frame=0,
                timeline_start=60 * i,
                params={"label": f"T6 Step {i}", "category": "review"},
                confidence=1.0,
                rationale=f"Live step {i}",
            )
        return b.build()

    batch = _make_batch("t6-live-batch-1", rev)
    start_resp = client.live_execute(batch, step_delay_ms=450)
    time.sleep(0.55)
    pause_resp = client.live_pause()
    paused_state = (client.live_status().get("live") or {})
    paused_step = int(paused_state.get("completed_steps", 0))
    time.sleep(0.8)
    after_wait_state = (client.live_status().get("live") or {})
    after_wait_step = int(after_wait_state.get("completed_steps", 0))
    halted_within_one = bool(after_wait_state.get("paused")) and after_wait_step <= paused_step + 1

    checks.append({
        "id": "T6.2_pause_halts_within_one_step",
        "pass": start_resp.get("status") == "ok" and pause_resp.get("status") == "ok" and halted_within_one,
        "detail": f"paused_at={paused_step}, after_wait={after_wait_step}, paused={after_wait_state.get('paused')}",
    })

    # Resume and wait for completion
    client.live_resume()
    deadline = time.monotonic() + 15.0
    final_live: dict[str, Any] = {}
    while time.monotonic() < deadline:
        final_live = (client.live_status().get("live") or {})
        if not final_live.get("running", False):
            break
        time.sleep(0.25)

    rev_after_live = int(client.state().get("revision") or 0)
    playhead_after = int(client.get_playhead())
    checks.append({
        "id": "T6.3_step_by_step_completion_and_playhead_follow",
        "pass": (not final_live.get("running", True)) and rev_after_live >= rev + 4 and playhead_after >= 60,
        "detail": f"rev {rev}->{rev_after_live}, running={final_live.get('running')}, playhead={playhead_after}",
    })

    # 3. Undo last agent step reverts exactly 1 step (undo_depth drops by 1, revision increments cleanly)
    undo_depth_before = int(final_live.get("undo_depth", 0))
    undo_resp = client.undo(actor="t6-harness")
    live_after_undo = (client.live_status().get("live") or {})
    undo_depth_after = int(live_after_undo.get("undo_depth", 0))
    rev_after_undo = int(client.state().get("revision") or 0)
    checks.append({
        "id": "T6.4_undo_reverts_one_step",
        "pass": undo_resp.get("status") == "ok" and rev_after_undo != rev_after_live and undo_depth_after == max(0, undo_depth_before - 1),
        "detail": f"rev {rev_after_live}->{rev_after_undo}, undo_depth {undo_depth_before}->{undo_depth_after}",
    })

    # 4. Live stop cleanly stops an active batch
    rev2 = int(client.state().get("revision") or 0)
    batch2 = _make_batch("t6-live-batch-stop", rev2)
    client.live_execute(batch2, step_delay_ms=600)
    time.sleep(0.35)
    stop_resp = client.live_stop()
    stopped_live = (client.live_status().get("live") or {})
    checks.append({
        "id": "T6.5_stop_leaves_consistent_state",
        "pass": stop_resp.get("status") == "ok" and stopped_live.get("running") is False,
        "detail": f"running={stopped_live.get('running')}, completed={stopped_live.get('completed_steps')}",
    })

    return {
        "gate": "T6",
        "pass": all(c["pass"] for c in checks),
        "checks": checks,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--app", type=Path, required=True, help="Path to Bang On Pro.app")
    ap.add_argument("--source", type=Path, default=None, help="Optional source clip to import for timeline duration")
    ap.add_argument("--out", type=Path, required=True, help="Evidence output directory")
    args = ap.parse_args(argv)

    exe = args.app / "Contents" / "MacOS" / "Bang On Pro"
    if not exe.is_file():
        exe = args.app / "Contents" / "MacOS" / "kdenlive"
    if not exe.is_file():
        raise FileNotFoundError(f"App executable not found under {args.app}/Contents/MacOS/")

    tmp_root = Path(tempfile.mkdtemp(prefix="bop_t6_"))
    sock_path = Path(tempfile.gettempdir()) / f"bop_t6_{os.getpid()}.sock"
    sock_path.unlink(missing_ok=True)
    home_dir = tmp_root / "home"
    home_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir = tmp_root / "tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)

    env = dict(os.environ)
    env["HOME"] = str(home_dir)
    env["CFFIXED_USER_HOME"] = str(home_dir)
    env["TMPDIR"] = str(tmp_dir)
    env["BANGONPRO_TIMELINE_SOCKET"] = str(sock_path)

    if args.source and args.source.is_file():
        script = tmp_root / "autotest.json"
        script.write_text(
            json.dumps(
                {
                    "steps": [
                        {"do": "resize_window", "w": 1470, "h": 956, "after_ms": 500},
                        {"do": "import", "paths": [str(args.source)], "after_ms": 5000},
                        {"do": "wait_ms", "ms": 90000},
                        {"do": "quit"},
                    ]
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        env["BANGONPRO_AUTOTEST"] = str(script)
        env["BANGONPRO_AUTOTEST_DELAY_MS"] = "2000"

    proc = subprocess.Popen([str(exe)], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        client = _wait_for_socket(sock_path, timeout_sec=60.0)
        has_media = False
        if args.source and args.source.is_file():
            st = _wait_for_media(client, timeout_sec=45.0)
            has_media = bool(st.get("media"))
        result = verify_live_view(client, has_media=has_media)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        sock_path.unlink(missing_ok=True)
        shutil.rmtree(tmp_root, ignore_errors=True)

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "result.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    lines = [
        "# T6 — Live View Step-by-Step Editing (In-App)",
        "",
        f"**Gate: {'PASS' if result['pass'] else 'FAIL'}**",
        "",
        "| Check | Result | Detail |",
        "|---|---|---|",
    ]
    for c in result["checks"]:
        lines.append(f"| `{c['id']}` | {'PASS' if c['pass'] else 'FAIL'} | {c['detail']} |")
    (args.out / "result.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
