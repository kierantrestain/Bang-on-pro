# T1 — cut all the silences (v1.8 Phase 1)

- **brief:** cut all the silences
- **source:** FX3_20261107_7580.MP4
- **project:** seq_main_draft.kdenlive
- **job:** t1_commit
- **commit:** 78f4f7133
- **independent_words:** 180
- **timeline:** 3840x2160 @ 60000/1001, 65.949s
- **label:** v1.8 Phase 1

**Gate: PASS** (9 applicable checks; failed: none)

| Check | Result | Measured | Limit | Detail |
|---|---|---|---|---|
| T1.1 Sequence matches the source's resolution and exact frame rate | PASS | 3840x2160 @ 60000/1001 | 3840x2160 @ 60000/1001 |  |
| T1.2 First clip starts within 0.15 s of the first spoken word | PASS | 0.115 | 0..0.15 | first word 'YouTube' starts 0.115s into the edit |
| T1.3 No pause longer than 0.35 s remains (silence between words) | PASS | 0.35 | 0.35 | 0 silent pause(s) over the limit; 5 gap(s) over 0.35 s hold audible non-speech sound: 0.90s at 0:04.59 (after 'Netflix.'), 1.14s at 0:20.42 (after 'YouTube.'), 0.42s at 0:25.30 (after 'means.'), 0.40s at 0:38.20 (after 'problem,'), 0.40s at 0:56.62 (after 'week.') |
| T1.3b No silent stretch longer than 0.35 s in the assembled dialogue (acoustic) | PASS | 0.35 | 0.35 | threshold -64.9 dBFS; longest silent run ends at 0:13.11 |
| T1.3c No word clipped at a cut | PASS | 0 | 0 | padding at cuts min 0.091s, median 0.120s |
| T1.4 No gaps or black frames between clips | PASS | 0 | 0 |  |
| T1.5 Audio and video clip lists are identical | PASS | V 9 / A 9 | identical |  |
| T1.6 Every edit point removes time | PASS | 0 | 0 | 8 edit point(s); all remove time |
| T1.7 Captions line up with the words within ±2 frames | n/a | None | 2 | no captions in this job |
| T1.8 Planned duration = actual duration ± 1 frame | PASS | 65.949 | 65.949 | planned 3953 frames at 60000/1001; timeline 3953 frames at 60000/1001 |
