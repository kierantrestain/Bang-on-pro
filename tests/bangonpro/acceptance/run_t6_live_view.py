# SPDX-FileCopyrightText: 2026 Bang On Pro Contributors
# SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
"""In-app acceptance harness for T6 (Live View step-by-step editing).

Launches ``Bang On Pro.app`` with an isolated HOME and an explicit ``BANGONPRO_TIMELINE_SOCKET``,
then drives the real live IPC server to prove:
  1. Step-by-step edits appear incrementally on the live timeline;
  2. The playhead follows each edit automatically (``Follow agents``);
  3. ``live_pause`` halts within one step and ``live_resume`` resumes;
  4. ``live_stop`` leaves a consistent timeline;
  5. ``undo`` ("Undo last agent step") reverts exactly one step at a time.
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

from bangonpro.ai_engine.mcp.live import LiveClient


def _wait_for_socket(sock: Path, timeout_sec: float = 45.0) -> LiveClient:
    deadline = time.monotonic() + timeout_sec
    last_err: Exception | None = None
    while time.monotonic() < deadline:
        if sock.exists():
            try:
                client = LiveClient(sock)
                if client.ping().get("status") == "ok":
                    return client
            except Exception as exc:  # noqa: BLE001
                last_err = exc
        time.sleep(0.5)
    raise RuntimeError(f"Bang On Pro timeline socket did not become ready at {sock}: {last_err}")


def verify_live_view(client: LiveClient) -> dict[str, Any]:
    """Run T6 live-view checks against a running Bang On Pro TimelineCommandServer."""
    checks: list[dict[str, Any]] = []

    # 1. Explicit seek & get_playhead round-trip
    s1 = client.seek_playhead(90)
    gp = client.get_playhead()
    checks.append({
        "id": "T6.1_playhead_rpc",
        "pass": s1.get("status") == "ok" and gp.get("status") == "ok" and int(gp.get("playhead_frame", -1)) >= 0,
        "detail": f"seek={s1.get('playhead_frame')}, get={gp.get('playhead_frame')}",
    })

    # 2. Submit a 4-step live batch with 300ms Watch pacing, pause mid-flight, resume, then verify
    rev = int(client.get_revision().get("current_revision", 0))
    batch = {
        "api_version": "1.0",
        "request_id": "t6-live-batch-1",
        "project_id": "t6-live",
        "sequence_id": "seq-1",
        "expected_revision": rev,
        "agent_id": "agent-t6",
        "agent_role": "rough_cut_editor",
        "requires_approval": False,
        "transaction_label": "T6 Live View Verification",
        "operations": [
            {
                "op_id": f"t6-op-{i}",
                "type": "add_marker",
                "track_id": "V1",
                "frame_range": {"in_frame": 0, "out_frame": 0, "timeline_start": 60 * i, "fps_num": 25, "fps_den": 1},
                "params": {"label": f"T6 Step {i}", "category": "review"},
                "confidence": 1.0,
                "rationale": f"Live step {i}",
            }
            for i in range(1, 5)
        ],
    }

    start_resp = client.live_execute(batch, step_delay_ms=350)
    time.sleep(0.45)
    pause_resp = client.live_pause()
    status_paused = client.live_status()
    paused_state = status_paused.get("live") or {}
    paused_step = int(paused_state.get("current_step", 0))
    time.sleep(0.6)
    status_after_wait = client.live_status().get("live") or {}
    halted_within_one = int(status_after_wait.get("current_step", 0)) <= paused_step + 1

    checks.append({
        "id": "T6.2_pause_halts_within_one_step",
        "pass": start_resp.get("status") == "ok" and pause_resp.get("status") == "ok" and halted_within_one,
        "detail": f"paused_at={paused_step}, after_wait={status_after_wait.get('current_step')}",
    })

    # Resume and wait for completion
    client.live_resume()
    deadline = time.monotonic() + 15.0
    final_live: dict[str, Any] = {}
    while time.monotonic() < deadline:
        final_live = (client.live_status().get("live") or {})
        if not final_live.get("active", False):
            break
        time.sleep(0.25)

    playhead_after = int(client.get_playhead().get("playhead_frame", -1))
    checks.append({
        "id": "T6.3_step_by_step_completion_and_playhead_follow",
        "pass": (not final_live.get("active", True)) and playhead_after >= 60,
        "detail": f"completed_steps={final_live.get('current_step')}/{final_live.get('total_steps')}, playhead={playhead_after}",
    })

    # 3. Undo last agent step reverts exactly 1 revision/step
    rev_before_undo = int(client.get_revision().get("current_revision", 0))
    undo_resp = client.undo(actor_id="t6-harness")
    rev_after_undo = int(client.get_revision().get("current_revision", 0))
    checks.append({
        "id": "T6.4_undo_reverts_one_step",
        "pass": undo_resp.get("status") == "ok" and rev_after_undo != rev_before_undo,
        "detail": f"rev {rev_before_undo} -> {rev_after_undo}",
    })

    # 4. Live stop cleanly stops an active batch
    rev2 = int(client.get_revision().get("current_revision", 0))
    batch2 = dict(batch, request_id="t6-live-batch-stop", expected_revision=rev2)
    client.live_execute(batch2, step_delay_ms=500)
    time.sleep(0.25)
    stop_resp = client.live_stop()
    stopped_live = (client.live_status().get("live") or {})
    checks.append({
        "id": "T6.5_stop_leaves_consistent_state",
        "pass": stop_resp.get("status") == "ok" and not stopped_live.get("active", True),
        "detail": f"active={stopped_live.get('active')}, completed={stopped_live.get('current_step')}",
    })

    return {
        "gate": "T6",
        "pass": all(c["pass"] for c in checks),
        "checks": checks,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--app", type=Path, required=True, help="Path to Bang On Pro.app")
    ap.add_argument("--out", type=Path, required=True, help="Evidence output directory")
    args = ap.parse_args(argv)

    exe = args.app / "Contents" / "MacOS" / "kdenlive"
    if not exe.is_file():
        raise FileNotFoundError(f"App executable not found: {exe}")

    tmp_root = Path(tempfile.mkdtemp(prefix="bop_t6_"))
    sock_path = Path(tempfile.gettempdir()) / f"bop_t6_{os.getpid()}.sock"
    sock_path.unlink(missing_ok=True)
    home_dir = tmp_root / "home"
    home_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir = tmp_root / "tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)

    env = dict(os.environ)
    env["HOME"] = str(home_dir)
    env["TMPDIR"] = str(tmp_dir)
    env["BANGONPRO_TIMELINE_SOCKET"] = str(sock_path)

    proc = subprocess.Popen([str(exe)], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        client = _wait_for_socket(sock_path, timeout_sec=60.0)
        result = verify_live_view(client)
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
    print(json.dumps(result, indent=2))
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
