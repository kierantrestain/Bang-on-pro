# SPDX-FileCopyrightText: 2026 Bang On Pro Contributors
# SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
"""T3 — free-form requests on clip 1, each judged on the emitted timeline and undone as one step.

Every request runs through the same path as the app's revision box (``department revise``: the built-in
rules first, the Director for anything else), on the same T1 draft, one after another. After each request:

* the edited draft is judged from files only, with the harness's own transcription (``independent_words``)
  and measured word edges: the T1 integrity checks (format, no gaps, picture = sound, no clipped word) plus
  one check of what the request asked for;
* ``department undo-revision`` must restore the draft's cut exactly (every clip entry on every track), so
  each request is undoable as one step, and the next request starts from the same draft.

Usage (macOS)::

    python -m tests.bangonpro.acceptance.run_t3 --job-dir <T1 draft job> --source FX3_20261107_7580.MP4 \\
        --model-dir ~/Library/Caches/BangOnPro/models --out docs/evidence/v1.8/phase2/T3/run [--only 1 5 9]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import defusedxml.ElementTree as ET

from tests.bangonpro.acceptance.checks import clip_map, source_to_timeline, t1_checks
from tests.bangonpro.acceptance.measure import (
    acoustic_words,
    decode_audio,
    independent_words,
    normal_word,
    probe,
    window_db,
)
from tests.bangonpro.acceptance.run_acceptance import pick_project
from tests.bangonpro.acceptance.timeline_inspect import Timeline, read_kdenlive

REPO_ROOT = Path(__file__).resolve().parents[3]
INTEGRITY = ("T1.1", "T1.3c", "T1.4", "T1.5")
DEAD_AIR_SEC = 1.0  # a silent stretch over 1 s in dialogue is dead air
FILLERS = {"um", "umm", "uh", "uhh", "er", "erm", "ah", "hmm", "mm"}
PUNCHY_RANGE = (20.0, 40.0)  # seconds on the T1 draft timeline (the "Think about what that means… television" stretch)

REQUESTS: list[dict] = [
    {"id": 1, "text": "cut all the silences", "check": "silences"},
    {"id": 2, "text": "remove the dead air", "check": "dead_air"},
    {"id": 3, "text": "remove the ums", "check": "ums"},
    {"id": 4, "text": "make it tighter", "check": "tighter"},
    {"id": 5, "text": "move the bit about Netflix to the start", "check": "netflix_first"},
    {"id": 6, "text": "zoom in when I say 'not even close'", "check": "zoom"},
    {"id": 7, "text": "add a title that says Why YouTube Won TV", "check": "title"},
    {"id": 8, "text": "end on the line about the gap", "check": "ends_on_gap"},
    {"id": 9, "text": "make three vertical shorts", "check": "shorts"},
    {"id": 10, "text": "make this part punchier", "check": "range_only", "range": PUNCHY_RANGE},
]


def department(*args: str, timeout: int = 1800) -> dict:
    """Run ``python -m bangonpro.ai_engine.department`` and return its JSON output."""
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT) + os.pathsep + os.environ.get("PYTHONPATH", "")}
    # Test runs learn into their own store: the editor's learned skills and preferences are never read or changed
    # (V1.8: a skill learned from one draft replayed on a test request and cut through a word).
    env.setdefault("BANGONPRO_INTEL_DIR", str(Path(os.environ.get("BANGONPRO_TEST_LEARNING_DIR", "/tmp/bop-acceptance-learning")) / "intelligence"))
    env.setdefault("BANGONPRO_PREFS_DIR", str(Path(os.environ.get("BANGONPRO_TEST_LEARNING_DIR", "/tmp/bop-acceptance-learning")) / "prefs"))
    p = subprocess.run([sys.executable, "-m", "bangonpro.ai_engine.department", *args], capture_output=True, text=True, timeout=timeout, env=env, check=False)
    out = p.stdout.strip()
    try:
        return json.loads(out[out.index("{"):]) if "{" in out else {"error": p.stderr[-2000:], "returncode": p.returncode}
    except json.JSONDecodeError:
        return {"error": (p.stderr or out)[-2000:], "returncode": p.returncode}


def clip_rows(path: Path) -> list[tuple]:
    """Every clip entry of every playlist: the cut, independent of ids the emitter regenerates."""
    root = ET.parse(path).getroot()
    return [(pl.get("id"), e.get("producer"), e.get("in"), e.get("out")) for pl in root.iter("playlist") for e in pl.findall("entry")]


def programme_words(tl: Timeline, words: list[dict]) -> list[dict]:
    """Source words that play in the programme, with their timeline times, in programme order."""
    a1 = tl.primary("audio") or tl.primary("video")
    if a1 is None:
        return []
    cmap = clip_map(tl, a1.clips)
    out = []
    for w in words:
        a, b = source_to_timeline(cmap, w["start"]), source_to_timeline(cmap, w["end"])
        if a is not None and b is not None and b >= a:
            out.append({**w, "tl_start": a, "tl_end": b})
    return sorted(out, key=lambda w: w["tl_start"])


def find_phrase(pw: list[dict], phrase: str) -> dict | None:
    toks = [normal_word(t) for t in phrase.split()]
    norm = [normal_word(w["word"]) for w in pw]
    for i in range(len(norm) - len(toks) + 1):
        if norm[i:i + len(toks)] == toks:
            return {"tl_start": pw[i]["tl_start"], "tl_end": pw[i + len(toks) - 1]["tl_end"]}
    return None


def zoom_keyframes(path: Path, tl: Timeline) -> list[tuple[float, float]]:
    """(timeline second, scale) of every keyframed rectangle on the picture tracks' clips (scale 1 = full frame)."""
    root = ET.parse(path).getroot()
    v_playlists = {t.playlist_id for t in tl.tracks if t.kind == "video"}
    fps = float(tl.fps)
    out = []
    for pl in root.iter("playlist"):
        if pl.get("id") not in v_playlists:
            continue
        pos = 0
        for item in pl:
            if item.tag == "blank":
                pos += int(float(item.get("length", 0) or 0)) if str(item.get("length", "0")).isdigit() else 0
                continue
            if item.tag != "entry":
                continue
            n = int(item.get("out", 0)) - int(item.get("in", 0)) + 1 if str(item.get("out", "0")).lstrip("-").isdigit() else 0
            for flt in item.iter("filter"):
                for prop in flt.findall("property"):
                    txt = (prop.text or "").strip()
                    if not re.match(r"^-?\d+[~|]?=", txt):
                        continue
                    for kf in txt.split(";"):
                        m = re.match(r"^(-?\d+)[~|]?=(.*)$", kf.strip())
                        if not m:
                            continue
                        nums = re.findall(r"-?\d+(?:\.\d+)?%?", m.group(2))
                        if len(nums) < 4:
                            continue
                        w = nums[2]
                        scale = float(w.rstrip("%")) / 100.0 if w.endswith("%") else float(w) / tl.width
                        out.append(((pos + int(m.group(1))) / fps, round(scale, 4)))
            pos += max(0, n)
    return out


def cut_points(tl: Timeline) -> list[float]:
    """Timeline seconds where one picture clip ends and the next begins."""
    v1 = tl.primary("video")
    return [round(tl.sec(c.tl_start), 3) for c in (v1.clips[1:] if v1 else [])]


def title_texts(path: Path) -> list[str]:
    """Text of every title producer placed on a track."""
    root = ET.parse(path).getroot()
    placed = {e.get("producer") for pl in root.iter("playlist") for e in pl.findall("entry")}
    out = []
    for prod in root.iter("producer"):
        props = {p.get("name"): (p.text or "") for p in prod.findall("property")}
        if prod.get("id") in placed and props.get("mlt_service") in ("kdenlivetitle", "qtext", "dynamictext"):
            out.append(re.sub(r"<[^>]+>", " ", props.get("xmldata") or props.get("text") or props.get("argument") or ""))
    return out


def judge(req: dict, job_dir: Path, base: dict, raw_words: list[dict], words: list[dict], src_info, pcm) -> list[dict]:
    """The request's own check plus the T1 integrity checks, on the edited draft.

    ``raw_words`` go to the T1 checks (which refine them on the sound themselves); ``words`` are the same words
    already refined, for this request's own checks.
    """
    proj = pick_project(job_dir)
    tl = read_kdenlive(proj)
    t1 = {c["id"]: c for c in t1_checks(tl, src_info, raw_words, pcm)}
    checks = [dict(t1[i]) for i in INTEGRITY if i in t1]
    pw = programme_words(tl, words)
    dur = tl.sec(tl.duration_frames)
    kind = req["check"]

    def add(name: str, passed: bool | None, value, limit, detail: str = "") -> None:
        checks.append({"id": f"T3.{req['id']}", "name": name, "passed": passed, "value": value, "threshold": limit, "detail": detail})

    if kind == "silences":
        for cid in ("T1.2", "T1.3", "T1.3b"):
            checks.append(dict(t1[cid]))
    elif kind == "dead_air":
        longest = t1["T1.3b"]["value"]
        add("No dead air (silent stretch over 1 s) remains", longest is not None and longest <= DEAD_AIR_SEC, longest, DEAD_AIR_SEC, t1["T1.3b"]["detail"])
    elif kind == "ums":
        lost = [w["word"] for w in base["programme_words"] if normal_word(w["word"]) not in FILLERS
                and not any(abs(x["start"] - w["start"]) < 0.05 for x in pw)]
        left = [w["word"] for w in pw if normal_word(w["word"]) in FILLERS]
        add("No filler remains and no other word is removed", not left and not lost, {"fillers_left": len(left), "words_lost": len(lost)}, "0 / 0",
            f"the source has {base['source_fillers']} filler(s) the harness can hear; lost: {lost[:6]}")
    elif kind == "tighter":
        add("The programme is shorter", dur < base["duration"] - 0.02, round(dur, 3), f"< {base['duration']:.3f}")
    elif kind == "netflix_first":
        hit = find_phrase(pw, "Netflix, 7.7%") or find_phrase(pw, "Netflix 7 .7%") or next(({"tl_start": w["tl_start"]} for w in pw if normal_word(w["word"]) in ("77", "7")), None)
        before = base["netflix_77_at"]
        add("The Netflix passage ('Netflix, 7.7%…') plays in the first 10 s", hit is not None and hit["tl_start"] <= 10.0,
            None if hit is None else round(hit["tl_start"], 2), "<= 10 s", f"was at {before:.2f} s on the draft")
    elif kind == "zoom":
        ph = find_phrase(pw, "not even close")
        kfs = zoom_keyframes(proj, tl)
        if ph is None:
            add("Zoom in when 'not even close' is said", False, None, "scale > 1.02 near the phrase", "the phrase is no longer in the programme")
        else:
            near = [s for t, s in kfs if ph["tl_start"] - 0.75 <= t <= ph["tl_end"] + 1.5]
            add("Zoom in when 'not even close' is said", bool(near) and max(near) > 1.02, max(near) if near else None, "scale > 1.02 from 0.75 s before to 1.5 s after",
                f"phrase at {ph['tl_start']:.2f}-{ph['tl_end']:.2f} s; keyframes near it: {near[:6]}")
    elif kind == "title":
        texts = title_texts(proj)
        ok = any(normal_word("Why YouTube Won TV") in normal_word(t) for t in texts)
        add("A title saying 'Why YouTube Won TV' is on the timeline", ok, len(texts), ">= 1 with the text", "; ".join(t.strip()[:60] for t in texts)[:200])
    elif kind == "ends_on_gap":
        last = pw[-1]["word"] if pw else None
        add("The programme ends on the line about the gap", last is not None and normal_word(last) == "gap", last, "'gap'",
            " ".join(w["word"] for w in pw[-6:]))
    elif kind == "shorts":
        man = job_dir / "draft" / "delivery_manifest.json"
        dels = [d for d in (json.loads(man.read_text(encoding="utf-8")).get("deliverables", []) if man.is_file() else []) if d.get("kind") == "vertical_clip"]
        good = []
        for d in dels:
            p = Path(d.get("project", ""))
            if p.is_file():
                vt = read_kdenlive(p)
                spoken = len(programme_words(vt, words))
                if vt.height > vt.width and abs(vt.width / vt.height - 9 / 16) < 0.01 and vt.sec(vt.duration_frames) >= 5.0 and spoken >= 5:
                    good.append(f"{vt.width}x{vt.height} {vt.sec(vt.duration_frames):.1f}s {spoken} words")
        add("Three vertical (9:16) shorts with speech", len(good) >= 3, len(good), ">= 3", "; ".join(good))
    elif kind == "range_only":
        a, b = req["range"]
        base_pw = base["programme_words"]
        pre_same = all(any(abs(x["start"] - w["start"]) < 0.05 and abs(x["tl_start"] - w["tl_start"]) < 0.02 for x in pw) for w in base_pw if w["tl_end"] <= a - 0.05)
        after_base = [w for w in base_pw if w["tl_start"] >= b + 0.05]
        shift = None
        post_same = True
        for w in after_base:
            m = next((x for x in pw if abs(x["start"] - w["start"]) < 0.05), None)
            if m is None:
                post_same = False
                break
            d = m["tl_start"] - w["tl_start"]
            shift = d if shift is None else shift
            post_same = post_same and abs(d - shift) < 0.02
        inside_before = b - a
        inside_after = (b + (shift or 0.0)) - a
        # T3's requirement is that only the range changes. "Punchier" may tighten it, re-cut it or re-frame it
        # (punch-ins): any of these inside, nothing outside. (Earlier harness versions demanded "shorter" only.)
        shorter = inside_after < inside_before - 0.02
        reframed = [round(t, 2) for t, sc in zoom_keyframes(proj, tl) if a - 0.05 <= t <= b + (shift or 0.0) + 0.05 and sc > 1.02]
        base_cuts = sum(1 for c in base["cut_points"] if a < c < b)
        cuts_now = sum(1 for c in cut_points(tl) if a < c < b + (shift or 0.0))
        changed = shorter or bool(reframed) or cuts_now != base_cuts
        add("Only the selected range changes (tighter, re-cut or re-framed)", pre_same and post_same and changed,
            {"before_range_unchanged": pre_same, "after_range_unchanged": post_same, "range_sec": [round(inside_before, 2), round(inside_after, 2)],
             "punch_ins_inside": reframed, "cuts_inside": [base_cuts, cuts_now]},
            "outside identical; inside changed", f"selection {a}-{b} s on the draft")
    return checks


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--job-dir", required=True, help="a T1 draft job (run_acceptance t1 --run)")
    ap.add_argument("--source", required=True)
    ap.add_argument("--model-dir", required=True)
    ap.add_argument("--asr-model", default="faster-whisper-small")
    ap.add_argument("--cache-dir", default=None)
    ap.add_argument("--out", required=True)
    ap.add_argument("--only", nargs="*", type=int, default=None)
    a = ap.parse_args(argv)

    job = Path(a.job_dir).expanduser()
    src = Path(a.source).expanduser()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    raw_words = independent_words(src, Path(a.model_dir).expanduser(), a.asr_model, cache_dir=Path(a.cache_dir).expanduser() if a.cache_dir else out / "cache")
    pcm = decode_audio(src)
    words = acoustic_words(raw_words, window_db(pcm))
    info = probe(src)
    base_proj = pick_project(job)
    base_tl = read_kdenlive(base_proj)
    base_rows = clip_rows(base_proj)
    base_pw = programme_words(base_tl, words)
    nf = find_phrase(base_pw, "Netflix, 7.7%") or next(({"tl_start": w["tl_start"]} for w in base_pw if normal_word(w["word"]) in ("77", "7")), {"tl_start": float("nan")})
    base = {"duration": base_tl.sec(base_tl.duration_frames), "programme_words": base_pw, "netflix_77_at": nf["tl_start"], "cut_points": cut_points(base_tl),
            "source_fillers": sum(1 for w in words if normal_word(w["word"]) in FILLERS)}

    rows = []
    for req in REQUESTS:
        if a.only and req["id"] not in a.only:
            continue
        t0 = time.monotonic()
        args = ["revise", str(job), req["text"]]
        if req.get("range"):
            args += ["--range-timeline", str(req["range"][0]), str(req["range"][1])]
        res = department(*args)
        wall = round(time.monotonic() - t0, 1)
        # The built-in rules return their revision record itself; the Director path returns {"path": ..., ...}.
        if "path" in res:
            how = str(res["path"])
            rev = res["revision"] if isinstance(res.get("revision"), dict) else {}
            status = rev.get("status") if how == "rules" else res.get("status")
        else:
            how, rev = ("rules", res) if "plan" in res else ("error", {})
            status = res.get("status") or res.get("error", "?")
        result = res.get("result") or {}
        try:
            checks = judge(req, job, base, raw_words, words, info, pcm)
        except Exception as exc:  # noqa: BLE001 - a broken draft is a failed request, reported with its reason
            checks = [{"id": f"T3.{req['id']}", "name": "Edited draft could be read", "passed": False, "value": None, "threshold": None, "detail": f"{type(exc).__name__}: {exc}"}]
        undo = department("undo-revision", str(job))
        restored = clip_rows(pick_project(job)) == base_rows
        if not restored and "error" in undo:
            restored = clip_rows(pick_project(job)) == base_rows
        passed = all(c["passed"] is not False for c in checks) and restored
        rows.append({"id": req["id"], "request": req["text"], "range": req.get("range"), "path": how, "status": status, "wall_sec": wall,
                     "edits": result.get("edits"), "understanding": next((t.get("understanding") for t in reversed(res.get("trace") or []) if t.get("understanding")), None),
                     "message": (rev.get("message") or res.get("message") or "")[:300], "checks": checks, "undo_restored_exactly": restored,
                     "undo": {k: undo.get("undone", undo).get(k) for k in ("revision", "kind", "edits_undone")} if isinstance(undo.get("undone", undo), dict) else undo,
                     "passed": passed})
        print(f"T3.{req['id']:<2} {'PASS' if passed else 'FAIL'}  {req['text']!r}  path={how} status={status} undo={'exact' if restored else 'NOT exact'} ({wall}s)", flush=True)
        for c in checks:
            if c["passed"] is False:
                print(f"       FAIL {c['id']} {c['name']}: {c['value']} (limit {c['threshold']}) {c['detail']}"[:400], flush=True)

    git = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=str(REPO_ROOT), check=False).stdout.strip()
    doc = {"title": "T3 — free-form requests on clip 1", "source": src.name, "draft": base_proj.name, "commit": git,
           "draft_duration_sec": round(base["duration"], 3), "requests": rows, "passed": bool(rows) and all(r["passed"] for r in rows)}
    (out / "result.json").write_text(json.dumps(doc, indent=2, default=str), encoding="utf-8")
    md = [f"# {doc['title']}", "", f"- **source:** {src.name}; **draft:** T1 draft, {base['duration']:.3f} s; **commit:** {git}",
          f"- **gate:** {'PASS' if doc['passed'] else 'FAIL'} ({sum(r['passed'] for r in rows)}/{len(rows)})", "",
          "| # | Request | Path | Request check | Integrity (T1.1/3c/4/5) | Undo restores the cut | Result |", "|---|---|---|---|---|---|---|"]
    for r in rows:
        own = [c for c in r["checks"] if c["id"].startswith("T3.") or c["id"] in ("T1.2", "T1.3", "T1.3b")]
        integ = [c for c in r["checks"] if c["id"] in INTEGRITY]
        own_s = "; ".join(f"{'PASS' if c['passed'] else 'FAIL'} {c['name']} ({c['value']})" for c in own)
        integ_s = "PASS" if all(c["passed"] is not False for c in integ) else "FAIL: " + ", ".join(c["id"] for c in integ if c["passed"] is False)
        rng = f" (selection {r['range'][0]}-{r['range'][1]} s)" if r.get("range") else ""
        md.append(f"| {r['id']} | \"{r['request']}\"{rng} | {r['path']} ({r['status']}) | {own_s} | {integ_s} | {'yes' if r['undo_restored_exactly'] else 'NO'} | **{'PASS' if r['passed'] else 'FAIL'}** |")
    (out / "result.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(out / "result.md")
    return 0 if doc["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
