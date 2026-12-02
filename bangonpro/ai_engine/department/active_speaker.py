# SPDX-FileCopyrightText: 2026 Bang On Pro Contributors
# SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
"""Who is talking, worked out from the voices and the pictures (V1.8, T8).

Multicamera shoots often share one sound recording: every camera carries the same room or desk mix, so the
per-microphone loudness the transcription uses to tell speakers apart sees one speaker. This module finds the
speakers another way:

1. **Voices.** Speaker embeddings (WeSpeaker ResNet34, ONNX) of short windows of speech, clustered with
   spectral clustering; the number of voices is chosen from the eigengap of the affinity graph.
2. **Faces.** Faces are found in each camera (YuNet, OpenCV) on a sample of the programme and followed as
   seats (a face that stays in one place); the mouth region of each seat is compared frame to frame.
   Pictures of faces (a poster or a screen showing a still) do not change pose and are left out.
3. **Who is who.** Each voice is matched to the seat whose mouth moves most while that voice talks
   (Hungarian assignment across all seats), which gives each voice a camera and a place in the frame.

The transcript is then relabelled word by word (a voice change splits a segment), and the rough cut follows the
detected speaker-to-camera map. The dialogue stays on one source, since the cameras carry the same sound.
Everything is measured and recorded (``state.metadata["active_speaker"]``); nothing is guessed when the
models are missing or the evidence is weak: the step then reports why and leaves the transcript as it was.
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

ASD_VERSION = "1.8-asd-1"
FACE_MODEL_ID = "yunet-face-2023mar"
FACE_MODEL_FILE = "face_detection_yunet_2023mar.onnx"
VOICE_MODEL_ID = "wespeaker-en-voxceleb-resnet34"
VOICE_MODEL_FILE = "wespeaker_en_voxceleb_resnet34.onnx"

SR = 16000
WIN_SEC, HOP_SEC = 1.5, 0.75
FACE_FPS = 10.0
FACE_WIDTH = 640
MAX_FACE_SEC = 360.0  # pictures analysed per camera: enough evidence to match voices to faces
CHUNK_SEC = 40.0
MAX_VOICES = 6
CROSSTALK_MAX_SEC, CROSSTALK_GAP_SEC = 1.0, 0.1
MAX_CLUSTER_WINDOWS = 2000  # the affinity graph stays small (2000 x 2000) on long programmes
STILL_FACE = 0.15  # face widths: posters and stills measured 0.03-0.07, the stillest person on camera 0.28


# --------------------------------------------------------------------------------------------- models
def model_paths(model_dir: str | Path | None = None) -> dict[str, Path | None]:
    from bangonpro.ai_engine.model_manager import resolve_model_dir

    root = resolve_model_dir(model_dir)
    out: dict[str, Path | None] = {}
    for mid, fname in ((FACE_MODEL_ID, FACE_MODEL_FILE), (VOICE_MODEL_ID, VOICE_MODEL_FILE)):
        p = root / mid / fname
        out[mid] = p if p.is_file() and p.stat().st_size > 0 else None
    return out


def video_cameras(state: Any) -> list[str]:
    return [cid for cid, a in state.media_assets.items() if a.has_video and a.camera_role != "audio_recorder"]


def level_spread_db(state: Any, cams: list[str], max_sec: float = 120.0) -> dict[str, float]:
    """How much the loudness difference between each camera's sound and the reference camera's varies (dB).

    Separate microphones are told apart by exactly this: the level difference swings with who is talking.
    When every camera carries the same mix it stays put (measured 0.0-0.3 dB on two cameras sharing one mix).
    Robust spread (IQR / 1.35) of the per-100 ms difference over the louder half (either camera) of up to ``max_sec``.
    """
    sync = state.sync_result
    ref = sync.reference_camera_id if sync and sync.reference_camera_id in cams else cams[0]
    # the span on the master clock where every camera has material (a camera that started late has no sound
    # before its offset: reading from 0 there would compare two different moments)
    lo, hi = 0.0, float(state.media_assets[ref].duration_sec)
    if sync:
        for cid in cams:
            lo = max(lo, float(sync.master_time(cid, 0.0)))
            hi = min(hi, float(sync.master_time(cid, float(state.media_assets[cid].duration_sec))))
    if hi - lo < 2.0:
        return {}
    dur = min(max_sec, hi - lo)
    start = lo + (hi - lo - dur) / 2.0

    def levels(cid: str) -> np.ndarray:
        t0 = sync.source_time(cid, start) if sync else start
        pcm = _ffmpeg_pcm(state.media_assets[cid].file_path, t0, dur)
        hop = SR // 10
        n = len(pcm) // hop
        return 10.0 * np.log10(np.mean(pcm[: n * hop].reshape(n, hop) ** 2, axis=1) + 1e-3) if n else np.zeros(0)

    base = levels(ref)
    out: dict[str, float] = {}
    for cid in cams:
        if cid == ref or not state.media_assets[cid].has_audio:
            continue
        other = levels(cid)
        n = min(len(base), len(other))
        if n < 20:
            continue
        b, o = base[:n], other[:n]
        # speech on either camera (the louder of the two): judging only where the reference is loud would see
        # one wearer's turns and miss exactly the swing that tells separate microphones apart
        both = np.maximum(b, o)
        loud = both >= np.median(both)
        d = o[loud] - b[loud]
        q75, q25 = np.percentile(d, [75, 25])
        out[cid] = round(float((q75 - q25) / 1.35), 3)
    return out


SHARED_SPREAD_DB = 1.5  # below this the cameras carry one mix: the microphones cannot tell speakers apart


def needed(state: Any) -> tuple[bool, str]:
    """Whether speakers must be found from voices and faces (the cameras' microphones cannot tell them apart)."""
    prefs = state.profile.get("camera_preferences") or {}
    if prefs.get("active_speaker_detection") is False:
        return False, "turned off in the profile"
    cams = [c for c in video_cameras(state) if state.media_assets[c].has_audio]
    if len(video_cameras(state)) < 2:
        return False, "one camera"
    if not [s for s in state.transcript_segments if not s.deleted]:
        return False, "no speech"
    if any(a.camera_role == "audio_recorder" or (a.has_audio and not a.has_video) for a in state.media_assets.values()) and len(cams) < 2:
        return True, "one sound recording for several cameras"
    if len(cams) < 2:
        return True, "only one camera recorded sound"
    spread = level_spread_db(state, cams)
    state.metadata["camera_level_spread_db"] = spread
    if spread and max(spread.values()) < SHARED_SPREAD_DB:
        return True, f"the cameras carry the same sound (level difference varies {max(spread.values()):.2f} dB; separate microphones vary far more)"
    return False, f"separate microphones (level difference varies up to {max(spread.values(), default=0.0):.1f} dB)"


# --------------------------------------------------------------------------------------------- audio
def _ffmpeg_pcm(path: str, start: float, dur: float | None) -> np.ndarray:
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{max(0.0, start):.3f}", "-i", path]
    if dur is not None:
        cmd += ["-t", f"{dur:.3f}"]
    cmd += ["-ac", "1", "-ar", str(SR), "-f", "s16le", "-"]
    res = subprocess.run(cmd, capture_output=True, timeout=3600, check=False)
    return np.frombuffer(res.stdout, dtype=np.int16).astype(np.float32)  # int16 scale, as the model was trained


def _mel_banks(n_fft: int = 512, n_mels: int = 80, lo: float = 20.0, hi: float = 8000.0) -> np.ndarray:
    def mel(f: np.ndarray | float) -> np.ndarray | float:
        return 1127.0 * np.log(1.0 + np.asarray(f) / 700.0)

    pts = np.linspace(mel(lo), mel(hi), n_mels + 2)
    mb = mel(np.fft.rfftfreq(n_fft, 1.0 / SR))
    fb = np.zeros((n_mels, n_fft // 2 + 1))
    for i in range(n_mels):
        a, c, b = pts[i], pts[i + 1], pts[i + 2]
        fb[i] = np.clip(np.minimum((mb - a) / (c - a), (b - mb) / (b - c)), 0.0, None)
    return fb


_FB = _mel_banks()


def fbank(sig: np.ndarray) -> np.ndarray:
    """80-band log mel filterbank, 25 ms / 10 ms, Kaldi conventions, mean-normalised (WeSpeaker input)."""
    n = 1 + (len(sig) - 400) // 160
    if n <= 0:
        return np.zeros((0, 80), dtype=np.float32)
    idx = np.arange(400)[None, :] + 160 * np.arange(n)[:, None]
    fr = sig[idx].astype(np.float64)
    fr = fr - fr.mean(1, keepdims=True)
    fr = np.concatenate([fr[:, :1] - 0.97 * fr[:, :1], fr[:, 1:] - 0.97 * fr[:, :-1]], 1)
    win = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(400) / 399)) ** 0.85
    spec = np.abs(np.fft.rfft(fr * win, 512)) ** 2
    f = np.log(np.maximum(spec @ _FB.T, 1.1920929e-07))
    return (f - f.mean(0)).astype(np.float32)


def speech_windows(segments: list[Any], total_sec: float) -> list[tuple[float, float]]:
    """Windows of WIN_SEC (hop HOP_SEC) at least half covered by spoken words (segments when there are none)."""
    spans: list[tuple[float, float]] = []
    for s in segments:
        words = [w for w in (s.words or []) if w.get("end_sec") is not None]
        if words:
            spans += [(float(w["start_sec"]), float(w["end_sec"])) for w in words]
        else:
            spans.append((float(s.start_sec), float(s.end_sec)))
    spans.sort()
    out: list[tuple[float, float]] = []
    j = 0
    t = 0.0
    while t + WIN_SEC <= total_sec + 1e-6:
        while j < len(spans) and spans[j][1] <= t:
            j += 1
        cov, k = 0.0, j
        while k < len(spans) and spans[k][0] < t + WIN_SEC:
            cov += max(0.0, min(t + WIN_SEC, spans[k][1]) - max(t, spans[k][0]))
            k += 1
        if cov >= 0.5 * WIN_SEC:
            out.append((round(t, 3), round(t + WIN_SEC, 3)))
        t += HOP_SEC
    return out


def embed_windows(model: Path, audio: np.ndarray, windows: list[tuple[float, float]], token: Any = None) -> np.ndarray:
    import onnxruntime as ort

    sess = ort.InferenceSession(str(model), providers=["CPUExecutionProvider"])
    name = sess.get_inputs()[0].name
    out = []
    for i, (a, b) in enumerate(windows):
        if token is not None and i % 50 == 0:
            token.check("speaker embeddings")
        seg = audio[int(a * SR): int(b * SR)]
        e = sess.run(None, {name: fbank(seg)[None]})[0][0]
        out.append(e / (np.linalg.norm(e) + 1e-9))
    return np.array(out, dtype=np.float32).reshape(len(out), -1)


def _kmeans_rows(x: np.ndarray, k: int, seeds: int = 8) -> np.ndarray:
    best, best_cost = None, np.inf
    for seed in range(seeds):
        rng = np.random.default_rng(seed)
        c = x[rng.choice(len(x), k, replace=False)]
        for _ in range(60):
            d = ((x[:, None] - c[None]) ** 2).sum(-1)
            lab = d.argmin(1)
            c2 = np.array([x[lab == j].mean(0) if (lab == j).any() else c[j] for j in range(k)])
            if np.allclose(c2, c):
                break
            c = c2
        cost = float(((x - c[lab]) ** 2).sum())
        if cost < best_cost:
            best, best_cost = lab, cost
    return np.asarray(best)


def cluster_voices(emb: np.ndarray, max_voices: int = MAX_VOICES) -> tuple[np.ndarray, dict[str, Any]]:
    """Spectral clustering of unit embeddings; the number of voices from the eigengap.

    The affinity graph is n x n: a long programme is clustered on an evenly spread sample of windows and every
    window then joins the voice whose centre it is nearest (a 2-hour show has ~9,600 windows)."""
    if len(emb) <= MAX_CLUSTER_WINDOWS:
        return _cluster_voices(emb, max_voices)
    idx = np.linspace(0, len(emb) - 1, MAX_CLUSTER_WINDOWS).round().astype(int)
    sub, info = _cluster_voices(emb[idx], max_voices)
    cents = np.array([emb[idx][sub == j].mean(0) for j in range(int(sub.max()) + 1)])
    cents /= np.linalg.norm(cents, axis=1, keepdims=True) + 1e-9
    return (emb @ cents.T).argmax(1), {**info, "clustered_on": len(idx), "windows": len(emb)}


def _cluster_voices(emb: np.ndarray, max_voices: int = MAX_VOICES) -> tuple[np.ndarray, dict[str, Any]]:
    n = len(emb)
    if n < 6:
        return np.zeros(n, dtype=int), {"voices": 1, "reason": "too little speech"}
    sim = emb @ emb.T
    aff = np.clip(sim, 0.0, None)
    np.fill_diagonal(aff, 0.0)
    k_nn = int(min(max(5, n // 20), 30, n - 1))
    for i in range(n):
        aff[i, np.argsort(aff[i])[:-k_nn]] = 0.0
    aff = np.maximum(aff, aff.T)
    d = 1.0 / np.sqrt(aff.sum(1) + 1e-9)
    lap = np.eye(n) - (d[:, None] * aff * d[None, :])
    w, v = np.linalg.eigh(lap)
    top = int(min(max_voices, n - 1))
    # relative eigengap: (w[k] - w[k-1]) / w[k] for k voices, k = 2..top (bounded, not fooled by w[k-1] ~ 0)
    rel = [(float(w[k] - w[k - 1]) / max(float(w[k]), 1e-6), k) for k in range(2, top + 1)]
    k = max(rel)[1] if rel else 1
    # one voice when the speech is all alike (no clear second group)
    if float(np.median(sim[np.triu_indices(n, 1)])) > 0.55 and float(w[1]) > 0.5 * float(w[2] if top >= 2 else 1.0):
        k = 1
    if k == 1:
        return np.zeros(n, dtype=int), {"voices": 1, "eigenvalues": [round(float(x), 4) for x in w[:8]]}
    u = v[:, :k]
    u = u / (np.linalg.norm(u, axis=1, keepdims=True) + 1e-9)
    lab = _kmeans_rows(u, k)
    # merge voices that are the same person (centroids alike), drop crumbs into the nearest voice
    while True:
        ids = sorted(set(lab.tolist()))
        cents = {j: emb[lab == j].mean(0) / (np.linalg.norm(emb[lab == j].mean(0)) + 1e-9) for j in ids}
        small = [j for j in ids if (lab == j).sum() < max(3, int(0.02 * n))]
        pair = max(((a, b) for a in ids for b in ids if a < b), key=lambda p: float(cents[p[0]] @ cents[p[1]]), default=None)
        if small and len(ids) > 1:
            j = small[0]
            others = [o for o in ids if o != j]
            for i in np.where(lab == j)[0]:
                lab[i] = max(others, key=lambda o: float(emb[i] @ cents[o]))
            continue
        if pair is not None and float(cents[pair[0]] @ cents[pair[1]]) > 0.8:
            lab[lab == pair[1]] = pair[0]
            continue
        break
    ids = sorted(set(lab.tolist()))
    remap = {j: i for i, j in enumerate(ids)}
    lab = np.array([remap[x] for x in lab.tolist()])
    return lab, {"voices": len(ids), "eigenvalues": [round(float(x), 4) for x in w[:8]], "chosen_by": "eigengap", "neighbours": k_nn}


# --------------------------------------------------------------------------------------------- faces
def _face_chunks(total_sec: float) -> list[tuple[float, float]]:
    if total_sec <= MAX_FACE_SEC:
        return [(0.0, total_sec)]
    n = int(MAX_FACE_SEC // CHUNK_SEC)
    starts = np.linspace(0.0, total_sec - CHUNK_SEC, n)
    return [(float(s), float(s + CHUNK_SEC)) for s in starts]


def _decode(path: str, start: float, dur: float, width: int, height: int) -> np.ndarray:
    res = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{max(0.0, start):.3f}", "-i", path, "-t", f"{dur:.3f}",
                          "-vf", f"fps={FACE_FPS},scale={width}:{height}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
                         capture_output=True, timeout=3600, check=False)
    a = np.frombuffer(res.stdout, dtype=np.uint8)
    n = a.size // (width * height * 3)
    return a[: n * width * height * 3].reshape(n, height, width, 3)


def track_seats(model: Path, path: str, src_w: int, src_h: int, chunks: list[tuple[float, float]], to_master: Callable[[float], float],
                token: Any = None) -> list[dict[str, Any]]:
    """Faces followed as seats over sampled chunks of one camera; per seat: mouth motion samples on the master clock."""
    import cv2

    w = FACE_WIDTH
    h = int(round(src_h * w / max(1, src_w) / 2) * 2)
    det = cv2.FaceDetectorYN.create(str(model), "", (w, h), 0.6, 0.3, 50)
    seats: list[dict[str, Any]] = []
    frames_total = 0
    for c0, c1 in chunks:
        if token is not None:
            token.check("face tracking")
        frames = _decode(path, c0, c1 - c0, w, h)
        prev: dict[int, np.ndarray] = {}
        for i, fr in enumerate(frames):
            frames_total += 1
            t_src = c0 + i / FACE_FPS
            _, faces = det.detect(fr)
            faces = [] if faces is None else faces
            gray = cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY).astype(np.float32)
            seen: dict[int, np.ndarray] = {}
            for f in faces:
                fx, fy, fw, fh = (float(f[0]), float(f[1]), float(f[2]), float(f[3]))
                cx, cy = fx + fw / 2, fy + fh / 2
                k = min(range(len(seats)), key=lambda j: (cx - seats[j]["cx"]) ** 2 + (cy - seats[j]["cy"]) ** 2, default=None)
                if k is None or (cx - seats[k]["cx"]) ** 2 + (cy - seats[k]["cy"]) ** 2 > (0.7 * max(fw, seats[k]["w"])) ** 2 or k in seen:
                    seats.append({"cx": cx, "cy": cy, "w": fw, "hits": 0, "xs": [], "px": [], "ws": [], "pose": [], "t": [], "motion": []})
                    k = len(seats) - 1
                s = seats[k]
                s["cx"], s["cy"], s["w"] = 0.9 * s["cx"] + 0.1 * cx, 0.9 * s["cy"] + 0.1 * cy, 0.9 * s["w"] + 0.1 * fw
                s["hits"] += 1
                s["xs"].append((cx / w, cy / h))
                s["px"].append((cx, cy, fw))
                s["ws"].append(fw / w)
                lm = np.array(f[4:14], dtype=np.float32).reshape(5, 2)
                s["pose"].append(((lm - [fx, fy]) / [max(fw, 1.0), max(fh, 1.0)]).reshape(-1))
                (rx, ry), (lx, ly) = lm[3], lm[4]
                mw = max(8.0, abs(lx - rx) * 1.6)
                mx, my = (rx + lx) / 2, (ry + ly) / 2 + 0.1 * mw
                x0, x1, y0, y1 = int(mx - mw / 2), int(mx + mw / 2), int(my - 0.45 * mw), int(my + 0.45 * mw)
                if x0 < 0 or y0 < 0 or x1 > w or y1 > h or x1 - x0 < 4 or y1 - y0 < 4:
                    continue
                crop = cv2.resize(gray[y0:y1, x0:x1], (32, 24))
                crop = (crop - crop.mean()) / (crop.std() + 1e-3)
                seen[k] = crop
                if k in prev:
                    s["t"].append(round(to_master(t_src), 3))
                    s["motion"].append(float(np.abs(crop - prev[k]).mean()))
            prev = seen
    out = []
    for s in seats:
        if not s["hits"]:
            continue
        pose = np.array(s["pose"]) if s["pose"] else np.zeros((1, 10))
        xs = np.array(s["xs"])
        px = np.array(s["px"])
        out.append({
            "x": round(float(np.median(xs[:, 0])), 4), "y": round(float(np.median(xs[:, 1])), 4), "w": round(float(np.median(s["ws"])), 4),
            "presence": round(s["hits"] / max(1, frames_total), 3),
            "pose_change": round(float(np.median(np.abs(pose - np.median(pose, 0)).mean(1))), 4),
            # how much the face moves about, in face widths: a picture of a face stays put, people do not
            "moves": round(float((np.std(px[:, 0]) + np.std(px[:, 1])) / max(1.0, float(np.median(px[:, 2])))), 4),
            "mouth_level": round(float(np.median(s["motion"])) if s["motion"] else 0.0, 4),
            "t": s["t"], "motion": s["motion"],
        })
    return out


def people(seats: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Seats that are people: present most of the time and changing pose (a picture of a face does not)."""
    keep, drop = [], []
    for s in seats:
        if s["presence"] < 0.3:
            continue
        if s["moves"] < STILL_FACE:
            drop.append({**s, "reason": "a picture of a face (it never moves)"})
            continue
        keep.append(s)
    return keep, drop


# --------------------------------------------------------------------------------------------- matching
def wide_cameras(seat_counts: dict[str, int]) -> set[str]:
    """The wide: the one angle with the most people in frame, three or more."""
    if not seat_counts:
        return set()
    top = max(seat_counts.values())
    tops = [c for c, n in seat_counts.items() if n == top]
    return set(tops) if top >= 3 and len(tops) == 1 else set()


def camera_roles_from_faces(seat_counts: dict[str, int], cameras: list[str]) -> dict[str, str]:
    """Roles for cameras nobody named, from the people each frames: the wide (see ``wide_cameras``), one face a
    close-up, otherwise a two-shot. A camera with no faces found gets no role (nothing to go on)."""
    wides = wide_cameras(seat_counts)
    out: dict[str, str] = {}
    for cid in cameras:
        n = seat_counts.get(cid, 0)
        if n:
            out[cid] = "wide" if cid in wides else ("close" if n == 1 else "two_shot")
    return out


def match_voices(windows: list[tuple[float, float]], labels: np.ndarray, seats: list[dict[str, Any]]) -> tuple[dict[int, int], np.ndarray]:
    """Voice -> seat by mouth movement while the voice talks (log of the ratio to the seat's own level)."""
    from scipy.optimize import linear_sum_assignment

    voices = sorted(set(labels.tolist()))
    score = np.zeros((len(voices), len(seats)))
    for j, s in enumerate(seats):
        t = np.asarray(s["t"])
        m = np.asarray(s["motion"])
        if not len(t):
            continue
        order = np.argsort(t)
        t, m = t[order], m[order]
        per_window = np.full(len(windows), np.nan)
        for i, (a, b) in enumerate(windows):
            lo, hi = np.searchsorted(t, a), np.searchsorted(t, b)
            if hi - lo >= 3:
                per_window[i] = m[lo:hi].mean()
        base = np.nanmean(per_window) if np.isfinite(per_window).any() else np.nan
        for vi, v in enumerate(voices):
            sel = per_window[labels == v]
            sel = sel[np.isfinite(sel)]
            score[vi, j] = float(np.log(sel.mean() / base)) if len(sel) >= 3 and base and base > 0 else -1.0
    rows, cols = linear_sum_assignment(-score)
    return {voices[r]: int(c) for r, c in zip(rows, cols, strict=True) if score[r, c] > 0.0}, score


def word_labels(segments: list[Any], windows: list[tuple[float, float]], labels: np.ndarray) -> list[list[int]]:
    """A voice for every word: the window centred nearest the word wins; one-word flickers follow their neighbours."""
    centres = np.array([(a + b) / 2 for a, b in windows])
    out: list[list[int]] = []
    flat: list[tuple[int, int, float]] = []
    for si, s in enumerate(segments):
        ws = s.words or [{"start_sec": s.start_sec, "end_sec": s.end_sec}]
        row = []
        for wi, w in enumerate(ws):
            mid = (float(w["start_sec"]) + float(w["end_sec"])) / 2
            i = int(np.argmin(np.abs(centres - mid))) if len(centres) else -1
            lab = int(labels[i]) if i >= 0 and abs(centres[i] - mid) <= WIN_SEC else -1
            row.append(lab)
            flat.append((si, wi, mid))
        out.append(row)
    seq = [out[si][wi] for si, wi, _ in flat]
    for k in range(len(seq)):
        if seq[k] < 0:
            seq[k] = seq[k - 1] if k else next((x for x in seq if x >= 0), 0)
    # runs shorter than 2 words and 0.6 s between two runs of one other voice are that voice
    k = 0
    while k < len(seq):
        e = k
        while e + 1 < len(seq) and seq[e + 1] == seq[k]:
            e += 1
        if 0 < k and e + 1 < len(seq) and seq[k - 1] == seq[e + 1] != seq[k] and (e - k + 1 < 2 or flat[e][2] - flat[k][2] < 0.6):
            for x in range(k, e + 1):
                seq[x] = seq[k - 1]
        k = e + 1
    for (si, wi, _), lab in zip(flat, seq, strict=True):
        out[si][wi] = lab
    return out


def relabel_segments(state: Any, per_word: list[list[int]], voice_names: dict[int, str], voice_cams: dict[int, str], fallback_cam: str) -> int:
    """Split segments where the voice changes and give each piece its speaker and camera. Returns the new count."""
    from bangonpro.ai_engine.state import TranscriptSegment

    live = [s for s in state.transcript_segments if not s.deleted]
    new: list[TranscriptSegment] = []
    for s, labs in zip(live, per_word, strict=True):
        words = s.words or []
        if not words:
            lab = labs[0]
            s.speaker_id = voice_names.get(lab, s.speaker_id)
            s.speaker_name = s.speaker_id
            s.camera_id = voice_cams.get(lab, fallback_cam)
            s.is_overlap, s.overlap_speakers = False, []
            new.append(s)
            continue
        runs: list[tuple[int, int, int]] = []
        for i, lab in enumerate(labs):
            if runs and runs[-1][2] == lab:
                runs[-1] = (runs[-1][0], i, lab)
            else:
                runs.append((i, i, lab))
        for n_run, (a, b, lab) in enumerate(runs):
            ws = words[a: b + 1]
            # crosstalk (inferred): a voice cuts in mid-sentence with no pause, for under a second
            nb = [runs[x] for x in (n_run - 1, n_run + 1) if 0 <= x < len(runs)]
            short = float(ws[-1]["end_sec"]) - float(ws[0]["start_sec"]) < CROSSTALK_MAX_SEC
            touching = [r for r in nb if r[2] != lab and min(abs(float(words[r[0]]["start_sec"]) - float(ws[-1]["end_sec"])),
                                                              abs(float(ws[0]["start_sec"]) - float(words[r[1]]["end_sec"]))) <= CROSSTALK_GAP_SEC]
            piece = TranscriptSegment(
                segment_id=s.segment_id, start_sec=float(ws[0]["start_sec"]) if a else s.start_sec,
                end_sec=float(ws[-1]["end_sec"]) if b < len(words) - 1 else s.end_sec,
                speaker_id=voice_names.get(lab, s.speaker_id), camera_id=voice_cams.get(lab, fallback_cam),
                text=" ".join(str(w.get("word", "")).strip() for w in ws).strip(), confidence=s.confidence,
                is_low_confidence=s.is_low_confidence, energy_db=s.energy_db, spectral_centroid_hz=s.spectral_centroid_hz,
                section_label=s.section_label, backend=s.backend, is_neural_inference=s.is_neural_inference,
                # the microphones' overlap flags are meaningless when every camera carries the same sound
                transcript_quality=s.transcript_quality, is_overlap=bool(short and touching),
                overlap_speakers=[voice_names.get(r[2], "") for r in touching] if short else [],
                is_filler_or_silence=s.is_filler_or_silence, words=[dict(w) for w in ws],
            )
            new.append(piece)
    deleted = [s for s in state.transcript_segments if s.deleted]
    allsegs = sorted(new + deleted, key=lambda x: (x.start_sec, x.end_sec))
    for i, s in enumerate(allsegs, 1):
        s.segment_id = f"seg_{i:04d}"
    state.transcript_segments = allsegs
    return len(new)


# --------------------------------------------------------------------------------------------- the step
def detect(state: Any, *, model_dir: str | Path | None = None, token: Any = None, progress: Callable[[float, str], None] | None = None) -> dict[str, Any]:
    """Run voices + faces + matching. Returns the report; changes nothing on the state."""
    paths = model_paths(model_dir)
    missing = [m for m, p in paths.items() if p is None]
    if missing:
        return {"version": ASD_VERSION, "applied": False, "reason": "models not installed: " + ", ".join(missing)}
    report = progress or (lambda _f, _m: None)
    sync = state.sync_result
    cams = video_cameras(state)
    ref = sync.reference_camera_id if sync and sync.reference_camera_id in state.media_assets else cams[0]
    audio_src = next((cid for cid, a in state.media_assets.items() if a.camera_role == "audio_recorder" and a.has_audio), None) or ref
    total = float(sync.common_duration_sec or state.media_assets[ref].duration_sec) if sync else float(state.media_assets[ref].duration_sec)
    segs = [s for s in state.transcript_segments if not s.deleted]

    report(0.05, "Finding the faces in each camera")
    chunks = _face_chunks(total)
    all_seats: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    for n_cam, cid in enumerate(cams):
        a = state.media_assets[cid]
        src_chunks = [(sync.source_time(cid, c0) if sync else c0, sync.source_time(cid, c1) if sync else c1) for c0, c1 in chunks]

        def to_master(t: float, _cid: str = cid) -> float:
            return float(sync.master_time(_cid, t)) if sync else t

        seats = track_seats(paths[FACE_MODEL_ID], a.file_path, a.width, a.height, src_chunks, to_master, token)  # type: ignore[arg-type]
        keep, drop = people(seats)
        all_seats += [{**s, "camera_id": cid} for s in keep]
        excluded += [{"camera_id": cid, "x": s["x"], "y": s["y"], "w": s["w"], "moves": s["moves"], "reason": s["reason"]} for s in drop]
        report(0.05 + 0.6 * (n_cam + 1) / len(cams), f"Faces found in {cid}")
    if not all_seats:
        return {"version": ASD_VERSION, "applied": False, "reason": "no faces found", "excluded_faces": excluded}

    report(0.7, "Listening for the different voices")
    start_src = sync.source_time(audio_src, 0.0) if sync else 0.0
    audio = _ffmpeg_pcm(state.media_assets[audio_src].file_path, start_src, total)
    windows = speech_windows(segs, min(total, len(audio) / SR))
    emb = embed_windows(paths[VOICE_MODEL_ID], audio, windows, token)  # type: ignore[arg-type]
    # no more voices than people on camera (someone off camera is folded into the nearest voice)
    labels, vinfo = cluster_voices(emb, max_voices=min(MAX_VOICES, max(2, len(all_seats))))
    if vinfo["voices"] < 2:
        return {"version": ASD_VERSION, "applied": False, "reason": "one voice", "voices": vinfo, "windows": len(windows), "excluded_faces": excluded}

    # A wide shows the same people again: voices are matched to the closer angles first, the wide only
    # takes a voice no closer angle could
    counts = {c: sum(1 for x in all_seats if x["camera_id"] == c) for c in cams}
    wides = wide_cameras(counts)
    near = [j for j, x in enumerate(all_seats) if x["camera_id"] not in wides] or list(range(len(all_seats)))
    m_near, _ = match_voices(windows, labels, [all_seats[j] for j in near])
    mapping = {v: near[j] for v, j in m_near.items()}
    _, score = match_voices(windows, labels, all_seats)
    rest = [v for v in sorted(set(labels.tolist())) if v not in mapping]
    far = [j for j in range(len(all_seats)) if j not in near]
    if rest and far:
        sub = np.isin(labels, rest)
        m_far, _ = match_voices([w for w, keep in zip(windows, sub, strict=True) if keep], labels[sub], [all_seats[j] for j in far])
        mapping.update({v: far[j] for v, j in m_far.items()})
    talk = {v: float(np.sum(labels == v) * HOP_SEC) for v in sorted(set(labels.tolist()))}
    order = sorted(talk, key=lambda v: windows[int(np.argmax(labels == v))][0])  # by first appearance
    names = {v: f"Speaker {i + 1}" for i, v in enumerate(order)}
    speakers: dict[str, Any] = {}
    for v in order:
        j = mapping.get(v)
        row = score[v]
        if j is not None:
            s = all_seats[j]
            pool = near if j in near else far  # the same person seen again in the wide is no rival
            others = [row[k] for k in pool if k != j]
            speakers[names[v]] = {"camera_id": s["camera_id"], "face": {"x": s["x"], "y": s["y"], "w": s["w"]},
                                  "score": round(float(row[j]), 3), "margin": round(float(row[j] - max(others, default=0.0)), 3),
                                  "talk_sec": round(talk[v], 1)}
        else:
            speakers[names[v]] = {"camera_id": None, "face": None, "score": None, "margin": None, "talk_sec": round(talk[v], 1)}
    return {
        "version": ASD_VERSION, "applied": True, "audio_source": audio_src, "voices": vinfo, "windows": len(windows),
        "face_seconds_per_camera": round(sum(c1 - c0 for c0, c1 in chunks), 1), "cameras": cams,
        "speakers": speakers, "excluded_faces": excluded, "wide_cameras": sorted(wides),
        "seats": [{"camera_id": s["camera_id"], "x": s["x"], "y": s["y"], "w": s["w"], "presence": s["presence"], "moves": s["moves"], "mouth_level": s["mouth_level"]} for s in all_seats],
        "scores": [[round(float(x), 3) for x in r] for r in score],
        "_labels": labels.tolist(), "_windows": windows, "_names": {int(k): v for k, v in names.items()},
    }


def apply(state: Any, rep: dict[str, Any]) -> dict[str, Any]:
    """Relabel the transcript from a detection report and record the speaker-to-camera map."""
    if not rep.get("applied"):
        state.metadata["active_speaker"] = {k: v for k, v in rep.items() if not k.startswith("_")}
        return state.metadata["active_speaker"]
    names = {int(k): v for k, v in rep["_names"].items()}
    cams = {v: (rep["speakers"][n]["camera_id"] or "") for v, n in names.items()}
    labels = np.asarray(rep["_labels"])
    windows = [tuple(w) for w in rep["_windows"]]
    live = [s for s in state.transcript_segments if not s.deleted]
    before = len(live)
    per_word = word_labels(live, windows, labels)  # type: ignore[arg-type]
    fallback = rep["audio_source"] if rep["audio_source"] in state.media_assets and state.media_assets[rep["audio_source"]].has_video else rep["cameras"][0]
    after = relabel_segments(state, per_word, names, {v: c for v, c in cams.items() if c}, fallback)
    public = {k: v for k, v in rep.items() if not k.startswith("_")}
    public["segments_before"], public["segments_after"] = before, after
    public["speaker_camera_map"] = {n: s["camera_id"] for n, s in rep["speakers"].items() if s["camera_id"]}
    state.metadata["active_speaker"] = public
    state.metadata["detected_speaker_camera_map"] = public["speaker_camera_map"]
    state.metadata["shared_dialogue_audio"] = rep["audio_source"]
    return public
