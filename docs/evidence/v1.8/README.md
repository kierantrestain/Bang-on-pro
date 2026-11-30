# V1.8 acceptance evidence

Each folder holds `result.md` (readable table) and `result.json` (machine-readable) written by
`tests/bangonpro/acceptance/run_acceptance.py`. `baseline/` is the V1.7 code; `phase1/` is this branch.
`phase2/T3/` records free-form requests carried out by the Director, each checked against the emitted
timeline (what is heard where, gaps, picture = sound, length) rather than the Director's own report.

## How a result is judged

- **Timeline:** read from the native `.kdenlive` file the pipeline emitted (frame rate, size, every clip and
  gap on every track). Nothing is taken from the pipeline's own summary.
- **Words:** the harness's own faster-whisper pass over the source (cached per file), independent of the
  pipeline's transcript. Word edges are then moved to the audio: a word is the sustained sound (at least
  6 dB over the room-tone floor for 30 ms) that overlaps its ASR span, searched up to 0.2 s either side.
  ASR word edges alone are only accurate to about ±0.2 s.
- **Pauses:** silence between kept words in the assembled order, measured acoustically. A gap filled with
  audible non-speech sound (a laugh, an exhale) is reported in the detail column, not counted as silence.
- **Clipped words:** a cut that passes through a word's sound.
- **Planned vs actual:** the job's `create_sequence.total_frames` against the timeline file.

## Test clip

`FX3_20261107_7580.MP4`: Sony FX3, 3840x2160, 59.94 fps (60000/1001), 97.6 s, one camera, one presenter.
The presenter flubs the first line, pauses for 6.6 s and re-reads it; T1 ("cut all the silences") does
not ask for retakes to be removed, so both takes remain (retake removal is part of T2).
