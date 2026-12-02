# T8 — multi-camera

- **jobs:** t8b (2 cameras), t8sync (camera 2 shifted 34 frames), t8wide (+ synthetic wide); **commit:** 8505b866a
- **gate:** PASS

| Check | Result | Measured | Limit | Detail |
|---|---|---|---|---|
| T8.1 Angles synced to within 1 frame (camera 2 copy shifted by a known amount) | PASS | {"clips_checked": 23, "points": 46, "max_error_frames": 0, "reported_offset_frames": -34, "true_offset_frames": -34} | <= 1 frame at every clip edge; reported offset = true shift |  |
| T8.2 Cuts follow the active speaker | PASS | {"turns_opened_on_speaker": "13/13", "speech_on_speaker": 0.8016, "identity_verified": "4/4", "speakers": 4, "how_found": "the cameras carry the same sound (level difference varies 0.00 dB; separate microphones vary far more)"} | every turn >= 2 s opens on the speaker within 1 s; speech on speaker >= 70%; identity matches the eye check |  |
| T8.3 Wide shots on crosstalk (three cameras: the two shot + a synthetic side-by-side wide) | PASS | {"crosstalk_sec": 4.68, "on_wide": 1.0, "role_given_to_the_wide": "wide", "turns_opened_on_speaker_or_wide": "13/13"} | >= 80% of crosstalk on the wide; the wide recognised from the faces it frames |  |
| T8.4 "more reaction shots" increases them | PASS | {"cutaways_before": 7, "cutaways_after": 12, "turns_opened_after": "13/13", "speech_on_speaker_after": 0.7135, "path": "rules", "undo_restored_exactly": true, "undo": null} | more cutaways to listeners; turns still open on the speaker; undo restores the cut |  |

## Speaker identity (eye check)

| Turn (s) | Verified | Detected speaker | Detected seat | OK |
|---|---|---|---|---|
| 28.0-34.0 | cam_1 x~0.55 | Speaker 1 | cam_1 x=0.5538 | yes |
| 14.9-17.3 | cam_2 x~0.78 | Speaker 2 | cam_2 x=0.7817 | yes |
| 84.0-90.0 | cam_2 x~0.41 | Speaker 3 | cam_2 x=0.4127 | yes |
| 57.8-60.8 | cam_1 x~0.24 | Speaker 4 | cam_1 x=0.2355 | yes |
