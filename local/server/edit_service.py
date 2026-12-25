"""edit_service.py - the mesh edits on stored runs: preview, apply, undo, redo.

An edited mesh is its own run (kind EDIT) holding every step. A new run never writes over it; undo and redo move
along its own steps and change no other file.
"""
from __future__ import annotations

import math
import os
import sys

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import service                                   # noqa: E402
from edits import align, core, merge, split      # noqa: E402
from project import Refused                      # noqa: E402

STATE = ("nodes", "elements", "metrics", "validation_warnings")


def _load(p, run_id):
    fid = p.floor_of_run(run_id)
    run = p.run(run_id, fid)
    if run.get("status") != "SUCCEEDED" or not run.get("elements"):
        raise Refused("only a finished mesh can be edited")
    fl = core.Floor(service.floor_of_run(p, fid, run), run.get("params"))
    return fid, run, fl, core.Mesh.of_run(run)


def _number(spec, key):
    try:
        v = float(spec.get(key))
    except (TypeError, ValueError):
        raise Refused(f"{key} must be a number") from None
    if not math.isfinite(v):
        raise Refused(f"{key} must be a number")
    return v


def _align_args(spec):
    out = {"axis": spec.get("axis"), "tol": _number(spec, "tol"), "target": spec.get("target") or "auto"}
    pick = spec.get("pick")
    if pick == "node":
        if spec.get("node") is None:
            raise Refused("click a node")
        out["node"] = int(spec["node"])
    elif pick == "window":
        w = spec.get("window")
        if not isinstance(w, list) or len(w) != 4:
            raise Refused("drag a window")
        out["window"] = [float(v) for v in w]
    elif pick != "floor":
        raise Refused("pick by node, window or whole floor")
    if out["target"] == "node":
        out["at"] = int(spec["at"]) if spec.get("at") is not None else None
    if out["target"] == "value":
        out["value"] = _number(spec, "value")
    return out


def _element(mesh, spec_id):
    i = int(spec_id) - 1
    if not 0 <= i < len(mesh.quads):
        raise Refused("no such element")
    return i


def _nearest_side(mesh, i, point):
    x, y = float(point[0]), float(point[1])

    def away(k):
        (ax, ay), (bx, by) = mesh.xy[mesh.quads[i][k]], mesh.xy[mesh.quads[i][(k + 1) % 4]]
        dx, dy = bx - ax, by - ay
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / ((dx * dx + dy * dy) or 1)))
        return math.hypot(x - ax - t * dx, y - ay - t * dy)
    k = min(range(4), key=away)
    return mesh.quads[i][k], mesh.quads[i][(k + 1) % 4]


def _candidates(fl, mesh, spec):
    op = spec.get("op")
    if op == "split":
        i = _element(mesh, spec.get("element"))
        return split.candidates(fl, mesh, i, _nearest_side(mesh, i, spec.get("point") or []), mode=spec.get("mode") or "through")
    if op == "merge":
        return merge.candidates(fl, mesh, [_element(mesh, e) for e in spec.get("elements") or []], mode=spec.get("mode") or "line")
    raise Refused("unknown edit")


def preview(p, run_id, spec):
    """Align only: what would move, and which rows would be left. Nothing is changed."""
    _, _, fl, mesh = _load(p, run_id)
    try:
        _, _, _, moves, skipped = align.apply(fl, mesh, **_align_args(spec))
    except core.Refused as e:
        return {"moves": [], "skipped": [], "refused": str(e)}
    return {"moves": [{"node": u, "from": list(a), "to": list(b)} for u, a, b in moves], "skipped": _skips(skipped), "refused": None}


def _skips(skipped):
    return [{"row": row, "why": why} for row, why in skipped]


def _state(fl, mesh, now):
    """The run fields of an edited mesh, shaped as the engine's."""
    thick = {s["section"]: s["thickness_in"] for s in fl.floor.get("slab_props", [])}
    shell = {s["uid"] for s in fl.floor["shells"]}
    elements = []
    for q, parent, pe in zip(mesh.quads, now["parents"], now["ms"]["per_element"]):
        rec = parent["rec"]
        elements.append({"local_uid": len(elements) + 1, "nodes": list(q), "area": pe["area"], "section": rec.get("section"),
                         "thickness_in": thick.get(rec.get("section")), "parent_uid": str(rec["uid"]) if rec["uid"] in shell else None})
    return {"nodes": [{"local_uid": n["local_uid"], "x": n["x"], "y": n["y"], "is_original": bool(n.get("is_original"))} for n in now["ms"]["nodes"]],
            "elements": elements, "metrics": now["ms"]["metrics"], "validation_warnings": now["warnings"]}


def _sentence(op, changes):
    return f"{op.capitalize()}: " + ", ".join(f"{name} {a} → {b}" for name, (a, b) in changes.items())


def _show(run):
    """Put the step the run stands on into its fields."""
    step = run["steps"][run["at"]]
    run.update({k: step[k] for k in STATE})
    run["edits"] = [s["edit"] for s in run["steps"][1:run["at"] + 1]]


def apply(p, run_id, spec):
    with service.lock:
        fid, run, fl, mesh = _load(p, run_id)
        skipped = []
        try:
            if spec.get("op") == "align":
                after, now, was, _, skipped = align.apply(fl, mesh, **_align_args(spec))
            else:
                after, now, was = core.judge(fl, mesh, _candidates(fl, mesh, spec))
        except core.Refused as e:
            raise Refused(str(e), 409) from None
        changes = core.summary(was, now)
        said = _sentence(spec["op"], changes)
        if skipped:
            said += f". {len(skipped)} row(s) left: " + "; ".join(f"{row} ({why})" for row, why in skipped[:3]) + (" …" if len(skipped) > 3 else "")
        step = {**_state(fl, after, now), "edit": {"op": spec["op"], "spec": spec, "changes": changes, "summary": said, "skipped": _skips(skipped)}}
        if run.get("kind") == "EDIT":
            run["steps"] = run["steps"][:run["at"] + 1] + [step]
            run["at"] += 1
            _show(run)
            p.save_edit(run)
            rid = run["id"]
        else:
            new = {k: v for k, v in run.items() if k not in ("id", "floor_id", "created_at")}
            new.update(kind="EDIT", source_run_id=run["id"], steps=[{k: run.get(k) for k in STATE}, step], at=1)
            _show(new)
            rid = p.add_run(fid, new)
    return {"run": service.full_run(p, rid), "said": said, "changes": changes}


def step(p, run_id, by):
    """Undo (by = -1) or redo (by = 1) one edit of an edited mesh."""
    with service.lock:
        run = p.run(run_id)
        word = "undo" if by < 0 else "redo"
        if run.get("kind") != "EDIT" or not 0 <= run["at"] + by < len(run["steps"]):
            raise Refused(f"nothing to {word}", 409)
        edit = run["steps"][run["at"] if by < 0 else run["at"] + 1]["edit"]
        run["at"] += 1 if by > 0 else -1
        _show(run)
        p.save_edit(run)
    return {"run": service.full_run(p, run_id), "said": f"{'Undone' if by < 0 else 'Redone'}: {edit['summary']}"}
