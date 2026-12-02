# T14 — learning that measurably improves results: how it was judged

**Material.** The owner's two-camera podcast, cut into three consecutive 37.5 s episodes (both cameras, same cut points).
Episodes 1 and 2 train; episode 3 is held out and never used for learning.

**The editor (simulated, one consistent rule).** On episodes 1 and 2 the editor asks the camera director to hold every
shot at least 3.5 s. They do it through the product's own "rerun with changes" path, which records each as a correction.
This is a stand-in for a person, so a real editor's corrections remain the proper evidence.

**Steps** (`tests/bangonpro/acceptance/run_t14.py`; learning store, preferences and settings in the run's own folders):

1. Episode 3 is edited with no learned preferences (the "before").
2. The two corrections are made.
3. `department learn recurring` finds the preference from the two jobs; it is approved, becoming profile version 1.
4. Episode 3 is edited again (the "after").
5. `department learn rollback --version 0`, and episode 3 is edited once more.

**Result** (`result.md`):

- T14.1: shots under the editor's 3.5 s went from 2 (2.68 s each) to 0.
- T14.2: no QC errors before or after, the same status, and the same turn openings (3/4). Speech on the speaker's camera
  went from 88% to 83%, the expected cost of holding shots longer.
- T14.3: the suggestion names its evidence (2 jobs, values 3.5 and 3.5, previously 2.0) and became version 1.
- T14.4: after rollback, episode 3 comes out clip-for-clip as before learning.

**Limits.**

- One simulated rule and one 37.5 s held-out episode.
- The learning tested is the parameter-level kind (recurring overrides). Skill learning from approvals and rejections
  is exercised by the unit tests, not here.
- The held-out episode's one missed turn opening (a speaker resuming after a 1.1 s pause, with a listener cutaway in
  it) is the same before and after learning. The T8 judge counts a same-speaker pause over 1 s as a new turn while the
  product treats it as a continuation; whether the judge should is the owner's call.
