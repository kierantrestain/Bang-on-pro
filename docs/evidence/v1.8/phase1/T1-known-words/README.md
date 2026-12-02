# T1.7 — Caption timing against known word boundaries

## Method

On FX3 (`T1b-captions`), the acceptance harness's independent word starts come from Whisper too, so when the
pipeline and the harness disagree on a word boundary inside unbroken speech (the single 18-frame cue at
76.0 s, *"formats, you can"*), neither side has a ground truth.

`tests/bangonpro/acceptance/run_t1_known_words.py` builds a 1920x1080 @ 60000/1001 clip from 64 words
synthesised individually with macOS `say` (Daniel voice), each trimmed to its audible onset/offset and joined
with 50 ms intra-sentence gaps and 0.45–1.6 s inter-sentence pauses. The exact start and end of every word is
recorded before encoding.

The clip runs through the real department production (`cut all the silences and add captions`) with
`faster-whisper-small`, and the standard `t1_checks` judge the emitted `.kdenlive` project and `captions.srt`
against those recorded ground-truth word positions.

## Result

- **All 10 T1 checks PASS** (`T1.1`–`T1.8`).
- **T1.7 caption timing:** worst cue **0.41 frames** against the ±2-frame limit (6/6 cues matched, 100%,
  including 3 mid-sentence cue starts separated by 50 ms from the preceding word).
- **T1.8 duration:** planned 2054 frames = timeline 2054 frames at 60000/1001.
- The real-footage FX3 cue table remains recorded in `docs/evidence/v1.8/phase1/T1b-captions/result.md`.
