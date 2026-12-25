"""column_list.py - which columns does a level mesh with? Port of backend/src/services/columnList.js.

The Gravity model holds columns the P3D model does not have. Nothing is dropped silently: every Gravity column that is
not used is listed, and so is every P3D column the parser could not use. Pure functions.
"""
from __future__ import annotations

import math

from build_floors import on_any_slab
from jsnum import jsround

SAME_TOL = 3         # in: the two models agree on the column
MOVED_TOL = 36       # in: the same column, at another place in the P3D model


def list_entry(story) -> dict:
    return {"columns": story["plan_columns"],
            "unread": [{"uid": r["uid"], "reason": r["reason"]} for r in story["rejections"] if r["kind"] == "COLUMN"]}


def entry_for_floor(entry, floor) -> dict:
    """{columns: on this floor's slab, rejected: the others with the reason}."""
    if "rejected" in entry:
        return entry
    at = {p["uid"]: p for p in floor["points"]}
    slabs = [[at[u] for u in s["vertices"]] for s in floor["shells"]]
    columns, rejected = [], list(entry["unread"])
    for c in entry["columns"]:
        if on_any_slab(c["x"], c["y"], slabs):
            columns.append(c)
        else:
            rejected.append({"uid": c["uid"], "x": c["x"], "y": c["y"], "section": c["section"], "reason": "no slab under it on this level"})
    return {"columns": columns, "rejected": rejected}


def compare_columns(gravity, p3d) -> dict:
    """Pair the columns of the two models, nearest pair first, each column once."""
    pairs = []
    for i, c in enumerate(p3d):
        for k, g in enumerate(gravity):
            d = math.hypot(c["x"] - g["x"], c["y"] - g["y"])
            if d <= MOVED_TOL:
                pairs.append((d, i, k))
    pairs.sort(key=lambda p: (p[0], 0 if p3d[p[1]].get("section") == gravity[p[2]].get("section") else 1, p[1], p[2]))
    of_p3d, of_gravity = {}, {}
    for p in pairs:
        if p[1] in of_p3d or p[2] in of_gravity:
            continue
        of_p3d[p[1]] = p
        of_gravity[p[2]] = p
    moved = [{"uid": p3d[i]["uid"], "gravity_uid": gravity[k]["uid"], "distance_in": jsround(d * 10) / 10}
             for d, i, k in of_p3d.values() if d > SAME_TOL]
    left_out = []
    for k, g in enumerate(gravity):
        p = of_gravity.get(k)
        if p and p[0] <= SAME_TOL:
            continue
        left_out.append({"uid": g["uid"], "label": g.get("label"), "section": g.get("section"), "x": g["x"], "y": g["y"],
                         "moved": bool(p), "reason": f"the P3D model has it {p[0]:.1f} in away" if p else "not in the P3D model"})
    return {"same": len(of_p3d) - len(moved), "moved": moved,
            "added": [c["uid"] for i, c in enumerate(p3d) if i not in of_p3d], "left_out": left_out}


def with_columns(floor, entry) -> dict:
    return {**floor, "plan_columns": entry["columns"]} if entry else floor
