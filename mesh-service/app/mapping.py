"""
mapping.py - level mapping (step 7): the same floor layout gets the same mesh, by COPYING it from another level.

Two levels of a tower often share one layout (same columns, walls, beams, slab outline, openings) and differ by a
fraction of an inch. A fresh engine run on each would give two different meshes. Instead the mesh of level A is
copied onto level B: same node ids, same elements, only node COORDINATES move, by exactly the layout difference.

    layout_compare(floor_a, floor_b)  -> {"same", "differences", "max_shift_in"}   (read only, fast)
    map_mesh(mesh_a, floor_a, floor_b, params) -> a result shaped like mesh_floor's, plus a "mapping" block
                                                  (or a REJECTED result, never a half-mapped mesh)

What moves (A -> B), in this order of strength:
  1. a node on a column of A goes to B's matching column, exactly
  2. a node on a wall / beam end, or on a slab outline / opening corner, goes to B's matching end / corner
  3. a node on two lines (two walls, a wall and the outline) goes to where B's two matching lines cross
  4. a node on one line (wall, beam, outline edge, opening edge) is projected on B's matching segment
  5. any other node is kept where it is
Then the result is measured on B with the engine's own measure_mesh and judged by the same hard checks: if B breaks a
KIND of rule that the source mesh does not break on A, the copy is refused.
No fuzzy matching: if the layouts differ by more than 0.5 in anywhere, or the counts differ, nothing is mapped.
"""
from __future__ import annotations

import math
from dataclasses import replace

from shapely.geometry import Point, Polygon
from shapely.ops import unary_union
from shapely.prepared import prep

from . import post
from .openings import pieces, slab_domain
from .engine import ENGINE_VERSION, Params, _parent_of, column_key, measure_mesh, real_openings, segment_key, shell_key
from .tune import broken_profile, hard_checks

LAYOUT_TOL = 0.5      # in: how far two levels may differ and still count as the same layout
ON_TOL = 0.01         # in: a node this close to a column / line of A is "on" it (same as the engine's NODE_TOL)
MOVE_TOL = 0.005      # in: a node that moved more than this counts as moved
SHOW = 8              # how many differences of one kind are written out
DRIFT = "DriftRecorder"


# ------------------------------------------------------------------ reading a floor
def _slab_parts(floor, exclude_sections=(), p=None, cols=(), segs=(), notes=None):
    """The slab polygons (same reading as the engine) and their union without the openings (app/openings.py; with p, opening_snap counts too). Returns (shells, domain); shells is [] when there is no slab."""
    pts = {pt["uid"]: (float(pt["x"]), float(pt["y"])) for pt in floor["points"]}
    shells = []
    for sh in sorted(floor["shells"], key=shell_key(pts)):
        if sh.get("section") in exclude_sections:
            continue
        xy = [pts[u] for u in (sh.get("vertices") or sh.get("corners") or []) if u in pts]
        if len(xy) < 3:
            continue
        poly = Polygon(xy)
        if not poly.is_valid:
            poly = poly.buffer(0)
        if poly.area > 0:
            shells.append({"rec": sh, "xy": xy, "poly": poly, "prep": prep(poly)})
    domain, moved = slab_domain([r["poly"] for r in shells], floor, p, cols, segs) if shells else (None, [])
    if notes is not None:
        from .cutin import moved_note
        notes += [moved_note(o) for o in moved]
    return shells, domain


def _rings(domain):
    """Every ring of the slab: [("outline" | "opening", [(x, y), ...] without the closing repeat)]. Openings are the engine's
    real openings (over 144 sq in, zero-width spurs and zero-area seams of the drawn slabs left out)."""
    out = []
    if domain is None:
        return out
    for poly in getattr(domain, "geoms", [domain]):
        out.append(("outline", list(poly.exterior.coords)[:-1]))
    for hole in real_openings(domain):
        out += [("opening", list(h.exterior.coords)[:-1]) for h in getattr(hole, "geoms", [hole])]
    return out


def _ring_distance(r1, r2):
    """Largest gap between two rings, both ways (Hausdorff distance)."""
    from shapely.geometry import LinearRing
    a, b = LinearRing(r1), LinearRing(r2)
    return max(a.hausdorff_distance(b), b.hausdorff_distance(a))


def _assign(pairs):
    """One-to-one matching from candidate (cost, ia, ib) triples: cheapest first, ties by index, so the order of the input does not matter."""
    used_a, used_b, got = set(), set(), {}
    for cost, ia, ib in sorted(pairs):
        if ia not in used_a and ib not in used_b:
            used_a.add(ia)
            used_b.add(ib)
            got[ia] = (ib, cost)
    return got


def _seg_cost(a, b):
    """How far apart two wall / beam segments are: the larger end gap, with the ends paired the nearer way. None = different kind."""
    if a["kind"] != b["kind"]:
        return None
    a1, a2, b1, b2 = (a["x1"], a["y1"]), (a["x2"], a["y2"]), (b["x1"], b["y1"]), (b["x2"], b["y2"])
    same = max(math.dist(a1, b1), math.dist(a2, b2))
    flip = max(math.dist(a1, b2), math.dist(a2, b1))
    return min(same, flip)


def _match(floor_a, floor_b):
    """Pair up the columns, walls / beams and slab rings of two floors. Returns a dict with the pairs, what is left over and the largest gap."""
    cols_a = [c for c in floor_a.get("plan_columns", []) if c.get("section") != DRIFT]
    cols_b = [c for c in floor_b.get("plan_columns", []) if c.get("section") != DRIFT]
    segs_a, segs_b = list(floor_a.get("plan_segments", [])), list(floor_b.get("plan_segments", []))
    rings_a, rings_b = _rings(_slab_parts(floor_a)[1]), _rings(_slab_parts(floor_b)[1])

    cands = []
    for i, a in enumerate(cols_a):
        for j, b in enumerate(cols_b):
            if abs(a["x"] - b["x"]) <= LAYOUT_TOL and abs(a["y"] - b["y"]) <= LAYOUT_TOL:
                d = math.hypot(a["x"] - b["x"], a["y"] - b["y"])
                if d <= LAYOUT_TOL:
                    cands.append((d, i, j))
    cols = _assign(cands)

    cands = []
    for i, a in enumerate(segs_a):
        for j, b in enumerate(segs_b):
            d = _seg_cost(a, b)
            if d is not None and d <= LAYOUT_TOL:
                cands.append((d, i, j))
    segs = _assign(cands)

    cands = []
    for i, (ka, ra) in enumerate(rings_a):
        for j, (kb, rb) in enumerate(rings_b):
            if ka == kb:
                d = _ring_distance(ra, rb)
                if d <= LAYOUT_TOL:
                    cands.append((d, i, j))
    rings = _assign(cands)

    diffs = []

    def leftovers(what, items_a, items_b, got, where):
        if len(items_a) != len(items_b):
            diffs.append(f"{what}: {len(items_a)} on {floor_a['story_label']}, {len(items_b)} on {floor_b['story_label']}")
        miss_a = [k for k in range(len(items_a)) if k not in got]
        miss_b = sorted(set(range(len(items_b))) - {v[0] for v in got.values()})
        for items, miss, lab, other in ((items_a, miss_a, floor_a["story_label"], floor_b["story_label"]),
                                        (items_b, miss_b, floor_b["story_label"], floor_a["story_label"])):
            for k in miss[:SHOW]:
                diffs.append(f"{what[:-1]} {where(items[k])} on {lab} has no match within {LAYOUT_TOL:g} in on {other}")
            if len(miss) > SHOW:
                diffs.append(f"... and {len(miss) - SHOW} more {what} on {lab} without a match")

    leftovers("columns", cols_a, cols_b, cols, lambda c: f"{c['uid']} at ({c['x']:.1f}, {c['y']:.1f})")

    def seg_where(g):
        return f"{g['kind'].lower()} {g['uid']} ({g['x1']:.1f}, {g['y1']:.1f})-({g['x2']:.1f}, {g['y2']:.1f})"
    # a beam only the source level has is harmless: the copied mesh keeps a line the target does not need. It is told, not refused.
    # (A wall, or a beam only the TARGET has, is a real difference: the mesh would have no line for it.)
    extra = [k for k, g in enumerate(segs_a) if k not in segs and g["kind"] == "BEAM"]
    notes = [f"{seg_where(segs_a[k])} is only on {floor_a['story_label']}: the mesh keeps its line" for k in extra]
    rest = [k for k in range(len(segs_a)) if k not in extra]
    leftovers("walls and beams", [segs_a[k] for k in rest], segs_b, {n: segs[k] for n, k in enumerate(rest) if k in segs}, seg_where)

    def ring_where(r):
        xs, ys = [v[0] for v in r[1]], [v[1] for v in r[1]]
        return f"{r[0]} near ({sum(xs) / len(xs):.1f}, {sum(ys) / len(ys):.1f})"
    leftovers("slab rings (outline and openings)", rings_a, rings_b, rings, ring_where)

    shift = max([c for _, c in cols.values()] + [c for _, c in segs.values()] + [c for _, c in rings.values()] + [0.0])
    return {"cols_a": cols_a, "cols_b": cols_b, "cols": cols, "segs_a": segs_a, "segs_b": segs_b, "segs": segs,
            "rings_a": rings_a, "rings_b": rings_b, "rings": rings, "differences": diffs, "notes": notes, "max_shift_in": shift}


def layout_compare(floor_a, floor_b):
    """
    Is the layout of floor B the same as floor A, within 0.5 in everywhere?
    Columns (DriftRecorder ignored), walls / beams, the slab outline and the openings must match one to one, in any order.
    One exception: a beam that only floor A has is listed in "notes" and does not make the layouts different.
    OUT: {"same": bool, "differences": [readable text], "notes": [readable text], "max_shift_in": the largest gap between matched items}
    """
    m = _match(floor_a, floor_b)
    return {"same": not m["differences"], "differences": m["differences"], "notes": m["notes"], "max_shift_in": round(m["max_shift_in"], 4)}


# ------------------------------------------------------------------ the node move
def _on_segment(p, a, b):
    """Distance from p to segment ab."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2))
    return math.dist(p, (a[0] + t * dx, a[1] + t * dy))


def _project(p, a, b):
    """The point of segment ab nearest to p."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2))
    return (a[0] + t * dx, a[1] + t * dy)


def _cross_point(l1, l2):
    """Where the infinite lines of two segments cross; None if they are (nearly) parallel."""
    (x1, y1), (x2, y2) = l1
    (x3, y3), (x4, y4) = l2
    d1, d2 = (x2 - x1, y2 - y1), (x4 - x3, y4 - y3)
    den = d1[0] * d2[1] - d1[1] * d2[0]
    if abs(den) < 1e-9 * max(1.0, math.hypot(*d1) * math.hypot(*d2)):
        return None
    t = ((x3 - x1) * d2[1] - (y3 - y1) * d2[0]) / den
    return (x1 + t * d1[0], y1 + t * d1[1])


class _Mover:
    """Moves a node of A to its place on B. Built once from the matched layouts."""

    def __init__(self, m):
        self.points = []        # (A point, B point): columns, wall / beam ends, ring corners
        self.lines = []         # (A segment, [B segments it may map to]): a wall / beam has one, a ring edge all edges of B's ring
        for i, (j, _) in sorted(m["cols"].items()):
            a, b = m["cols_a"][i], m["cols_b"][j]
            self.points.append(((a["x"], a["y"]), (b["x"], b["y"])))
        for i, (j, _) in sorted(m["segs"].items()):
            a, b = m["segs_a"][i], m["segs_b"][j]
            a1, a2, b1, b2 = (a["x1"], a["y1"]), (a["x2"], a["y2"]), (b["x1"], b["y1"]), (b["x2"], b["y2"])
            if math.dist(a1, b1) + math.dist(a2, b2) > math.dist(a1, b2) + math.dist(a2, b1):
                b1, b2 = b2, b1
            self.points += [(a1, b1), (a2, b2)]
            self.lines.append(((a1, a2), [(b1, b2)]))
        for i, (j, _) in sorted(m["rings"].items()):
            ra, rb = m["rings_a"][i][1], m["rings_b"][j][1]
            # a corner of A's ring that has a corner of B's ring within the layout tolerance goes to it; a corner that lies on
            # a straight run of B's ring (B has fewer corners) is handled like any node on a line
            for v in ra:
                w = min(rb, key=lambda w: math.dist(v, w))
                if math.dist(v, w) <= LAYOUT_TOL:
                    self.points.append((v, w))
            # an edge of A's ring maps to whichever edge of B's ring the node is nearest to (the rings are within 0.5 in)
            edges_b = [(rb[e], rb[(e + 1) % len(rb)]) for e in range(len(rb))]
            for k in range(len(ra)):
                self.lines.append(((ra[k], ra[(k + 1) % len(ra)]), edges_b))

    def move(self, p):
        # 1-2: on a column, a wall / beam end or a ring corner: that point's partner, exactly
        best = min(self.points, key=lambda ab: math.dist(p, ab[0]), default=None)
        if best is not None and math.dist(p, best[0]) <= ON_TOL:
            return best[1]
        # 3-4: on lines
        on = [min(bl, key=lambda e: _on_segment(p, *e)) for al, bl in self.lines if _on_segment(p, *al) <= ON_TOL]
        if not on:
            return p
        if len(on) > 1:
            for k in range(1, len(on)):
                q = _cross_point(on[0], on[k])
                if q is not None and math.dist(q, p) <= 10 * LAYOUT_TOL:
                    return q                       # on two lines: stays on both
        q = _project(p, *on[0])
        for line in on[1:]:                        # lines that are one on top of the other: slide onto each in turn
            q = _project(q, *line)
        return q


# ------------------------------------------------------------------ measuring on a floor
def _target_domain(domain, segs, cols, p):
    """The slab the mesh is supposed to cover: the whole slab, or without the cores that hold nothing (mesh_core_slab off)."""
    if p.mesh_core_slab:
        return domain
    empty = [c["poly"] for c in post.find_cores(segs, domain, cols) if not c["inner"]]
    return domain.difference(unary_union(empty)) if empty else domain


def _measure(xy, quads, floor, p, original, excluded_uids=(), parents=True):
    """measure_mesh on one floor. Returns (measure_mesh result, warnings, the slab records, which openings are open)."""
    cols = sorted((c for c in floor.get("plan_columns", [])
                   if c.get("section") not in p.exclude_column_sections and str(c["uid"]) not in excluded_uids),
                  key=column_key)
    segs = sorted(floor.get("plan_segments", []), key=segment_key)
    warnings: list = []
    shells, domain = _slab_parts(floor, p.exclude_sections, p, cols, segs, warnings)
    cores = post.find_cores(segs, domain, cols)
    rim = unary_union([c["poly"] for c in cores]) if cores else None
    par = None
    if parents:
        par = [_parent_of(shells, Point(sum(xy[u][0] for u in q) / 4, sum(xy[u][1] for u in q) / 4)) for q in quads]
    ms = measure_mesh(xy, quads, domain, cols, segs, p, warnings, area_domain=_target_domain(domain, segs, cols, p),
                      parents=par, original=original, rim_cores=rim)
    state = {"cut": [], "partly": [], "not_cut": []}
    if parents and floor.get("openings"):
        from .cutin import opening_report, solid_floor
        polys = [r["poly"] for r in shells]
        ops = pieces(polys, floor, p, cols, segs)[1]
        state, said = opening_report(floor, ops, slab_domain(polys, solid_floor(floor), p, cols, segs)[0], xy, quads, cols)
        warnings += said
    return ms, warnings, par, state


def _rejected(reason, mapping=None):
    out = {"status": "REJECTED", "engine_version": ENGINE_VERSION, "rejection_reason": reason,
           "nodes": [], "elements": [], "metrics": None, "validation_warnings": [], "suggested_column_exclusions": []}
    if mapping is not None:
        out["mapping"] = mapping
    return out


def map_mesh(mesh_a, floor_a, floor_b, params=None):
    """
    Copy the mesh of floor A onto floor B (same layout). Same topology and ids; only node coordinates move.

    IN : mesh_a {"nodes": [{local_uid, x, y, is_original}], "elements": [{nodes: [4 ids], ...}]} - ids must be 1..n,
         floor_a, floor_b (floor JSON as for mesh_floor), params (the Params the source mesh was built with)
    OUT: a result shaped like mesh_floor's (status SUCCEEDED, nodes, elements, metrics, validation_warnings, params)
         plus "mapping": {"source_story", "max_node_move_in", "nodes_moved", "layout"}.
         A layout that differs, a mesh that is not 1..n, or a copy that breaks any rule more often than the source does
         gives a REJECTED result with the reason, like mesh_floor does.
    """
    p = params or Params()
    from .slab import partners, prepare
    source, p = p, replace(p, exclude_slab_uids=partners(floor_a, floor_b, p.exclude_slab_uids))          # single slab parts by their place: names differ from level to level
    (floor_a, _), (floor_b, slab_notes) = prepare(floor_a, source), prepare(floor_b, p)          # slab left out, edge tolerance: as when the source was meshed
    layout_info = {"source_story": floor_a.get("story_label"), "layout": None}
    if not floor_a["shells"] or not floor_b["shells"]:
        return _rejected("every slab object of this floor is left out", layout_info)
    m = _match(floor_a, floor_b)
    layout = {"same": not m["differences"], "differences": m["differences"], "notes": m["notes"], "max_shift_in": round(m["max_shift_in"], 4)}
    layout_info["layout"] = layout
    if not layout["same"]:
        return _rejected(f"the layout of {floor_b['story_label']} differs from {floor_a['story_label']}, so its mesh cannot be copied: "
                         + "; ".join(layout["differences"][:3]), layout_info)

    ids = sorted(n["local_uid"] for n in mesh_a["nodes"])
    if ids != list(range(1, len(ids) + 1)):
        return _rejected("the source mesh node ids are not 1..n", layout_info)
    xy_a = {n["local_uid"]: (float(n["x"]), float(n["y"])) for n in mesh_a["nodes"]}
    quads = [list(e["nodes"]) for e in sorted(mesh_a["elements"], key=lambda e: e["local_uid"])]
    original = {n["local_uid"] for n in mesh_a["nodes"] if n.get("is_original")}

    # the node move
    mover = _Mover(m)
    xy_b, moved, longest = {}, 0, 0.0
    for k in sorted(xy_a):
        q = mover.move(xy_a[k])
        d = math.dist(xy_a[k], q)
        longest = max(longest, d)
        moved += d > MOVE_TOL
        xy_b[k] = q

    # columns the user switched off by uid on A stay switched off on their partners on B
    off = {str(u) for u in p.exclude_column_uids}
    off_b = {str(m["cols_b"][j]["uid"]) for i, (j, _) in m["cols"].items() if str(m["cols_a"][i]["uid"]) in off}

    ms_a, _, _, _ = _measure(xy_a, quads, floor_a, p, original, off, parents=False)
    ms_b, warnings, parents, opened = _measure(xy_b, quads, floor_b, p, original, off_b)
    # no rule may be broken more often than on the source, the shape rules (corner angles, a line through every column) included
    had = broken_profile(ms_a["metrics"], p, True)
    worse = sorted(k for k, n in broken_profile(ms_b["metrics"], p, True).items() if n > had.get(k, 0))
    mapping = {**layout_info, "max_node_move_in": round(longest, 4), "nodes_moved": moved}
    if worse:
        why = [t for t in hard_checks(ms_b["metrics"], p, True)]
        return _rejected(f"the copied mesh breaks a rule on {floor_b['story_label']} more than the source mesh does on "
                         f"{floor_a['story_label']} ({', '.join(worse)}): " + "; ".join(why), mapping)

    elements = []
    for ids_, parent, pe in zip(quads, parents, ms_b["per_element"]):
        elements.append({"local_uid": len(elements) + 1, "nodes": list(ids_), "area": pe["area"],
                         "parent_uid": parent["rec"]["uid"], "section": parent["rec"].get("section"),
                         "min_angle": pe["min_angle"], "aspect": pe["aspect"]})
    return {
        "status": "SUCCEEDED",
        "engine_version": ENGINE_VERSION,
        "rejection_reason": None,
        "params": {"target_size": p.target_size, "snap_tol": p.snap_tol, "wall_snap_tol": p.wall_snap_tol,
                   "min_node_spacing": p.min_node_spacing, "min_keep_fraction": p.min_keep_fraction,
                   "line_edits": p.line_edits, "exclude_sections": p.exclude_sections,
                   "exclude_column_sections": p.exclude_column_sections, "exclude_column_uids": p.exclude_column_uids,
                   "opening_growth": p.opening_growth, "opening_snap": p.opening_snap, "mesh_core_slab": p.mesh_core_slab,
                   "edge_max_side": p.edge_max_side, "min_strip": p.min_strip, "exclude_slab_uids": p.exclude_slab_uids, "edge_tol": p.edge_tol},
        "nodes": ms_b["nodes"],
        "elements": elements,
        "metrics": ms_b["metrics"],
        "validation_warnings": [*slab_notes, *warnings],
        "openings": opened,
        "mapping": mapping,
    }
