# T4 — Forced mid-batch failure rollback (in-app)

- **commit:** 901423cbb; **app:** Bang On Pro.app; **source:** FX3_20261107_7580.MP4; **gate:** PASS

| Check | Result | Measured | Limit |
|---|---|---|---|
| T4.F0 Baseline batch commits cleanly on live timeline | PASS | status=ok, rev=0->1, clips=1 | status=ok, rev+1, >=1 clip |
| T4.F1 Mid-batch failure rolls back cleanly without rollback error | PASS | status=rolled_back, results=4, earlier_rolled_back=True | status=rolled_back, 3 earlier ops rolled back, 5th op unreached |
| T4.F2 Revision counter is unchanged after failed batch | PASS | resp_rev=1, live_rev=1 | 1 |
| T4.F3 Live timeline state (sequences, tracks, clips) is identical after rollback | PASS | tracks 4->4, clips 1->1, identical=True | exact match with pre-failure state |
| T4.F4 One undo reverts the baseline batch cleanly (undo stack unpolluted) | PASS | undo_status=ok, clips=0 (initial 0) | undo ok and clips restored to initial count |
