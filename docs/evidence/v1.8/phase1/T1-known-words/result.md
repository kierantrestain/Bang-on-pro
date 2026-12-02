# T1 on a clip with known word boundaries

- **commit:** 7960923cd; **words:** 64 (synthesised one by one, positions recorded); **gate:** PASS

| Check | Result | Measured | Limit | Detail |
|---|---|---|---|---|
| T1.1 Sequence matches the source's resolution and exact frame rate | PASS | 1920x1080 @ 60000/1001 | 1920x1080 @ 60000/1001 |  |
| T1.2 First clip starts within 0.15 s of the first spoken word | PASS | 0.072 | 0..0.15 | first word 'YouTube' starts 0.072s into the edit |
| T1.3 No pause longer than 0.35 s remains (silence between words) | PASS | 0.12 | 0.35 | 0 silent pause(s) over the limit |
| T1.3b No silent stretch longer than 0.35 s in the assembled dialogue (acoustic) | PASS | 0.21 | 0.35 | threshold -234.0 dBFS; longest silent run ends at 0:16.39 |
| T1.3c No word clipped at a cut | PASS | 0 | 0 | padding at cuts min 0.043s, median 0.100s |
| T1.4 No gaps or black frames between clips | PASS | 0 | 0 |  |
| T1.5 Audio and video clip lists are identical | PASS | V 6 / A 6 | identical |  |
| T1.6 Every edit point removes time | PASS | 0 | 0 | 5 edit point(s); all remove time |
| T1.7 Captions line up with the words within ±2 frames | PASS | 0.41 | 2 | 6 cue(s), 6 matched (100%), 0 unmatched |
| T1.8 Planned duration = actual duration ± 1 frame | PASS | 34.268 | 34.268 | planned 2054 frames at 60000/1001; timeline 2054 frames at 60000/1001 |
