# SPDX-FileCopyrightText: 2026 Bang On Pro Contributors
# SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
"""T1 (with T1.7 caption timing) against word boundaries that are known exactly.

On FX3 the harness's reference word starts come from Whisper too, so a disagreement inside continuous speech cannot
say which side is right (TRACKER open item 7). Here each word is synthesised on its own (macOS ``say``), trimmed to
its sound, and joined at recorded offsets: about 50 ms apart inside a sentence, with pauses of 0.4-1.6 s between
some sentences. The truth is the exact position of every word. The clip (4K-free 1920x1080 at 60000/1001, PCM sound)
goes through the real production ("cut all the silences and add captions") and the standard T1 checks judge it
against those positions.

Usage (macOS)::

    python -m tests.bangonpro.acceptance.run_t1_known_words --work <dir> --model-dir <models> --out <dir>
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
from tests.bangonpro.acceptance.checks import t1_checks
from tests.bangonpro.acceptance.measure import decode_audio, probe
from tests.bangonpro.acceptance.run_acceptance import (
    pick_project,
    planned_frames_from_commands,
)
from tests.bangonpro.acceptance.timeline_inspect import read_kdenlive

REPO_ROOT = Path(__file__).resolve().parents[3]
SR = 48000
# (sentence, pause after it in seconds)
SCRIPT = [
    ("YouTube now gets twice as much of the television audience as Netflix.", 1.4),
    ("Almost nobody is making television for it.", 0.5),
    ("Think about what that means for people who make shows.", 1.6),
    ("Sets, multiple cameras and formats are still rare on the platform.", 0.45),
    ("That is the gap, and a few people have noticed it already.", 1.2),
    ("The next few years will reward the ones who build it properly.", 0.0),
]
INNER_GAP = 0.05
LEAD, TAIL = 1.0, 0.8


def _say(word: str, path: Path, voice: str) -> np.ndarray:
    subprocess.run(["say", "-v", voice, "-r", "175", "-o", str(path), word], check=True)
    res = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"], capture_output=True, check=True)
    x = np.frombuffer(res.stdout, dtype=np.float32)
    win = int(0.005 * SR)
    n = len(x) // win
    db = 20 * np.log10(np.sqrt(np.mean(x[: n * win].reshape(n, win) ** 2, axis=1)) + 1e-9)
    on = np.flatnonzero(db > -45.0)
    return x[on[0] * win: (on[-1] + 1) * win] if on.size else x


def make_clip(work: Path, voice: str = "Daniel") -> tuple[Path, list[dict]]:
    work.mkdir(parents=True, exist_ok=True)
    parts: list[np.ndarray] = [np.zeros(int(LEAD * SR), dtype=np.float32)]
    t = LEAD
    words: list[dict] = []
    for sentence, pause in SCRIPT:
        tokens = sentence.split()
        for k, tok in enumerate(tokens):
            audio = _say(tok.strip(".,"), work / "w.aiff", voice)
            words.append({"word": tok, "start": round(t, 4), "end": round(t + len(audio) / SR, 4)})
            parts.append(audio)
            t += len(audio) / SR
            gap = INNER_GAP if k < len(tokens) - 1 else pause
            parts.append(np.zeros(int(gap * SR), dtype=np.float32))
            t += int(gap * SR) / SR
    parts.append(np.zeros(int(TAIL * SR), dtype=np.float32))
    pcm = np.concatenate(parts)
    pcm = (pcm / max(1e-6, float(np.abs(pcm).max())) * 0.5).astype(np.float32)
    wav = work / "speech.f32"
    wav.write_bytes(pcm.tobytes())
    clip = work / "known_words.mov"
    dur = len(pcm) / SR
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=0x404850:s=1920x1080:r=60000/1001:d={dur:.4f}",
                    "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", str(wav), "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
                    "-c:a", "pcm_s16le", "-shortest", str(clip)], check=True)
    wav.unlink()
    (work / "known_words.json").write_text(json.dumps(words, indent=1), encoding="utf-8")
    return clip, words


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--work", required=True)
    ap.add_argument("--model-dir", required=True)
    ap.add_argument("--asr-model", default="faster-whisper-small")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    work, out = Path(a.work).expanduser(), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    clip, words = make_clip(work)
    env = dict(os.environ, PYTHONPATH=str(REPO_ROOT) + os.pathsep + os.environ.get("PYTHONPATH", ""),
               BANGONPRO_INTEL_DIR=str(work / "learning" / "intelligence"), BANGONPRO_PREFS_DIR=str(work / "learning" / "prefs"))
    job = work / "jobs" / "known"
    subprocess.run(["rm", "-rf", str(job)], check=False)
    subprocess.run([sys.executable, "-m", "bangonpro.ai_engine.department", "run", "cut all the silences and add captions", "--inputs", f"cam_main={clip}",
                    "--mode", "full_production_draft", "--job-root", str(job.parent), "--job-id", job.name, "--model-dir", a.model_dir, "--asr-model", a.asr_model],
                   env=env, capture_output=True, text=True, timeout=3600, check=False)
    tl = read_kdenlive(pick_project(job))
    info = probe(clip)
    pcm = decode_audio(clip)
    srt = job / "draft" / "captions.srt"
    cmds = job / "draft" / "timeline_commands.json"
    planned = planned_frames_from_commands(cmds) if cmds.is_file() else None
    checks = t1_checks(tl, info, words, pcm, captions_srt=srt if srt.is_file() else None, planned_frames=planned)
    git = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=str(REPO_ROOT), check=False).stdout.strip()
    result = {"title": "T1 on a clip with known word boundaries", "commit": git, "words": len(words), "checks": checks,
              "passed": all(c["passed"] is not False for c in checks)}
    (out / "result.json").write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    md = [f"# {result['title']}", "", f"- **commit:** {git}; **words:** {len(words)} (synthesised one by one, positions recorded); **gate:** {'PASS' if result['passed'] else 'FAIL'}", "",
          "| Check | Result | Measured | Limit | Detail |", "|---|---|---|---|---|"]
    md += [f"| {c['id']} {c['name']} | {'PASS' if c['passed'] else ('n/a' if c['passed'] is None else 'FAIL')} | {c['value']} | {c['threshold']} | {str(c.get('detail', ''))[:200]} |" for c in checks]
    (out / "result.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
