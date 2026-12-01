# T2 — the Appendix A brief on clip 1

- **job:** t2final; **project:** seq_main_draft.kdenlive; **length:** 46.613 s; **commit:** 607c3a9d5
- **Director pass:** {'status': 'needs_attention', 'edits': 14, 'reasoner': 'authenticated_cli'}
- **measured checks:** PASS (8/8); **for a person to judge:** T2.1, T2.2, T2.10

| Check | Result | Measured | Limit | Detail |
|---|---|---|---|---|
| T2.1 An opening on a strong statement | judge | null | editorial judgement | opens: “15 .8 % of everything Americans watch on their TV is YouTube. Netflix, 7 .7%, not even close.…” |
| T2.2 A coherent order | judge | null | editorial judgement | 123 words in 46.6s |
| T2.3 An animated title card | PASS | ["Why YouTube Won TV"] | title at the start, animated | 'Why YouTube Won TV' 0.0-2.8s animated=True |
| T2.4 At least 2 topic headings | PASS | 3 | >= 2 | 'The Big Screen' 14.9s; 'Here’s the Problem' 22.4s; 'Proper TV' 33.4s |
| T2.5 Callouts only for facts actually spoken | PASS | {"callouts": 3, "not_spoken": 0} | >= 1, all spoken | 'YouTube 15.8%'; 'Netflix 7.7%'; 'Sets Multiple cameras Formats ' |
| T2.6 Punch-ins cover every jump cut (at least 2 punch-ins) | PASS | {"jump_cuts": 1, "covered": 1, "punch_ins": 2} | all jump cuts covered; >= 2 punch-ins | jump cuts covered at 26.08s; punch-ins at 20.67-21.87s, 26.08-46.61s |
| T2.7 Captions | PASS | 16 | >= 5 cues | captions.srt |
| T2.8 Cleaned audio at -14 LUFS ±1 (rendered draft) | PASS | -14.1 | -14.0 ±1.0 | measured on the draft's sound rendered by melt (the app's own audio chain) |
| T2.9 Natural colour (corrected, not pushed) | PASS | [{"t": 12.64, "luma": [75.3, 95.3], "saturation": [0.204, 0.198]}, {"t": 22.98,  | luma within ±25% (+20), saturation x0.75-1.35 of the source | source frame vs rendered frame at the same moment |
| T2.10 An ending on a strong thought | judge | null | editorial judgement | ends: “…you want to watch again next week. Almost none of that exists on YouTube yet, that's the gap.” |
| T2.11 Coverage report: every instruction, done-with-evidence or not-done-with-reason, verifiable on the timeline | PASS | {"instructions": 35, "listed": 35, "done": 21, "not_done": 1, "for_the_editor":  | all listed, none claimed without the timeline showing it |  |
