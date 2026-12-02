"""Rough Cut pacing (V1.2.2): pause compression, protected beats and disfluency removal.

V1.2.1 excised **every** interior silence longer than the threshold (leaving
``2 x keep_padding_sec``). V1.2.2 never removes meaningful content merely because it
contains silence:

* each pause is **classified** (dead air, turn gap, after a question, before a
  punchline, next to laughter/applause/reaction) from the transcript, timed words and
  the non-speech activity measured by the Editorial Intelligence agent;
* unprotected pauses are **compressed** to a natural, show-specific length (daily news
  is tight, podcasts keep conversational breath) and only when the saving is worth an
  edit point; protected pauses keep their timing up to a profile maximum;
* cut points never fall inside speech evidence (segments, timed words, non-speech
  activity), so no word or transcript segment is ever split by a pause cut;
* with genuine word timestamps, false starts, stutters and immediately repeated phrases
  are removed on word boundaries (never when the brief asks to keep every word).

Everything here is deterministic and pure (state in, plan out), so the quality-loop
assessor can recompute it without re-running inference.

Profile keys (all optional, inside ``editing_rules``; format defaults in
``FORMAT_PACING_DEFAULTS``): ``pause_policy`` (compress | remove | keep),
``natural_pause_sec``, ``turn_pause_sec``, ``protected_pause_max_sec``,
``reaction_pause_max_sec``, ``min_pause_saving_sec``, ``protect_question_pauses``,
``protect_punchline_pauses``, ``protect_reaction_pauses``, ``remove_false_starts``,
``remove_stutters``, ``remove_repeated_phrases``, ``remove_fillers``, ``edge_guard_sec``.

SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
"""

from __future__ import annotations

import bisect
import itertools
import re
from dataclasses import asdict, dataclass, field
from typing import Any

from bangonpro.ai_engine.department import editorial_text as et
from bangonpro.ai_engine.state import ProjectAnalysisState, TimeInterval

# Show-specific pacing defaults (seconds). Daily news is tight; podcasts and interviews
# keep conversational breath; gameshows protect suspense and long audience reactions.
FORMAT_PACING_DEFAULTS: dict[str, dict[str, Any]] = {
    "daily_news": {"beat_pause_sec": 0.5, "natural_pause_sec": 0.35, "turn_pause_sec": 0.45, "protected_pause_max_sec": 0.8, "reaction_pause_max_sec": 2.0, "min_pause_saving_sec": 0.25, "remove_fillers": True},
    "podcast": {"beat_pause_sec": 0.85, "natural_pause_sec": 0.6, "turn_pause_sec": 0.7, "protected_pause_max_sec": 1.5, "reaction_pause_max_sec": 4.0, "min_pause_saving_sec": 0.4, "remove_fillers": False},
    "interview": {"beat_pause_sec": 0.9, "natural_pause_sec": 0.7, "turn_pause_sec": 0.8, "protected_pause_max_sec": 1.8, "reaction_pause_max_sec": 4.0, "min_pause_saving_sec": 0.4, "remove_fillers": False},
    "gameshow": {"beat_pause_sec": 0.75, "natural_pause_sec": 0.45, "turn_pause_sec": 0.5, "protected_pause_max_sec": 3.0, "reaction_pause_max_sec": 8.0, "min_pause_saving_sec": 0.3, "remove_fillers": False},
    "sports_discussion": {"beat_pause_sec": 0.75, "natural_pause_sec": 0.45, "turn_pause_sec": 0.5, "protected_pause_max_sec": 1.2, "reaction_pause_max_sec": 4.0, "min_pause_saving_sec": 0.3, "remove_fillers": False},
    # V1.6 single-presenter YouTube: jump cuts between thoughts, breath kept only where it lands a point.
    "youtube": {"beat_pause_sec": 0.45, "natural_pause_sec": 0.3, "turn_pause_sec": 0.35, "protected_pause_max_sec": 0.8, "reaction_pause_max_sec": 2.0, "min_pause_saving_sec": 0.2, "remove_fillers": True},
    "social": {"beat_pause_sec": 0.35, "natural_pause_sec": 0.25, "turn_pause_sec": 0.3, "protected_pause_max_sec": 0.6, "reaction_pause_max_sec": 1.5, "min_pause_saving_sec": 0.2, "remove_fillers": True},
}
_GENERIC_DEFAULTS: dict[str, Any] = {
    "pause_policy": "compress",
    "protect_question_pauses": True,
    "protect_punchline_pauses": True,
    "protect_reaction_pauses": True,
    "remove_false_starts": True,
    "remove_stutters": True,
    "remove_repeated_phrases": True,
    "edge_guard_sec": 0.06,
}
# Safe ranges applied when reading (learned overlays are also clamped by the Learning Agent)
_BOUNDS: dict[str, tuple[float, float]] = {
    "natural_pause_sec": (0.1, 3.0),
    "beat_pause_sec": (0.1, 3.0),
    "turn_pause_sec": (0.1, 3.0),
    "protected_pause_max_sec": (0.2, 8.0),
    "reaction_pause_max_sec": (0.3, 15.0),
    "min_pause_saving_sec": (0.1, 3.0),
    "edge_guard_sec": (0.02, 0.3),
}
TURN_BEAT_MAX_SEC = 2.0  # V1.3: longer pauses inside a turn are dead air
PROTECTED_KINDS: frozenset[str] = frozenset({"after_question", "before_punchline", "reaction_beat"})
# Audible reactions only ("humour" spans the setup line itself, so it is not a reaction time)
REACTION_MOMENTS: frozenset[str] = frozenset({"laughter", "applause", "reaction"})

# Word-level disfluency vocabularies (conservative: only words that commonly stutter)
_STUTTER_PRONE: frozenset[str] = frozenset(
    {"i", "i'm", "i've", "i'd", "we", "we're", "you", "you're", "he", "she", "they", "they're", "it", "it's", "the", "a", "an",
     "and", "but", "or", "so", "to", "of", "in", "on", "at", "for", "with", "my", "our", "your", "this", "what", "when", "if", "because", "like"}
)
_EMPHATIC_OK: frozenset[str] = frozenset(
    {"no", "yes", "very", "really", "go", "bye", "ha", "oh", "far", "more", "much", "many", "ok", "okay", "yeah", "right", "now", "again", "never", "hey", "wow", "please", "come", "well"}
)


def format_key(profile: dict[str, Any]) -> str:
    ft = str(profile.get("format_type") or "").lower()
    if ft in FORMAT_PACING_DEFAULTS:
        return ft
    pid = str(profile.get("profile_id") or "").lower()
    for key in FORMAT_PACING_DEFAULTS:
        if key.split("_")[0] in pid:
            return key
    return "podcast"


def resolve_pacing_rules(state: ProjectAnalysisState) -> dict[str, Any]:
    """Merge format defaults, profile ``editing_rules`` and brief directives (in that order)."""
    from bangonpro.ai_engine.department.editorial_brief import interpret_brief

    fmt = format_key(state.profile)
    rules: dict[str, Any] = {**_GENERIC_DEFAULTS, **FORMAT_PACING_DEFAULTS[fmt]}
    er = state.profile.get("editing_rules", {}) or {}
    for k in list(rules) + ["keep_padding_sec"]:
        if k in er:
            rules[k] = er[k]
    rules.setdefault("keep_padding_sec", float(er.get("keep_padding_sec", 0.2)))
    brief = interpret_brief(state.instruction or state.intent.raw_instruction or "")
    pacing = brief["directives"].get("pacing", "natural")
    rules["brief_pacing"] = pacing
    rules["keep_every_word"] = bool(brief["directives"].get("keep_every_word"))
    # V1.8: remove obvious retakes and repeated intro restarts by default on full rough cuts
    # (silence-only cuts keep remove_retakes opt-in unless asked; keep_every_word always disables it).
    explicit_retake = bool(
        re.search(
            r"false starts?|\bretakes?\b|repeated takes?|unnecessary repetition|second takes?|mistakes?",
            str(state.instruction or state.intent.raw_instruction or ""),
            re.IGNORECASE,
        )
    )
    rules["remove_retakes"] = (
        bool(er.get("remove_retakes"))
        or explicit_retake
        or (bool(state.intent.build_rough_cut) and er.get("remove_retakes") is not False)
    )
    # V1.8: an explicit "cut all the silences" removes every pause (a natural-pause request still wins).
    rules["remove_all_silence"] = bool(brief["directives"].get("remove_all_silence")) and not (brief["directives"].get("loose") or brief["directives"].get("keep_natural_pauses"))
    if rules["remove_all_silence"]:
        rules["pause_policy"] = "remove"
        rules["keep_padding_sec"] = min(float(rules.get("keep_padding_sec", 0.2)), 0.1)
    if pacing == "tight":
        for k in ("natural_pause_sec", "turn_pause_sec"):
            rules[k] = float(rules[k]) * 0.6
        rules["protected_pause_max_sec"] = float(rules["protected_pause_max_sec"]) * 0.75
        rules["min_pause_saving_sec"] = float(rules["min_pause_saving_sec"]) * 0.75
    elif pacing == "loose":
        for k in ("natural_pause_sec", "turn_pause_sec", "protected_pause_max_sec"):
            rules[k] = float(rules[k]) * 1.5
    if rules["keep_every_word"]:
        rules.update({"remove_false_starts": False, "remove_stutters": False, "remove_repeated_phrases": False, "remove_fillers": False, "remove_retakes": False})
    for k, (lo, hi) in _BOUNDS.items():
        try:
            rules[k] = float(min(hi, max(lo, float(rules[k]))))
        except (TypeError, ValueError):
            rules[k] = float(FORMAT_PACING_DEFAULTS[fmt].get(k, _GENERIC_DEFAULTS.get(k, lo)))
    if str(rules.get("pause_policy")) not in ("compress", "remove", "keep"):
        rules["pause_policy"] = "compress"
    rules["format"] = fmt
    return rules


@dataclass
class PacingPlan:
    kept: list[TimeInterval]
    cuts: list[dict[str, Any]] = field(default_factory=list)
    pauses: list[dict[str, Any]] = field(default_factory=list)
    disfluencies: list[dict[str, Any]] = field(default_factory=list)
    rules: dict[str, Any] = field(default_factory=dict)
    start_bound: float = 0.0
    end_bound: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        removed = sum(c["end_sec"] - c["start_sec"] for c in self.cuts)
        prot = [p for p in self.pauses if p["protected"]]
        return {
            "method": "v1.2.2 pause classification + compression; word-boundary disfluency removal",
            "rules": self.rules,
            "start_bound_sec": round(self.start_bound, 4),
            "end_bound_sec": round(self.end_bound, 4),
            "kept_intervals": [asdict(k) for k in self.kept],
            "cuts": self.cuts,
            "pauses": self.pauses,
            "disfluencies": self.disfluencies,
            "retakes_removed": [d for d in self.disfluencies if d.get("kind") == "retake"],
            "stats": {
                "interior_cuts": len(self.cuts),
                "removed_sec": round(removed, 3),
                "pauses_classified": len(self.pauses),
                "protected_pauses": len(prot),
                "protected_kept_sec": round(sum(p["kept_sec"] for p in prot), 3),
                "disfluencies_removed": len(self.disfluencies),
            },
        }


# ---------------------------------------------------------------------------
# Speech evidence: everything a cut must never land inside
# ---------------------------------------------------------------------------
def speech_evidence(state: ProjectAnalysisState) -> list[tuple[float, float, str]]:
    """Sorted, merged regions of speech or reaction audio: segments, timed words, activity."""
    regs: list[tuple[float, float, str]] = []
    for s in state.transcript_segments:
        if s.end_sec > s.start_sec:
            regs.append((float(s.start_sec), float(s.end_sec), "segment"))
        for w in et.segment_words(s):
            if w["end_sec"] > w["start_sec"]:
                regs.append((w["start_sec"], w["end_sec"], "word"))
    for ev in state.metadata.get("nonspeech_activity", []) or []:
        if float(ev.get("end_sec", 0)) > float(ev.get("start_sec", 0)):
            regs.append((float(ev["start_sec"]), float(ev["end_sec"]), "activity"))
    regs.sort()
    merged: list[list[Any]] = []
    for s, e, k in regs:
        if merged and s <= merged[-1][1] + 1e-6:
            merged[-1][1] = max(merged[-1][1], e)
            if k != "segment":
                merged[-1][2] = merged[-1][2] if merged[-1][2] == "activity" else k
        else:
            merged.append([s, e, k])
    return [(float(a), float(b), str(c)) for a, b, c in merged]


def _silent_subgaps(gap: tuple[float, float], evidence: list[tuple[float, float, str]]) -> list[tuple[float, float]]:
    s0, e0 = gap
    out: list[tuple[float, float]] = []
    cur = s0
    for es, ee, _ in evidence:
        if ee <= cur or es >= e0:
            continue
        if es > cur:
            out.append((cur, es))
        cur = max(cur, ee)
    if e0 > cur:
        out.append((cur, e0))
    return [g for g in out if g[1] - g[0] > 1e-3]


ENERGY_WINDOW_SEC = 0.01
SOUND_ABOVE_FLOOR_DB = 6.0  # sound = sustained energy at least this far above the room-tone floor
SOUND_SUSTAIN_WINDOWS = 3  # 30 ms: a click is not speech
WORD_SEARCH_SEC = 0.20  # ASR word edges are typically within ±200 ms of the acoustic edges
INNER_SILENCE_SEC = 0.6  # no spoken word holds this much continuous silence


def _dialogue_envelope(state: ProjectAnalysisState, cam: str | None = None) -> tuple[Any, float, str] | None:
    """10 ms dB envelope of a camera's audio (its own clock), the sound threshold and the camera id.

    Without ``cam`` the dialogue master (the sync reference) is used. The envelope is cached in the
    transient PCM cache (never serialised). ``None`` when there is no audio to measure, in which case
    word timings are used as they are.
    """
    import numpy as np

    sync = state.sync_result
    if cam is None:
        cam = sync.reference_camera_id if sync is not None and sync.reference_camera_id in state.media_assets else None
    if cam is None or cam not in state.media_assets or state.media_assets[cam].audio_codec is None:
        cam = next((c for c, a in state.media_assets.items() if a.audio_codec is not None), None)
    if cam is None:
        return None
    key = f"_envelope_db:{cam}"
    env = state.audio_pcm_cache.get(key)
    if env is None:
        pcm = state.audio_pcm_cache.get(cam)
        if pcm is None:
            try:
                from bangonpro.ai_engine.agents.ingest_sync import extract_mono_pcm

                pcm = extract_mono_pcm(state.media_assets[cam].file_path, sample_rate=state.audio_sample_rate)
            except (OSError, RuntimeError, ValueError):
                return None
        n = max(1, int(state.audio_sample_rate * ENERGY_WINDOW_SEC))
        nwin = len(pcm) // n
        if nwin == 0:
            return None
        # chunked float32: an hour of 16 kHz audio never needs a second full-size copy in memory
        env = np.empty(nwin, dtype=np.float32)
        step = 65536
        for w0 in range(0, nwin, step):
            w1 = min(nwin, w0 + step)
            blk = np.asarray(pcm[w0 * n:w1 * n], dtype=np.float32).reshape(-1, n)
            env[w0:w1] = 20.0 * np.log10(np.sqrt(np.mean(blk * blk, axis=1)) + 1e-12)
        state.audio_pcm_cache[key] = env
    floor = float(np.percentile(env, 10))
    speech = float(np.percentile(env, 90))
    thr = min(floor + SOUND_ABOVE_FLOOR_DB, speech - 10.0)
    return env, thr, cam


def _sustained_mask(env: Any, thr: float) -> Any:
    """Boolean 10 ms mask of runs with at least ``SOUND_SUSTAIN_WINDOWS`` windows >= ``thr``."""
    import numpy as np

    loud = env >= thr
    sustained = np.zeros_like(loud)
    run_start = None
    for i, v in enumerate(np.append(loud, False)):
        if v and run_start is None:
            run_start = i
        elif not v and run_start is not None:
            if i - run_start >= SOUND_SUSTAIN_WINDOWS:
                sustained[run_start:i] = True
            run_start = None
    return sustained


def _snap_cut_to_silence(
    cut_s: float,
    cut_e: float,
    *,
    sustained: Any,
    offset: float,
    margin_w: int,
    g_lo: float,
    g_hi: float,
) -> tuple[float, float]:
    """Ensure neither edge of a pause cut lands inside or within ``margin_w`` windows of sustained sound."""
    n = len(sustained)
    if n == 0 or cut_e <= cut_s:
        return cut_s, cut_e
    hi_limit = min(n - 1, int((g_hi + offset) / ENERGY_WINDOW_SEC))
    lo_limit = max(0, int((g_lo + offset) / ENERGY_WINDOW_SEC))

    cs_i = max(lo_limit, min(hi_limit, round((cut_s + offset) / ENERGY_WINDOW_SEC)))
    ce_i = max(lo_limit, min(hi_limit, round((cut_e + offset) / ENERGY_WINDOW_SEC)))

    # Move cut_s forward out of any sustained sound within ±margin_w windows
    while cs_i < ce_i and sustained[max(0, cs_i - margin_w):min(n, cs_i + margin_w + 1)].any():
        cs_i += 1
    # Move cut_e backward out of any sustained sound within ±margin_w windows
    while ce_i > cs_i and sustained[max(0, ce_i - margin_w):min(n, ce_i + margin_w + 1)].any():
        ce_i -= 1

    new_s = max(g_lo, cs_i * ENERGY_WINDOW_SEC - offset)
    new_e = min(g_hi, ce_i * ENERGY_WINDOW_SEC - offset)
    return new_s, new_e


def refined_words(state: ProjectAnalysisState, *, inner_silence_sec: float | None = None) -> list[tuple[float, float]]:
    """Timed words with their edges moved to where the sound actually starts and stops (master clock).

    Each word's start is searched up to 200 ms either side of the ASR edge for the first sustained
    sound, and its end for the last, without crossing a neighbouring word. A word whose span holds no
    sustained sound keeps its ASR timing. This is what makes a cut land in real silence rather than in
    the breath of room tone ASR attaches to a word, or in the soft onset it misses.
    """
    import numpy as np

    timed = sorted(
        (float(w["start_sec"]), float(w["end_sec"]), not et.is_speech_token(w.get("word")), str(getattr(s, "speaker_id", "") or ""))
        for s in state.transcript_segments for w in et.segment_words(s) if w["end_sec"] > w["start_sec"]
    )
    raw: list[tuple[float, float]] = [(s, e) for s, e, _, _ in timed]
    if not raw:
        return []
    env_info = _dialogue_envelope(state)
    if env_info is None:
        return raw
    env, thr, cam = env_info
    sustained = _sustained_mask(env, thr)
    if float(sustained.mean()) < 0.02:
        return raw  # almost no detectable sound (silent or unusable audio): the envelope cannot judge words
    sync = state.sync_result
    to_cam = (lambda t: sync.source_time(cam, t)) if sync is not None else (lambda t: t)
    offset = to_cam(0.0)
    out: list[tuple[float, float]] = []
    soundless: set[int] = set()
    # Words ASR heard in silence, found before refining so they never bound a real neighbour: the only sound
    # in the span is the previous word's tail (a run that began before it and ends inside it), under 20% of
    # the span, with nothing right after (macOS CI long-form journey: Whisper tiny's "about." began exactly
    # where the host's "you" ended).
    for k, (s, e) in enumerate(raw):
        if timed[k][2]:
            continue
        w0, w1 = max(0, int(to_cam(s) / ENERGY_WINDOW_SEC)), min(len(sustained), int(np.ceil(to_cam(e) / ENERGY_WINDOW_SEC)))
        span = sustained[w0:w1]
        after = sustained[w1:min(len(sustained), w1 + int(WORD_SEARCH_SEC / ENERGY_WINDOW_SEC))]
        if span.size and span[0] and w0 > 0 and sustained[w0 - 1] and float(span.mean()) < 0.2 and not after.any():
            quiet = np.flatnonzero(~span)
            if quiet.size and not span[quiet[0]:].any():
                soundless.add(k)
    real = [k for k in range(len(raw)) if not timed[k][2] and k not in soundless]
    next_real: dict[int, float] = {}
    for a_k, b_k in itertools.pairwise(real):
        next_real[a_k] = raw[b_k][0]
    for k, (s, e) in enumerate(raw):
        if k in soundless:
            p = out[-1][1] if out else s
            out.append((p, p))
            continue
        if timed[k][2]:
            # A token with no letters or digits ("-" for a cut-off, a lone "...") is not speech: ASR
            # gives it the silence next to a word, which would otherwise hold a pause open by up to
            # half a second. It collapses onto the word it touches (resolved after the loop).
            p = out[-1][1] if out else s
            out.append((p, p))
            continue
        lo = max(s - WORD_SEARCH_SEC, out[-1][1] if out else 0.0)
        hi = min(e + WORD_SEARCH_SEC, next_real.get(k, e + WORD_SEARCH_SEC))
        a = max(0, int((to_cam(lo)) / ENERGY_WINDOW_SEC))
        b = min(len(sustained), int(np.ceil(to_cam(hi) / ENERGY_WINDOW_SEC)))
        idx = np.flatnonzero(sustained[a:b]) if b > a else np.array([], dtype=int)
        if idx.size == 0:
            # No sustained sound anywhere around the word: ASR heard it in silence (Whisper tiny wrote
            # "about." over the pause after a cut-off question, V1.8 long-form journey on macOS). Like a
            # punctuation token it is not speech and collapses onto the word it touches.
            p = out[-1][1] if out else s
            out.append((p, p))
            soundless.add(k)
            continue
        # Keep only the sound runs that overlap the ASR span: a breath that ends before the word or a
        # sound that starts after it is not part of the word.
        cam_s, cam_e = to_cam(s), to_cam(e)
        runs: list[tuple[int, int]] = []
        r0 = prev = None
        for j in idx:
            j = a + int(j)
            if r0 is None:
                r0 = prev = j
            elif j == prev + 1:
                prev = j
            else:
                runs.append((r0, prev))
                r0 = prev = j
        if r0 is not None:
            runs.append((r0, prev))
        def _ov(r: tuple[int, int], a0: float, a1: float) -> float:
            # judged on the run's true extent: the search window may have cut it short
            r0, r1 = r
            while r0 > 0 and sustained[r0 - 1]:
                r0 -= 1
            while r1 + 1 < len(sustained) and sustained[r1 + 1]:
                r1 += 1
            return max(0.0, min((r1 + 1) * ENERGY_WINDOW_SEC, a1) - max(r0 * ENERGY_WINDOW_SEC, a0))

        prev_span = (to_cam(raw[k - 1][0]), to_cam(raw[k - 1][1])) if k > 0 else None
        next_span = (to_cam(raw[k + 1][0]), to_cam(raw[k + 1][1])) if k + 1 < len(raw) else None
        # a run straddling two words' ASR spans belongs to the word it overlaps most (ASR often misplaces
        # the boundary between two words by a few hundred ms)
        mine = [
            r for r in runs
            if (r[1] + 1) * ENERGY_WINDOW_SEC > cam_s - 0.02 and r[0] * ENERGY_WINDOW_SEC < cam_e + 0.02
            and not (_ov(r, cam_s, cam_e) < 0.3 * (cam_e - cam_s) and (
                (prev_span and _ov(r, *prev_span) > _ov(r, cam_s, cam_e)) or (next_span and _ov(r, *next_span) > _ov(r, cam_s, cam_e))))
        ]
        if not mine:
            out.append((s, e))
            continue
        i0, i1 = mine[0][0], mine[-1][1]
        # Sound running past the search edge belongs to the word: follow it (up to 0.3 s more), but never
        # into the neighbouring word's ASR span.
        prev_end = out[-1][1] if out else 0.0
        nxt = next_real.get(k, float("inf"))
        if i0 == a:
            while i0 > 0 and sustained[i0 - 1] and (a - (i0 - 1)) * ENERGY_WINDOW_SEC <= 0.3 and (i0 - 1) * ENERGY_WINDOW_SEC - offset > prev_end:
                i0 -= 1
        if i1 == b - 1:
            while i1 + 1 < len(sustained) and sustained[i1 + 1] and ((i1 + 1) - (b - 1)) * ENERGY_WINDOW_SEC <= 0.3 and (i1 + 2) * ENERGY_WINDOW_SEC - offset < nxt:
                i1 += 1
        s2 = i0 * ENERGY_WINDOW_SEC - offset
        e2 = (i1 + 1) * ENERGY_WINDOW_SEC - offset
        out.append((max(prev_end, min(s2, e)), min(nxt, max(e2, s2 + ENERGY_WINDOW_SEC))))
    # V1.8 (T8): a word never holds a long silence. ASR stretches a word over a hesitation ("too soft ... on
    # ... the younger generation": "the" spanned 1.5 s, 1.15 s of it silent), which kept the pause out of
    # reach of the pacing cuts and left dead air in the edit. The word keeps the stretch of sound (islands
    # closer than INNER_SILENCE_SEC together) that overlaps its ASR span most; a word with no sound inside
    # is left as it was.
    eff_inner_silence = float(inner_silence_sec) if inner_silence_sec is not None else INNER_SILENCE_SEC
    gap_w = round(eff_inner_silence / ENERGY_WINDOW_SEC)
    for k, (a0, b0) in enumerate(out):
        if k in soundless or timed[k][2] or b0 - a0 < eff_inner_silence:
            continue
        i0 = max(0, round(to_cam(a0) / ENERGY_WINDOW_SEC))
        i1 = min(len(sustained), round(to_cam(b0) / ENERGY_WINDOW_SEC))
        on = np.flatnonzero(sustained[i0:i1])
        if on.size == 0:
            continue
        groups: list[list[int]] = [[int(on[0]), int(on[0])]]
        for j in on[1:]:
            if int(j) - groups[-1][1] > gap_w:
                groups.append([int(j), int(j)])
            else:
                groups[-1][1] = int(j)
        if len(groups) == 1 and groups[0][0] < gap_w and (i1 - i0 - 1 - groups[0][1]) < gap_w:
            continue
        cs, ce = to_cam(raw[k][0]), to_cam(raw[k][1])

        def _in_asr(g: list[int], i0: int = i0, cs: float = cs, ce: float = ce) -> float:
            return max(0.0, min((i0 + g[1] + 1) * ENERGY_WINDOW_SEC, ce) - max((i0 + g[0]) * ENERGY_WINDOW_SEC, cs))

        g = max(groups, key=lambda g: (_in_asr(g), g[1] - g[0]))
        # sound left over must belong to a neighbour it touches; otherwise the word stays as it was (no
        # sound may end up outside every word, where a pause cut could clip it)
        give_prev, give_next, orphan = None, None, False
        for o in groups:
            if o is g:
                continue
            o_s, o_e = (i0 + o[0]) * ENERGY_WINDOW_SEC - offset, (i0 + o[1] + 1) * ENERGY_WINDOW_SEC - offset
            if k > 0 and o_s - out[k - 1][1] <= 0.02 and o[0] < g[0]:
                give_prev = o_e
            elif k + 1 < len(out) and out[k + 1][0] - o_e <= 0.02 and o[0] > g[0]:
                give_next = o_s
            elif o_e - o_s >= 0.1:
                orphan = True
        if orphan:
            continue
        if give_prev is not None:
            out[k - 1] = (out[k - 1][0], give_prev)
        if give_next is not None:
            out[k + 1] = (give_next, out[k + 1][1])
        out[k] = (max(a0, (i0 + g[0]) * ENERGY_WINDOW_SEC - offset), min(b0, (i0 + g[1] + 1) * ENERGY_WINDOW_SEC - offset))
    # Punctuation tokens: onto the previous word's end ("you -" cut off) or the next word's start
    # ("- Let us"): the neighbour from the same speaker, else whichever is nearer in the ASR timing.
    punct = [k for k in range(len(raw)) if timed[k][2] or k in soundless]

    def _side(k: int) -> str:
        same_prev = k > 0 and timed[k - 1][3] == timed[k][3]
        same_next = k + 1 < len(raw) and timed[k + 1][3] == timed[k][3]
        if same_prev != same_next:
            return "prev" if same_prev else "next"
        d_prev = raw[k][0] - raw[k - 1][1] if k > 0 else float("inf")
        d_next = raw[k + 1][0] - raw[k][1] if k + 1 < len(raw) else float("inf")
        return "next" if d_next < d_prev else "prev"

    for k in punct:
        if _side(k) == "prev" and k > 0:
            out[k] = (out[k - 1][1], out[k - 1][1])
    for k in reversed(punct):
        if _side(k) == "next" and k + 1 < len(raw):
            out[k] = (out[k + 1][0], out[k + 1][0])
    return out


def audible_words(state: ProjectAnalysisState, words: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The words that are actually heard: punctuation tokens and words with no sound under them are dropped
    (their measured span is empty). Without audio every spoken token is kept."""
    try:
        amap = acoustic_word_map(state)  # identity when there is no audio to measure
    except (OSError, RuntimeError, ValueError):
        amap = {}
    out = []
    for w in words:
        if not et.is_speech_token(w.get("word")):
            continue
        span = amap.get((float(w["start_sec"]), float(w["end_sec"])))
        if span is not None and span[1] - span[0] <= 1e-6:
            continue
        out.append(w)
    return out


def acoustic_word_map(state: ProjectAnalysisState) -> dict[tuple[float, float], tuple[float, float]]:
    """ASR (start, end) -> measured (start, end) for every timed word (identity when there is no audio)."""
    raw = sorted(
        (float(w["start_sec"]), float(w["end_sec"])) for s in state.transcript_segments for w in et.segment_words(s) if w["end_sec"] > w["start_sec"]
    )
    return dict(zip(raw, refined_words(state), strict=False))


def _word_gaps(state: ProjectAnalysisState, lo: float, hi: float, words: list[tuple[float, float]] | None = None) -> list[tuple[float, float]] | None:
    """Silent gaps between timed words inside ``[lo, hi]`` (audible non-speech activity still blocks a cut).

    Returns ``None`` when the transcript carries no word timings (a VAD-only transcript), so the caller
    falls back to the silence detector's intervals.
    """
    regs: list[tuple[float, float]] = list(words) if words is not None else [
        (float(w["start_sec"]), float(w["end_sec"])) for s in state.transcript_segments for w in et.segment_words(s) if w["end_sec"] > w["start_sec"]
    ]
    if not regs:
        return None
    for ev in state.metadata.get("nonspeech_activity", []) or []:
        if float(ev.get("end_sec", 0)) > float(ev.get("start_sec", 0)):
            regs.append((float(ev["start_sec"]), float(ev["end_sec"])))
    regs.sort()
    merged: list[list[float]] = []
    for s, e in regs:
        if merged and s <= merged[-1][1] + 1e-6:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    gaps = []
    for (_, e0), (s1, _) in zip(merged, merged[1:]):
        a, b = max(lo, e0), min(hi, s1)
        if b - a > 1e-3:
            gaps.append((a, b))
    return gaps


def _moments(state: ProjectAnalysisState) -> list[dict[str, Any]]:
    ctx = state.metadata.get("editorial_context") or {}
    if ctx.get("moments") is not None:
        return list(ctx["moments"])
    from bangonpro.ai_engine.department.editorial_analysis import detect_moments

    return detect_moments(state)


# ---------------------------------------------------------------------------
# Pause classification
# ---------------------------------------------------------------------------
class SegmentIndex:
    """Bisect index over transcript segments for O(log n) neighbour lookups (built per call)."""

    def __init__(self, segments: list[Any]) -> None:
        self.by_end = sorted(segments, key=lambda s: s.end_sec)
        self.by_start = sorted(segments, key=lambda s: s.start_sec)
        self.ends = [s.end_sec for s in self.by_end]
        self.starts = [s.start_sec for s in self.by_start]

    def neighbours(self, s0: float, e0: float) -> tuple[Any, Any]:
        """The speech either side of a gap: the last segment that started before it and the first that
        ends after it.

        Gap edges are measured from the sound (acoustic word edges) while segment edges come from ASR,
        which typically starts a segment early and ends it late by a few hundred ms; matching edges
        within 50 ms skipped the segment that really bounds the gap and classified a pause inside one
        host turn as a turn change to the guest (V1.8 long-form journey). A gap inside one segment
        returns that segment on both sides.
        """
        i = bisect.bisect_left(self.starts, s0 - 0.02) - 1
        j = bisect.bisect_right(self.ends, e0 + 0.02)
        return (self.by_start[i] if i >= 0 else None), (self.by_end[j] if j < len(self.by_end) else None)


def classify_gap(
    gap: tuple[float, float],
    state: ProjectAnalysisState,
    moments: list[dict[str, Any]],
    rules: dict[str, Any],
    index: SegmentIndex | None = None,
) -> tuple[str, list[str]]:
    """Return ``(kind, reasons)`` for one silent gap between two pieces of speech evidence."""
    s0, e0 = gap
    prev, nxt = (index or SegmentIndex(state.transcript_segments)).neighbours(s0, e0)
    reasons: list[str] = []
    reactions = [m for m in moments if m["type"] in REACTION_MOMENTS]
    if rules.get("protect_reaction_pauses", True):
        for m in reactions:
            if m["start_sec"] - 0.35 <= e0 and m["end_sec"] + 0.35 >= s0:
                reasons.append(f"next to {m['type']} at {m['start_sec']:.1f}s")
                return "reaction_beat", reasons
        for ev in state.metadata.get("nonspeech_activity", []) or []:
            if float(ev["start_sec"]) - 0.35 <= e0 and float(ev["end_sec"]) + 0.35 >= s0:
                reasons.append(f"non-speech {ev.get('kind_hint', 'activity')} on the mics")
                return "reaction_beat", reasons
    if prev is not None and prev is nxt:
        # a pause between two words of one segment: one speaker mid-thought
        if (gap[1] - gap[0]) <= TURN_BEAT_MAX_SEC:
            reasons.append("beat inside one speaker's turn")
            return "turn_beat", reasons
        reasons.append("same-speaker pause")
        return "dead_air", reasons
    if rules.get("protect_question_pauses", True) and prev is not None and prev.is_neural_inference:
        # The beat after a question is for the answer, or a short rhetorical pause. A long silence
        # after which the asker simply carries on (nobody answered) is dead air (V1.7 long-form
        # journey: 5 s after "...first channel tomorrow?" before the same host resumed kept 1.6 s).
        answered = nxt is None or nxt.speaker_id != prev.speaker_id or (gap[1] - gap[0]) <= TURN_BEAT_MAX_SEC
        if answered and et.is_question_text(prev.text):
            reasons.append(f"after question by {prev.speaker_id}: '{et.last_sentence(prev.text)[-60:]}'")
            return "after_question", reasons
    if rules.get("protect_punchline_pauses", True) and nxt is not None and (nxt.end_sec - nxt.start_sec) <= 6.0:
        for m in reactions:
            if nxt.end_sec - 0.3 <= m["start_sec"] <= nxt.end_sec + 1.2:
                reasons.append(f"beat before a line that gets a {m['type']}")
                return "before_punchline", reasons
    if prev is not None and nxt is not None and prev.speaker_id != nxt.speaker_id:
        reasons.append(f"turn change {prev.speaker_id} -> {nxt.speaker_id}")
        return "turn_gap", reasons
    if prev is not None and nxt is not None and prev.speaker_id == nxt.speaker_id and (gap[1] - gap[0]) <= TURN_BEAT_MAX_SEC:
        # V1.3: a short pause inside one speaker's turn is a thinking beat, not dead air. Without
        # words it cannot be told apart from hesitation, so it keeps the format's beat length.
        reasons.append("beat inside one speaker's turn")
        return "turn_beat", reasons
    reasons.append("same-speaker pause" if prev is not None and nxt is not None else "pause")
    return "dead_air", reasons


def _target_keep(kind: str, rules: dict[str, Any], dur: float) -> float:
    if rules["pause_policy"] == "keep":
        return dur
    if rules["pause_policy"] == "remove":
        return min(dur, 2.0 * float(rules.get("keep_padding_sec", 0.2)))
    if kind == "after_question" and rules.get("format") == "podcast" and dur > TURN_BEAT_MAX_SEC:
        # A long, otherwise silent handover still gets a conversational answer beat.
        # Allow headroom for acoustic-boundary uncertainty and outward frame rounding
        # so the actual retained dead air remains within the one-second release gate.
        return min(dur, float(rules["protected_pause_max_sec"]), 0.85)
    if kind in ("after_question", "before_punchline"):
        return min(dur, float(rules["protected_pause_max_sec"]))
    if kind == "reaction_beat":
        return min(dur, max(float(rules["protected_pause_max_sec"]), float(rules["natural_pause_sec"])))
    if kind == "turn_gap":
        return min(dur, float(rules["turn_pause_sec"]))
    if kind == "turn_beat":
        return min(dur, max(float(rules["natural_pause_sec"]), float(rules.get("beat_pause_sec", rules["natural_pause_sec"]))))
    return min(dur, float(rules["natural_pause_sec"]))


def pause_inventory(state: ProjectAnalysisState, *, moments: list[dict[str, Any]] | None = None, rules: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Every interior pause (silent sub-gap) with its editorial kind and target kept length."""
    rules = rules or resolve_pacing_rules(state)
    moments = moments if moments is not None else _moments(state)
    evidence = speech_evidence(state)
    index = SegmentIndex(state.transcript_segments)
    out: list[dict[str, Any]] = []
    for iv in state.silence_intervals:
        if iv.label != "silence":
            continue
        for g in _silent_subgaps((iv.start_sec, iv.end_sec), evidence):
            if g[1] - g[0] < 0.15:
                continue
            kind, reasons = classify_gap(g, state, moments, rules, index)
            out.append(
                {
                    "start_sec": round(g[0], 4),
                    "end_sec": round(g[1], 4),
                    "kind": kind,
                    "protected": kind in PROTECTED_KINDS,
                    "original_sec": round(g[1] - g[0], 3),
                    "target_keep_sec": round(_target_keep(kind, {**rules, "pause_policy": "compress"}, g[1] - g[0]), 3),
                    "reasons": reasons,
                }
            )
    return out


# ---------------------------------------------------------------------------
# Disfluencies (word level; needs genuine ASR word timestamps)
# ---------------------------------------------------------------------------
def find_disfluencies(state: ProjectAnalysisState, rules: dict[str, Any]) -> list[dict[str, Any]]:
    if not any(rules.get(k) for k in ("remove_false_starts", "remove_stutters", "remove_repeated_phrases", "remove_fillers")):
        return []
    found: list[dict[str, Any]] = []
    for seg in et.spoken_segments(state.transcript_segments):
        if not et.words_have_asr_timing(seg):
            continue
        words = et.segment_words(seg)
        if len(words) < 2:
            continue
        norm = [et.norm_token(w["word"]) for w in words]
        remove: dict[int, str] = {}
        n = len(words)
        i = 0
        while i < n:
            # 1. Truncated word: partial-word stutter ("th- the") or a false start ("we were- we went")
            if rules.get("remove_false_starts", True) and et.is_truncated(words[i]["word"]) and i + 1 < n:
                frag = norm[i]
                if frag and norm[i + 1].startswith(frag) and len(frag) <= 6:
                    remove[i] = "partial_word"
                    i += 1
                    continue
                c = i
                while c > 0 and not et.ends_sentence(words[c - 1]["word"]) and words[c]["start_sec"] - words[c - 1]["end_sec"] < 0.3 and i - c < 6:
                    c -= 1
                if (i - c + 1) <= 6 and (norm[i + 1] == norm[c] or (i - c + 1) <= 3):
                    for k in range(c, i + 1):
                        remove[k] = "false_start"
                    i += 1
                    continue
            # 2. Immediately repeated phrase / stutter: remove the first copy
            matched = False
            for size in (4, 3, 2, 1):
                if i + 2 * size > n or any(k in remove for k in range(i, i + 2 * size)):
                    continue
                a, b = norm[i:i + size], norm[i + size:i + 2 * size]
                if a != b or not all(a):
                    continue
                gap = words[i + size]["start_sec"] - words[i + size - 1]["end_sec"]
                if gap > 1.0 or any(et.ends_sentence(words[k]["word"]) for k in range(i, i + size)):
                    continue
                if size == 1:
                    if not rules.get("remove_stutters", True) or a[0] not in _STUTTER_PRONE or a[0] in _EMPHATIC_OK:
                        continue
                    kind = "stutter"
                else:
                    if not rules.get("remove_repeated_phrases", True) or all(t in _EMPHATIC_OK for t in a):
                        continue
                    kind = "repeated_phrase"
                for k in range(i, i + size):
                    remove[k] = kind
                i += size
                matched = True
                break
            if matched:
                continue
            if rules.get("remove_fillers") and norm[i] in et.FILLER_TOKENS:
                remove[i] = "filler"
            i += 1
        if len(remove) >= n:  # never empty a whole segment
            continue
        # Group consecutive removed indices into word-boundary cut spans
        idxs = sorted(remove)
        runs: list[list[int]] = []
        for k in idxs:
            if runs and k == runs[-1][-1] + 1 and remove[k] == remove[runs[-1][-1]]:
                runs[-1].append(k)
            else:
                runs.append([k])
        for run in runs:
            first, last = run[0], run[-1]
            prev_end = words[first - 1]["end_sec"] if first > 0 else None
            next_start = words[last + 1]["start_sec"] if last + 1 < n else None
            if next_start is None:
                continue  # trailing disfluency: the pause logic handles what follows
            start = words[first]["start_sec"]
            start = max(prev_end, start - 0.03) if prev_end is not None else start - 0.03
            end = next_start - min(0.03, max(0.0, next_start - words[last]["end_sec"]) / 2.0)
            if end - start < 0.12:
                continue
            found.append(
                {
                    "start_sec": round(start, 4),
                    "end_sec": round(end, 4),
                    "kind": remove[first],
                    "text": " ".join(words[k]["word"] for k in run),
                    "segment_id": seg.segment_id,
                    "speaker_id": seg.speaker_id,
                    "word_count": len(run),
                }
            )
    return found


# ---------------------------------------------------------------------------
# Kept intervals
# ---------------------------------------------------------------------------
RETAKE_SIMILARITY = 0.7
RETAKE_MAX_GAP_SEC = 8.0
RETAKE_MIN_GAP_SEC = 0.5
RETAKE_MIN_WORDS = 6

_INTRO_OPENER_RE = re.compile(
    r"\b(?:hey|hi|hello|welcome|what'?s\s+up|yo)\s+(?:guys|everyone|everybody|y'?all|folks|back)\b"
    r"|\bmy\s+name\s+is\b"
    r"|\bin\s+(?:today'?s|this)\s+video\b"
    r"|\bi\s+am\s+[a-z0-9_]+\s+(?:aka|also\s+known\s+as)\b",
    re.IGNORECASE,
)
_PREROLL_META_RE = re.compile(
    r"\b(?:test\s+video|make\s+this\s+video|start\s+again|let\s+me\s+start|take\s+(?:one|two|three|\d)|rolling|check\s+one\s+two)\b",
    re.IGNORECASE,
)
_DANGLING_END_WORDS = frozenset(
    {"the", "a", "an", "to", "of", "in", "is", "are", "was", "aka", "and", "or", "but", "get", "for", "with", "about", "since", "all", "around"}
)
_RHETORICAL_INTENSIFIERS = frozenset({"really", "actually", "truly", "literally", "seriously"})


def _merge_retake_spans(spans: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not spans:
        return []
    ordered = sorted(spans, key=lambda d: (float(d["start_sec"]), float(d["end_sec"])))
    merged: list[dict[str, Any]] = [dict(ordered[0])]
    for cur in ordered[1:]:
        prev = merged[-1]
        if float(cur["start_sec"]) <= float(prev["end_sec"]) + 0.15:
            prev["end_sec"] = max(float(prev["end_sec"]), float(cur["end_sec"]))
            prev["word_count"] = int(prev.get("word_count", 0)) + int(cur.get("word_count", 0))
            if cur.get("kept_take"):
                prev["kept_take"] = cur["kept_take"]
        else:
            merged.append(dict(cur))
    return merged


def find_retakes(state: ProjectAnalysisState) -> list[dict[str, Any]]:
    """Detect repeated intro restarts, flubbed full-sentence retakes, and aborted mid-sentence restarts.

    Handles three clean, high-precision patterns without cutting rhetorical emphasis:
    1. Repeated intro/greeting chains in the opening portion of a single-speaker clip (e.g. restarting
       "Welcome guys, my name is..." multiple times, plus any pre-roll "this is a test video" warm-up
       right before the intro chain) -> keeps only the final clean intro take.
    2. Sentence-level retakes and prefix restarts (e.g. "YouTube now gets twice as much..." restarted
       after a pause, or "I've seen all the repos." immediately restated as "I've seen all the free
       repos on GitHub..."). Intentional rhetorical emphasis ("Think about what that means. Think about
       what that really means.") stays untouched.
    3. Aborted dangling false starts ending on an incomplete word/phrase followed by a pause and
       immediate restart (e.g. "is get [pause] Get moe" or "since the audience is a All around / since
       the target audience is very broad").
    """
    import difflib

    # Whole utterances from ASR words (split on sentence punctuation, speaker change, or >0.9s pause)
    units: list[dict[str, Any]] = []
    cur: list[dict[str, Any]] = []
    spk = None
    for seg in sorted(et.spoken_segments(state.transcript_segments), key=lambda x: x.start_sec):
        if not getattr(seg, "is_neural_inference", False) or not et.words_have_asr_timing(seg):
            continue
        for w in et.segment_words(seg):
            word_txt = str(w.get("word", "")).strip()
            if not word_txt:
                continue
            gap = float(w["start_sec"]) - float(cur[-1]["end_sec"]) if cur else 0.0
            # Also split when a greeting opener restarts mid-run without punctuation (e.g. "...aka welcome guys")
            if cur and (seg.speaker_id != spk or gap > 0.9):
                units.append({"start": float(cur[0]["start_sec"]), "end": float(cur[-1]["end_sec"]), "text": " ".join(str(x["word"]) for x in cur), "words": list(cur), "speaker": spk, "segment_id": seg.segment_id})
                cur = []
            cur.append(w)
            spk = seg.speaker_id
            if et.ends_sentence(word_txt):
                units.append({"start": float(cur[0]["start_sec"]), "end": float(cur[-1]["end_sec"]), "text": " ".join(str(x["word"]) for x in cur), "words": list(cur), "speaker": spk, "segment_id": seg.segment_id})
                cur = []
    if cur:
        units.append({"start": float(cur[0]["start_sec"]), "end": float(cur[-1]["end_sec"]), "text": " ".join(str(x["word"]) for x in cur), "words": list(cur), "speaker": spk, "segment_id": None})
    if len(units) < 2:
        return []

    # Further split any long unpunctuated unit that contains an internal greeting restart ("...aka welcome guys")
    split_units: list[dict[str, Any]] = []
    for u in units:
        ws = u["words"]
        cut_positions: list[int] = [0]
        for idx in range(1, len(ws) - 1):
            pair = f"{ws[idx]['word']} {ws[idx + 1]['word']}"
            if re.match(r"^(?:hey|hi|hello|welcome)\s+(?:guys|everyone|everybody|y'?all|folks)\b", pair, re.IGNORECASE):
                cut_positions.append(idx)
        if len(cut_positions) == 1:
            split_units.append(u)
        else:
            cut_positions.append(len(ws))
            for c0, c1 in itertools.pairwise(cut_positions):
                sub = ws[c0:c1]
                if sub:
                    split_units.append({"start": float(sub[0]["start_sec"]), "end": float(sub[-1]["end_sec"]), "text": " ".join(str(x["word"]) for x in sub), "words": list(sub), "speaker": u["speaker"], "segment_id": u["segment_id"]})
    units = split_units

    out: list[dict[str, Any]] = []
    total_end = max(u["end"] for u in units)

    # 1. Repeated intro / greeting chain in the opening portion of a clip:
    #    Start collecting intro hits in the opening window, then keep chaining any subsequent
    #    intro restarts within 25s of the previous restart so long multi-take intros on shorter
    #    clips are captured completely.
    opening_limit = min(120.0, max(60.0, total_end * 0.50))
    all_intro_hits = [i for i, u in enumerate(units) if _INTRO_OPENER_RE.search(u["text"])]
    intro_hits: list[int] = []
    for idx in all_intro_hits:
        if not intro_hits:
            if units[idx]["start"] <= opening_limit:
                intro_hits.append(idx)
        elif units[idx]["start"] - units[intro_hits[-1]]["start"] <= 30.0 and units[idx]["start"] - units[intro_hits[0]]["start"] <= 95.0:
            intro_hits.append(idx)
        else:
            break
    cut_before_idx = 0
    if len(intro_hits) >= 2:
        first_i, last_i = intro_hits[0], intro_hits[-1]
        lead_spk = units[last_i]["speaker"]
        if units[last_i]["start"] - units[first_i]["start"] <= 95.0 and all(units[k]["speaker"] == lead_spk for k in range(first_i, last_i + 1)):
            # Check if the utterance right before last_i was the greeting ("Welcome guys.") that belongs WITH last_i ("My name is...")
            keep_i = last_i
            if (
                keep_i > first_i
                and re.match(r"^(?:welcome|hey|hi|hello)\s+(?:guys|everyone|everybody)[.!?]?$", units[keep_i - 1]["text"].strip(), re.IGNORECASE)
                and units[keep_i]["start"] - units[keep_i - 1]["end"] <= 0.85
                and re.search(r"\b(?:my\s+name\s+is|i\s+am|in\s+(?:today'?s|this)\s+video)\b", units[keep_i]["text"], re.IGNORECASE)
            ):
                keep_i -= 1
            # If there is short pre-roll warm-up chatter before the first intro attempt ("This is a test video... Okay"), drop that too
            start_i = first_i
            if first_i > 0 and all(units[k]["speaker"] == lead_spk for k in range(first_i)):
                preroll_text = " ".join(units[k]["text"] for k in range(first_i))
                if units[first_i]["start"] <= 25.0 and _PREROLL_META_RE.search(preroll_text):
                    start_i = 0
            if keep_i > start_i:
                dropped_text = " ".join(units[k]["text"] for k in range(start_i, keep_i))
                out.append({
                    "start_sec": round(max(0.0, float(units[start_i]["start"]) - 0.03), 4),
                    "end_sec": round(max(0.0, float(units[keep_i]["start"]) - 0.03), 4),
                    "kind": "retake",
                    "text": dropped_text[:160],
                    "segment_id": units[start_i].get("segment_id"),
                    "speaker_id": lead_spk,
                    "word_count": sum(len(units[k]["words"]) for k in range(start_i, keep_i)),
                    "similarity": 1.0,
                    "kept_take": str(units[keep_i]["text"])[:120],
                })
                cut_before_idx = keep_i

    # 2 & 3. Sentence retakes, prefix restarts, and aborted dangling false starts after the opening
    i = cut_before_idx
    while i < len(units) - 1:
        a = units[i]
        b = units[i + 1]
        if a["speaker"] != b["speaker"]:
            i += 1
            continue
        gap = float(b["start"]) - float(a["end"])
        ta = [t for t in (et.norm_token(w) for w in str(a["text"]).split()) if t]
        tb = [t for t in (et.norm_token(w) for w in str(b["text"]).split()) if t]
        if not ta or not tb:
            i += 1
            continue

        matched_ratio: float | None = None
        # 2a. Full-sentence retake (original high-precision rule)
        if RETAKE_MIN_GAP_SEC <= gap <= RETAKE_MAX_GAP_SEC and len(ta) >= RETAKE_MIN_WORDS and len(tb) >= RETAKE_MIN_WORDS:
            ratio = difflib.SequenceMatcher(None, ta, tb[:len(ta)], autojunk=False).ratio()
            if ratio >= RETAKE_SIMILARITY:
                matched_ratio = ratio

        # 2b. Short/medium immediate prefix restart ("I've seen all the repos." -> "I've seen all the free repos on github...")
        if matched_ratio is None and 0.0 <= gap <= 4.0 and 3 <= len(ta) <= 10 and len(tb) >= len(ta) + 2 and ta[:3] == tb[:3]:
            extra_in_b = set(tb[: len(ta) + 2]) - set(ta)
            # Keep rhetorical emphasis like "Think about what that means." -> "Think about what that really means..."
            if not (extra_in_b & _RHETORICAL_INTENSIFIERS):
                ratio = difflib.SequenceMatcher(None, ta, tb[: len(ta) + 2], autojunk=False).ratio()
                if ratio >= 0.72:
                    matched_ratio = ratio

        # 3. Aborted dangling false start ("is get [pause] Get moe", "And of course since the audience is a All around / since the target audience is very broad")
        if matched_ratio is None and 0.0 <= gap <= 4.5 and 1 <= len(ta) <= 12:
            raw_a_end = str(a["text"]).strip()
            a_unpunctuated = not et.ends_sentence(raw_a_end)
            if a_unpunctuated and ta[-1] in _DANGLING_END_WORDS:
                if len(ta) <= 3 and tb[0] == ta[-1] and gap >= 0.45:
                    matched_ratio = 0.85
                else:
                    content_a = {w for w in ta if len(w) >= 4 and w not in et.STOPWORDS}
                    content_b = {w for w in tb[:10] if len(w) >= 4 and w not in et.STOPWORDS}
                    if content_a and len(content_a & content_b) >= 1 and ("since" in ta and "since" in tb[:3] or len(content_a & content_b) >= 2):
                        matched_ratio = 0.8

        if matched_ratio is not None:
            out.append({
                "start_sec": round(max(0.0, float(a["start"]) - 0.03), 4),
                "end_sec": round(max(0.0, float(b["start"]) - 0.03), 4),
                "kind": "retake",
                "text": str(a["text"]),
                "segment_id": a.get("segment_id"),
                "speaker_id": a["speaker"],
                "word_count": len(ta),
                "similarity": round(float(matched_ratio), 3),
                "kept_take": str(b["text"])[:120],
            })
        i += 1

    return _merge_retake_spans(out)


def compute_pacing_plan(state: ProjectAnalysisState, common_duration: float, rules: dict[str, Any] | None = None) -> PacingPlan:
    """Kept master-clock intervals after setup-delay trim, pause compression and disfluency removal."""
    rules = dict(rules or resolve_pacing_rules(state))
    er = state.profile.get("editing_rules", {}) or {}
    keep_pad = float(rules.get("keep_padding_sec", er.get("keep_padding_sec", 0.2)))
    guard = float(rules["edge_guard_sec"])
    trim_setup = bool(er.get("trim_setup_delay", True)) and state.intent.remove_setup_delay
    remove_silence = bool(state.intent.remove_silence) or bool(er.get("remove_silence"))  # V1.8: a revision can ask for it
    excise_interruptions = bool(er.get("excise_interruption_gaps", True)) and (state.intent.remove_silence or state.intent.build_rough_cut)
    evidence = speech_evidence(state)

    range_start, range_end = 0.0, float(common_duration)
    if state.intent.time_range_sec is not None:
        r0, r1 = state.intent.time_range_sec
        range_start = max(0.0, min(common_duration, float(r0)))
        range_end = max(range_start, min(common_duration, float(r1)))
    # Trim bounds follow words/segments only: crew noise in a setup delay must not defeat the trim
    ev_in = [e for e in evidence if e[1] > range_start and e[0] < range_end and e[2] != "activity"]

    start_bound = range_start
    if trim_setup and state.setup_delay_sec >= 0.40:
        start_bound = max(range_start, state.setup_delay_sec - keep_pad)
        if ev_in:
            start_bound = min(start_bound, max(range_start, ev_in[0][0] - max(guard, keep_pad * 0.5)))
    end_bound = range_end
    if remove_silence:
        for iv in state.silence_intervals:
            if iv.label == "trailing_silence":
                cand = min(range_end, iv.start_sec + keep_pad)
                if ev_in:
                    cand = max(cand, min(range_end, ev_in[-1][1] + max(guard, keep_pad * 0.5)))
                if cand > start_bound + 0.5:
                    end_bound = cand
        # V1.8: removing silence always trims the dead air before the first and after the last word,
        # whether or not a setup delay was detected (the edit never opens on seconds of room tone).
        # Word edges are measured acoustically, so the padding is real padding, not ASR slack.
        eff_inner = 0.32 if rules.get("remove_all_silence") else INNER_SILENCE_SEC
        acoustic_words = [w for w in refined_words(state, inner_silence_sec=eff_inner) if w[1] > range_start and w[0] < range_end]
        first_s = acoustic_words[0][0] if acoustic_words else (ev_in[0][0] if ev_in else None)
        last_e = acoustic_words[-1][1] if acoustic_words else (ev_in[-1][1] if ev_in else None)
        if first_s is not None and last_e is not None:
            head = max(range_start, first_s - max(guard, keep_pad))
            tail = min(range_end, last_e + max(guard, keep_pad))
            if tail > head + 0.5:
                start_bound = max(start_bound, head)
                # With measured word edges the acoustic tail is authoritative: the silence detector's
                # trailing-silence start can fall inside the last word's decay and clip it.
                end_bound = tail if acoustic_words else min(end_bound, tail)
    else:
        acoustic_words = []
    plan = PacingPlan(kept=[], rules=rules, start_bound=start_bound, end_bound=end_bound)
    if end_bound <= start_bound + 0.25:
        plan.kept = [TimeInterval(round(range_start, 4), round(max(range_start + 0.5, range_end), 4), "kept_full")]
        return plan

    moments = _moments(state)
    index = SegmentIndex(state.transcript_segments)
    cuts: list[dict[str, Any]] = []
    if remove_silence:
        candidates: list[tuple[float, float]] = []
        # V1.8: pause candidates are the gaps between the words' measured (acoustic) edges whenever words
        # and audio exist, whatever the policy; the policy only decides how much of each pause is kept.
        # ASR segment ends run past the real end of speech (often by ~0.5 s), so gaps measured from them kept
        # extra dead air on top of the planned pause.
        word_gaps = _word_gaps(state, start_bound, end_bound, acoustic_words) if acoustic_words else None
        if word_gaps is None and rules.get("remove_all_silence"):
            word_gaps = _word_gaps(state, start_bound, end_bound)
        if word_gaps is not None:
            candidates = word_gaps
        else:
            for iv in state.silence_intervals:
                if iv.label != "silence":
                    continue
                lo, hi = max(start_bound, iv.start_sec), min(end_bound, iv.end_sec)
                if hi - lo <= 0.15:
                    continue
                candidates += _silent_subgaps((lo, hi), evidence)
        env_info = _dialogue_envelope(state)
        cut_sustained = None
        cut_offset = 0.0
        cut_margin_w = 4
        if env_info is not None:
            _env, _thr, _cam = env_info
            _cand_mask = _sustained_mask(_env, _thr)
            if float(_cand_mask.mean()) >= 0.02:
                cut_sustained = _cand_mask
                _sync = state.sync_result
                cut_offset = _sync.source_time(_cam, 0.0) if _sync is not None else 0.0
                _fps = float(state.fps_num) / max(1.0, float(state.fps_den))
                cut_margin_w = max(2, round((1.0 / max(_fps, 1.0)) / ENERGY_WINDOW_SEC))
        for g in candidates:
            dur = g[1] - g[0]
            kind, reasons = classify_gap(g, state, moments, rules, index)
            keep = _target_keep(kind, rules, dur)
            if rules["pause_policy"] == "remove":
                min_saving = 0.15
            else:
                min_saving = float(rules["min_pause_saving_sec"])
            lead = max(guard, keep * 0.55)
            tail = max(guard, keep - lead, guard)
            cut_s, cut_e = g[0] + lead, g[1] - tail
            if cut_sustained is not None and cut_e > cut_s:
                cut_s, cut_e = _snap_cut_to_silence(
                    cut_s,
                    cut_e,
                    sustained=cut_sustained,
                    offset=cut_offset,
                    margin_w=cut_margin_w,
                    g_lo=g[0],
                    g_hi=g[1],
                )
            protected = kind in PROTECTED_KINDS and rules["pause_policy"] != "remove"
            decided_cut = (cut_e - cut_s) >= min_saving and rules["pause_policy"] != "keep"
            plan.pauses.append(
                {
                    "start_sec": round(g[0], 4),
                    "end_sec": round(g[1], 4),
                    "kind": kind,
                    "protected": protected,
                    "original_sec": round(dur, 3),
                    "kept_sec": round(dur - (cut_e - cut_s) if decided_cut else dur, 3),
                    "reasons": reasons,
                }
            )
            if decided_cut:
                cuts.append({"start_sec": round(cut_s, 4), "end_sec": round(cut_e, 4), "kind": f"pause:{kind}", "reason": "; ".join(reasons)})
    if excise_interruptions:
        for iv in state.interruption_intervals or []:
            lo = max(start_bound, iv.start_sec + keep_pad)
            hi = min(end_bound, iv.end_sec - keep_pad)
            for g in _silent_subgaps((lo, hi), evidence):
                if g[1] - g[0] >= 0.25:
                    cuts.append({"start_sec": round(g[0], 4), "end_sec": round(g[1], 4), "kind": "interruption_gap", "reason": f"recording interruption {iv.duration_sec:.1f}s"})

    disfl = find_disfluencies(state, rules) if (state.intent.build_rough_cut or remove_silence) else []
    if rules.get("remove_retakes") and (state.intent.build_rough_cut or remove_silence):
        takes = find_retakes(state)
        disfl = [d for d in disfl if not any(t["start_sec"] <= d["start_sec"] and d["end_sec"] <= t["end_sec"] for t in takes)] + takes
    disfl = [d for d in disfl if d["start_sec"] >= start_bound - 0.05 and d["end_sec"] <= end_bound]
    for d in disfl:
        d["start_sec"] = max(d["start_sec"], start_bound)
    for _attempt in range(3):
        all_cuts = sorted(cuts + [{"start_sec": d["start_sec"], "end_sec": d["end_sec"], "kind": f"disfluency:{d['kind']}", "reason": f"removed {d['kind'].replace('_', ' ')} '{d['text']}'"} for d in disfl], key=lambda c: c["start_sec"])
        kept, merged = _kept_from_cuts(start_bound, end_bound, all_cuts)
        # A sliver of silence between two cuts is a flash of room tone: drop it
        if len(kept) > 1:
            slivers = [k for k in kept if k.duration_sec < 0.3 and not any(e[0] < k.end_sec and e[1] > k.start_sec for e in evidence)]
            if slivers and len(slivers) < len(kept):
                extra = [{"start_sec": k.start_sec - 0.001, "end_sec": k.end_sec + 0.001, "kind": "sliver", "reason": "silent sliver between cuts"} for k in slivers]
                kept, merged = _kept_from_cuts(start_bound, end_bound, all_cuts + extra)
        # A disfluency cut must not strand a sliver of speech (flash frame); cancel it instead
        bad = set()
        for k in kept:
            if k.duration_sec < 0.3 and any(e[0] < k.end_sec and e[1] > k.start_sec for e in evidence):
                for d in disfl:
                    if abs(d["end_sec"] - k.start_sec) < 1e-3 or abs(d["start_sec"] - k.end_sec) < 1e-3:
                        bad.add(id(d))
        if not bad:
            break
        disfl = [d for d in disfl if id(d) not in bad]
    plan.kept = kept
    plan.cuts = merged
    plan.disfluencies = disfl
    return plan


def _kept_from_cuts(start: float, end: float, cuts: list[dict[str, Any]]) -> tuple[list[TimeInterval], list[dict[str, Any]]]:
    merged: list[dict[str, Any]] = []
    for c in sorted(cuts, key=lambda c: c["start_sec"]):
        cs, ce = max(start, c["start_sec"]), min(end, c["end_sec"])
        if ce - cs < 0.05:
            continue
        if merged and cs <= merged[-1]["end_sec"] + 0.05:
            merged[-1]["end_sec"] = round(max(merged[-1]["end_sec"], ce), 4)
            merged[-1]["kind"] += "+" + c["kind"]
            merged[-1]["reason"] += "; " + c["reason"]
        else:
            merged.append({**c, "start_sec": round(cs, 4), "end_sec": round(ce, 4)})
    kept: list[TimeInterval] = []
    cursor = start
    for c in merged:
        if c["start_sec"] > cursor + 0.10:
            kept.append(TimeInterval(round(cursor, 4), round(c["start_sec"], 4), f"kept_{len(kept) + 1}"))
        cursor = max(cursor, c["end_sec"])
    if end > cursor + 0.10:
        kept.append(TimeInterval(round(cursor, 4), round(end, 4), f"kept_{len(kept) + 1}"))
    if not kept:
        kept.append(TimeInterval(round(start, 4), round(end, 4), "kept_1"))
    for c in merged:
        c["saved_sec"] = round(c["end_sec"] - c["start_sec"], 4)
    return kept, merged


# ---------------------------------------------------------------------------
# Objective pacing metrics (used by the Rough Cut assessor, QC and the evaluation)
# ---------------------------------------------------------------------------
# Reference values are fixed per format (NOT read from the editable rules) so a correction
# cannot move the goalposts it is measured against.
REF_PROTECTED_FLOOR: dict[str, float] = {"daily_news": 0.5, "podcast": 0.8, "interview": 0.9, "gameshow": 1.2, "sports_discussion": 0.6, "social": 0.4, "youtube": 0.45}
REF_NATURAL_CAP: dict[str, float] = {"daily_news": 0.6, "podcast": 1.0, "interview": 1.1, "gameshow": 0.8, "sports_discussion": 0.8, "social": 0.45, "youtube": 0.55}
REF_MAX_EDITS_PER_MIN: dict[str, float] = {"daily_news": 16.0, "podcast": 8.0, "interview": 6.0, "gameshow": 14.0, "sports_discussion": 12.0, "social": 20.0, "youtube": 18.0}
_REF_RULES: dict[str, Any] = {"protect_question_pauses": True, "protect_punchline_pauses": True, "protect_reaction_pauses": True}


def _overlap(a: tuple[float, float], kept: list[TimeInterval]) -> float:
    return sum(max(0.0, min(a[1], k.end_sec) - max(a[0], k.start_sec)) for k in kept)


def interior_cut_points(kept: list[TimeInterval]) -> list[tuple[float, float]]:
    """(out_point, in_point) pairs on the master clock for every interior splice."""
    return [(kept[i].end_sec, kept[i + 1].start_sec) for i in range(len(kept) - 1)]


def pacing_metrics(state: ProjectAnalysisState, kept: list[TimeInterval], *, declared_disfluencies: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Measure pause handling and cut safety of a kept-interval list against fixed references."""
    fmt = format_key(state.profile)
    floor = REF_PROTECTED_FLOOR[fmt]
    cap = REF_NATURAL_CAP[fmt]
    evidence = speech_evidence(state)
    moments = _moments(state)
    index = SegmentIndex(state.transcript_segments)
    protected, unprot = [], []
    for iv in state.silence_intervals:
        if iv.label != "silence":
            continue
        for g in _silent_subgaps((iv.start_sec, iv.end_sec), evidence):
            if g[1] - g[0] < 0.15:
                continue
            kind, _ = classify_gap(g, state, moments, _REF_RULES, index)
            if kind == "turn_beat":
                continue  # V1.3: kept at a bounded beat length (< 1 s); neither dead air nor protected
            row = {"start_sec": round(g[0], 3), "end_sec": round(g[1], 3), "kind": kind, "original_sec": round(g[1] - g[0], 3), "kept_sec": round(_overlap(g, kept), 3)}
            (protected if kind in PROTECTED_KINDS else unprot).append(row)
    retained = [p for p in protected if p["kept_sec"] >= min(p["original_sec"], floor) - 0.05]
    # Dead air counts only where trimming would save at least 0.3 s (worth an editor's edit point)
    worth = [p for p in unprot if p["original_sec"] - cap >= 0.3]
    excess_possible = sum(p["original_sec"] - cap for p in worth)
    excess = sum(max(0.0, p["kept_sec"] - cap) for p in worth)
    dead_air_kept = [p for p in worth if p["kept_sec"] - cap >= 0.3]
    # Cut safety
    words = audible_words(state, [w for s in state.transcript_segments for w in et.segment_words(s)])
    declared = [(d["start_sec"], d["end_sec"]) for d in (declared_disfluencies or [])]
    inside_word, inside_segment = [], []
    for out_pt, in_pt in interior_cut_points(kept):
        for t in (out_pt, in_pt):
            w = et.inside_word(t, words)
            if w is not None:
                inside_word.append({"at_sec": round(t, 3), "word": w["word"], "word_start": round(w["start_sec"], 3)})
                continue
            for s in state.transcript_segments:
                if s.start_sec + 0.08 < t < s.end_sec - 0.08 and not et.segment_words(s):
                    inside_segment.append({"at_sec": round(t, 3), "segment_id": s.segment_id})
                    break
    lost = []
    for w in words:
        if not et.is_speech_token(w.get("word")):
            continue  # a punctuation-only ASR token is not a word that can be lost
        mid = (w["start_sec"] + w["end_sec"]) / 2.0
        if any(a - 1e-3 <= mid <= b + 1e-3 for a, b in declared):
            continue
        if mid < kept[0].start_sec - 1e-3 or mid > kept[-1].end_sec + 1e-3:
            continue  # setup/trailing trims are bounded separately
        if not any(k.start_sec - 1e-3 <= mid <= k.end_sec + 1e-3 for k in kept):
            lost.append({"word": w["word"], "at_sec": round(mid, 3), "word_start": round(w["start_sec"], 3)})
    edited = sum(k.duration_sec for k in kept)
    n_cuts = max(0, len(kept) - 1)
    return {
        "format": fmt,
        "protected_pauses": len(protected),
        "protected_retained": len(retained),
        "protected_retention": round(len(retained) / len(protected), 4) if protected else 1.0,
        "protected_detail": protected,
        "unprotected_pauses": len(unprot),
        "dead_air_excess_possible_sec": round(excess_possible, 3),
        "dead_air_excess_kept_sec": round(excess, 3),
        "dead_air_removed_ratio": round(1.0 - excess / excess_possible, 4) if excess_possible > 1e-6 else 1.0,
        "dead_air_kept": dead_air_kept,
        "protected_lost": [p for p in protected if p not in retained],
        "flash_fragments": [{"at_sec": round(k.start_sec, 3), "duration_sec": round(k.duration_sec, 3)} for k in kept if k.duration_sec < 0.3 and any(e[0] < k.end_sec and e[1] > k.start_sec for e in evidence)],
        "cuts_inside_words": inside_word,
        "cuts_inside_segments": inside_segment,
        "words_lost": lost,
        "interior_cuts": n_cuts,
        "edited_sec": round(edited, 3),
        "edits_per_min": round(n_cuts / (edited / 60.0), 3) if edited > 1 else 0.0,
        "ref_max_edits_per_min": REF_MAX_EDITS_PER_MIN[fmt],
    }


__all__ = [
    "FORMAT_PACING_DEFAULTS",
    "PROTECTED_KINDS",
    "PacingPlan",
    "SegmentIndex",
    "classify_gap",
    "compute_pacing_plan",
    "find_disfluencies",
    "format_key",
    "interior_cut_points",
    "pacing_metrics",
    "pause_inventory",
    "resolve_pacing_rules",
    "speech_evidence",
]
