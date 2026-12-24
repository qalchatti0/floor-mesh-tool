"""
openings.py - the slab with its openings cut out.

An ETABS opening is an area object of its own; the slab objects are drawn solid under it. floor["openings"] (optional) = [{"uid", "vertices":
[[x, y], ...]}] lists the ones to cut. They become plain holes of the slab, exactly like a hole drawn between slab objects, so every rule for
holes applies: no element over them, their corners stay corners.

    slab_domain(polys, floor, p, cols, segs) -> (slab with its holes, report of the sides that opening_snap moved)

opening_snap (in, user setting, 0 = off): a straight side of a hole moves OUTWARD to the nearest column, wall or beam line within this distance,
the way the hand meshes draw them. The hole gets larger, never smaller, and never covers a column, a wall or a beam. No column or wall moves.
"""
from __future__ import annotations

from shapely.geometry import Polygon, box
from shapely.ops import unary_union


SQUARE = 0.65         # with opening_snap on, an outline that fills this share of its rectangle is drawn as the rectangle

TRUE = 2.0            # in: corners of an opening this close to one line stand on it (sides drawn a little off square, 1 in jogs)


def _true(xy):
    """The outline with its almost aligned corners on one line, the outer one, so the opening never gets smaller."""
    out = [list(q) for q in xy]
    for k in (0, 1):
        mid = (min(q[k] for q in xy) + max(q[k] for q in xy)) / 2
        order, group = sorted(range(len(xy)), key=lambda i: (xy[i][k], i)), []
        for i in order + [None]:
            if i is not None and (not group or xy[i][k] - xy[group[0]][k] <= TRUE):
                group.append(i)
                continue
            vals = [xy[j][k] for j in group]
            at = min(vals) if sum(vals) / len(vals) < mid else max(vals)
            for j in group:
                out[j][k] = at
            group = [i]
    return [tuple(q) for q in out]


def outlines(floor) -> list:
    """[(uid, outline, how far a corner went in in)] in the order of where they are. The outline is the drawn one with its almost straight sides put straight; it
    stays as drawn where that would not contain the drawn one. An outline that touches itself gives one entry per part."""
    out = []
    for o in sorted(floor.get("openings") or [], key=lambda r: (sorted((float(q[0]), float(q[1])) for q in r["vertices"]), str(r["uid"]))):
        xy = [(float(q[0]), float(q[1])) for q in o["vertices"]]
        if len(xy) < 3:
            continue
        drawn, true = Polygon(xy), Polygon(_true(xy))
        moved = max(abs(a[k] - b[k]) for a, b in zip(xy, _true(xy)) for k in (0, 1))
        if not (drawn.is_valid and true.is_valid and true.buffer(0.01).contains(drawn)):
            true, moved = drawn if drawn.is_valid else drawn.buffer(0), 0.0
        out += [(str(o["uid"]), g, moved) for g in getattr(true, "geoms", [true]) if g.geom_type == "Polygon" and g.area > 0]
    return out


def opening_polys(floor) -> list:
    return [g for _, g, _ in outlines(floor)]


def _targets(sd, cols, segs):
    """Coordinates a side may move to: columns beside it, and walls / beams along it."""
    vert = sd["axis"] == "V"
    out = []
    for c in cols:
        across, along = (c["x"], c["y"]) if vert else (c["y"], c["x"])
        out.append((across, along, along))
    for g in segs:
        (c1, a1), (c2, a2) = ((g["x1"], g["y1"]), (g["x2"], g["y2"])) if vert else ((g["y1"], g["x1"]), (g["y2"], g["x2"]))
        if abs(c1 - c2) <= 0.05:
            out.append((c1, min(a1, a2), max(a1, a2)))
    return out


def snap_out(poly, reach, cols, segs):
    """Every bare side of one opening goes out to the nearest column / wall / beam line within reach. Returns (opening, the moves in in). A side stays as
    drawn when another column would stand close behind its new place: the mesh line of that column runs there, and the wedge in between has no element."""
    from .engine import NODE_TOL, _clear_of_features, _grown_polygon, find_openings
    clear = lambda q: _clear_of_features(q.difference(poly), q.buffer(-1.0), cols, segs)
    square = box(*poly.bounds)
    start = square if poly.area >= SQUARE * square.area and clear(square) else poly          # a small step in the outline is not worth two mesh lines
    hole = find_openings(box(*start.buffer(100.0).bounds).difference(start), segs, 1.0)
    if len(hole) != 1:
        return poly, []
    h, grow, wedge = hole[0], {}, {}
    for sd in h["sides"]:
        if sd["lined"]:
            continue
        best = None
        for c, lo, hi in _targets(sd, cols, segs):
            d = (c - sd["c"]) * sd["sign"]
            if NODE_TOL < d <= reach and hi >= sd["lo"] - reach and lo <= sd["hi"] + reach and (best is None or d < best):
                best = d
        if best is not None:
            grow[sd["k"]] = best
            beside = [(c["x"], c["y"]) if sd["axis"] == "V" else (c["y"], c["x"]) for c in cols]
            wedge[sd["k"]] = any(NODE_TOL < (across - sd["c"]) * sd["sign"] - best <= reach for across, along in beside if sd["lo"] <= along <= sd["hi"])
    while grow:
        q = _grown_polygon(h, grow)
        ok = q.is_valid and q.buffer(0.01).contains(start) and clear(q)
        if ok and not any(wedge[k] for k in grow):
            return q, [round(v, 1) for _, v in sorted(grow.items())]
        grow.pop(max((k for k in grow if wedge[k] or not ok), key=lambda k: (grow[k], k)))          # the longest move first
    return start, [0.0] if start is not poly and start.area > poly.area + 1.0 else []


def pieces(polys, floor, p=None, cols=(), segs=(), holes=True):
    """(solid slab, the openings to take out of it one by one, report of what opening_snap changed). An opening marked as_is keeps its outline (engine.slab_parts
    hands every slab the outlines of the whole floor). holes=False: the holes between slab objects are left out."""
    solid = unary_union(polys)
    reach = float(getattr(p, "opening_snap", 0.0) or 0.0)
    drawn = outlines(floor)
    ops = [g for _, g, _ in drawn]
    report = [{"at": [round(v, 1) for v in g.bounds], "moved_in": [], "straight": round(m, 1)} for _, g, m in drawn if m > 0.25]
    if reach > 0:
        done = {str(o["uid"]) for o in floor.get("openings") or [] if o.get("as_is")}
        still = [uid in done for uid, _, _ in drawn]
        if holes:
            ops += [Polygon(r) for g in getattr(solid, "geoms", [solid]) for r in g.interiors if Polygon(r).area >= 144.0]
        out = []
        for i, q in enumerate(ops):
            new, moved = (q, []) if i < len(still) and still[i] else snap_out(q, reach, cols, segs)
            out.append(new)
            if moved:
                report.append({"at": [round(v, 1) for v in q.bounds], "moved_in": moved})
        ops = out
    return solid, ops, report


def slab_domain(polys, floor, p=None, cols=(), segs=()):
    solid, ops, report = pieces(polys, floor, p, cols, segs)
    cut = solid.difference(unary_union(ops)) if ops else solid
    return (cut if cut.area > 0 else solid), report
