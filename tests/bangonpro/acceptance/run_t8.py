# SPDX-FileCopyrightText: 2026 Bang On Pro Contributors
# SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
"""T8 — multi-camera, judged on the delivered files of department jobs on the T8 podcast.

* T8.1 the angles are synced to within 1 frame. The two podcast cameras carry the same sound and were already
  aligned, so a job runs with a copy of camera 2 shifted by a known number of frames: that shift is the truth.
  On the delivered Kdenlive project every picture clip must show the source frame the true shift predicts for
  the moment the dialogue track plays there (each clip's first and last frame), and the reported offset must
  equal the shift.
* T8.2 cuts follow the active speaker: every speaker turn of 2 s or more opens on the speaker's camera within
  1 s, and most speech (>= 70%) is shown on the speaker's camera (the rest are cutaways to the listeners).
  The speaker map is checked against one turn of each voice verified by eye (data/t8_speakers_verified.json).
* T8.3 wide shots on crosstalk: no wide was shot, so a three-camera version adds a synthetic wide (both
  cameras side by side, the same sound); at least 80% of the crosstalk is shown on it.
* T8.4 "more reaction shots" (the revision box path) increases the cutaways to listeners, and turns still
  open on the speaker; the revision is then undone and the cut must come back exactly.

Usage (macOS)::

    python -m tests.bangonpro.acceptance.run_t8 --job <2-camera job> --sync-job <job with the shifted copy> \\
        --shifted-camera cam_2 --shift-frames 34 --wide-job <3-camera job> --wide-camera cam_3 --out <dir>
"""

from __future__ import annotations

import argparse
import json
import subprocess
from fractions import Fraction
from pathlib import Path

from tests.bangonpro.acceptance.run_acceptance import pick_project
from tests.bangonpro.acceptance.run_t3 import clip_rows, department
from tests.bangonpro.acceptance.timeline_inspect import Timeline, read_kdenlive

REPO_ROOT = Path(__file__).resolve().parents[3]
DATA = Path(__file__).resolve().parent / "data" / "t8_speakers_verified.json"
MIN_TURN_SEC = 2.0
OPEN_WITHIN_SEC = 1.0
SPEECH_ON_SPEAKER_MIN = 0.70
CROSSTALK_ON_WIDE_MIN = 0.80


def _check(cid: str, name: str, passed: bool | None, value, limit, detail: str = "") -> dict:
    return {"id": cid, "name": name, "passed": passed, "value": value, "threshold": limit, "detail": detail}


class Draft:
    """A delivered draft: picture and dialogue clips on the master clock (via the dialogue track)."""

    def __init__(self, job: Path) -> None:
        self.job = job
        self.draft = job / "draft"
        self.tl: Timeline = read_kdenlive(pick_project(job))
        self.fps = Fraction(self.tl.fps_num, self.tl.fps_den)
        inv = json.loads((self.draft / "media_inventory.json").read_text(encoding="utf-8"))
        self.cam_of = {str(Path(i["path"]).resolve()): i["camera_id"] for i in inv["inputs"]}
        st = json.loads((self.draft / "analysis_state.json").read_text(encoding="utf-8"))
        self.offsets = {k: float(v) for k, v in (st.get("sync_result") or {}).get("offsets_sec", {}).items()}
        self.offset_frames = {k: int(v) for k, v in (st.get("sync_result") or {}).get("offsets_project_frames", {}).items()}
        self.v1 = self.tl.primary("video").clips
        self.a1 = self.tl.primary("audio").clips
        doc = json.loads((self.draft / "transcript.json").read_text(encoding="utf-8"))
        self.segments = [s for s in doc["segments"] if not s.get("deleted")]
        self.speakers = {s["speaker_id"]: s for s in doc.get("speakers", [])}
        p = self.draft / "active_speakers.json"
        self.asd = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
        # picture spans on the master clock
        self.spans: list[tuple[float, float, str]] = []
        for c in self.v1:
            m0, m1 = self.master_at(c.tl_start), self.master_at(c.tl_end - 1)
            if m0 is not None and m1 is not None:
                self.spans.append((m0, m1 + float(1 / self.fps), self.cam(c.resource)))

    def cam(self, resource: str) -> str:
        return self.cam_of.get(str(Path(resource).resolve()), resource)

    def audio_src_at(self, f: int) -> tuple[str, int] | None:
        c = next((c for c in self.a1 if c.tl_start <= f < c.tl_end), None)
        return None if c is None else (self.cam(c.resource), c.src_in + (f - c.tl_start))

    def master_at(self, f: int) -> float | None:
        a = self.audio_src_at(f)
        return None if a is None else float(Fraction(a[1]) / self.fps) - self.offsets.get(a[0], 0.0)

    def on_screen(self, t: float) -> str | None:
        return next((cam for m0, m1, cam in self.spans if m0 - 1e-6 <= t < m1), None)

    def kept(self, t: float) -> bool:
        return self.on_screen(t) is not None

    def turns(self) -> list[dict]:
        out: list[dict] = []
        for s in sorted(self.segments, key=lambda x: x["start_sec"]):
            if out and out[-1]["speaker_id"] == s["speaker_id"] and s["start_sec"] - out[-1]["end"] < 1.0:
                out[-1]["end"] = max(out[-1]["end"], s["end_sec"])
                out[-1]["cams"][s["camera_id"]] = out[-1]["cams"].get(s["camera_id"], 0.0) + s["end_sec"] - s["start_sec"]
            else:
                out.append({"speaker_id": s["speaker_id"], "start": s["start_sec"], "end": s["end_sec"], "cams": {s["camera_id"]: s["end_sec"] - s["start_sec"]}})
        for t in out:
            t["camera_id"] = max(t["cams"], key=t["cams"].get)
        return out

    def samples(self, a: float, b: float, step: float = 0.04) -> list[float]:
        n = max(1, int((b - a) / step))
        return [a + i * step for i in range(n)]

    def follow(self, allowed_extra: set[str] = frozenset()) -> dict:
        """Turn openings on the speaker's camera, and the share of speech shown on it."""
        rows, opened = [], 0
        for t in self.turns():
            if t["end"] - t["start"] < MIN_TURN_SEC:
                continue
            kept = [x for x in self.samples(t["start"], t["end"]) if self.kept(x)]
            if not kept:
                continue
            first = kept[0]
            window = [x for x in kept if x <= first + OPEN_WITHIN_SEC]
            ok = any(self.on_screen(x) in ({t["camera_id"]} | set(allowed_extra)) for x in window)
            opened += ok
            rows.append({"speaker": self.speakers.get(t["speaker_id"], {}).get("display_name", t["speaker_id"]), "start": round(t["start"], 2),
                         "end": round(t["end"], 2), "camera": t["camera_id"], "on_screen_at_open": self.on_screen(first), "opened_on_speaker": ok})
        on = tot = 0.0
        for s in self.segments:
            for x in self.samples(s["start_sec"], s["end_sec"]):
                cam = self.on_screen(x)
                if cam is None:
                    continue
                tot += 1
                on += cam == s["camera_id"]
        return {"turns": rows, "turns_opened": opened, "turn_count": len(rows), "speech_on_speaker": round(on / tot, 4) if tot else None}

    def cutaways(self) -> int:
        """Shots of a camera that is not the speaker's while that speaker talks (listener / reaction shots)."""
        n = 0
        for m0, m1, cam in self.spans:
            talk: dict[str, float] = {}
            for s in self.segments:
                o = min(m1, s["end_sec"]) - max(m0, s["start_sec"])
                if o > 0:
                    talk[s["camera_id"]] = talk.get(s["camera_id"], 0.0) + o
            if talk and sum(talk.values()) >= 0.5 * (m1 - m0) and talk.get(cam, 0.0) < 0.25 * sum(talk.values()):
                n += 1
        return n


def sync_check(d: Draft, shifted: str, shift_frames: int) -> dict:
    """Every picture clip shows the frame the true shift predicts for what the dialogue plays at that point."""
    errs = []
    for c in d.v1:
        cam = d.cam(c.resource)
        for f in (c.tl_start, c.tl_end - 1):
            a = d.audio_src_at(f)
            if a is None:
                continue
            a_cam, a_src = a
            # truth on the unshifted camera's clock: the shifted copy's frame n is that camera's frame n + shift
            a_true = a_src + (shift_frames if a_cam == shifted else 0)
            v_true = c.src_in + (f - c.tl_start) + (shift_frames if cam == shifted else 0)
            errs.append(abs(v_true - a_true))
    reported = d.offset_frames.get(shifted)
    return {"clips_checked": len(d.v1), "points": len(errs), "max_error_frames": max(errs) if errs else None,
            "reported_offset_frames": reported, "true_offset_frames": -shift_frames}


def identity_check(d: Draft) -> tuple[bool, list[dict]]:
    truth = json.loads(DATA.read_text(encoding="utf-8"))
    rows, ok_all = [], True
    for v in truth["turns"]:
        talk: dict[str, float] = {}
        for s in d.segments:
            o = min(v["end_sec"], s["end_sec"]) - max(v["start_sec"], s["start_sec"])
            if o > 0:
                talk[s["speaker_id"]] = talk.get(s["speaker_id"], 0.0) + o
        sid = max(talk, key=talk.get) if talk else None
        name = d.speakers.get(sid, {}).get("display_name") if sid else None
        face = ((d.asd.get("speakers") or {}).get(name) or {}).get("face") or {}
        cam = ((d.asd.get("speakers") or {}).get(name) or {}).get("camera_id")
        ok = cam == v["camera_id"] and face.get("x") is not None and abs(float(face["x"]) - float(v["face_x"])) <= 0.08
        ok_all = ok_all and ok
        rows.append({"turn": [v["start_sec"], v["end_sec"]], "verified": f"{v['camera_id']} x~{v['face_x']}", "detected_speaker": name,
                     "detected": f"{cam} x={face.get('x')}", "ok": ok})
    return ok_all, rows


def crosstalk_on(d: Draft, cam: str) -> dict:
    on = tot = 0.0
    for s in d.segments:
        if not s.get("is_overlap"):
            continue
        for x in d.samples(s["start_sec"], s["end_sec"]):
            c = d.on_screen(x)
            if c is None:
                continue
            tot += 1
            on += c == cam
    return {"crosstalk_sec": round(tot * 0.04, 2), "on_wide": round(on / tot, 4) if tot else None}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--job", required=True)
    ap.add_argument("--sync-job", required=True)
    ap.add_argument("--shifted-camera", default="cam_2")
    ap.add_argument("--shift-frames", type=int, required=True)
    ap.add_argument("--wide-job", required=True)
    ap.add_argument("--wide-camera", default="cam_3")
    ap.add_argument("--out", required=True)
    ap.add_argument("--skip-revision", action="store_true")
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    checks: list[dict] = []

    sd = Draft(Path(a.sync_job).expanduser())
    sc = sync_check(sd, a.shifted_camera, a.shift_frames)
    checks.append(_check("T8.1", "Angles synced to within 1 frame (camera 2 copy shifted by a known amount)",
                         sc["max_error_frames"] is not None and sc["max_error_frames"] <= 1 and sc["reported_offset_frames"] == sc["true_offset_frames"], sc,
                         "<= 1 frame at every clip edge; reported offset = true shift"))

    d = Draft(Path(a.job).expanduser())
    fol = d.follow()
    ident_ok, ident = identity_check(d)
    checks.append(_check("T8.2", "Cuts follow the active speaker",
                         fol["turn_count"] > 0 and fol["turns_opened"] == fol["turn_count"] and (fol["speech_on_speaker"] or 0) >= SPEECH_ON_SPEAKER_MIN and ident_ok,
                         {"turns_opened_on_speaker": f"{fol['turns_opened']}/{fol['turn_count']}", "speech_on_speaker": fol["speech_on_speaker"],
                          "identity_verified": f"{sum(r['ok'] for r in ident)}/{len(ident)}", "speakers": len(d.speakers),
                          "how_found": (d.asd.get("why") or "")[:120]},
                         f"every turn >= {MIN_TURN_SEC:.0f} s opens on the speaker within {OPEN_WITHIN_SEC:.0f} s; speech on speaker >= {SPEECH_ON_SPEAKER_MIN:.0%}; identity matches the eye check",
                         "; ".join(f"{r['speaker']} {r['start']}-{r['end']} opened on {r['on_screen_at_open']} (speaker on {r['camera']})" for r in fol["turns"] if not r["opened_on_speaker"])[:300]))

    wd = Draft(Path(a.wide_job).expanduser())
    ct = crosstalk_on(wd, a.wide_camera)
    wfol = wd.follow(allowed_extra={a.wide_camera})
    roles = json.loads((wd.draft / "camera_plan.json").read_text(encoding="utf-8")).get("roles_of_these_cameras", {})
    checks.append(_check("T8.3", "Wide shots on crosstalk (three cameras: the two shot + a synthetic side-by-side wide)",
                         ct["on_wide"] is not None and ct["on_wide"] >= CROSSTALK_ON_WIDE_MIN and roles.get(a.wide_camera) == "wide",
                         {**ct, "role_given_to_the_wide": roles.get(a.wide_camera), "turns_opened_on_speaker_or_wide": f"{wfol['turns_opened']}/{wfol['turn_count']}"},
                         f">= {CROSSTALK_ON_WIDE_MIN:.0%} of crosstalk on the wide; the wide recognised from the faces it frames"))

    if not a.skip_revision:
        base_rows = clip_rows(pick_project(d.job))
        before = d.cutaways()
        res = department("revise", str(d.job), "more reaction shots")
        after_d = Draft(d.job)
        after = after_d.cutaways()
        afol = after_d.follow()
        undo = department("undo-revision", str(d.job))
        restored = clip_rows(pick_project(d.job)) == base_rows
        how = str(res.get("path") or ("rules" if "plan" in res else res.get("error", "?")))[:80]
        checks.append(_check("T8.4", "\"more reaction shots\" increases them", after > before and afol["turns_opened"] == afol["turn_count"] and restored,
                             {"cutaways_before": before, "cutaways_after": after, "turns_opened_after": f"{afol['turns_opened']}/{afol['turn_count']}",
                              "speech_on_speaker_after": afol["speech_on_speaker"], "path": how, "undo_restored_exactly": restored,
                              "undo": (undo.get("undone") or {}).get("kind") if isinstance(undo.get("undone"), dict) else str(undo)[:80]},
                             "more cutaways to listeners; turns still open on the speaker; undo restores the cut"))

    git = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=str(REPO_ROOT), check=False).stdout.strip()
    result = {"title": "T8 — multi-camera", "jobs": {"two_cameras": d.job.name, "shifted_copy": sd.job.name, "with_wide": wd.job.name}, "commit": git,
              "speaker_turns": fol["turns"], "identity": ident, "checks": checks, "passed": all(c["passed"] for c in checks)}
    (out / "result.json").write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    md = [f"# {result['title']}", "", f"- **jobs:** {d.job.name} (2 cameras), {sd.job.name} (camera 2 shifted {a.shift_frames} frames), {wd.job.name} (+ synthetic wide); **commit:** {git}",
          f"- **gate:** {'PASS' if result['passed'] else 'FAIL'}", "", "| Check | Result | Measured | Limit | Detail |", "|---|---|---|---|---|"]
    for c in checks:
        md.append(f"| {c['id']} {c['name']} | {'PASS' if c['passed'] else 'FAIL'} | {json.dumps(c['value'], default=str)[:400]} | {c['threshold']} | {str(c['detail'])[:300]} |")
    md += ["", "## Speaker identity (eye check)", "", "| Turn (s) | Verified | Detected speaker | Detected seat | OK |", "|---|---|---|---|---|"]
    md += [f"| {r['turn'][0]}-{r['turn'][1]} | {r['verified']} | {r['detected_speaker']} | {r['detected']} | {'yes' if r['ok'] else 'NO'} |" for r in ident]
    (out / "result.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
