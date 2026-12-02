# In-app AI Assistant run: "cut all the silences"

- **app:** Bang On Pro.app
- **source:** FX3_20261107_7580.MP4
- **Accept & apply:** ok, revision 0 -> 1, 26/26 steps

| Project | Profile | Sequences (tracks / clips) |
|---|---|---|
| start | 1920x1080 @ 25/1 | Sequence 1: 4 / 0 |
| applied | 3840x2160 @ 60000/1001 | Sequence 1: 4 / 18 |
| undone | 3840x2160 @ 60000/1001 | Sequence 1: 4 / 0 |

**Markers on the applied cut: PASS** (2 markers, 0 after the cut's last frame 3953)

**T1 on the applied cut: PASS** (failed: none)

| Check | Result | Measured | Limit |
|---|---|---|---|
| T1.1 Sequence matches the source's resolution and exact frame rate | PASS | 3840x2160 @ 60000/1001 | 3840x2160 @ 60000/1001 |
| T1.2 First clip starts within 0.15 s of the first spoken word | PASS | 0.115 | 0..0.15 |
| T1.3 No pause longer than 0.35 s remains (silence between words) | PASS | 0.35 | 0.35 |
| T1.3b No silent stretch longer than 0.35 s in the assembled dialogue (acoustic) | PASS | 0.35 | 0.35 |
| T1.3c No word clipped at a cut | PASS | 0 | 0 |
| T1.4 No gaps or black frames between clips | PASS | 0 | 0 |
| T1.5 Audio and video clip lists are identical | PASS | V 9 / A 9 | identical |
| T1.6 Every edit point removes time | PASS | 0 | 0 |
| T1.7 Captions line up with the words within ±2 frames | n/a | None | 2 |
| T1.8 Planned duration = actual duration ± 1 frame | n/a | None | None |
