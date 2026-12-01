"""``python -m bangonpro.ai_engine.mcp`` - connect Claude Code, Codex, Grok Build or Antigravity to Bang On Pro's agents.

  serve --job DIR [--allow DIR ...]     stdio MCP server (what the AI client starts)
  config --client claude|codex|grok|agy --job DIR [--allow DIR] [--apply]
                                        print (or apply) the client's own connection command
  authorise --client P [--priority ...] allow Bang On Pro to ask that CLI for plans (app-driven); several may be authorised
  revoke [--client P]                   withdraw one provider's permission (default: all)
  providers [--priority P ...] [--test] provider order, availability, cooldowns, failover events; --test makes one minimal call each
  instruct --job DIR "instruction"      rules first; then a learned skill; then the authorised providers (with failover)
  resume --job DIR --task ID            continue a blocked or interrupted task from its checkpoint
  learn --job DIR ACTION [...]          department learning: status, lessons, skills, strategies, performance, optimise,
                                        approve/reject/disable/enable/rollback, settings, export, forget
  status --job DIR                      connection and draft status

SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from bangonpro.ai_engine.department.version import APP_VERSION as DEPT_VERSION


def _private_stdin() -> Any:
    """The client's protocol stream on a private descriptor; standard input becomes /dev/null.

    Media tools the agents run (ffmpeg, melt) read standard input unless told otherwise. Inherited, they
    consumed part of the client's next message and the server answered a parse error to "initialize"
    (Linux CI, V1.8: the server started measuring loudness with ffmpeg). Children now inherit /dev/null.
    """
    try:
        fd = os.dup(sys.stdin.fileno())
        null = os.open(os.devnull, os.O_RDONLY)
        os.dup2(null, sys.stdin.fileno())
        os.close(null)
    except (OSError, ValueError, AttributeError):
        return sys.stdin  # no real descriptor (embedded or test streams): nothing to protect
    return os.fdopen(fd, "r", encoding="utf-8", errors="replace", newline=None, buffering=1)


def make_server(job_dir: str, allow: list[str] | None = None) -> tuple[Any, Any]:
    from bangonpro.ai_engine.mcp.protocol import McpServer
    from bangonpro.ai_engine.mcp.tools import INSTRUCTIONS, BopTools
    from bangonpro.ai_engine.mcp.workspace import Workspace

    ws = Workspace(job_dir, allowed_roots=allow or [])
    bt = BopTools(ws)
    server = McpServer(bt.tool_list(), name="bangonpro", version=DEPT_VERSION, instructions=INSTRUCTIONS, on_initialize=bt.on_initialize, on_call=bt.on_call)
    return server, bt


def serve_command(job: str, allow: list[str]) -> list[str]:
    cmd = [sys.executable, "-m", "bangonpro.ai_engine.mcp", "serve", "--job", str(Path(job).resolve())]
    for a in allow:
        cmd += ["--allow", str(Path(a).resolve())]
    return cmd


def client_config(client: str, job: str, allow: list[str]) -> dict[str, Any]:
    cmd = serve_command(job, allow)
    pkg_root = str(Path(__file__).resolve().parents[3])
    if client == "claude":
        add = ["claude", "mcp", "add", "--scope", "user", "bangonpro", "--env", f"PYTHONPATH={pkg_root}", "--", *cmd]
        return {"client": "Claude Code", "command": shlex.join(add), "argv": add,
                "note": "Claude Code uses your own signed-in account. Read-only tools are marked; Claude asks before edits unless you allow them."}
    if client in ("grok", "agy"):
        # Both CLIs read stdio MCP servers from their own settings; we print the standard entry rather than edit unverified files.
        entry = {"mcpServers": {"bangonpro": {"command": cmd[0], "args": cmd[1:], "env": {"PYTHONPATH": pkg_root}}}}
        return {"client": {"grok": "Grok Build", "agy": "Google Antigravity"}[client], "json": entry,
                "note": "Add this stdio server in the client's MCP settings. It runs locally; nothing is exposed to the network. "
                        "Grok Bot (web/X) can only reach remote MCP servers, so it is not connected to the local editor."}
    toml = "[mcp_servers.bangonpro]\n" + f"command = {json.dumps(cmd[0])}\n" + f"args = {json.dumps(cmd[1:])}\n" + f'env = {{ PYTHONPATH = {json.dumps(pkg_root)} }}\n'
    return {"client": "Codex", "config_file": str(Path.home() / ".codex" / "config.toml"), "toml": toml, "note": "Codex uses your own signed-in ChatGPT account or its configured login."}


def apply_config(cfg: dict[str, Any]) -> str:
    if "json" in cfg:
        return "add the printed entry in the client's MCP settings"
    if "argv" in cfg:
        if not shutil.which("claude"):
            raise SystemExit("claude is not installed; run the printed command after installing Claude Code")
        res = subprocess.run(cfg["argv"], capture_output=True, text=True, check=False)
        return (res.stdout + res.stderr).strip()
    path = Path(cfg["config_file"])
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    out, skip = [], False
    for ln in lines:  # replace our own section only; every other line stays exactly as it was
        t = ln.strip()
        if t.startswith("["):
            skip = t == "[mcp_servers.bangonpro]" or t.startswith("[mcp_servers.bangonpro.")
        if not skip:
            out.append(ln)
    path.write_text("\n".join([*out, "", cfg["toml"]]).lstrip("\n"), encoding="utf-8")
    return f"wrote [mcp_servers.bangonpro] to {path}"


def instruct(job: str, instruction: str, *, allow: list[str] | None = None, range_timeline: tuple[float, float] | None = None, reasoner: Any = None) -> dict[str, Any]:
    """Rules first (deterministic, offline); the authorised reasoning client for anything else."""
    from bangonpro.ai_engine.department import ProductionJob

    rec = ProductionJob(job).revise(instruction, range_timeline=range_timeline)
    return after_rules(job, instruction, rec, allow=allow, range_timeline=range_timeline, reasoner=reasoner)


# A request for a change relative to the draft ("tighter", "punchier", "more reactions"): changing nothing fails it.
_RELATIVE = re.compile(r"\b(tighter|tighten|punchier|snappier|faster|quicker|pacier|shorter|shorten|more|less|fewer|better|stronger|improve|speed (?:it|this) up)\b", re.IGNORECASE)


def after_rules(job: str, instruction: str, rec: dict[str, Any], *, allow: list[str] | None = None, range_timeline: tuple[float, float] | None = None,
                reasoner: Any = None) -> dict[str, Any]:
    """What the built-in rules did decides the next step: done, or the Director takes the request.

    V1.8 (T3): a rule that understood the words but changed nothing ("make it tighter" on a cut with no pauses
    left, "make this part punchier" on a tight section) is undone and handed to the Director instead of being
    reported as done.
    """
    from bangonpro.ai_engine.department import ProductionJob

    if rec.get("status") not in ("not_understood", "needs_selection") and rec.get("changed") is not False:
        return {"path": "rules", "revision": rec}
    if rec.get("changed") is False and not _RELATIVE.search(instruction):
        # "cut all the silences" on a draft with none left: the request already holds; nothing is the right answer
        # (V1.8 T3: handing it on let a learned skill cut a word on a draft that needed no change).
        return {"path": "rules", "revision": {**rec, "message": "Nothing to change: the draft already does this."}}
    if rec.get("changed") is False:
        j = ProductionJob(job)
        open_revs = [r for r in j.doc.get("revisions", []) if (r.get("snapshot") or r.get("kind") == "agents") and not r.get("undone")]
        if open_revs and open_revs[-1].get("revision") == rec.get("revision"):
            j.undo_revision()  # only the no-op itself, never an earlier revision
        rec = {**rec, "status": "no_change", "message": "The built-in rules found nothing to change; the Director takes the request."}
    return reasoning_fallback(job, instruction, rec, allow=allow, reasoner=reasoner, range_timeline=range_timeline)


def reasoning_fallback(job: str, instruction: str, rec: dict[str, Any], *, allow: list[str] | None = None, reasoner: Any = None,
                       range_timeline: tuple[float, float] | None = None) -> dict[str, Any]:
    """The rule interpreter did not understand: the Executive asks the authorised reasoning client.

    With a timeline selection the Director works inside it only: everything outside is locked for the task
    (the tools refuse edits there with LOCKED_REGION), then the editor's own locks are restored exactly.
    """
    if range_timeline is not None:
        return _within_selection(job, range_timeline, lambda: reasoning_fallback(job, f"{instruction} (the editor selected {range_timeline[0]:.2f}-{range_timeline[1]:.2f} s "
                                                                                  "on the timeline: change only that section)", {**rec, "selection_limited": False},
                                                                                  allow=allow, reasoner=reasoner))
    from bangonpro.ai_engine.department import ProductionJob
    from bangonpro.ai_engine.mcp.execution import run_cycle
    from bangonpro.ai_engine.mcp.reasoning import CliReasoner, ReasonerError

    from bangonpro.ai_engine.mcp.execution import run_skill

    def record(out: dict[str, Any], path: str) -> None:
        # The Agent Control Centre reads the outcome from the job, whichever path did the work.
        job_obj = ProductionJob(job)
        res = out.get("result") or {}
        msg = {"verified": f"Done by the agents ({res.get('edits', 0)} edits, verified by Quality Control)",
               "needs_attention": f"The agents made {res.get('edits', 0)} edits; {len(res.get('unresolved') or [])} issue(s) need your review",
               "blocked": "No reasoning provider is available right now; the task is saved and resumes where it stopped",
               "interrupted": "Stopped; the task resumes where it stopped"}.get(out["status"], f"The agents could not complete this: {out['status']}")
        if path == "skill" and out["status"] == "verified":
            msg = f"Done with a learned skill, no reasoning call ({res.get('edits', 0)} edits, verified by Quality Control)"
        if out["status"] == "needs_input" and out.get("questions"):
            msg = "The Director needs one answer before editing: " + " ".join(str(q) for q in out["questions"])[:400]
        # V1.8: the Director's reading of the request (including any choice it made between readings) is shown to the editor
        understanding = next((t.get("understanding") for t in reversed(out.get("trace") or []) if t.get("phase") == "plan" and t.get("understanding")), None)
        job_obj.doc["last_revision"] = {"revision": rec["revision"], "instruction": instruction, "status": out["status"], "message": msg, "path": path,
                                        **({"understanding": str(understanding)[:600]} if understanding else {})}
        # V1.8 (T3 "undoable as one step"): a request the agents carried out is a revision like any other, so
        # "Undo last revision" removes every edit of its task at once, not one agent edit at a time.
        if out.get("task_id") and int(res.get("edits") or 0) > 0:
            job_obj.doc.setdefault("revisions", []).append({"revision": len(job_obj.doc["revisions"]) + 1, "ts_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                                            "instruction": instruction, "status": out["status"], "kind": "agents", "task_id": out["task_id"],
                                                            "path": path, "edits": int(res.get("edits") or 0)})
        job_obj._save(force=True)

    if rec.get("selection_limited"):
        rec["message"] = "This instruction needs clarification within the selected range. No edit was made."
        job_obj = ProductionJob(job)
        job_obj.doc["last_revision"] = rec
        job_obj._save(force=True)
        return {"path": "rules", "revision": rec}

    _, bt = make_server(job, allow)
    try:
        rsn = reasoner or CliReasoner()
    except ReasonerError as exc:
        # No provider: a learned, validated skill can still do it deterministically.
        sk = run_skill(bt, instruction)
        if sk is not None and sk["status"] == "verified":
            record(sk, "skill")
            return {"path": "skill", **sk}
        return {"path": "rules", "revision": rec, "reasoning": f"unavailable: {exc}"}
    out = run_cycle(bt, instruction, rsn)
    path = "skill" if out.get("reasoner") == "skill" else str(out.get("reasoner") or "reasoning")
    record(out, path)
    if path == "skill":
        return {"path": "skill", **out}
    return {"path": "reasoning", "reasoner": out.get("reasoner"), **out}


def _within_selection(job: str, rng: tuple[float, float], fn: Any) -> dict[str, Any]:
    from bangonpro.ai_engine.department import ProductionJob

    j = ProductionJob(job)
    before = [list(r) for r in j.doc.get("locked_ranges", [])]
    shots = j._latest_state().rough_cut_shots
    end = float(shots[-1].timeline_out_sec) if shots else 0.0
    a, b = float(min(rng)), float(max(rng))
    try:
        if a > 0.05:
            j.lock_range(0.0, a, timeline=True)
        if end - b > 0.05:
            j.lock_range(b, end - 1e-3, timeline=True)
        return fn()
    finally:
        j = ProductionJob(job)
        j.doc["locked_ranges"] = before
        j._save(force=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m bangonpro.ai_engine.mcp")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--job", required=True)
    s.add_argument("--allow", action="append", default=[])
    c = sub.add_parser("config")
    c.add_argument("--client", choices=("claude", "codex", "grok", "agy"), required=True)
    c.add_argument("--job", required=True)
    c.add_argument("--allow", action="append", default=[])
    c.add_argument("--apply", action="store_true")
    au = sub.add_parser("authorise")
    au.add_argument("--client", choices=("claude", "codex", "grok", "agy"), required=True)
    au.add_argument("--model")
    au.add_argument("--max-calls", type=int, default=None)
    au.add_argument("--max-calls-per-day", type=int, default=None)
    au.add_argument("--priority", nargs="+")
    rv = sub.add_parser("revoke")
    rv.add_argument("--client", choices=("claude", "codex", "grok", "agy"))
    pv = sub.add_parser("providers")
    pv.add_argument("--priority", nargs="+")
    pv.add_argument("--test", action="store_true")
    pv.add_argument("--check-auth", action="store_true")
    pv.add_argument("--client", choices=("claude", "codex", "grok", "agy"))
    action = pv.add_mutually_exclusive_group()
    action.add_argument("--configure")
    action.add_argument("--connect", action="store_true")
    action.add_argument("--check-sign-in", action="store_true")
    action.add_argument("--disconnect", action="store_true")
    rs = sub.add_parser("resume")
    rs.add_argument("--job", required=True)
    rs.add_argument("--task", required=True)
    rs.add_argument("--allow", action="append", default=[])
    ln = sub.add_parser("learn")
    ln.add_argument("--job", required=True)
    ln.add_argument("action")
    ln.add_argument("--agent")
    ln.add_argument("--id")
    ln.add_argument("--version", type=int)
    ln.add_argument("--kind", choices=("knowledge", "skill", "strategy"))
    ln.add_argument("--setting")
    ln.add_argument("--value", help="JSON value")
    ln.add_argument("--series")
    ln.add_argument("--path")
    ln.add_argument("--text")
    ln.add_argument("--everything", action="store_true")
    ins = sub.add_parser("instruct")
    ins.add_argument("--job", required=True)
    ins.add_argument("--allow", action="append", default=[])
    ins.add_argument("--range-timeline", nargs=2, type=float)
    ins.add_argument("instruction")
    stt = sub.add_parser("status")
    stt.add_argument("--job", required=True)
    a = ap.parse_args(argv)

    if a.cmd == "serve":
        from bangonpro.ai_engine.mcp.protocol import ToolError

        protocol_in = _private_stdin()
        try:
            server, bt = make_server(a.job, a.allow)
        except ToolError as exc:
            print(json.dumps({"error": exc.to_dict()}), file=sys.stderr)
            return 2
        try:
            server.serve(inp=protocol_in)
        finally:
            bt.disconnect()
        return 0
    if a.cmd == "config":
        cfg = client_config(a.client, a.job, a.allow)
        if a.apply:
            cfg["applied"] = apply_config(cfg)
        cfg.pop("argv", None)
        print(json.dumps(cfg, indent=1))
        return 0
    if a.cmd == "authorise":
        from bangonpro.ai_engine.mcp.reasoning import authorise

        print(json.dumps(authorise(a.client, model=a.model, max_calls_per_task=a.max_calls, max_calls_per_day=a.max_calls_per_day, priority=a.priority), indent=1))
        return 0
    if a.cmd == "revoke":
        from bangonpro.ai_engine.mcp.reasoning import revoke

        revoke(a.client)
        print(json.dumps({"revoked": a.client or "all"}))
        return 0
    if a.cmd == "providers":
        from bangonpro.ai_engine.mcp.reasoning import configure, provider_connection, provider_self_test, reasoning_status, revoke, set_priority

        if (a.connect or a.check_sign_in or a.disconnect) and not a.client:
            pv.error("This operation requires --client")
        message = None
        try:
            if a.priority:
                set_priority(a.priority)
            if a.configure:
                configure(json.loads(a.configure))
            if a.connect or a.check_sign_in:
                message = provider_connection(a.client, launch=a.connect)
            if a.disconnect:
                revoke(a.client)
                message = "Bang On Pro authorisation withdrawn. The official client keeps its sign-in."
            tests = provider_self_test([a.client] if a.client else None) if a.test else None
            out = reasoning_status(check_auth=a.check_auth)
            if tests is not None:
                out["self_test"] = tests
            if message:
                out["message"] = message
            print(json.dumps(out, indent=1))
            return 0
        except (OSError, ValueError, RuntimeError) as exc:
            print(json.dumps({"error": str(exc)}))
            return 2
    if a.cmd == "resume":
        from bangonpro.ai_engine.mcp.execution import resume_cycle
        from bangonpro.ai_engine.mcp.reasoning import CliReasoner, ReasonerError

        _, bt = make_server(a.job, a.allow)
        try:
            rsn: Any = CliReasoner()
        except ReasonerError as exc:
            print(json.dumps({"status": "blocked", "reason": str(exc)}))
            return 1
        print(json.dumps(resume_cycle(bt, a.task, rsn), indent=1, default=str))
        return 0
    if a.cmd == "learn":
        from bangonpro.ai_engine.department.learning_controls import learn_action

        _, bt = make_server(a.job)
        largs = {k: v for k, v in {"action": a.action, "agent": a.agent, "id": a.id, "version": a.version, "kind": a.kind, "setting": a.setting,
                                   "value": json.loads(a.value) if a.value is not None else None, "series": a.series, "path": a.path, "text": a.text,
                                   "everything": a.everything or None}.items() if v is not None}
        print(json.dumps(learn_action(bt, largs), indent=1, default=str))
        return 0
    if a.cmd == "instruct":
        print(json.dumps(instruct(a.job, a.instruction, allow=a.allow, range_timeline=tuple(a.range_timeline) if a.range_timeline else None), indent=1, default=str))
        return 0
    if a.cmd == "status":
        from bangonpro.ai_engine.mcp.protocol import CallContext

        _, bt = make_server(a.job)
        print(json.dumps(bt.status({}, CallContext(request_id="cli", client_name="cli")), indent=1, default=str))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
