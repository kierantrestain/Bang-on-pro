# SPDX-FileCopyrightText: 2026 Bang On Pro Contributors
# SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
"""T14 — learning that measurably improves results, judged on a held-out production.

Three episodes of the owner's two-camera podcast (consecutive 37.5 s stretches of both cameras). Episodes 1 and 2
train, episode 3 is held out.

1. **Before learning:** episode 3 is edited with no learned preferences.
2. **The editor's corrections (simulated, labelled):** on episodes 1 and 2 the editor asks the camera director to hold
   shots at least 3.5 s, through the product's "rerun with changes" path (``department rerun <job> multicam_director
   --profile-overrides``), which records each as a correction.
3. **Learning:** ``department learn recurring`` must find the preference from the two jobs, and the editor approves it
   (a new, versioned profile).
4. **After learning:** episode 3 is edited again.
   - T14.1: it needs fewer of the editor's corrections (shots shorter than the editor's 3.5 s).
   - T14.2: nothing regresses: no QC errors added, speaker turns still open on the speaker.
   - T14.3: the learned preference carries its evidence (two jobs).
5. **Rollback (T14.4):** after ``department learn rollback --version 0`` episode 3 comes out exactly as before learning.

The learning store, preferences and reasoning settings live in the run's own folders; the editor's are never touched.
The corrections are a simulated editor applying one consistent rule, not a person.

Usage (macOS)::

    python -m tests.bangonpro.acceptance.run_t14 --media <dir with ep{1,2,3}_cam{1,2}.mp4> --model-dir <models> --work <dir> --out <dir>
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from tests.bangonpro.acceptance.run_acceptance import pick_project
from tests.bangonpro.acceptance.run_t3 import clip_rows
from tests.bangonpro.acceptance.run_t8 import Draft

REPO_ROOT = Path(__file__).resolve().parents[3]
PROFILE = "podcast_multicam"
EDITOR_MIN_SHOT = 3.5
BRIEF = "Edit this podcast: cut between the cameras to follow whoever is speaking, and remove the dead air."


def _check(cid: str, name: str, passed: bool | None, value, limit, detail: str = "") -> dict:
    return {"id": cid, "name": name, "passed": passed, "value": value, "threshold": limit, "detail": detail}


class Runner:
    def __init__(self, work: Path, model_dir: str, asr: str) -> None:
        self.work, self.model_dir, self.asr = work, model_dir, asr
        self.env = dict(os.environ)
        self.env["PYTHONPATH"] = str(REPO_ROOT) + os.pathsep + self.env.get("PYTHONPATH", "")
        self.env["BANGONPRO_PREFS_DIR"] = str(work / "prefs")
        self.env["BANGONPRO_INTEL_DIR"] = str(work / "intelligence")
        self.env["BANGONPRO_CONFIG_DIR"] = str(work / "config")

    def dept(self, *args: str, timeout: int = 3600) -> dict:
        p = subprocess.run([sys.executable, "-m", "bangonpro.ai_engine.department", *args], capture_output=True, text=True, timeout=timeout, env=self.env, check=False)
        out = p.stdout.strip()
        try:
            return json.loads(out[out.index("{"):]) if "{" in out else {"error": p.stderr[-1500:], "returncode": p.returncode}
        except json.JSONDecodeError:
            return {"error": (p.stderr or out)[-1500:], "returncode": p.returncode}

    def edit(self, media: Path, ep: int, job_id: str) -> Path:
        jobs = self.work / "jobs"
        shutil.rmtree(jobs / job_id, ignore_errors=True)
        self.dept("run", BRIEF, "--inputs", f"cam_1={media / f'ep{ep}_cam1.mp4'}", f"cam_2={media / f'ep{ep}_cam2.mp4'}", "--profile", PROFILE,
                  "--mode", "full_production_draft", "--job-root", str(jobs), "--job-id", job_id, "--model-dir", self.model_dir, "--asr-model", self.asr)
        return jobs / job_id


def measure(job: Path) -> dict:
    """The editor's rule (no shot under 3.5 s) and the things that must not regress."""
    d = Draft(job)
    spans = [(m0, m1) for m0, m1, _ in d.spans]
    lengths = [b - a for a, b in spans]
    short = [round(x, 2) for x in lengths[:-1] if x < EDITOR_MIN_SHOT - 0.05]  # the last shot ends with the programme
    doc = json.loads((job / "job.json").read_text(encoding="utf-8"))
    qc_errors = int(((doc.get("draft_qc") or {}).get("error_count")) or 0)
    fol = d.follow()
    return {"shots": len(lengths), "shots_under_editor_minimum": len(short), "short_lengths": short, "qc_errors": qc_errors, "status": doc.get("status"),
            "turns_opened": f"{fol['turns_opened']}/{fol['turn_count']}", "turns_ok": fol["turns_opened"] == fol["turn_count"],
            "speech_on_speaker": fol["speech_on_speaker"], "learning": (doc.get("agents") or {}).get("learning", {}).get("summary")}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--media", required=True)
    ap.add_argument("--model-dir", required=True)
    ap.add_argument("--asr-model", default="faster-whisper-small")
    ap.add_argument("--work", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    media, work, out = Path(a.media).expanduser(), Path(a.work).expanduser(), Path(a.out)
    for sub in ("prefs", "intelligence", "config"):
        shutil.rmtree(work / sub, ignore_errors=True)
    out.mkdir(parents=True, exist_ok=True)
    r = Runner(work, str(Path(a.model_dir).expanduser()), a.asr_model)

    before_job = r.edit(media, 3, "ep3_before")
    before = measure(before_job)
    before_rows = clip_rows(pick_project(before_job))

    corrections = []
    for ep in (1, 2):
        job = r.edit(media, ep, f"ep{ep}")
        res = r.dept("rerun", str(job), "multicam_director", "--profile-overrides", json.dumps({"min_shot_duration_sec": EDITOR_MIN_SHOT}))
        corrections.append({"episode": ep, "rerun_status": res.get("status"), "error": res.get("error")})
    found = r.dept("learn", "recurring", "--profile", PROFILE)
    sugg = [s for s in found.get("suggestions") or [] if "min_shot_duration_sec" in json.dumps(s.get("overlay"))]
    approved = r.dept("learn", "approve", "--profile", PROFILE, "--id", sugg[0]["suggestion_id"]) if sugg else {"error": "no suggestion"}

    after_job = r.edit(media, 3, "ep3_after")
    after = measure(after_job)

    rolled = r.dept("learn", "rollback", "--profile", PROFILE, "--version", "0")
    back_job = r.edit(media, 3, "ep3_rolled_back")
    back_rows = clip_rows(pick_project(back_job))

    checks = [
        _check("T14.1", "The held-out episode needs fewer of the editor's corrections", after["shots_under_editor_minimum"] < before["shots_under_editor_minimum"],
               {"before": before["shots_under_editor_minimum"], "after": after["shots_under_editor_minimum"], "before_lengths": before["short_lengths"],
                "after_lengths": after["short_lengths"]}, f"fewer shots under {EDITOR_MIN_SHOT} s than before learning"),
        _check("T14.2", "Nothing regresses on the held-out episode", after["qc_errors"] <= before["qc_errors"] and after["turns_ok"] >= before["turns_ok"]
               and after["status"] == before["status"],
               {"qc_errors": [before["qc_errors"], after["qc_errors"]], "turns_opened": [before["turns_opened"], after["turns_opened"]],
                "speech_on_speaker": [before["speech_on_speaker"], after["speech_on_speaker"]], "status": [before["status"], after["status"]]},
               "no QC errors added; turns still open on the speaker; same status"),
        _check("T14.3", "The learned preference is versioned and carries its evidence (two jobs)", bool(sugg) and (sugg[0].get("evidence") or {}).get("jobs", 0) >= 2
               and approved.get("new_version") is not None,
               {"suggestion": {k: sugg[0].get(k) for k in ("reason", "overlay", "evidence")} if sugg else None, "approved": approved, "corrections": corrections},
               "a suggestion from >= 2 jobs, approved into a new version"),
        _check("T14.4", "Rollback restores the edit from before learning exactly", rolled.get("active_version") == 0 and back_rows == before_rows,
               {"active_version_after_rollback": rolled.get("active_version"), "identical_to_before": back_rows == before_rows}, "version 0; identical clips"),
    ]
    git = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=str(REPO_ROOT), check=False).stdout.strip()
    result = {"title": "T14 — learning with a held-out production", "commit": git, "profile": PROFILE, "editor_rule": f"no shot under {EDITOR_MIN_SHOT} s (simulated editor)",
              "before": before, "after": after, "checks": checks, "passed": all(c["passed"] for c in checks)}
    (out / "result.json").write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    md = [f"# {result['title']}", "", f"- **commit:** {git}; **gate:** {'PASS' if result['passed'] else 'FAIL'}; **editor:** {result['editor_rule']}", "",
          "| Check | Result | Measured | Limit |", "|---|---|---|---|"]
    md += [f"| {c['id']} {c['name']} | {'PASS' if c['passed'] else 'FAIL'} | {json.dumps(c['value'], default=str)[:500]} | {c['threshold']} |" for c in checks]
    (out / "result.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
