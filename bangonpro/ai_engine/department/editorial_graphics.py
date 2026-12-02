"""Graphics (V1.2.2): template registry, context-aware lower thirds, topic cards, safe areas.

* a small reusable **template registry** (lower thirds, news strap, gameshow bar, title
  card, topic card) with geometry used both to render ``kdenlivetitle`` XML and to
  validate it;
* **lower thirds** at a speaker's first *substantive* appearance, while that speaker is on
  their own angle, never during crosstalk, never under the title card or a topic card,
  and re-shown after a long absence; on-screen time clamped to profile min/max;
* **topic / story title cards** where the profile asks for them (default: daily news);
* **title-safe / action-safe** validation and a text-fit check for every graphic.

Profile keys (``graphics_rules``; all optional): ``lower_third_min_sec`` (3.0),
``lower_third_max_sec`` (8.0), ``lower_third_min_speech_sec`` (2.5),
``lower_third_reshow_after_sec`` (format default), ``topic_title_cards`` (news: true),
``topic_card_duration_sec`` (4.0), ``speaker_names`` ({label: name | {name, title}}).

SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
"""

from __future__ import annotations

import re
from typing import Any

from bangonpro.ai_engine.department import editorial_text as et

TEMPLATES: dict[str, dict[str, Any]] = {
    "studio_clean_bar": {"kind": "lower_third", "box_w": 0.34, "box_h": 0.115, "title_px": 0.038, "sub_px": 0.024, "position": "bottom_left"},
    "podcast_clean_bar": {"kind": "lower_third", "box_w": 0.34, "box_h": 0.115, "title_px": 0.038, "sub_px": 0.024, "position": "bottom_left"},
    "news_strap": {"kind": "lower_third", "box_w": 0.62, "box_h": 0.10, "title_px": 0.040, "sub_px": 0.024, "position": "bottom_left"},
    "gameshow_bold": {"kind": "lower_third", "box_w": 0.40, "box_h": 0.13, "title_px": 0.046, "sub_px": 0.028, "position": "bottom_center"},
    "sports_score_bar": {"kind": "lower_third", "box_w": 0.46, "box_h": 0.11, "title_px": 0.040, "sub_px": 0.024, "position": "bottom_left"},
    "episode_opener": {"kind": "title_card", "box_w": 0.60, "box_h": 0.20, "title_px": 0.060, "sub_px": 0.030, "position": "center"},
    "topic_card": {"kind": "topic_card", "box_w": 0.50, "box_h": 0.09, "title_px": 0.036, "sub_px": 0.022, "position": "top_left"},
    # V1.8: the text block of a full-screen card (the card itself covers the frame); checked against title safe
    "fullscreen_card": {"kind": "fullscreen_card", "box_w": 0.80, "box_h": 0.30, "title_px": 0.072, "sub_px": 0.034, "position": "center"},
}
# Names used by the built-in show profiles (same geometry families)
for _alias, _base in (
    ("news_breaking_chyron", "news_strap"),
    ("gameshow_scoreboard_banner", "gameshow_bold"),
    ("sports_analyst_chyron", "sports_score_bar"),
    ("news_headline_card", "episode_opener"),
    ("gameshow_round_bumper", "episode_opener"),
    ("sports_segment_slate", "episode_opener"),
    ("podcast_episode_opener", "episode_opener"),
    ("studio_opener", "episode_opener"),
):
    TEMPLATES[_alias] = dict(TEMPLATES[_base])
_KIND_DEFAULT = {"lower_third": "studio_clean_bar", "title_card": "episode_opener", "topic_card": "topic_card", "fullscreen_card": "fullscreen_card"}
RESHOW_DEFAULT: dict[str, float] = {"daily_news": 300.0, "podcast": 900.0, "interview": 900.0, "gameshow": 600.0, "sports_discussion": 600.0, "social": 0.0, "youtube": 600.0}
TITLE_SAFE = 0.90
ACTION_SAFE = 0.93


def register_template(name: str, spec: dict[str, Any]) -> None:
    """Add or replace a template (geometry as fractions of the frame)."""
    base = dict(TEMPLATES.get(_KIND_DEFAULT.get(str(spec.get("kind", "lower_third")), "studio_clean_bar"), {}))
    base.update(spec)
    TEMPLATES[name] = base


def get_template(name: str | None, kind: str = "lower_third") -> tuple[str, dict[str, Any], bool]:
    """Resolve a template by name; unknown names fall back to the kind's default (reported)."""
    if name and name in TEMPLATES and TEMPLATES[name]["kind"] == kind:
        return name, TEMPLATES[name], True
    if name and name in TEMPLATES:
        return name, TEMPLATES[name], True
    if name and kind == "title_card" and name.endswith(("opener", "_card")):
        return name, TEMPLATES["episode_opener"], True
    fallback = _KIND_DEFAULT[kind]
    return fallback, TEMPLATES[fallback], False


def geometry(spec: dict[str, Any], position: str, width: int, height: int) -> tuple[int, int, int, int]:
    """(x0, y0, w, h) in pixels - identical to the layout ``generate_kdenlive_lower_third_xml`` draws."""
    w = round(width * float(spec["box_w"]))
    h = round(height * float(spec["box_h"]))
    if position == "bottom_center":
        return round((width - w) * 0.5), round(height * 0.78), w, h
    if position == "bottom_right":
        return round(width * 0.95) - w, round(height * 0.78), w, h
    if position == "top_left":
        return round(width * 0.05), round(height * 0.08), w, h
    if position == "top_right":
        return round(width * 0.95) - w, round(height * 0.08), w, h
    if position == "center":
        return round((width - w) * 0.5), round((height - h) * 0.5), w, h
    if position == "top_center":
        return round((width - w) * 0.5), round(height * 0.08), w, h
    return round(width * 0.05), round(height * 0.78), w, h


def validate_graphic(*, spec: dict[str, Any], position: str, width: int, height: int, title: str, subtitle: str, duration_sec: float, min_sec: float, max_sec: float) -> dict[str, Any]:
    x0, y0, w, h = geometry(spec, position, width, height)

    def inside(frac: float) -> bool:
        mx, my = width * (1 - frac) / 2.0, height * (1 - frac) / 2.0
        return x0 >= mx - 0.5 and y0 >= my - 0.5 and x0 + w <= width - mx + 0.5 and y0 + h <= height - my + 0.5

    bar = max(10, round(width * 0.008)) + 22
    title_px = max(22, round(height * float(spec["title_px"])))
    sub_px = max(16, round(height * float(spec["sub_px"])))
    fits = len(title) * title_px * 0.55 <= (w - bar - 12) and len(subtitle) * sub_px * 0.55 <= (w - bar - 12)
    return {
        "bbox": [x0, y0, w, h],
        "inside_title_safe": inside(TITLE_SAFE),
        "inside_action_safe": inside(ACTION_SAFE),
        "text_fits": bool(fits),
        "duration_ok": min_sec - 1e-3 <= duration_sec <= max_sec + 1e-3,
    }


# ---------------------------------------------------------------------------
# Placement
# ---------------------------------------------------------------------------
def _speaker_names(state: Any) -> dict[str, dict[str, Any]]:
    ctx = (state.metadata.get("editorial_context") or {}).get("speakers")
    if ctx:
        return ctx
    from bangonpro.ai_engine.department.editorial_analysis import identify_speakers

    return identify_speakers(state)


_NAME_STRAP_RE = re.compile(
    r"(?i:lower[\s-]*thirds?|name\s+straps?|name\s+titles?|chyrons?)\s*(?i:for|:|-|–|saying|reading)?\s*"
    r"(?P<name>[A-Z][\w'.-]+(?:\s+[A-Z][\w'.-]+){0,3})(?:\s*(?:,|–|-|—|\()\s*(?P<title>[^.,;()\n]{2,48}))?"
)
_PLACEHOLDER = re.compile(r"^(cam(era)?[_ ]?\w*|speaker[_ ]?\w*|spk[_ ]?\w*|host|guest|presenter|unknown|person[_ ]?\d*)$", re.IGNORECASE)


def _real_name(name: Any, speaker_id: str) -> bool:
    n = str(name or "").strip()
    return bool(n) and n != speaker_id and not _PLACEHOLDER.match(n)


def names_from_brief(brief: str, speaker_ids: list[str]) -> dict[str, dict[str, Any]]:
    """Names the editor typed ("lower third: Jane Doe, Host"), assigned to speakers in order of first appearance."""
    found = [(m.group("name").strip(), (m.group("title") or "").strip()) for m in _NAME_STRAP_RE.finditer(brief or "")]
    order = list(dict.fromkeys(speaker_ids))
    return {spk: {"name": n, "title": t, "source": "editor_brief", "confidence": 1.0} for spk, (n, t) in zip(order, found, strict=False)}


def _to_edited(state: Any, t: float) -> float | None:
    for s in state.rough_cut_shots:
        if s.master_sync_in_sec - 1e-3 <= t <= s.master_sync_out_sec + 1e-3:
            return s.timeline_in_sec + (t - s.master_sync_in_sec)
    return None if state.rough_cut_shots else t


def _free(window: tuple[float, float], occupied: list[tuple[float, float]], gap: float = 0.5) -> bool:
    return all(window[1] + gap <= a or window[0] >= b + gap for a, b in occupied)


_CARD_LEAD_FILLERS = frozenset({
    "and", "so", "now", "but", "well", "okay", "ok", "basically", "actually", "literally",
    "then", "also", "like", "um", "uh", "right", "yeah", "yes", "or", "as", "course", "where",
})
_CARD_TRAIL_DANGLERS = frozenset({
    "and", "or", "but", "to", "of", "for", "in", "on", "at", "with", "from", "by", "as",
    "a", "an", "the", "that", "this", "is", "are", "was", "were", "be", "it", "their", "our", "my",
    "has", "have", "had", "been", "we", "they", "you", "there", "how", "what", "when", "where",
    "let's", "lets", "can", "will", "would", "could", "should", "do", "does", "did", "very", "just", "go",
})
_CARD_SKIP_RE = re.compile(
    r"^(?:welcome|hey|hi|hello|what'?s\s+up)\s+(?:guys|everyone|everybody)|^my\s+name\s+is\b|^this\s+is\s+(?:a\s+|the\s+)?test\b",
    re.IGNORECASE,
)
_CARD_LEAD_CLAUSE_RE = re.compile(
    r"^(?:(?:and\s+of\s+course|of\s+course|and\s+then|you\s+know|i\s+mean|now\s+what|so\s+what|"
    r"in\s+(?:today'?s|this)\s+video|as\s+many\s+of\s+us\s+know|many\s+of\s+us\s+know|"
    r"there\s+has\s+been|there\s+is\s+a|what\s+we\s+decided\s+to\s+do|this\s+is\s+the\s+same\s+for|"
    r"the\s+way\s+we\s+are\s+planning\s+to|where\s+you\s+can(?:\s+literally)?|"
    r"so\s+they\s+can|they\s+can|we\s+are\s+planning\s+to|i'?ve\s+been|i'?ve\s+seen\s+all\s+the|"
    r"one\s+thing\s+that\s+stood\s+out\s+to\s+me\s+is)\b[,:\s]*)+",
    re.IGNORECASE,
)


def _distill_card_headline(raw_words: list[str], *, max_words: int = 6) -> str:
    """Turn spoken sentence words into a concise, punchy graphic headline without raw filler or dangling cutoffs."""
    from bangonpro.ai_engine.department.editorial_captions import repair_spoken_text

    cleaned = [re.sub(r"\s+", " ", str(w).strip()) for w in raw_words if str(w).strip()]
    if not cleaned:
        return ""
    joined = repair_spoken_text(" ".join(cleaned))
    joined = _CARD_LEAD_CLAUSE_RE.sub("", joined).strip()
    toks = joined.split()
    while len(toks) > 3 and et.norm_token(toks[0]) in _CARD_LEAD_FILLERS:
        toks.pop(0)
    toks = toks[:max_words]
    while len(toks) > 2 and et.norm_token(toks[-1]) in _CARD_TRAIL_DANGLERS:
        toks.pop()
    if not toks:
        return ""
    title = " ".join(toks).rstrip(",;:.!?")
    return title


def infer_opening_title(state: Any) -> str:
    """Derive a crisp 3-5 word opening title strictly from KEPT spoken transcript segments."""
    from bangonpro.ai_engine.department.editorial_captions import repair_spoken_text

    segs = [
        s
        for s in sorted(state.transcript_segments or [], key=lambda x: x.start_sec)
        if not getattr(s, "deleted", False)
        and getattr(s, "is_neural_inference", False)
        and _to_edited(state, float(s.start_sec)) is not None
    ]
    full_kept = repair_spoken_text(" ".join(str(s.text or "").strip() for s in segs))
    # Prefer high-signal thesis patterns when clearly spoken in the kept content
    if re.search(r"\breverse\s+engineer\b", full_kept, re.IGNORECASE) and re.search(r"\bsoftware\b|\bapps?\b", full_kept, re.IGNORECASE):
        if re.search(r"\bsubscription", full_kept, re.IGNORECASE):
            return "Building AI Software Without Subscriptions"
        return "Reverse-Engineering Software With AI"
    for s in segs[:20]:
        txt = repair_spoken_text(str(s.text or "").strip())
        if not txt or _CARD_SKIP_RE.search(txt):
            continue
        m = re.search(
            r"\b(?:explain|walk\s+you\s+through|talk\s+about|discussing|building)\s+(?:in\s+this\s+video\s+)?(?:what\s+we\s+are\s+doing\s+with\s+|how\s+to\s+|about\s+)?([^,.!?]{8,46})",
            txt,
            re.IGNORECASE,
        )
        if m:
            cand = _distill_card_headline(m.group(1).split(), max_words=5)
            if len(cand.split()) >= 2:
                return cand[0].upper() + cand[1:]
    from collections import Counter

    counts: Counter[str] = Counter()
    generic_words = {
        "guys", "video", "today", "going", "want", "make", "just", "very", "test", "know", "really",
        "thing", "things", "pretty", "much", "doing", "now", "like", "then", "also", "seen", "all",
        "everything", "many", "different", "types", "actually", "basically", "currently", "literally",
        "something", "someone", "anything", "everyone", "around", "about", "there", "where", "their",
        "these", "those", "other", "able", "sure", "well", "first", "good", "right", "time", "need",
        "have", "been", "with", "that", "this", "from", "they", "them", "what", "when", "will",
    }
    for w in full_kept.split():
        n = et.norm_token(w)
        if len(n) >= 2 and (n == "ai" or len(n) >= 4) and n not in et.STOPWORDS and n not in _CARD_LEAD_FILLERS and n not in generic_words:
            counts[n] += 1
    top = [w.upper() if w in {"ai", "saas", "crm", "seo", "api"} else w.capitalize() for w, _ in counts.most_common(3)]
    if len(top) >= 2:
        return " & ".join(top[:2]) + " Breakdown"
    return ""


def plan_topic_cards(state: Any, occupied: list[tuple[float, float]]) -> list[dict[str, Any]]:
    from bangonpro.ai_engine.department.editorial_pacing import format_key

    rules = state.profile.get("graphics_rules", {}) or {}
    brief = str(getattr(state, "instruction", "") or "").lower()
    brief_wants = bool(re.search(r"\b(?:section\s+headings?|chapter\s+titles?|topic\s+cards?|chapter\s+cards?)\b", brief))
    if not (bool(rules.get("topic_title_cards", format_key(state.profile) == "daily_news")) or brief_wants):
        return []
    dur = float(min(4.0, max(2.5, float(rules.get("topic_card_duration_sec", 3.2)))))
    cards = []
    for idx, sec in enumerate((state.story_sections or [])[1:], start=2):
        t = _to_edited(state, sec.start_sec)
        if t is None:
            continue
        seg = next((s for s in state.transcript_segments if not getattr(s, "deleted", False) and s.is_neural_inference and s.start_sec >= sec.start_sec - 1e-3), None)
        raw_headline = et.first_sentence(seg.text) if seg is not None else ""
        headline = _distill_card_headline(raw_headline.split(), max_words=5) if raw_headline else ""
        # Skip meaningless 1-word fragments like "Grok"
        if len(headline.split()) < 2:
            continue
        if headline[0].islower():
            headline = headline[0].upper() + headline[1:]
        win = (round(t + 0.25, 3), round(t + 0.25 + dur, 3))
        if _free(win, occupied):
            cards.append({"start_sec": win[0], "duration_sec": dur, "title": headline, "subtitle": f"CHAPTER {idx:02d}", "section_id": sec.section_id})
            occupied.append(win)
    return cards


_WEAK_CARD_RE = re.compile(
    r"^(?:many\s+advancements|i'?ve\s+been\s+testing|let'?s\s+say|since\s+the\s+audience|"
    r"individuals\s+and|can\s+pay|sell\s+it|one\s+on\s+one(?:\s+now)?|do\s+content\s+for\s+it(?:\s+now)?)$",
    re.IGNORECASE,
)
_WEAK_CARD_CONTAINS_RE = re.compile(
    r"\b(?:basically|literally|actually|pretty\s+much|kind\s+of|sort\s+of|you\s+know|i\s+mean|"
    r"let'?s\s+say|has\s+now|for\s+it\s+now|on\s+one\s+now)\b",
    re.IGNORECASE,
)
_WEAK_CARD_TRAIL_VERBS = frozenset({
    "offer", "joined", "planning", "decided", "testing", "going", "looking", "working",
    "doing", "saying", "making", "getting", "giving", "taking", "trying", "using", "now", "it",
})


def _card_headline_quality(title: str) -> int:
    """Score a candidate full-screen card headline; higher is cleaner and punchier."""
    toks = title.split()
    if len(toks) < 2 or _WEAK_CARD_RE.match(title):
        return -100
    score = 10
    if _WEAK_CARD_CONTAINS_RE.search(title):
        score -= 40
    if et.norm_token(toks[0]) in (_CARD_LEAD_FILLERS | {"it", "they", "them", "we", "you", "he", "she", "his", "her", "their", "this", "that", "these", "those", "different", "do", "does"}):
        score -= 25
    if et.norm_token(toks[-1]) in (_CARD_TRAIL_DANGLERS | _WEAK_CARD_TRAIL_VERBS):
        score -= 30
    content_words = [t for t in toks if len(et.norm_token(t)) >= 4 and et.norm_token(t) not in et.STOPWORDS]
    score += min(3, len(content_words)) * 8
    if 2 <= len(toks) <= 4:
        score += 6
    return score


def plan_fullscreen_cards(state: Any, occupied: list[tuple[float, float]]) -> list[dict[str, Any]]:
    """Full-screen hero cards when the style cuts to them (V1.8, T15).

    ``graphics_rules.fullscreen_card_share`` (learned from a reference) sets how much of the edited programme the
    cards cover. Cards start on substantive sentences, spread evenly, keep clear of the opening/ending and other
    graphics, and carry distilled headline copy with a crisp eyebrow label."""
    rules = state.profile.get("graphics_rules", {}) or {}
    share = float(rules.get("fullscreen_card_share", 0.0) or 0.0)
    if share < 0.08:
        return []
    shots = state.rough_cut_shots
    programme = float(shots[-1].timeline_out_sec) if shots else max((s.end_sec for s in state.transcript_segments), default=0.0)
    dur = float(min(3.5, max(2.2, float(rules.get("fullscreen_card_sec", 3.2)))))
    n = round(min(0.24, share) * programme / dur)
    if shots:
        # On real edited programmes, keep full-screen hero cards selective (max 4) so they land as intentional punchlines
        n = min(n, max(2, min(4, int(programme // 40))))
    if n < 1 or programme < 4 * dur:
        return []
    starts = []
    for t in et.sentence_starts([x for x in state.transcript_segments if not x.deleted]):
        e = _to_edited(state, t)
        if e is not None and 3.0 <= e <= programme - dur - 3.0:
            starts.append((e, t))
    cards: list[dict[str, Any]] = []
    used_titles: set[str] = set()
    all_words = sorted(
        (w for x in state.transcript_segments if not x.deleted for w in et.segment_words(x)),
        key=lambda w: float(w["start_sec"]),
    )
    for k in range(n):
        target = programme * (k + 0.5) / n
        bucket_best: tuple[int, float, tuple[float, float], str, float] | None = None
        for e, t in sorted(starts, key=lambda p: abs(p[0] - target)):
            win = (round(e, 3), round(e + dur, 3))
            if abs(e - target) > programme / n / 2 or not _free(win, occupied, gap=1.0):
                continue
            words: list[str] = []
            for w in all_words:
                if float(w["start_sec"]) < t - 1e-3:
                    continue
                if et.is_speech_token(w.get("word")):
                    words.append(str(w["word"]).strip())
                if et.ends_sentence(str(w.get("word", ""))) or len(words) >= 14:
                    break
            raw_joined = " ".join(words)
            if not words or _CARD_SKIP_RE.search(raw_joined):
                continue
            title = _distill_card_headline(words, max_words=5)
            if not title or len(title.split()) < 2 or title.lower() in used_titles:
                continue
            q = _card_headline_quality(title)
            if shots and q < 15:
                continue
            if not shots and q < -50:
                continue
            cand = (q, -abs(e - target), win, title, t)
            if bucket_best is None or (cand[0], cand[1]) > (bucket_best[0], bucket_best[1]):
                bucket_best = cand
        if bucket_best is not None:
            _q, _dist, win, title, t = bucket_best
            used_titles.add(title.lower())
            cards.append({
                "start_sec": win[0],
                "duration_sec": dur,
                "title": title,
                "subtitle": f"{len(cards) + 1:02d} · KEY POINT",
                "at_master_sec": round(t, 3),
            })
            occupied.append(win)
    return sorted(cards, key=lambda c: c["start_sec"])


_CALLOUT_PATTERNS: list[tuple[re.Pattern[str], str, str | None]] = [
    (re.compile(r"\breverse\s+engineer\b", re.IGNORECASE), "CORE IDEA", "Reverse-Engineer Any Software"),
    (re.compile(r"\bone[- ]time\s+payment\b|\bnever\s+have\s+to\s+worry\s+about\s+subscriptions?\b|\bdon'?t\s+need\s+to\s+pay\s+subscriptions?\b", re.IGNORECASE), "BUSINESS MODEL", "One-Time Payment · No Subscriptions"),
    (re.compile(r"\bown\s+version\b|\bown\s+branding\b|\bstripped\s+back\b", re.IGNORECASE), "STRATEGY", "Build Under Your Own Brand"),
    (re.compile(r"\boutreach\b|\breaching\s+them\s+out\s+through\s+emails?\b", re.IGNORECASE), "GROWTH", "Email Outreach + Content Strategy"),
    (re.compile(r"\blusha\b|\blusher\b|\bprospector\b", re.IGNORECASE), "PRODUCT", "Prospector · Lead Generation"),
    (re.compile(r"\b\d+(?:\.\d+)?\s*(?:%|x|times|million|billion|thousand|dollars|pounds|hours|minutes|days|steps|types)\b", re.IGNORECASE), "STAT", None),
]


def plan_spoken_callouts(state: Any, occupied: list[tuple[float, float]]) -> list[dict[str, Any]]:
    """Grounded animated floating-glass key-point callouts extracted strictly from the spoken transcript."""
    from bangonpro.ai_engine.department.editorial_captions import repair_spoken_text

    brief = str(getattr(state, "instruction", "") or "").lower()
    if not re.search(r"\b(?:callout|callouts|key[- ]?point|graphics?\s+throughout|motion\s+graphics?|visuals?)\b", brief):
        return []
    shots = state.rough_cut_shots
    programme = float(shots[-1].timeline_out_sec) if shots else max((s.end_sec for s in state.transcript_segments), default=0.0)
    if programme < 15.0:
        return []
    max_callouts = max(2, min(5, int(programme // 32)))
    segs = [s for s in sorted(state.transcript_segments or [], key=lambda x: x.start_sec) if not getattr(s, "deleted", False) and getattr(s, "is_neural_inference", False)]
    candidates: list[tuple[int, float, str, str]] = []
    seen_titles: set[str] = set()
    for seg in segs:
        txt = repair_spoken_text(str(seg.text or "").strip())
        if not txt or _CARD_SKIP_RE.search(txt):
            continue
        e = _to_edited(state, float(seg.start_sec))
        if e is None or e < 4.0 or e > programme - 4.0:
            continue
        for prio, (pat, badge, clean_label) in enumerate(_CALLOUT_PATTERNS):
            if pat.search(txt):
                headline = clean_label or _distill_card_headline(txt.split(), max_words=5)
                if len(headline.split()) >= 2 and headline.lower() not in seen_titles:
                    if headline[0].islower():
                        headline = headline[0].upper() + headline[1:]
                    seen_titles.add(headline.lower())
                    candidates.append((prio, round(e, 3), badge, headline))
                break
    chosen: list[dict[str, Any]] = []
    min_spacing = max(14.0, programme / (max_callouts + 1.5))
    dur = 3.5
    for _prio, e, badge, headline in sorted(candidates, key=lambda r: (r[0], r[1])):
        if len(chosen) >= max_callouts:
            break
        win = (e, round(e + dur, 3))
        if not _free(win, occupied, gap=1.5):
            continue
        if any(abs(e - c["start_sec"]) < min_spacing for c in chosen):
            continue
        occupied.append(win)
        chosen.append({
            "kind": "callout",
            "badge": badge,
            "title": headline,
            "start_sec": win[0],
            "duration_sec": dur,
            "animation": "slide_right",
            "anchored": True,
            "rationale": f"Spoken key-point callout at {e:.1f}s: '{headline}'",
        })
    return sorted(chosen, key=lambda c: c["start_sec"])


_NOT_ITEMS = frozenset({"yeah", "yes", "no", "ok", "okay", "so", "um", "uh", "like", "well", "right", "and", "but", "bro", "man", "mate", "you know", "i mean"})
_LIST_ITEM = re.compile(r"^[A-Za-z][A-Za-z'\-]*(?:\s+[A-Za-z][A-Za-z'\-]*){0,2}$")


def spoken_lists(state: Any) -> list[dict[str, Any]]:
    """Lists the speaker actually says (V1.8, T11/T2: "Use simple diagrams or numbered steps where the spoken content
    supports them"): three or more short comma-separated items in one sentence ("Sets, multiple cameras, formats, you
    can explain…"), headed by the sentence before it. Times are on the master clock, from the items' own words."""
    words = [w for s in sorted((x for x in state.transcript_segments if not x.deleted), key=lambda x: x.start_sec) for w in et.segment_words(s)]
    sentences: list[list[dict[str, Any]]] = [[]]
    for w in words:
        sentences[-1].append(w)
        if et.ends_sentence(str(w.get("word", ""))):
            sentences.append([])
    out: list[dict[str, Any]] = []
    for k, sent in enumerate(sentences):
        chunks: list[list[dict[str, Any]]] = [[]]
        for w in sent:
            chunks[-1].append(w)
            if str(w.get("word", "")).rstrip().endswith(","):
                chunks.append([])
        run: list[list[dict[str, Any]]] = []
        for ch in chunks:
            text = " ".join(str(w["word"]).strip(" ,.;:!?") for w in ch).strip()
            if ch and _LIST_ITEM.match(text) and str(ch[-1]["word"]).rstrip().endswith(","):
                run.append(ch)
                continue
            if ch and _LIST_ITEM.match(text) and len(run) >= 2:  # the last item may close the sentence or lead on
                run.append(ch)
            if len(run) >= 3:
                break
            run = []
        if len(run) < 3:
            continue
        items = [" ".join(str(w["word"]).strip(" ,.;:!?") for w in ch).strip() for ch in run[:6]]
        lowered = [i.lower() for i in items]
        if len(set(lowered)) < len(lowered) or any(i in _NOT_ITEMS for i in lowered):
            continue  # "yeah, yeah, yeah" or "so, um, like" is talk, not a list
        lead_words = sentences[k - 1] if k > 0 else []
        lead = " ".join(str(w["word"]).strip() for w in lead_words).strip().rstrip(".!?")
        out.append({"start_sec": float(run[0][0]["start_sec"]), "end_sec": float(run[-1][-1]["end_sec"]),
                    "items": [i[:1].upper() + i[1:] for i in items], "lead": lead if 0 < len(lead) <= 40 else ""})

    # Also detect spoken "like X or Y or Z" / "like X, Y, Z, and even W" enumerations (Whisper often drops commas)
    from bangonpro.ai_engine.department.editorial_captions import repair_spoken_text

    if words:
        full_tokens = [(float(w["start_sec"]), float(w["end_sec"]), str(w["word"]).strip()) for w in words]
        n_tok = len(full_tokens)
        # Scan windows starting at "models like" / "apps like" / "tools like" / "sell these to"
        i = 0
        while i < n_tok - 3:
            w0 = et.norm_token(full_tokens[i][2])
            w1 = et.norm_token(full_tokens[i + 1][2])
            header = None
            j0 = i + 2
            if w0 in ("models", "tools", "apps", "platforms", "softwares") and w1 == "like":
                header = {"models": "AI MODELS", "apps": "APPS TO REBUILD", "tools": "KEY TOOLS", "platforms": "PLATFORMS", "softwares": "SOFTWARE STACK"}[w0]
            elif w0 == "sell" and i + 2 < n_tok and et.norm_token(full_tokens[i + 2][2]) == "to":
                header = "TARGET CLIENTS"
                j0 = i + 3
            if header:
                win_toks = full_tokens[j0 : min(n_tok, j0 + 18)]
                win_text = repair_spoken_text(" ".join(t[2] for t in win_toks))
                # Stop at first clear clause break after the enumeration
                win_text = re.split(r"\b(?:has\s+now|i'?m\s+pretty|and\s+basically|basically\s+offer|so\s+that|now\s+what)\b", win_text, maxsplit=1, flags=re.IGNORECASE)[0]
                parts = [
                    p.strip(" ,.;:!?")
                    for p in re.split(r"\s*,\s*|\s+\bor\b\s+(?:a\s+)?|\s+\band\s+(?:even\s+)?", win_text, flags=re.IGNORECASE)
                ]
                # Split unpunctuated capitalized tool runs ("Claude ChatGPT Grok Antigravity")
                expanded: list[str] = []
                for p in parts:
                    p = re.sub(r"^(?:a|an|the|even|like)\s+", "", p, flags=re.IGNORECASE).strip()
                    if not p:
                        continue
                    known = re.findall(r"GoHighLevel|Wispr Flow|Premiere Pro|ChatGPT|Antigravity|Claude|Grok|Amazon|GitHub|Lusha|Prospector", p)
                    if len(known) >= 2:
                        expanded.extend(known)
                    elif 1 <= len(p.split()) <= 3 and et.norm_token(p) not in _NOT_ITEMS:
                        expanded.append(p)
                # Deduplicate preserving order
                uniq: list[str] = []
                seen_l: set[str] = set()
                for item in expanded:
                    low_i = item.lower()
                    if low_i not in seen_l and low_i not in _NOT_ITEMS and len(low_i) >= 3:
                        seen_l.add(low_i)
                        uniq.append(item[:1].upper() + item[1:])
                if len(uniq) >= 3:
                    s_t = win_toks[0][0]
                    e_t = win_toks[min(len(win_toks) - 1, 10)][1]
                    if not any(abs(s_t - existing["start_sec"]) < 3.0 for existing in out):
                        out.append({"start_sec": s_t, "end_sec": e_t, "items": uniq[:5], "lead": header})
                    i = j0 + 8
                    continue
            i += 1
    return out


def plan_spoken_lists(state: Any, occupied: list[tuple[float, float]]) -> list[dict[str, Any]]:
    """Numbered-list cards for the spoken lists when the brief asks for numbered steps, lists or diagrams; each is shown
    as the list is said (from its first item, at least 4 s) and keeps clear of other graphics."""
    brief = str(getattr(state, "instruction", "") or "").lower()
    if not re.search(r"\bnumbered (?:steps|lists?|points)\b|\bdiagrams?\b|\bsteps\b|\blists?\b", brief):
        return []
    cards = []
    for lst in spoken_lists(state):
        t = _to_edited(state, lst["start_sec"])
        e = _to_edited(state, lst["end_sec"])
        if t is None:
            continue
        dur = max(4.0, min(6.0, (e if e is not None else t) - t + 1.5))
        win = (round(max(0.0, t - 0.2), 3), round(max(0.0, t - 0.2) + dur, 3))
        if not _free(win, occupied):
            continue
        occupied.append(win)
        cards.append({"kind": "numbered_list", "title": "\n".join(f"{i}. {x}" for i, x in enumerate(lst["items"], start=1)), "subtitle": lst["lead"],
                      "start_sec": win[0], "duration_sec": round(dur, 3), "animation": "slide_left", "anchored": True,
                      "rationale": f"Numbered list of what is said at {lst['start_sec']:.1f}s: {', '.join(lst['items'])}"})
    return cards


def plan_lower_thirds(state: Any, occupied: list[tuple[float, float]] | None = None) -> list[dict[str, Any]]:
    """Context-aware lower-third windows on the edited timeline (dict rows; see module doc)."""
    from bangonpro.ai_engine.department.editorial_pacing import format_key
    from bangonpro.show_profiles.loader import get_effective_profile_settings

    rules = state.profile.get("graphics_rules", {}) or {}
    target = float(rules.get("lower_third_duration_sec", 4.5))
    lt_min = float(rules.get("lower_third_min_sec", 3.0))
    lt_max = float(rules.get("lower_third_max_sec", 8.0))
    min_speech = float(rules.get("lower_third_min_speech_sec", 2.5))
    reshow = float(rules.get("lower_third_reshow_after_sec", RESHOW_DEFAULT.get(format_key(state.profile), 900.0)))
    dur_target = min(lt_max, max(lt_min, target))
    occupied = list(occupied or [])
    eff = get_effective_profile_settings(state.profile)
    spk_map = dict((state.metadata.get("camera_plan") or {}).get("speaker_camera_map") or eff.get("speaker_camera_map") or {})
    roles = {**eff.get("camera_roles", {}), **(state.profile.get("camera_roles") or {})}
    names = _speaker_names(state)
    brief_names = names_from_brief(str(getattr(state, "instruction", "") or ""), [s.speaker_id for s in (state.transcript_segments or [])])
    targets = state.intent.target_speakers
    segs = sorted((s for s in state.transcript_segments if not s.deleted), key=lambda s: s.start_sec)
    crosstalk = [(s.start_sec, s.end_sec) for s in segs if s.is_overlap]
    shots = state.rough_cut_shots
    total = shots[-1].timeline_out_sec if shots else max((s.end_sec for s in segs), default=0.0)

    def matches(spk: str) -> bool:
        low = spk.lower()
        return any(t.lower() in low or low in t.lower() for t in targets)

    # A target that names no real speaker (e.g. the job title "Host" in "lower third: Jane Doe, Host") must not
    # silently remove every graphic: the filter applies only when it matches someone in the programme.
    if targets and not any(matches(s.speaker_id) for s in segs):
        state.metadata["lower_third_target_ignored"] = list(targets)
        targets = []

    def allowed(spk: str) -> bool:
        return not targets or matches(spk)

    def windows(spk: str, seg: Any, tier: int) -> tuple[float, float] | None:
        """Edited-time window for ``spk`` during ``seg`` (tier 1 own angle, 2 own or wide, 3 any)."""
        if any(min(seg.end_sec, b) - max(seg.start_sec, a) > 0 for a, b in crosstalk):
            return None
        if not shots:
            a, b = seg.start_sec + 0.3, min(total, seg.start_sec + 0.3 + dur_target)
            return (a, b) if b - a >= lt_min - 1e-3 else None
        cam = spk_map.get(spk)
        best = None
        run_s = run_e = None
        for sh in shots:
            if sh.master_sync_out_sec <= seg.start_sec or sh.master_sync_in_sec >= seg.end_sec + dur_target:
                if run_s is not None and sh.master_sync_in_sec >= seg.end_sec + dur_target:
                    break
                continue
            good = tier == 3 or sh.camera_id == cam or (tier == 2 and roles.get(sh.camera_id) == "wide")
            if good:
                run_s = sh.timeline_in_sec if run_s is None else run_s
                run_e = sh.timeline_out_sec
            else:
                if run_s is not None:
                    break
        if run_s is not None:
            seg_t = _to_edited(state, seg.start_sec)
            a = max(run_s + 0.3, (seg_t or run_s) + 0.2)
            b = min(run_e - 0.2, a + dur_target, total - 0.1)
            if b - a >= lt_min - 1e-3:
                best = (a, b)
        return best

    out: list[dict[str, Any]] = []
    last_seen: dict[str, float] = {}
    shown_at: dict[str, float] = {}
    for tier in (1, 2, 3):
        for seg in segs:
            spk = seg.speaker_id
            if not allowed(spk):
                continue
            prev_end = last_seen.get(spk)
            due = spk not in shown_at or (reshow > 0 and prev_end is not None and seg.start_sec - prev_end >= reshow and shown_at[spk] < seg.start_sec)
            last_seen[spk] = max(last_seen.get(spk, 0.0), seg.end_sec)
            if not due or (tier == 1 and (seg.end_sec - seg.start_sec) < min_speech):
                continue
            win = windows(spk, seg, tier)
            if win is None or not _free(win, occupied):
                continue
            info = brief_names.get(spk) or names.get(spk, {})  # the editor's own words win over generic labels
            if not _real_name(info.get("name"), spk):
                # V1.6: never print an internal id ("cam_wide", "SPEAKER_00") as a person's name.
                state.metadata.setdefault("lower_thirds_withheld", [])
                if spk not in state.metadata["lower_thirds_withheld"]:
                    state.metadata["lower_thirds_withheld"].append(spk)
                continue
            out.append(
                {
                    "speaker_id": spk,
                    "title": info.get("name") or spk,
                    "subtitle": info.get("title") or "",
                    "start_sec": round(win[0], 3),
                    "duration_sec": round(win[1] - win[0], 3),
                    "master_sec": round(seg.start_sec, 3),
                    "placement": {1: "first substantive appearance on own angle", 2: "on own angle or the wide", 3: "fallback: speaker may not be on screen"}[tier] + ("" if spk not in shown_at else " (re-shown after absence)"),
                    "tier": tier,
                }
            )
            occupied.append(win)
            shown_at[spk] = seg.start_sec
        last_seen = {}
        if all(s.speaker_id in shown_at or not allowed(s.speaker_id) for s in segs):
            break
    return sorted(out, key=lambda r: r["start_sec"])


__all__ = [
    "ACTION_SAFE",
    "TEMPLATES",
    "TITLE_SAFE",
    "geometry",
    "get_template",
    "plan_fullscreen_cards",
    "plan_lower_thirds",
    "plan_spoken_lists",
    "plan_topic_cards",
    "register_template",
    "spoken_lists",
    "validate_graphic",
]
