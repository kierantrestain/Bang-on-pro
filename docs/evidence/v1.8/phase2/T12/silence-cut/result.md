# T1 — cut all the silences ()

- **brief:** cut all the silences
- **source:** Test video.MOV
- **project:** seq_main_draft.kdenlive
- **job:** t1
- **commit:** 7b0fde1c9
- **independent_words:** 590
- **timeline:** 3840x2160 @ 30/1, 225.767s
- **label:** 

**Gate: PASS** (9 applicable checks; failed: none)

| Check | Result | Measured | Limit | Detail |
|---|---|---|---|---|
| T1.1 Sequence matches the source's resolution and exact frame rate | PASS | 3840x2160 @ 30/1 | 3840x2160 @ 30/1 |  |
| T1.2 First clip starts within 0.15 s of the first spoken word | PASS | 0.07 | 0..0.15 | first word 'This' starts 0.070s into the edit |
| T1.3 No pause longer than 0.35 s remains (silence between words) | PASS | 0.35 | 0.35 | 0 silent pause(s) over the limit; 21 gap(s) over 0.35 s hold audible non-speech sound: 0.50s at 0:04.86 (after 'for.'), 0.41s at 0:18.41 (after 'through'), 0.58s at 0:20.65 (after 'recently.'), 0.45s at 0:23.69 (after 'okay.'), 0.47s at 0:29.23 (after 'the') |
| T1.3b No silent stretch longer than 0.35 s in the assembled dialogue (acoustic) | PASS | 0.36 | 0.35 | threshold -61.2 dBFS; longest silent run ends at 0:09.79 |
| T1.3c No word clipped at a cut | PASS | 0 | 0 | padding at cuts min 0.053s, median 0.193s |
| T1.4 No gaps or black frames between clips | PASS | 0 | 0 |  |
| T1.5 Audio and video clip lists are identical | PASS | V 47 / A 47 | identical |  |
| T1.6 Every edit point removes time | PASS | 0 | 0 | 46 edit point(s); all remove time |
| T1.7 Captions line up with the words within ±2 frames | n/a | None | 2 | no captions in this job |
| T1.8 Planned duration = actual duration ± 1 frame | PASS | 225.767 | 225.767 | planned 6773 frames at 30/1; timeline 6773 frames at 30/1 |
