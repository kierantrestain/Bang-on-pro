# SPDX-FileCopyrightText: 2026 Bang On Pro Contributors
# SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
"""Independent measurements of source media: probe, audio, words, silence.

These deliberately do not import the production pipeline. The word timings come from the
harness's own faster-whisper pass (cached per file), so a gate cannot pass just because the
pipeline agrees with itself.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

import numpy as np

SAMPLE_RATE = 16000
WINDOW_SEC = 0.01


def _tool(name: str) -> str:
    found = shutil.which(name)
    if not found:
        raise RuntimeError(f"{name} is required on PATH for the acceptance harness")
    return found


@dataclass(frozen=True)
class SourceInfo:
    path: str
    fps_num: int
    fps_den: int
    width: int
    height: int
    duration_sec: float

    @property
    def fps(self) -> Fraction:
        return Fraction(self.fps_num, self.fps_den)


def probe(path: str | Path) -> SourceInfo:
    out = subprocess.run(
        [_tool("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,r_frame_rate:format=duration", "-of", "json", str(path)],
        capture_output=True, text=True, check=True, timeout=120,
    ).stdout
    data = json.loads(out)
    st = data["streams"][0]
    rate = Fraction(st["r_frame_rate"])
    return SourceInfo(str(path), rate.numerator, rate.denominator, int(st["width"]), int(st["height"]), float(data["format"]["duration"]))


def decode_audio(path: str | Path, sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    raw = subprocess.run(
        [_tool("ffmpeg"), "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(sample_rate), "-f", "f32le", "-"],
        capture_output=True, check=True, timeout=1800,
    ).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()


def window_db(pcm: np.ndarray, sample_rate: int = SAMPLE_RATE, window_sec: float = WINDOW_SEC) -> np.ndarray:
    n = int(sample_rate * window_sec)
    usable = (len(pcm) // n) * n
    frames = pcm[:usable].reshape(-1, n)
    rms = np.sqrt(np.mean(frames.astype(np.float64) ** 2, axis=1)) + 1e-12
    return 20.0 * np.log10(rms)


def silence_threshold_db(db: np.ndarray) -> float:
    """Sound threshold: 6 dB above the room-tone floor (10th percentile), kept 10 dB under speech."""
    floor = float(np.percentile(db, 10))
    speech = float(np.percentile(db, 90))
    return float(min(floor + 6.0, speech - 10.0))


def sound_mask(db: np.ndarray, sustain: int = 3) -> tuple[np.ndarray, float]:
    """Windows that are part of sustained sound (>= ``sustain`` consecutive windows over threshold)."""
    thr = silence_threshold_db(db)
    loud = db >= thr
    out = np.zeros_like(loud)
    start = None
    for i, v in enumerate(np.append(loud, False)):
        if v and start is None:
            start = i
        elif not v and start is not None:
            if i - start >= sustain:
                out[start:i] = True
            start = None
    return out, thr


def acoustic_words(words: list[dict], db: np.ndarray, search: float = 0.2) -> list[dict]:
    """Independent words with edges moved to the sustained sound within ±``search`` s (never across a neighbour)."""
    mask, _ = sound_mask(db)
    ws = sorted(words, key=lambda w: w["start"])
    out: list[dict] = []
    for k, w in enumerate(ws):
        lo = max(w["start"] - search, out[-1]["end"] if out else 0.0)
        hi = min(w["end"] + search, ws[k + 1]["start"] if k + 1 < len(ws) else w["end"] + search)
        a, b = max(0, int(lo / WINDOW_SEC)), min(len(mask), int(np.ceil(hi / WINDOW_SEC)))
        # sound runs in the search window; the word is the runs that overlap its ASR span (a breath that
        # ends before the word, or a sound that starts after it, is not part of it)
        runs, start = [], None
        for i in range(a, b + 1):
            v = i < b and bool(mask[i])
            if v and start is None:
                start = i
            elif not v and start is not None:
                runs.append((start, i))
                start = None
        def full(r: tuple[int, int]) -> tuple[int, int]:
            """The run's true extent (the search window may have cut it short)."""
            s0, e0 = r
            while s0 > 0 and mask[s0 - 1]:
                s0 -= 1
            while e0 < len(mask) and mask[e0]:
                e0 += 1
            return s0, e0

        def ov(r: tuple[int, int], a0: float, a1: float) -> float:
            f = full(r)
            return max(0.0, min(f[1] * WINDOW_SEC, a1) - max(f[0] * WINDOW_SEC, a0))

        prev_w = ws[k - 1] if k > 0 else None
        next_w = ws[k + 1] if k + 1 < len(ws) else None
        # a sound run straddling two words' ASR spans is credited to the word it overlaps most
        mine = [r for r in runs if r[1] * WINDOW_SEC > w["start"] - 0.02 and r[0] * WINDOW_SEC < w["end"] + 0.02
                and not (ov(r, w["start"], w["end"]) < 0.3 * (w["end"] - w["start"]) and (
                    (prev_w and ov(r, prev_w["start"], prev_w["end"]) > ov(r, w["start"], w["end"]))
                    or (next_w and ov(r, next_w["start"], next_w["end"]) > ov(r, w["start"], w["end"]))))]
        if not mine:
            out.append(dict(w))
            continue
        s2, e2 = mine[0][0] * WINDOW_SEC, mine[-1][1] * WINDOW_SEC
        out.append({**w, "start": round(max(lo, min(s2, w["end"])), 3), "end": round(min(hi, max(e2, s2 + WINDOW_SEC)), 3), "asr_start": w["start"], "asr_end": w["end"]})
    return out


def file_identity(path: str | Path) -> str:
    p = Path(path)
    st = p.stat()
    h = hashlib.sha256(f"{p.resolve()}|{st.st_size}|{int(st.st_mtime)}".encode())
    with p.open("rb") as f:
        h.update(f.read(1 << 20))
        if st.st_size > (2 << 20):
            f.seek(-(1 << 20), 2)
            h.update(f.read(1 << 20))
    return h.hexdigest()[:24]


def independent_words(path: str | Path, model_dir: str | Path, model: str = "faster-whisper-small", cache_dir: str | Path | None = None) -> list[dict]:
    """Word timings from the harness's own faster-whisper pass, cached by file identity + model."""
    cache = Path(cache_dir) if cache_dir else Path(path).parent
    cache.mkdir(parents=True, exist_ok=True)
    key = cache / f"words_{file_identity(path)}_{model}.json"
    if key.is_file():
        return json.loads(key.read_text(encoding="utf-8"))
    from faster_whisper import WhisperModel

    wm = WhisperModel(str(Path(model_dir) / model), device="cpu", compute_type="int8")
    # Decode with ffmpeg ourselves: faster-whisper's PyAV loader is version-sensitive.
    audio = decode_audio(path, SAMPLE_RATE)
    segments, _info = wm.transcribe(audio, word_timestamps=True, vad_filter=False, beam_size=5, condition_on_previous_text=False)
    words = []
    for seg in segments:
        for w in seg.words or []:
            text = w.word.strip()
            if text and w.end > w.start:
                words.append({"word": text, "start": round(float(w.start), 3), "end": round(float(w.end), 3), "p": round(float(w.probability), 3)})
    key.write_text(json.dumps(words), encoding="utf-8")
    return words


def normal_word(text: str) -> str:
    return "".join(ch for ch in text.casefold() if ch.isalnum())


__all__ = ["SAMPLE_RATE", "SourceInfo", "decode_audio", "file_identity", "independent_words", "normal_word", "probe", "silence_threshold_db", "window_db"]
