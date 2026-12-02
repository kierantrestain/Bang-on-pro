# T14 — learning with a held-out production

- **commit:** 96f43e768; **gate:** PASS; **editor:** no shot under 3.5 s (simulated editor)

| Check | Result | Measured | Limit |
|---|---|---|---|
| T14.1 The held-out episode needs fewer of the editor's corrections | PASS | {"before": 2, "after": 0, "before_lengths": [2.68, 2.68], "after_lengths": []} | fewer shots under 3.5 s than before learning |
| T14.2 Nothing regresses on the held-out episode | PASS | {"qc_errors": [0, 0], "turns_opened": ["3/4", "3/4"], "speech_on_speaker": [0.8811, 0.8335], "status": ["draft_ready", "draft_ready"]} | no QC errors added; turns still open on the speaker; same status |
| T14.3 The learned preference is versioned and carries its evidence (two jobs) | PASS | {"suggestion": {"reason": "min_shot_duration_sec was changed in 2 jobs (2.0 -> 3.5)", "overlay": {"min_shot_duration_sec": 3.5}, "evidence": {"jobs": 2, "observations": 2, "job_ids": ["ep1", "ep2"], "values": [3.5, 3.5], "current_value": 2.0}}, "approved": {"suggestion_id": "sug_e1b0069880", "decision": "approve", "active_version": 1, "new_version": 1}, "corrections": [{"episode": 1, "rerun_status": "draft_ready", "error": null}, {"episode": 2, "rerun_status": "draft_ready", "error": null}]} | a suggestion from >= 2 jobs, approved into a new version |
| T14.4 Rollback restores the edit from before learning exactly | PASS | {"active_version_after_rollback": 0, "identical_to_before": true} | version 0; identical clips |
