# SPDX-FileCopyrightText: 2026 Bang On Pro Contributors
# SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
"""T13 — usage limits, provider availability and interruption recovery, on real material.

In this release Codex is the only reasoning provider the product lets an editor use: Claude Code, Grok and Antigravity
are blocked (``mcp/subscriptions.BLOCKED``) because they expose no check that rules out a fall-back to paid credits.
So a live failover between two subscriptions cannot happen for a real editor today. The router's failover itself
is covered by ``test_v15_intelligence.py`` with fake providers. On real material this gate checks what an editor
meets:

* T13.1 the provider has hit its usage limit (recorded exactly as a real limit is: parked, with its reset time) and a
  creative request needs reasoning ("add a title that says Why YouTube Won TV", T3 #7): nothing on the timeline changes,
  nothing is called done, and the answer says reasoning is unavailable and when it is back;
* T13.2 once the limit has reset, the same request is carried out (verified, the title on the timeline once), and
  undo restores the cut exactly;
* T13.3 a production killed outright (SIGKILL) while an agent runs is reported as interrupted, ``department resume``
  finishes it, and its edit is identical to an uninterrupted run of the same production (every clip of every track).

The reasoning settings live in their own folder (``BANGONPRO_CONFIG_DIR``): the editor's own settings, budget and
ledger are never touched.

Usage (macOS)::

    python -m tests.bangonpro.acceptance.run_t13 --base-job <T1 draft job> --source FX3_20261107_7580.MP4 \\
        --model-dir ~/Library/Caches/BangOnPro/models --work <dir on a disk with room> --out <dir>
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

from tests.bangonpro.acceptance.run_acceptance import pick_project
from tests.bangonpro.acceptance.run_t3 import clip_rows, title_texts

REPO_ROOT = Path(__file__).resolve().parents[3]
REQUEST = "add a title that says Why YouTube Won TV"
TITLE = "why youtube won tv"


def _check(cid: str, name: str, passed: bool | None, value, limit, detail: str = "") -> dict:
    return {"id": cid, "name": name, "passed": passed, "value": value, "threshold": limit, "detail": detail}


def _env(config_dir: Path, learning: Path) -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    env["BANGONPRO_CONFIG_DIR"] = str(config_dir)
    env["BANGONPRO_INTEL_DIR"] = str(learning / "intelligence")
    env["BANGONPRO_PREFS_DIR"] = str(learning / "prefs")
    return env


def department(env: dict[str, str], *args: str, timeout: int = 1800) -> dict:
    p = subprocess.run([sys.executable, "-m", "bangonpro.ai_engine.department", *args], capture_output=True, text=True, timeout=timeout, env=env, check=False)
    out = p.stdout.strip()
    try:
        return json.loads(out[out.index("{"):]) if "{" in out else {"error": p.stderr[-2000:], "returncode": p.returncode}
    except json.JSONDecodeError:
        return {"error": (p.stderr or out)[-2000:], "returncode": p.returncode}


def _titles(job: Path) -> list[str]:
    return [" ".join(t.lower().replace("’", "'").split()) for t in title_texts(pick_project(job))]


def _copy_job(src: Path, dst: Path) -> Path:
    shutil.rmtree(dst, ignore_errors=True)
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("._*"))
    # job.json only: checkpoints carry a SHA-256 of their content (the job points loaded states at its own folder)
    doc = dst / "job.json"
    doc.write_text(doc.read_text(encoding="utf-8").replace(str(src), str(dst)), encoding="utf-8")
    return dst


def _reasoning_config(config_dir: Path, *, parked_until: float | None) -> None:
    """The editor's authorisation and consent (Codex only, as the product allows), in a folder of their own; with
    ``parked_until`` Codex is recorded as out of usage until then, as the router records a real limit."""
    from bangonpro.ai_engine.mcp import reasoning as rz

    config_dir.mkdir(parents=True, exist_ok=True)
    real = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "bangonpro" / "reasoning.json"
    cfg = json.loads(real.read_text(encoding="utf-8")) if real.is_file() else {}
    cfg.setdefault("providers", {}).setdefault("codex", {})["authorised"] = True
    cfg["privacy"] = {**(cfg.get("privacy") or {}), "mode": "connected_subscriptions", "consent": True}
    (config_dir / "reasoning.json").write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    state = {"providers": {}}
    if parked_until is not None:
        state["providers"]["codex"] = {"failures": 1, "kind": "usage_exhausted", "message": "You've hit your usage limit. Try again in 2 hours.",
                                       "since": rz._now_iso(time.time()), "until": parked_until, "reported_reset": True}
    (config_dir / "provider_state.json").write_text(json.dumps(state, indent=2), encoding="utf-8")


def _wait_for_agent(job: Path, agent: str, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        ev = job / "events.jsonl"
        if ev.is_file() and any(f'"agent": "{agent}"' in ln and '"agent_started"' in ln for ln in ev.read_text(encoding="utf-8", errors="replace").splitlines()):
            return True
        time.sleep(0.5)
    return False


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--base-job", required=True, help="a finished T1 draft job (copied, never changed)")
    ap.add_argument("--source", required=True)
    ap.add_argument("--model-dir", required=True)
    ap.add_argument("--asr-model", default="faster-whisper-small")
    ap.add_argument("--work", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--kill-at-agent", default="rough_cut")
    a = ap.parse_args(argv)
    work, out = Path(a.work).expanduser(), Path(a.out)
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    learning = work / "learning"
    checks: list[dict] = []

    # T13.1 — out of usage, nothing else to turn to
    config = work / "config"
    _reasoning_config(config, parked_until=time.time() + 7200)
    env = _env(config, learning)
    job = _copy_job(Path(a.base_job).expanduser(), work / "jobs" / "usage")
    before_rows, before_titles = clip_rows(pick_project(job)), _titles(job)
    res = department(env, "revise", str(job), REQUEST)
    rev = res.get("revision") if isinstance(res.get("revision"), dict) else res
    unchanged = clip_rows(pick_project(job)) == before_rows and _titles(job) == before_titles
    message = str(res.get("message") or rev.get("message") or "")
    says_when = "nothing was changed" in message.lower() and "available again at" in message.lower()  # what the editor reads
    not_done = str(res.get("status") or rev.get("status") or "") not in ("verified", "applied", "done")
    checks.append(_check("T13.1", "Out of usage: nothing changes, nothing is called done, the answer says when reasoning is back",
                         unchanged and not_done and says_when,
                         {"status": res.get("status") or rev.get("status"), "path": res.get("path"), "timeline_unchanged": unchanged, "says_when": says_when,
                          "message": message[:300] or str(res.get("error") or "")[:300], "retry_at_given": bool(res.get("retry_at"))},
                         "unchanged timeline; not verified; the editor is told nothing changed and when reasoning is back (local time)"))

    # T13.2 — the limit has reset: the same request goes through
    _reasoning_config(config, parked_until=None)
    res2 = department(env, "revise", str(job), REQUEST)
    titles = _titles(job)
    found = sum(1 for t in titles if TITLE in t)
    status2 = res2.get("status") or (res2.get("revision") or {}).get("status")
    undo = department(env, "undo-revision", str(job))
    restored = clip_rows(pick_project(job)) == before_rows
    checks.append(_check("T13.2", "After the reset the request is carried out once, and undo restores the cut", status2 == "verified" and found == 1 and restored,
                         {"status": status2, "path": res2.get("path"), "titles_with_the_text": found, "undo_restored_exactly": restored,
                          "undo": (undo.get("undone") or {}).get("kind") if isinstance(undo.get("undone"), dict) else str(undo)[:120]},
                         "verified; the title once; undo exact"))
    provider_state = json.loads((config / "provider_state.json").read_text(encoding="utf-8")) if (config / "provider_state.json").is_file() else {}

    # T13.3 — a production killed mid-agent, then resumed
    jobs = work / "jobs"
    run_args = ["run", "cut all the silences", "--inputs", f"cam_main={a.source}", "--mode", "full_production_draft", "--job-root", str(jobs),
                "--model-dir", str(Path(a.model_dir).expanduser()), "--asr-model", a.asr_model]
    shutil.rmtree(jobs / "clean", ignore_errors=True)
    shutil.rmtree(jobs / "killed", ignore_errors=True)
    department(env, *run_args, "--job-id", "clean", timeout=3600)
    p = subprocess.Popen([sys.executable, "-m", "bangonpro.ai_engine.department", *run_args, "--job-id", "killed"], env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    reached = _wait_for_agent(jobs / "killed", a.kill_at_agent, 1800)
    p.send_signal(signal.SIGKILL)
    p.wait(30)
    st = department(env, "status", str(jobs / "killed"))
    status_after_kill = st.get("status")
    resumed = department(env, "resume", str(jobs / "killed"), timeout=3600)
    doc = json.loads((jobs / "killed" / "job.json").read_text(encoding="utf-8"))
    same = clip_rows(pick_project(jobs / "killed")) == clip_rows(pick_project(jobs / "clean"))
    checks.append(_check("T13.3", "Killed mid-agent, reported interrupted, resumed to the same edit as an uninterrupted run",
                         reached and status_after_kill == "interrupted" and doc.get("status") in ("draft_ready", "awaiting_review") and same and int(doc.get("resume_attempts", 0)) == 1,
                         {"killed_during": a.kill_at_agent if reached else None, "status_after_kill": status_after_kill, "status_after_resume": doc.get("status"),
                          "resume_attempts": doc.get("resume_attempts"), "identical_to_uninterrupted": same, "resume_error": resumed.get("error")},
                         "interrupted -> resume -> draft identical to the clean run"))

    git = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=str(REPO_ROOT), check=False).stdout.strip()
    result = {"title": "T13 — usage limits and interruption recovery", "commit": git, "request": REQUEST, "checks": checks,
              "provider_state_after": {k: {kk: vv for kk, vv in v.items() if kk in ("kind", "until", "failures")} for k, v in (provider_state.get("providers") or {}).items()},
              "not_tested_live": "failover between two subscriptions: only Codex is permitted in this release (others blocked for billing safety)",
              "passed": all(c["passed"] for c in checks)}
    (out / "result.json").write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    md = [f"# {result['title']}", "", f"- **commit:** {git}; **gate:** {'PASS' if result['passed'] else 'FAIL'}",
          f"- **not tested live:** {result['not_tested_live']}", "", "| Check | Result | Measured | Limit |", "|---|---|---|---|"]
    md += [f"| {c['id']} {c['name']} | {'PASS' if c['passed'] else 'FAIL'} | {json.dumps(c['value'], default=str)[:400]} | {c['threshold']} |" for c in checks]
    (out / "result.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
