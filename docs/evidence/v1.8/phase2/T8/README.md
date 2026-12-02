# T8 — multi-camera: how it was judged

**Footage.** The owner's podcast clip: two cameras, 112.52 s at 25 fps, each framing two people (four in all). Both cameras
carry the same sound mix, so the per-microphone loudness the transcription uses to tell speakers apart sees one speaker.
A screen behind the guests shows the show's poster, which has a face on it.

**Brief.** "Edit this podcast: cut between the cameras to follow whoever is speaking, and remove the dead air." Department
pipeline, `full_production_draft`, faster-whisper small, run headless with the harness's own learning store.

**What the product does now (V1.8).**

- It measures whether the cameras carry one sound mix: the level difference between each camera and the reference camera,
  every 100 ms over the louder half of up to two minutes. Separate microphones swing with who is talking; one mix does not
  (0.00 dB here, and 0.004 dB on the shifted copy).
- If they do, it finds the speakers from the voices and the faces (`bangonpro/ai_engine/department/active_speaker.py`):
  WeSpeaker ResNet34 voice embeddings clustered by spectral clustering (four voices, from the eigengap), YuNet faces
  followed as seats in each camera, posters and stills left out because they never move (0.02–0.05 face widths against
  0.28+ for the stillest person), and each voice matched to the seat whose mouth moves most while it talks. The closer
  angles are matched first; a wide only takes a voice no closer angle could. The transcript is relabelled word by word,
  `active_speakers.json` records who is who, and the dialogue stays on one source.
- Cameras nobody gave a role get one from the faces they frame (here two two-shots; no wide). Without a real wide, crosstalk
  and quick exchanges follow whoever has the floor instead of cutting to a two-shot that may show neither person. A cutaway
  never covers the first moments of someone starting to talk. A jump-cut cover changes angle exactly at the splice. An
  editor's "more reaction shots" sets the cutting rhythm, and the quality loop no longer undoes it.

**Checks** (`tests/bangonpro/acceptance/run_t8.py`, judged on the delivered Kdenlive project, transcript and speaker map):

| Check | How | Limit |
|---|---|---|
| T8.1 sync | A copy of camera 2 cut 1.36 s (34 frames) late gives the truth. At both edges of every picture clip, the frame shown must be the frame the true shift predicts for the moment the dialogue track plays there | ≤ 1 frame; reported offset = −34 frames |
| T8.2 speaker following | Every speaker turn of 2 s or more opens on the speaker's camera within 1 s, and most speech is on the speaker's camera. The speaker map is checked against one turn of each voice verified by eye (`tests/bangonpro/acceptance/data/t8_speakers_verified.json`) | all turns; ≥ 70%; 4/4 |
| T8.3 crosstalk on the wide | No wide was shot, so a third input is both cameras side by side (synthetic, same sound) | ≥ 80% of crosstalk on it, and it is recognised as the wide |
| T8.4 more reaction shots | "more reaction shots" through the revision box path: cutaways to listeners (shots of another camera while someone talks) are counted before and after, then the revision is undone | more cutaways; all turns still open on the speaker; undo restores the cut exactly |

**Limits of this evidence.**

- The speaker labels the judge uses are the product's own; only one turn per voice is verified by eye.
- The 70% and 80% limits are the harness's, not the spec's.
- Crosstalk is inferred: a voice cuts in mid-sentence with no pause for under a second. With one sound mix it is not
  measured as simultaneous speech.
- The wide is synthetic.
- The 112 s clip is short. Clustering samples at most 2,000 windows, so long programmes stay bounded, but no hour-long
  multicam show has been run yet.

No frames or images of the people are kept in the repository.
