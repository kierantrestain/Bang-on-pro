# SPDX-FileCopyrightText: 2026 Bang On Pro Contributors
# SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
"""Place markers made on the footage's (master) timeline onto the edited timeline.

Agents that run before the cut exists (transcription and diarisation) can only say *where in the
footage* something is. Their markers carry ``params["timebase"] = "master"``. Once the rough cut has
decided what to keep (``state.kept_master_intervals``), every output of the run (the batches the app
applies, and the projects the engine writes) must show those markers where that moment now plays,
not at its old footage time. ``place_master_markers_on_edit`` does that on copies, at output time, so
the agents' own records stay in footage time and a re-run of the cut never maps a marker twice.
"""

from __future__ import annotations

import copy
import math
from typing import Any

from bangonpro.ai_engine.state import TimeInterval

# Categories that describe material the cut removed: shown at the edit point where it was removed.
_SNAP_TO_EDIT_POINT = frozenset({"setup_trim", "take_boundary"})


def map_master_to_edited_sec(master_sec: float, kept_intervals: list[TimeInterval]) -> float | None:
    """Map a timestamp on the master sync timeline to the edited rough-cut timeline (None: the moment was cut)."""
    cursor = 0.0
    for iv in kept_intervals:
        if iv.start_sec <= master_sec <= iv.end_sec:
            return round(cursor + (master_sec - iv.start_sec), 4)
        cursor += iv.duration_sec
    return None


def _edit_point_after(master_sec: float, kept_intervals: list[TimeInterval]) -> float | None:
    """Edited time of the first kept moment after ``master_sec`` (the edit point that replaced removed material)."""
    cursor = 0.0
    for iv in kept_intervals:
        if iv.start_sec >= master_sec:
            return round(cursor, 4)
        cursor += iv.duration_sec
    return None


def _frame(sec: float, fps: float) -> int:
    return math.floor(sec * fps + 0.5)  # round half up, like ProjectAnalysisState.sec_to_frame


def place_master_markers_on_edit(batches: list[dict[str, Any]], kept_intervals: list[TimeInterval]) -> list[dict[str, Any]]:
    """Copies of ``batches`` with every master-time marker moved onto the edited timeline.

    * no cut was made (``kept_intervals`` empty): the footage *is* the timeline, nothing changes;
    * a section marker is dropped: the rough cut places its own copy of every section on the edit;
    * a setup-delay or take-boundary marker whose moment was cut sits at the edit point that replaced it;
    * any other marker whose moment was cut (a diarisation review on removed speech) is dropped;
    * a batch left with no operations is dropped (its steps had nothing left to show).
    """
    if not kept_intervals:
        return batches
    out: list[dict[str, Any]] = []
    for batch in batches:
        ops = batch.get("operations") or []
        if not any(op.get("type") == "add_marker" and (op.get("params") or {}).get("timebase") == "master" for op in ops):
            out.append(batch)
            continue
        nb = copy.deepcopy(batch)
        kept_ops = []
        for op in nb["operations"]:
            params = op.get("params") or {}
            if op.get("type") != "add_marker" or params.get("timebase") != "master":
                kept_ops.append(op)
                continue
            if params.get("category") == "section":
                continue
            fr = op.setdefault("frame_range", {})
            fps = int(fr.get("fps_num") or 25) / int(fr.get("fps_den") or 1)
            start_frame = int(fr.get("timeline_start", fr.get("in_frame", 0)))
            master_start = start_frame / fps
            edited = map_master_to_edited_sec(master_start, kept_intervals)
            if edited is None and params.get("category") in _SNAP_TO_EDIT_POINT:
                edited = _edit_point_after(master_start, kept_intervals)
            if edited is None:
                continue
            master_end = int(fr.get("out_frame", start_frame)) / fps
            edited_end = map_master_to_edited_sec(master_end, kept_intervals)
            f_start = _frame(edited, fps)
            f_end = max(f_start, _frame(edited_end, fps)) if edited_end is not None else f_start
            fr.update({"in_frame": f_start, "out_frame": f_end, "timeline_start": f_start})
            params.update({"timebase": "edit", "master_sec": round(master_start, 4), "frame": f_start})
            kept_ops.append(op)
        if kept_ops:
            nb["operations"] = kept_ops
            out.append(nb)
    return out
