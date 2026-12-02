# SPDX-FileCopyrightText: 2026 Bang On Pro Contributors
# SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
"""T11 — whole productions with zero mandatory manual timeline edits.

A production needs a manual timeline edit when its draft cannot be used as it is:
- Quality Control blocked it (a critical defect on the emitted timeline), or reported an error;
- an agent failed;
- or an instruction of the brief is not on the timeline (the brief ledger marks it "not done", checked against the
  emitted timeline with timecodes).

Instructions left "for the editor" (judgements such as "the strongest concluding thought") are reported but are not
edits. Each production is judged from its own job record (``job.json``), written by the product after its final
checks on the emitted timeline.

Usage::

    python -m tests.bangonpro.acceptance.run_t11 --job "FX3, Appendix A brief=<job dir>" --job "Podcast=<job dir>" ... --out <dir>
"""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]


def judge(job: Path) -> dict:
    d = json.loads((job / "job.json").read_text(encoding="utf-8"))
    ledger = (d.get("brief_coverage") or {}).get("ledger") or []
    not_done = [r.get("text") for r in ledger if r.get("status") == "not_done"]
    failed = sorted(a for a, r in (d.get("agents") or {}).items() if r.get("active", True) and r.get("status") not in ("completed", "skipped", None))
    qc = d.get("draft_qc") or {}
    blocked = d.get("qc_blocked")
    mandatory = len(not_done) + (1 if blocked else 0) + int(qc.get("error_count") or 0) + len(failed)
    return {
        "job": job.name, "status": d.get("status"), "qc_blocked": (blocked or {}).get("codes"), "qc_errors": int(qc.get("error_count") or 0), "failed_agents": failed,
        "instructions": len(ledger), "done": sum(1 for r in ledger if r.get("status") == "done"), "not_done": not_done,
        "for_the_editor": sum(1 for r in ledger if r.get("status") == "unchecked"), "mandatory_manual_edits": mandatory,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--job", action="append", required=True, help="label=job dir (repeat)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for item in a.job:
        label, _, path = item.partition("=")
        rows.append({"production": label, **judge(Path(path).expanduser())})
    passed = all(r["mandatory_manual_edits"] == 0 and r["status"] in ("draft_ready", "awaiting_review") for r in rows)
    git = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=str(REPO_ROOT), check=False).stdout.strip()
    result = {"title": "T11 — zero mandatory manual timeline edits", "commit": git, "productions": rows, "passed": passed}
    (out / "result.json").write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    md = [f"# {result['title']}", "", f"- **commit:** {git}; **gate:** {'PASS' if passed else 'FAIL'}", "",
          "| Production | Status | QC blocked / errors | Failed agents | Brief: done / not done / for the editor | Mandatory manual edits |", "|---|---|---|---|---|---|"]
    for r in rows:
        md.append(f"| {r['production']} (`{r['job']}`) | {r['status']} | {r['qc_blocked'] or '-'} / {r['qc_errors']} | {', '.join(r['failed_agents']) or '-'} | "
                  f"{r['done']} / {len(r['not_done'])} / {r['for_the_editor']} | **{r['mandatory_manual_edits']}** |")
    undone = [(r["production"], t) for r in rows for t in r["not_done"]]
    if undone:
        md += ["", "Instructions not on the timeline:", ""] + [f"- {p}: {t}" for p, t in undone]
    (out / "result.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
