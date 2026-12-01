# T10 — export

- **job:** t10; **commit:** 7b424b432; **gate:** PASS

| Check | Result | Measured | Limit | Detail |
|---|---|---|---|---|
| T10.1 Master at the source's resolution and frame rate, -14 LUFS ±1 | PASS | {"size": "3840x2160", "rate": "60000/1001", "lufs": -14.7, "duration": 65.77} | 3840x2160 @ 60000/1001; -14 ±1 | first pass -14.7 LUFS, corrected=False |
| T10.2 Every 9:16 short keeps the subject framed | PASS | [{"index": 1, "size": "1080x1920", "framing": ["held on subject"], "uncertain_share": 0.0, "subject_centres": [0.31, 0.43, 0.5, 0.5, 0.43], "issues": [], "ok": true}, {"index": 2, "size": "1080x1920", "framing": ["held on subject"], "uncertain_share": 0.0, "subject_centres": [0.31, 0.42, 0.53, 0.31, | 9:16, subject evidence for >= 90%, subject centre in the middle half on rendered frames |  |
| T10.3 The .srt matches the captions on the timeline | PASS | {"srt_cues": 17, "timeline_captions": 17, "mismatched": 0} | same cues, text and times (±1 frame) |  |
| T10.4 OTIO has the same cuts as the Kdenlive project | PASS | {"kdenlive_clips": 9, "otio_clips": 9} | identical (source in, length, position) for every picture clip | opening the file in Premiere or Resolve is not automated here |
