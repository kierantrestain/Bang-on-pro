# T1 — cut all the silences (baseline: v1.7 code (1dc5f3dc9))

- **brief:** cut all the silences
- **source:** FX3_20261107_7580.MP4
- **project:** seq_main_draft.kdenlive
- **job:** t1_baseline
- **commit:** 78f4f7133
- **independent_words:** 180
- **timeline:** 1920x1080 @ 25/1, 83.200s
- **label:** baseline: v1.7 code (1dc5f3dc9)

**Gate: FAIL** (9 applicable checks; failed: T1.1, T1.2, T1.3, T1.3b, T1.3c, T1.6)

| Check | Result | Measured | Limit | Detail |
|---|---|---|---|---|
| T1.1 Sequence matches the source's resolution and exact frame rate | FAIL | 1920x1080 @ 25/1 | 3840x2160 @ 60000/1001 |  |
| T1.2 First clip starts within 0.15 s of the first spoken word | FAIL | 15.13 | 0..0.15 | first word 'YouTube' starts 15.130s into the edit |
| T1.3 No pause longer than 0.35 s remains (silence between words) | FAIL | 2.85 | 0.35 | 2 silent pause(s) over the limit; longest: 2.85s at 0:00.00 (start), 0.70s at 0:19.61 (after 'Netflix.'); 5 gap(s) over 0.35 s hold audible non-speech sound: 0.43s at 0:29.94 (after 'again.'), 0.57s at 0:41.70 (after 'means.'), 0.49s at 0:49.84 (after 'snacks.'), 0.40s at 1:13.84 (after 'week.'), 0.49s at 1:21.01 (after 'dropouts.') |
| T1.3b No silent stretch longer than 0.35 s in the assembled dialogue (acoustic) | FAIL | 3.08 | 0.35 | threshold -64.9 dBFS; longest silent run ends at 0:10.49 |
| T1.3c No word clipped at a cut | FAIL | 4 | 0 | clipped: '.8' @0:37.48, 'everything' @0:38.86, 'multiple' @1:14.53, 'fine.' @1:29.58; padding at cuts min 0.070s, median 0.250s |
| T1.4 No gaps or black frames between clips | PASS | 0 | 0 |  |
| T1.5 Audio and video clip lists are identical | PASS | V 10 / A 10 | identical |  |
| T1.6 Every edit point removes time | FAIL | 7 | 0 | 9 edit point(s); split at 0:05.84, split at 0:07.64, split at 0:32.32, split at 0:33.44, split at 0:52.12, split at 1:07.08 |
| T1.7 Captions line up with the words within ±2 frames | n/a | None | 2 | no captions in this job |
| T1.8 Planned duration = actual duration ± 1 frame | PASS | 83.2 | 83.2 | planned 2080 frames at 25/1; timeline 2080 frames at 25/1 |
