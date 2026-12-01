# T3 — free-form requests on clip 1

- **source:** FX3_20261107_7580.MP4; **draft:** T1 draft, 65.949 s; **commit:** db6556764
- **gate:** PASS (10/10)

| # | Request | Path | Request check | Integrity (T1.1/3c/4/5) | Undo restores the cut | Result |
|---|---|---|---|---|---|---|
| 1 | "cut all the silences" | rules (awaiting_review) | PASS First clip starts within 0.15 s of the first spoken word (0.115); PASS No pause longer than 0.35 s remains (silence between words) (0.35); PASS No silent stretch longer than 0.35 s in the assembled dialogue (acoustic) (0.35) | PASS | yes | **PASS** |
| 2 | "remove the dead air" | rules (awaiting_review) | PASS No dead air (silent stretch over 1 s) remains (0.35) | PASS | yes | **PASS** |
| 3 | "remove the ums" | rules (awaiting_review) | PASS No filler remains and no other word is removed ({'fillers_left': 0, 'words_lost': 0}) | PASS | yes | **PASS** |
| 4 | "make it tighter" | rules (awaiting_review) | PASS The programme is shorter (60.56) | PASS | yes | **PASS** |
| 5 | "move the bit about Netflix to the start" | reasoning (verified) | PASS The Netflix passage ('Netflix, 7.7%…') plays in the first 10 s (0.97) | PASS | yes | **PASS** |
| 6 | "zoom in when I say 'not even close'" | reasoning (verified) | PASS Zoom in when 'not even close' is said (1.1201) | PASS | yes | **PASS** |
| 7 | "add a title that says Why YouTube Won TV" | reasoning (verified) | PASS A title saying 'Why YouTube Won TV' is on the timeline (1) | PASS | yes | **PASS** |
| 8 | "end on the line about the gap" | reasoning (needs_attention) | PASS The programme ends on the line about the gap (gap.) | PASS | yes | **PASS** |
| 9 | "make three vertical shorts" | rules (awaiting_review) | PASS Three vertical (9:16) shorts with speech (3) | PASS | yes | **PASS** |
| 10 | "make this part punchier" (selection 20.0-40.0 s) | reasoning (needs_attention) | PASS Only the selected range changes (tighter, re-cut or re-framed) ({'before_range_unchanged': True, 'after_range_unchanged': True, 'range_sec': [20.0, 20.0], 'punch_ins_inside': [20.59, 33.53], 'cuts_inside': [4, 7]}) | PASS | yes | **PASS** |
