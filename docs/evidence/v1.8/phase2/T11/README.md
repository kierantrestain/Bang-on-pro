# T11 — zero mandatory manual timeline edits: how it was judged

A production needs a manual timeline edit when its draft cannot be used as it is:
- QC blocked it or reported an error;
- an agent failed;
- or a brief instruction is not on the emitted timeline. The brief ledger marks each instruction against the emitted
  timeline with timecodes.

Instructions that need a person's judgement ("open with the strongest statement", "end on the strongest concluding
thought") are listed "for the editor" and are not counted as edits. `tests/bangonpro/acceptance/run_t11.py` reads each
production's own job record.

**Productions:** FX3 with the Appendix A brief (the T2 production), FX3 "cut all the silences", the owner's two-camera
podcast (T8), and FX3 in the style learned from the Kallaway reference (T15).

**What T11 needed.**

- T2's one undone instruction, "Use simple diagrams or numbered steps where the spoken content supports them". FX3 says
  "Sets, multiple cameras, formats". Spoken lists now become a numbered-list card as they are said, when the brief asks
  (`7d111696` onwards). Rerun: 22 done, 0 not done, 13 for the editor.
- The Appendix A production needs AI reasoning (the Director's title, headings, callouts and punch-ins). On the owner's
  Mac, Codex had been parked until the next day by a usage check at 00:32 that later turned out not to block. With a
  fresh settings folder the router re-checked Codex (included usage only, never paid credits) and the Director pass
  verified 13 edits. The park now lasts until the earliest reset of a full usage window, not the latest.

**Limits.**

- The short briefs ("cut all the silences", the podcast brief) have one instruction each left to the editor. The
  ledger has no automatic check for silence removal; QC's dead-air check (0 errors) covers it.
- Four productions, three of them from one source clip.
