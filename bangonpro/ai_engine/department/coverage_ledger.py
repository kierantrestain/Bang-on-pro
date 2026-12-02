"""The brief's requirement ledger, verified on the emitted timeline (V1.8, T2).

Every instruction of the editor's brief (whole sentences and bullets; headings in capitals are context, not
instructions) gets one of three outcomes, decided only from evidence a reader can check in the draft:

* ``done``      - the timeline shows it, with the evidence and its timecodes;
* ``not_done``  - it is not on the timeline, and why;
* ``unchecked`` - no automatic check exists for it (for example "open with the strongest statement"): the
  editor judges it in the draft. Never reported as done.

A keyword match on the brief is not evidence: V1.7/V1.8 listed "Add a title card" as handled while the
timeline had no graphics at all.

SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from bangonpro.ai_engine.department.brief_coverage import _VERBS

# Capability keys and the words that ask for them. A sentence may ask for several; it is done only when all are.
CAPABILITIES: list[tuple[str, str]] = [
    ("title_card", r"\btitle(?:\s+card)?\b|opening title"),
    ("topic_cards", r"\btopic cards?\b|\bsection headings?\b|animated headings|introduce (?:the )?key sections"),
    ("callouts", r"\bcallouts?\b|highlight (?:a few )?important phrases"),
    ("diagrams", r"\bdiagrams?\b|numbered steps"),
    ("motion_graphics", r"\bmotion graphics\b"),
    ("captions", r"\bcaptions?\b|\bsubtitles?\b"),
    ("punch_ins", r"\bpunch[- ]?ins?\b|vary framing|\bzooms?\b"),
    ("dead_air", r"\bdead air\b|long pauses|tight pacing|tighten (?:the |up the )?(?:pauses|pacing|gaps)"),
    ("natural_pauses", r"natural pauses|let strong moments breathe"),
    ("setup", r"\bremove setup\b|\bsetup\b"),
    ("false_starts", r"false starts?|unnecessary repetition|\bretakes?\b"),
    ("loudness", r"\bloudness\b"),
    ("noise", r"background noise"),
    ("colour", r"\bexposure\b|white balance|skin tones?"),
    ("aspect", r"aspect ratio"),
    ("opening", r"\bopen with\b"),
    ("ending", r"\bend on\b"),
    ("editable_draft", r"editable draft"),
    ("clipped_words", r"clipped words|awkward cuts"),
    ("uncertain_words", r"uncertain words"),
    ("no_invention", r"never invent"),
    ("graphics_clear", r"clear of my face|overlapping graphics"),
]
_HEADING = re.compile(r"^[^a-z]*[A-Z]{3,}[^a-z]*$")
_JOIN = re.compile(r"\s+(?:and then|then)\s+|,?\s+and\s+(?=(?:" + _VERBS + r")\b)", re.IGNORECASE)
_ENUMERATOR = re.compile(r"(?m)(?:^|\s)\d{1,2}[.)](?=\s)")  # "1. Sets 2. Multiple cameras": list numbering, not a fact
_GRAPHIC_PREFIX = re.compile(r"^(title|topic|lower third|callout|stat|diagram|steps|list|quote|section)[^:]*:", re.IGNORECASE)


def instructions(brief: str) -> tuple[list[str], list[str]]:
    """``(instructions, headings)``: whole sentences and bullets; capitalised lines are headings (context)."""
    items: list[str] = []
    heads: list[str] = []
    for raw in (brief or "").splitlines():
        line = raw.strip().lstrip("•*-– ").strip()
        if not line:
            continue
        if _HEADING.match(line):
            heads.append(line)
            continue
        for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z])", line):
            # "Tighten the pauses and add zooms on every punchline" is two instructions; commas inside one
            # instruction ("clean bold typography, white text and one accent colour") are not split.
            for s in _JOIN.split(sentence):
                s = s.strip(" ,;")
                if len(re.findall(r"[A-Za-z']+", s)) >= 2:
                    items.append(s)
    return items, heads


def _tc(sec: float) -> str:
    m, s = divmod(max(0.0, float(sec)), 60.0)
    return f"{int(m)}:{s:04.1f}"


def _graphics(compiled: Any) -> list[dict[str, Any]]:
    """Every graphic on the timeline: kind, text, start/end seconds."""
    out = []
    fps = compiled.fps
    for c in compiled.v2_clips:
        p = c.params or {}
        if p.get("clip_kind") != "kdenlivetitle":
            continue
        name = str(p.get("display_name") or "")
        kind = str(p.get("graphic_kind") or "")
        if not kind:
            low = name.lower()
            kind = ("title_card" if low.startswith("title") else "topic_card" if low.startswith("topic") else
                    "lower_third" if low.startswith("lower third") else "title_card" if c.timeline_start / fps < 1.0 else "title")
        text = " ".join(str(p.get(k) or "") for k in ("title", "subtitle", "metric")).strip() or _GRAPHIC_PREFIX.sub("", name).strip()
        out.append({"kind": kind, "text": text, "start": c.timeline_start / fps, "end": (c.timeline_end_inclusive + 1) / fps})
    return out


def _zooms(compiled: Any) -> list[float]:
    """Timeline seconds where a picture clip carries a keyframed scale above 100% (a punch-in)."""
    out = []
    for c in compiled.v1_clips:
        for f in c.filters or []:
            for v in (f.get("properties") or {}).values():
                for m in re.finditer(r"(-?\d+)[~|]?=([-\d.%\s]+)", str(v)):
                    nums = re.findall(r"-?\d+(?:\.\d+)?%?", m.group(2))
                    if len(nums) >= 4:
                        w = nums[2]
                        scale = float(w.rstrip("%")) / 100.0 if w.endswith("%") else float(w) / max(1, compiled.width)
                        if scale > 1.02:
                            out.append(round((c.timeline_start + int(m.group(1))) / compiled.fps, 2))
    return sorted(set(out))


def _codes(doc: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for d in (doc.get("draft_qc") or {}).get("defects", []):
        out.setdefault(d["code"], []).append(d)
    return out


def _spoken_text(st: Any) -> str:
    return " ".join(str(s.text or "") for s in getattr(st, "transcript_segments", []) or []).lower()


def verify(brief: str, compiled: Any, doc: dict[str, Any], st: Any) -> list[dict[str, Any]]:
    """One ledger row per instruction: ``{text, status, evidence|reason, capabilities}``."""
    graphics = _graphics(compiled) if compiled is not None else []
    zooms = _zooms(compiled) if compiled is not None else []
    codes = _codes(doc)
    meta = getattr(st, "metadata", {}) or {}
    rc = meta.get("rough_cut_decisions") or {}
    spoken = _spoken_text(st)

    def kinds(*ks: str) -> list[dict[str, Any]]:
        return [g for g in graphics if g["kind"] in ks]

    def listed(gs: list[dict[str, Any]]) -> str:
        return "; ".join(f"'{g['text'][:40]}' {_tc(g['start'])}-{_tc(g['end'])}" for g in gs[:6])

    def title() -> tuple[str, str]:
        g = [x for x in kinds("title_card", "title", "opener") if x["start"] < 10.0]
        return ("done", f"title {listed(g)}") if g else ("not_done", "No title card is on the timeline: no title text was given in the brief or the show profile, and none was chosen.")

    def topics() -> tuple[str, str]:
        g = kinds("topic_card", "section_heading", "chapter_card")
        if len(g) >= 2:
            return "done", f"{len(g)} section headings: {listed(g)}"
        return "not_done", (f"Only one section heading ({listed(g)})" if g else "No section headings are on the timeline") + ": the recording was analysed as a single topic."

    def callouts() -> tuple[str, str]:
        g = kinds("callout", "stat", "statistic", "number", "quote", "keyword")
        return ("done", f"{len(g)} callouts: {listed(g)}") if g else ("not_done", "No text callouts are on the timeline.")

    def diagrams() -> tuple[str, str]:
        g = kinds("diagram", "numbered_steps", "steps", "list", "chart") + [x for x in graphics if len(_ENUMERATOR.findall(x["text"])) >= 2 and x["kind"] not in ("diagram", "numbered_steps", "steps", "list", "chart")]
        if g:
            return "done", listed(g)
        # V1.8 (T11): "where the spoken content supports them" - with no list in the speech there is nothing to number
        from bangonpro.ai_engine.department.editorial_graphics import spoken_lists

        try:
            said = spoken_lists(st) if st is not None else []
        except Exception:  # noqa: BLE001 - the check never blocks the report
            said = []
        if not said:
            return "unchecked", "The speech has no list or steps to number; a diagram is for the editor to decide."
        return "not_done", f"No diagram or numbered steps were added, though a list is said ({', '.join(said[0]['items'])})."

    def motion() -> tuple[str, str]:
        g = [x for x in graphics if x["kind"] != "lower_third"]
        return ("done", f"{len(g)} animated graphics: {listed(g)}") if g else ("not_done", "No motion graphics are on the timeline.")

    def captions() -> tuple[str, str]:
        cues = list(getattr(compiled, "captions", []) or [])
        if not cues:
            return "not_done", "No captions are on the timeline."
        fps = compiled.fps
        first = min(int((c.get("timeline_start", c.get("in_frame", 0))) or 0) for c in cues) / fps
        return "done", f"{len(cues)} caption cues from {_tc(first)}"

    def punch() -> tuple[str, str]:
        # "Occasional punch-ins" is plural: one is not done (T2 asks for punch-ins across at least two cuts)
        if len(zooms) >= 2:
            return "done", f"{len(zooms)} punch-ins at " + ", ".join(_tc(t) for t in zooms[:8])
        return "not_done", (f"Only one punch-in, at {_tc(zooms[0])}" if zooms else "No punch-ins (scale changes) are on the timeline") + "."

    def dead_air() -> tuple[str, str]:
        bad = codes.get("RESIDUAL_DEAD_AIR", []) + codes.get("OPENING_DEAD_AIR", [])
        if bad:
            return "not_done", "Dead air remains at " + ", ".join(f"{_tc(d['start'])}" for d in bad[:6])
        return "done", "Quality Control found no dead air on the timeline"

    def natural() -> tuple[str, str]:
        n = len(rc.get("protected_pauses") or rc.get("pauses_kept") or [])
        return ("done", f"{n} natural pauses kept") if n else ("unchecked", "No record of kept pauses; listen to the draft.")

    def setup() -> tuple[str, str]:
        delay = float(getattr(st, "setup_delay_sec", 0.0) or 0.0)
        shots = getattr(st, "rough_cut_shots", []) or []
        if delay >= 0.4 and shots and shots[0].master_sync_in_sec >= delay - 0.05:
            return "done", f"{delay:.1f} s of setup before the first word removed"
        return ("done", "no setup before the first word") if delay < 0.4 else ("not_done", "The setup before the first word is still in the edit.")

    def false_starts() -> tuple[str, str]:
        n = len(rc.get("retakes_removed") or [])
        return ("done", f"{n} false start(s) removed") if n else ("not_done", "No false start or repeated take was removed.")

    def loudness() -> tuple[str, str]:
        bad = codes.get("LOUDNESS_MISSED", [])
        return ("not_done", bad[0]["message"]) if bad else ("done", "Dialogue loudness measured within the target by Quality Control")

    def noise() -> tuple[str, str]:
        names = [str(f.get("mlt_service") or f.get("name") or "") for f in getattr(compiled, "audio_filters", []) or []]
        names += [str(f.get("mlt_service") or "") for c in getattr(compiled, "a1_clips", []) for f in c.filters or []]
        den = [n for n in names if re.search(r"afftdn|anlmdn|rnnoise|denoise|highpass|noise", n, re.IGNORECASE)]
        return ("done", "noise reduction: " + ", ".join(sorted(set(den)))) if den else ("not_done", "No noise reduction is on the dialogue.")

    def colour() -> tuple[str, str]:
        n = sum(1 for c in getattr(compiled, "v1_clips", []) for f in c.filters or []
                if re.search(r"lift|gamma|gain|colou?r|eq|brightness|white|levels|curves|lut", str(f.get("mlt_service") or f.get("kdenlive_id") or ""), re.IGNORECASE))
        return ("done", f"colour correction on {n} clip(s)") if n else ("not_done", "No colour correction is on the picture.")

    def aspect() -> tuple[str, str]:
        assets = [a for a in (getattr(st, "media_assets", {}) or {}).values() if getattr(a, "has_video", False)]
        if not assets or compiled is None:
            return "unchecked", "No source picture to compare."
        a = assets[0]
        same = abs(compiled.width / compiled.height - a.width / max(1, a.height)) < 0.01
        return ("done", f"{compiled.width}x{compiled.height}, the source's aspect ratio") if same else ("not_done", f"The sequence is {compiled.width}x{compiled.height}; the source is {a.width}x{a.height}.")

    def editable() -> tuple[str, str]:
        p = (doc.get("artifacts") or {}).get("kdenlive_project")
        return ("done", "editable project in the draft folder") if p else ("not_done", "No editable project was written.")

    def clipped() -> tuple[str, str]:
        bad = codes.get("CLIPPED_WORD", []) + codes.get("CUT_INSIDE_WORD", [])
        return ("not_done", "; ".join(d["message"] for d in bad[:3])) if bad else ("done", "Quality Control found no cut inside a word")

    def uncertain() -> tuple[str, str]:
        marks = [m for m in getattr(st, "review_markers", []) or [] if re.search(r"uncertain|low.confidence|check word", str(getattr(m, "label", "")), re.IGNORECASE)]
        return ("done", f"{len(marks)} uncertain words marked for review") if marks else ("not_done", "Uncertain words are not flagged for review.")

    def invention() -> tuple[str, str]:
        made_up = []
        for g in graphics:
            if g["kind"] in ("title_card", "title", "topic_card", "section_heading", "lower_third"):
                continue
            for num in re.findall(r"\d+(?:[.,]\d+)?", _ENUMERATOR.sub(" ", g["text"])):
                if num.replace(",", ".") not in spoken.replace(" .", ".").replace(",", "."):
                    made_up.append(f"'{g['text'][:40]}' ({num} is never said)")
        return ("not_done", "; ".join(made_up[:4])) if made_up else ("done", "every number in the callouts is spoken in the recording" if graphics else "no facts were added")

    def clear() -> tuple[str, str]:
        bad = [d for c, ds in codes.items() if re.search(r"GRAPHIC|OVERLAP|FACE", c) for d in ds]
        if bad:
            return "not_done", "; ".join(d["message"] for d in bad[:3])
        return ("done", "no graphic overlaps a face, a caption or another graphic (Quality Control)") if graphics else ("done", "no graphics to collide")

    def judged(what: str) -> Callable[[], tuple[str, str]]:
        return lambda: ("unchecked", f"Whether the edit {what} is an editorial judgement: check it in the draft.")

    checks: dict[str, Callable[[], tuple[str, str]]] = {
        "title_card": title, "topic_cards": topics, "callouts": callouts, "diagrams": diagrams, "motion_graphics": motion, "captions": captions,
        "punch_ins": punch, "dead_air": dead_air, "natural_pauses": natural, "setup": setup, "false_starts": false_starts, "loudness": loudness,
        "noise": noise, "colour": colour, "aspect": aspect, "opening": judged("opens on the strongest moment"), "ending": judged("ends on the strongest thought"),
        "editable_draft": editable, "clipped_words": clipped, "uncertain_words": uncertain, "no_invention": invention, "graphics_clear": clear,
    }
    rows = []
    items, _heads = instructions(brief)
    for text in items:
        low = text.lower()
        caps = [k for k, rx in CAPABILITIES if re.search(rx, low)]
        if not caps:
            rows.append({"text": text, "status": "unchecked", "capabilities": [], "reason": "A general direction for the whole edit: judge it in the draft."})
            continue
        results = [(k, *checks[k]()) for k in caps]
        if any(s == "not_done" for _k, s, _m in results):
            status = "not_done"
        elif all(s == "done" for _k, s, _m in results):
            status = "done"
        else:
            status = "unchecked"
        row: dict[str, Any] = {"text": text, "status": status, "capabilities": caps}
        row["evidence" if status == "done" else "reason"] = " | ".join(m for _k, s, m in results if (s == "done") == (status == "done"))
        if status != "done":
            done_parts = [m for _k, s, m in results if s == "done"]
            if done_parts:
                row["evidence"] = " | ".join(done_parts)
        rows.append(row)
    return rows


def apply_ledger(coverage: dict[str, Any], ledger: list[dict[str, Any]]) -> dict[str, Any]:
    """Coverage as the app shows it, from the verified ledger: only verified rows are ``handled``.

    A row not done keeps the interpreter's own explanation (why it was not applied: no rule, no subscription...),
    followed by what the timeline shows.
    """
    out = dict(coverage or {})
    earlier = [c for c in (coverage or {}).get("not_handled", []) if isinstance(c, dict) and c.get("reason")]

    def why(row: dict[str, Any]) -> str:
        low = row["text"].lower()
        prior = next((c["reason"] for c in earlier if c["text"].strip().lower() in low or low in c["text"].strip().lower()), "")
        own = row.get("reason", "")
        return f"{prior} ({own})" if prior and own else (prior or own)

    out["ledger"] = ledger
    out["handled"] = [r["text"] for r in ledger if r["status"] == "done"]
    out["not_handled"] = [{"text": r["text"], "reason": why(r), "status": r["status"]} for r in ledger if r["status"] != "done"]
    out["verified_on_timeline"] = True
    return out


__all__ = ["CAPABILITIES", "apply_ledger", "instructions", "verify"]
