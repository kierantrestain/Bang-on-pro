# T15 — reference-style editing: how it was judged

**Reference.** The owner's reference, a professionally edited 20-minute talking-head explainer (Kallaway, "6 Types of
Personal Brands"). It was given twice, once as "the Kallaway reference" and once with the podcast clips; it is the same
video. It is not in the repository.

**Footage and brief.** FX3 test clip 1 (one camera, 4K 59.94), brief "Edit this into a YouTube video.", department
pipeline, edited twice: with the default profile (`youtube_talking_head`) and with the style the product learned from
the reference (`department style analyze … --save`, kept in a separate profiles folder).

**Judge** (`tests/bangonpro/acceptance/run_t15.py`):

- Each draft is rendered through MLT in pieces at the project's size, then shrunk to 640x360 by ffmpeg.
- The render is measured by the same analyser that measured the reference (`reference_style.analyse_reference_video`),
  so the three sets of numbers compare like for like.
- For every dimension, the styled edit must be no further from the reference than the default edit, beyond a small
  tolerance.
- More than half of the dimensions where the default edit differs from the reference must move closer.

**What the learner measured wrongly before V1.8, and now measures where it happens.**

- *Transitions*: V1.6 compared frames sampled tens of seconds apart, so this reference (almost all hard cuts) read as
  85% dissolves. Transitions are now judged at each cut, net of the picture's own motion: 3.7% dissolves.
- *Punch-ins*: the same comparison read content changes as zooms. A punch-in is now a cut to the same picture at a
  different scale: none here (its cuts go to graphics cards).
- *Captions*: the reference's card text read as centred captions. Captions are now judged only on frames that show the
  presenter: none.
- *Coverage*: V1.6 looked only at the first three minutes; frames now span the whole video. 19% of the programme is
  full-screen graphics cards.
- *Colour*: the grade aimed at the average of every frame, blue cards included, which turned the presenter blue twice
  over once cards were added. The grade now aims at the presenter frames' own look.
- *Fades*: they are now read in the first and last two seconds.

**What the learned style now does.** Besides pacing, loudness and the grade, a style that cuts to cards gets full-screen
cards: as long as the reference's typical shot, covering about the same share of the programme, each starting on a
sentence and carrying its first words. Content-aware cards (lists, stats) remain the Director's job (`bop_add_graphic`).

**Limits of this evidence.**

- One reference and one source clip, and a 68-second edit, so a single card moves the cut rate a lot.
- The tolerances are the harness's own.
- Loudness: the first runs came out ~1.3 dB under the Audio Engineer's target. That is fixed: the draft's sound is
  now measured through MLT and the trim corrected, and both jobs now render on target. The judge's AAC proxy reads
  0.2–0.6 dB lower than the jobs' own PCM measurement.
- Pauses: the learned pause lengths did not change FX3's cut, because its pauses are kept as meaningful ones.
