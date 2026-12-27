"""
slab.py - which slab is meshed, and where its edge is.

    prepare(floor, params) -> (floor, notes)

The floor that comes back is a copy with two user settings worked in, so every later step sees a plain floor; the input is not changed.

1. LEFT OUT: slab objects of the types in Params.exclude_sections and the single ones in Params.exclude_slab_uids go, and with them the columns, walls and openings that
   stand further from the slab that stays than the edge tolerance. Every column and wall that goes that way is in the notes: nothing is dropped silently.
2. EDGE TOLERANCE (Params.edge_tol, in; owner 12-24: "one distance, both ways"): the hand meshes do not follow every inch of the slab edge. The edge goes straight on past
   a pocket in it that is no deeper than the tolerance, and past a piece of slab that stands out no further (_go_straight): on l04 such pockets, 90 in wide and 55 in deep,
   each took two mesh lines through the whole floor, and the hand mesh has none. Then a straight stretch of the outer
   edge goes in or out to the line of the columns and walls beside it when that is no further than the tolerance, and a step in the edge smaller than that is taken out.
   A column on left-out slab no further than REACH from the slab that stays keeps its node: the edge bends out to it (_reach_out).
   What must stay true (_allowed): no column, wall or beam that stood on the slab is left outside, no opening loses slab around it, nothing goes further from the drawn edge
   than the tolerance, no hole opens or closes, and the joint between two separate slabs stays as wide as drawn. The sides of openings have a setting of their own (opening_snap).
Fixed order by place: the same layout gives the same slab.
"""
from __future__ import annotations

import math

from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

ON = 1.0            # in: a column or wall this close to the slab stands on it; a point this close to a stretch of the edge belongs to it
STRAIGHT = 0.05     # in: a stretch of the edge is level or upright when its ends differ by no more than this
LEAST = 0.05        # in: a smaller move is none
MOST_MOVES = 300
CLEAR = 24.0         # in: an edge never comes closer than this to an opening it was further away from
ON_LINE = 15.0      # deg: the edge goes straight on past a pocket when it turns no more than this at either side of it
CORNER = 30.0       # deg: a pocket has a corner that turns at least this much; a rounded edge has none and stays as drawn
REACH = 24.0        # in: the slab goes out this far to a column that stands on left-out slab (owner 12-24, as in the hand meshes: 12 in on p01, 21 in on l03; the next one is 168 in off)
JOINT = 60.0        # in: the slab may go out to a column beside another slab when so much stays open between the two; closer than this it is a joint and stays as wide as drawn
POCKET_POINTS = 6   # points of the edge that may lie in one pocket


def _verts(sh):
    return sh.get("vertices") or sh.get("corners") or ()


def _poly(sh, pts):
    xy = [pts[u] for u in _verts(sh) if u in pts]
    return Polygon(xy).buffer(0) if len(xy) >= 3 else Polygon()


def _points(floor):
    return {q["uid"]: (float(q["x"]), float(q["y"])) for q in floor["points"]}


def _line(g):
    return LineString([(g["x1"], g["y1"]), (g["x2"], g["y2"])])


def prepare(floor, p):
    if floor.get("prepared"):
        return floor, []
    notes, doubtful, full = [], set(), floor
    sections, uids = set(p.exclude_sections), {str(u) for u in p.exclude_slab_uids}
    if any(sh.get("section") in sections or str(sh["uid"]) in uids for sh in floor["shells"]):
        near = max(ON, float(p.edge_tol or 0.0))
        floor, doubtful = _leave_out(floor, sections, uids, near, max(near, REACH) if p.edge_tol else near, notes)
    if p.edge_tol and floor["shells"]:
        pts = _points(floor)
        drawn = unary_union([_poly(sh, pts) for sh in floor["shells"]])
        ok = _allowed(floor, p, drawn, float(p.edge_tol))          # every step against the slab as drawn
        floor = _go_straight(floor, p, float(p.edge_tol), notes, ok)
        floor = _move_edges(floor, p, float(p.edge_tol), notes, ok)
        if doubtful:
            floor = _reach_out(floor, p, full, drawn, doubtful, notes, _allowed(floor, p, drawn, float(p.edge_tol), REACH))
    if doubtful:
        floor = _not_reached(floor, doubtful, notes)
    return ({**floor, "prepared": True} if notes else floor), notes


def prepared(floor, p, build):
    """The result of build(floor, p) for the prepared floor, with the notes on it; None when there is nothing to prepare."""
    if floor.get("prepared") or not (p.exclude_sections or p.exclude_slab_uids or p.edge_tol):
        return None
    ready, notes = prepare(floor, p)
    if not ready["shells"]:
        from .engine import _rejected
        return _rejected("every slab object of this floor is left out")
    r = build({**ready, "prepared": True}, p)
    if notes:
        r = {**r, "validation_warnings": [*notes, *(r.get("validation_warnings") or [])]}
        if "target" in r:          # the first ones are about the input: they stay when slabs are joined
            r["target"] = {**r["target"], "warnings": r["target"]["warnings"] + len(notes)}
    return r


# ------------------------------------------------------------------ slab that is left out
def _leave_out(floor, sections, uids, near, near_column, notes):
    """(the floor without the slab that goes, the columns and walls that stand on that slab but no further than near (a column: near_column) from the slab that stays: {("COLUMN" or kind, uid)}).
    The edge may still go out to those; _not_reached looks at them again."""
    pts = _points(floor)
    keep, gone = [], []
    for sh in floor["shells"]:
        (gone if sh.get("section") in sections or str(sh["uid"]) in uids else keep).append(sh)
    stays, goes = (unary_union([_poly(sh, pts) for sh in part]) for part in (keep, gone))
    kinds = {}
    for sh in gone:
        n, a = kinds.get(str(sh.get("section")), (0, 0.0))
        kinds[str(sh.get("section"))] = n + 1, a + _poly(sh, pts).area
    for name, (n, a) in sorted(kinds.items()):
        notes.append({"kind": "SHELL", "uid": name, "reason": f"{n} slab object(s) of type {name}, {a / 144:,.0f} sq ft, left out of the mesh as set"})
    doubtful = set()

    def off(kind, uid, g):          # on slab that goes, and further from the slab that stays than its edge may move
        d = stays.distance(g)
        if d <= ON or goes.distance(g) > ON:
            return False
        far = d > (near_column if kind == "COLUMN" else near)
        if not far:
            doubtful.add((kind, str(uid)))
        return far
    cols = [c for c in floor.get("plan_columns", []) if not off("COLUMN", c["uid"], Point(c["x"], c["y"])) or _gone("COLUMN", c, notes)]
    segs = [g for g in floor.get("plan_segments", []) if not off(g["kind"], g["uid"], _line(g)) or _gone(g["kind"], g, notes)]
    ops = [o for o in floor.get("openings") or [] if len(o["vertices"]) < 3 or Polygon(o["vertices"]).buffer(0).intersection(stays).area > 1.0]
    n = len(floor.get("openings") or []) - len(ops)
    if n:
        notes.append({"kind": "SHELL", "uid": "openings", "reason": f"{n} ticked opening(s) lie on slab that is left out"})
    return {**floor, "shells": keep, "plan_columns": cols, "plan_segments": segs, "openings": ops}, doubtful


def _gone(kind, g, notes, close=False):
    """The note for a column, wall or beam that goes with the slab it stands on (close: the edge could have gone out to it and did not). Returns False."""
    why = "stands on slab that is left out" + (", close to the slab that stays, but the mesh edge did not reach it" if close else "")
    if kind == "COLUMN":
        notes.append({"kind": kind, "uid": g["uid"], "x": g["x"], "y": g["y"], "reason": why + ": no node for it"})
    else:
        notes.append({"kind": kind, "uid": g["uid"], "x": (g["x1"] + g["x2"]) / 2, "y": (g["y1"] + g["y2"]) / 2, "reason": why + ": no mesh line for it"})
    return False


def _not_reached(floor, doubtful, notes):
    """The edges have settled: a column or wall on left-out slab that none of them went out to goes too, with its note."""
    pts = _points(floor)
    room = unary_union([_poly(sh, pts) for sh in floor["shells"]]).buffer(ON)
    cols = [c for c in floor["plan_columns"] if ("COLUMN", str(c["uid"])) not in doubtful or room.covers(Point(c["x"], c["y"])) or _gone("COLUMN", c, notes, True)]
    segs = [g for g in floor["plan_segments"] if (g["kind"], str(g["uid"])) not in doubtful or room.intersects(_line(g)) or _gone(g["kind"], g, notes, True)]
    return {**floor, "plan_columns": cols, "plan_segments": segs}


def partners(floor_a, floor_b, uids, tol=3.0):
    """The slab parts of floor B that stand where these parts of floor A stand (names differ from level to level, places do not), and the names in uids that floor A does
    not have: they are floor B's own."""
    if not uids:
        return []
    (pa, pb), uids = (_points(f) for f in (floor_a, floor_b)), [str(u) for u in uids]

    def corners(sh, pts):
        return [pts[u] for u in _verts(sh) if u in pts]

    def same(a, b):
        return bool(a and b) and all(min(math.dist(q, r) for r in b) <= tol for q in a) and all(min(math.dist(q, r) for r in a) <= tol for q in b)
    mine = [corners(sh, pa) for sh in floor_a["shells"] if str(sh["uid"]) in uids]
    have = {str(sh["uid"]) for sh in floor_a["shells"]}
    return sorted({str(sh["uid"]) for sh in floor_b["shells"] if any(same(m, corners(sh, pb)) for m in mine)} | {u for u in uids if u not in have})


# ------------------------------------------------------------------ the edge tolerance
def _turn(a, b, c):
    t = math.degrees(math.atan2(c[1] - b[1], c[0] - b[0]) - math.atan2(b[1] - a[1], b[0] - a[0]))
    return abs((t + 180.0) % 360.0 - 180.0)


def _joined(drawn, now, wide=math.inf):
    """Do two separate slabs stand closer together than drawn (or are they one)? The joint between them stays open: on l01 and l02 a stretch that went out to a column line
    closed a joint of 3 and 10 in, and the mesh ran on over it. Slabs that still stand wide or more apart have no joint between them."""
    a, b = (list(getattr(g, "geoms", [g])) for g in (drawn, now))
    if len(a) != len(b):
        return True
    if len(a) == 1:
        return False
    was = [max(range(len(a)), key=lambda k: (a[k].intersection(g).area, -k)) for g in b]
    return any(b[i].distance(b[j]) < min(a[was[i]].distance(a[was[j]]) - STRAIGHT, wide) for i in range(len(b)) for j in range(i))


def _allowed(floor, p, drawn, tol, out=0.0):
    """Returns ok(slab before, slab after) for a change of the edge. out: so far it may go outward when that is more than tol."""
    ex, near = {str(u) for u in p.exclude_column_uids}, drawn.buffer(ON)
    cols = [Point(float(c["x"]), float(c["y"])) for c in floor.get("plan_columns", []) if c.get("section") not in p.exclude_column_sections and str(c["uid"]) not in ex]
    held = [g for g in cols + [_line(s) for s in floor.get("plan_segments", [])] if near.covers(g)]
    ops = [q for q in (Polygon(o["vertices"]).buffer(0) for o in floor.get("openings") or [] if len(o["vertices"]) >= 3) if q.intersects(drawn)]
    ops += [q for g in getattr(drawn, "geoms", [drawn]) for q in map(Polygon, g.interiors) if q.area > 144.0]          # and the holes left between the slab objects
    reach = drawn.buffer(max(tol, out) + ON, join_style=2)

    def parts(g):
        return list(getattr(g, "geoms", [g]))

    def edge(g):
        return unary_union([k.exterior for k in parts(g)])

    def ok(was, now):
        if now.is_empty or _joined(drawn, now, JOINT if out else math.inf) or sum(len(k.interiors) for k in parts(now)) != sum(len(k.interiors) for k in parts(was)):
            return False
        if now.difference(reach).area > 1.0:
            return False
        if (not out or was.difference(now).area > 1.0) and drawn.difference(now.buffer(tol + ON, join_style=2)).area > 1.0:          # a reach that takes no slab away stops no shorter than the edge did
            return False
        room = now.buffer(ON)
        if not all(room.covers(g) for g in held):
            return False
        for q in ops:
            if now.intersection(q).area < was.intersection(q).area - 1.0:
                return False
            d0, d1 = q.distance(edge(was)), q.distance(edge(now))
            if d1 > ON if d0 <= ON else d1 < min(d0, CLEAR) - STRAIGHT:          # an opening at the edge stays at the edge; no thin strip beside one
                return False
        return True
    return ok


def _pockets(slab, tol):
    """The places where the outer edge leaves its line and comes back to it no further than tol away: [(points in it, depth, first point, the points, last point)], the smallest first."""
    out = []
    for g in getattr(slab, "geoms", [slab]):
        r = [tuple(q) for q in (g.exterior.coords if g.exterior.is_ccw else g.exterior.coords[::-1])[:-1]]
        n = len(r)
        for i in range(n):
            for m in range(2, min(POCKET_POINTS + 1, n - 3) + 1):
                a, d, inner = r[i], r[(i + m) % n], [r[(i + k) % n] for k in range(1, m)]
                L = math.dist(a, d)
                if L <= ON or _turn(r[i - 1], a, d) > ON_LINE or _turn(a, d, r[(i + m + 1) % n]) > ON_LINE:
                    continue
                ux, uy = (d[0] - a[0]) / L, (d[1] - a[1]) / L
                off = max(abs((q[0] - a[0]) * uy - (q[1] - a[1]) * ux) for q in inner)
                along = [(q[0] - a[0]) * ux + (q[1] - a[1]) * uy for q in inner]
                chain = [a, *inner, d]
                if LEAST < off <= tol and min(along) >= -tol and max(along) <= L + tol and max(_turn(*chain[k - 1:k + 2]) for k in range(1, m)) >= CORNER:
                    out.append((m - 1, round(off, 3), a, inner, d))
    return sorted(out)


def _go_straight(floor, p, tol, notes, ok):
    pts, shells, refused = _points(floor), list(floor["shells"]), set()
    slab = unary_union([_poly(sh, pts) for sh in shells])
    while True:
        for _, off, a, inner, d in _pockets(slab, tol):
            key = (a, d, len(inner))
            if key in refused:
                continue
            refused.add(key)
            there = [[u for u in _verts(sh) if u in pts and any(math.dist(pts[u], q) <= LEAST for q in inner)] for sh in shells]
            mine = [k for k, us in enumerate(there) if us]
            if len(mine) != 1 or len(there[mine[0]]) < len(inner):          # more than one slab object at the pocket: it stays as drawn
                continue
            k, name = mine[0], "vertices" if shells[mine[0]].get("vertices") else "corners"
            new = {**shells[k], name: [u for u in _verts(shells[k]) if u not in there[k]]}
            if len(new[name]) < 3:
                continue
            others = unary_union([_poly(sh, pts) for i, sh in enumerate(shells) if i != k])
            whole, change = unary_union([_poly(new, pts), others]), Polygon([a, *inner, d]).buffer(0).area
            if not ok(slab, whole) or whole.symmetric_difference(slab).area > 1.05 * change + 1.0:
                continue
            if _poly(new, pts).intersection(others).area > _poly(shells[k], pts).intersection(others).area + 1.0:
                continue
            more = whole.area > slab.area
            shells[k], slab = new, whole
            notes.append({"kind": "SLAB", "uid": f"edge at {(a[0] + d[0]) / 2:.0f}, {(a[1] + d[1]) / 2:.0f}", "x": round((a[0] + d[0]) / 2, 1), "y": round((a[1] + d[1]) / 2, 1),
                          "reason": f"the mesh edge goes straight on past {'a pocket in the slab' if more else 'a piece of slab that stands out'}, {math.dist(a, d):.0f} in long and "
                                    f"{off:.0f} in {'deep' if more else 'wide'} (edge tolerance {tol:g} in)"})
            break
        else:
            return {**floor, "shells": shells}


def _reach_out(floor, p, full, drawn, doubtful, notes, ok):
    """The slab goes out to every column of doubtful that no edge reached and that stands no further than REACH from the drawn slab, the nearest one first. full = the floor
    before anything was left out. Two ways, the first one that does the slab no harm (ok; no wedge between two slab objects; no opening covered):

        a slab corner drawn that near goes to the column, as long as the mesh edge stops no more than the edge tolerance short of the drawn slab
        the side beside it bends out to it, between the ends of the stretch where no other slab object lies along it

    All corners and sides that near are weighed, so neither the way the slab was drawn nor a mirror decides. A column closer than REACH to one that has its node is left: two nodes
    that near leave strips no element fits in. One that cannot be reached stays outside, and _not_reached names it."""
    pts, points, shells, first = _points(floor), list(floor["points"]), list(floor["shells"]), _points(full)
    ex, kept, cols = {str(u) for u in p.exclude_column_uids}, [], []
    for c in floor["plan_columns"]:
        if c.get("section") not in p.exclude_column_sections and str(c["uid"]) not in ex:
            (cols if ("COLUMN", str(c["uid"])) in doubtful else kept).append((float(c["x"]), float(c["y"]), str(c["uid"])))
    ops = [Polygon(o["vertices"]).buffer(0) for o in full.get("openings") or [] if len(o["vertices"]) >= 3]
    was = [_poly(sh, pts) for sh in shells]
    slab, reached, nodes = unary_union(was), 0, []          # nodes: the places of doubtful columns that stand on the slab by now
    near = REACH + 1.4143 * float(p.edge_tol) + LEAST          # the edges may have gone in by the tolerance before, both of them at a corner

    def joints(shapes, whole):
        """The length along which slab objects touch each other: it gets shorter when a wedge opens between two of them."""
        return (sum(q.length for q in shapes) - whole.length) / 2.0

    def ways(at):
        """[(points, slab objects, numbers of the ones that change, 0 for a corner, 1 for a side that faces the column, 2 for one that ends before it)]"""
        for q in sorted({pts[u] for sh in shells for u in _verts(sh) if u in pts and u in first and math.dist(first[u], at) <= REACH + LEAST}):
            there = {u for u in pts if math.dist(pts[u], q) <= LEAST}
            yield {**pts, **{u: at for u in there}}, shells, {k for k, sh in enumerate(shells) if there & set(_verts(sh))}, 0
        new, corners = f"edge {at[0]:.1f} {at[1]:.1f}", sorted({(pts[u], str(u), u) for sh in shells for u in _verts(sh) if u in pts}, key=lambda c: c[:2])
        for k, sh in enumerate(shells):
            vs = [u for u in _verts(sh) if u in pts]
            for i, (a, b) in enumerate(zip(vs, vs[1:] + vs[:1])):
                side, L = LineString([pts[a], pts[b]]), math.dist(pts[a], pts[b])
                if L <= LEAST or side.distance(Point(at)) > near:
                    continue
                here, on = side.project(Point(at)), {}
                for q, _, u in corners:          # the other slab objects have a corner there: the joint with one of them may end at it
                    t = side.project(Point(q))
                    if u not in vs and LEAST < t < L - LEAST and side.distance(Point(q)) <= LEAST:
                        on.setdefault(round(t, 2), u)
                before, after = [t for t in on if t <= here], [t for t in on if t > here]
                mid = [*([on[max(before)]] if before else []), new, *([on[min(after)]] if after else [])]
                name = "vertices" if sh.get("vertices") else "corners"
                yield {**pts, new: at}, [{**g, name: vs[:i + 1] + mid + vs[i + 1:]} if j == k else g for j, g in enumerate(shells)], {k}, 1 if LEAST < here < L - LEAST else 2

    for x, y, uid in sorted(cols, key=lambda c: (round(slab.distance(Point(c[:2])), 3), c)):
        at = (x, y)
        if slab.distance(Point(at)) <= ON:
            kept.append((x, y, uid))
            nodes.append(at)
            continue
        if drawn.distance(Point(at)) > REACH + LEAST or any(math.dist(at, c[:2]) < REACH for c in kept):
            continue
        good = []
        for P, els, changed, kind in ways(at):
            rings = [[P[u] for u in _verts(els[k]) if u in P] for k in sorted(changed)]
            if any(len(r) < 3 or not Polygon(r).is_valid for r in rings):
                continue
            now = [_poly(sh, P) if k in changed else was[k] for k, sh in enumerate(els)]
            whole = unary_union(now)
            if any(n.area <= 1.0 < w.area for n, w in zip(now, was)) or sum(n.area for n in now) - whole.area > sum(w.area for w in was) - slab.area + 1.0:
                continue
            if joints(now, whole) < joints(was, slab) - ON or not ok(slab, whole) or any(whole.distance(Point(q)) > ON for q in [at, *nodes]):
                continue
            more = whole.difference(slab)
            if any(more.intersection(o).area > 1.0 for o in ops):
                continue
            place = round(more.centroid.x, 1), round(more.centroid.y, 1)          # at a tie the place decides, not the order of the input
            good.append(((kind, round(slab.difference(whole).area, 1), round(more.area, 1), place), len(good), P, els, now, whole))
        if good:
            _, _, pts, shells, was, slab = min(good, key=lambda g: g[:2])
            reached += 1
            nodes.append(at)
            kept.append((x, y, uid))
            notes.append({"kind": "SLAB", "uid": f"edge at {x:.0f}, {y:.0f}", "x": round(x, 1), "y": round(y, 1),
                          "reason": f"the slab edge goes {drawn.distance(Point(at)):.1f} in out to column {uid}, which stands on slab that is left out"})
    if not reached:
        return floor
    have = {q["uid"] for q in points}
    points = [{**q, "x": pts[q["uid"]][0], "y": pts[q["uid"]][1]} for q in points] + [{"uid": u, "x": q[0], "y": q[1]} for u, q in pts.items() if u not in have]
    return {**floor, "points": points, "shells": shells}


def _stretches(slab):
    """The level and upright stretches of the outer edge: [(axis, coordinate, from, to, outward)], by place. axis 0 = upright (an x), 1 = level (a y)."""
    out = []
    for g in getattr(slab, "geoms", [slab]):
        ring = [tuple(q) for q in (g.exterior.coords if g.exterior.is_ccw else g.exterior.coords[::-1])[:-1]]          # the slab is on the left
        n, runs = len(ring), []
        for i in range(n):
            a, b = ring[i], ring[(i + 1) % n]
            ax = 0 if abs(a[0] - b[0]) <= STRAIGHT else 1 if abs(a[1] - b[1]) <= STRAIGHT else None
            runs.append([ax, a, b])
        start = next((i for i in range(n) if runs[i][0] is None or runs[i][0] != runs[i - 1][0]), 0)
        runs, merged = runs[start:] + runs[:start], []
        for ax, a, b in runs:
            if ax is not None and merged and merged[-1][0] == ax and abs(merged[-1][1][ax] - b[ax]) <= STRAIGHT:
                merged[-1][2] = b
            else:
                merged.append([ax, a, b])
        for ax, a, b in merged:
            if ax is None:
                continue
            up = b[1 - ax] > a[1 - ax]
            out.append((ax, (a[ax] + b[ax]) / 2, *sorted((a[1 - ax], b[1 - ax])), 1 if up == (ax == 0) else -1))
    return sorted(out)


def _move_edges(floor, p, tol, notes, ok):
    pts = _points(floor)
    drawn = dict(pts)
    used = sorted({u for sh in floor["shells"] for u in _verts(sh) if u in pts}, key=lambda u: (pts[u], str(u)))
    ex = {str(u) for u in p.exclude_column_uids}
    cols = [(float(c["x"]), float(c["y"])) for c in floor.get("plan_columns", []) if c.get("section") not in p.exclude_column_sections and str(c["uid"]) not in ex]
    walls = [((float(g["x1"]), float(g["y1"])), (float(g["x2"]), float(g["y2"]))) for g in floor.get("plan_segments", [])]
    slab = unary_union([_poly(sh, pts) for sh in floor["shells"]])
    refused, moved = set(), []

    def targets(ax, c, lo, hi):
        """How far away from the stretch, outward counted plus, the columns and wall ends beside it stand."""
        for q in cols + [e for w in walls for e in w]:
            if lo - ON <= q[1 - ax] <= hi + ON:
                yield q[ax] - c
        for a, b in walls:          # a wall along the edge that is longer than the stretch
            if abs(a[ax] - b[ax]) <= STRAIGHT and min(a[1 - ax], b[1 - ax]) <= hi and max(a[1 - ax], b[1 - ax]) >= lo:
                yield a[ax] - c

    def wanted(ax, c, lo, hi, out, sides):
        beside = [d * out for d in targets(ax, c, lo, hi) if abs(d) <= tol]
        if beside:
            return max(beside) * out          # the outermost one: none of the others is left outside
        steps = [s for s in sides if s[0] == ax and s[4] == out and s[1] != c and abs(s[1] - c) <= tol and (abs(s[2] - hi) <= STRAIGHT or abs(s[3] - lo) <= STRAIGHT)
                 and s[3] - s[2] >= hi - lo]          # the shorter stretch goes to the line of the longer one beside it
        return min(steps, key=lambda s: (abs(s[1] - c), s))[1] - c if steps else 0.0

    def tried(ax, c, lo, hi, d):
        """The points with this stretch moved by d, or None when the slab does not allow it."""
        a, b = sorted((c, c + d))
        new = dict(pts)
        for u in used:
            q = pts[u]
            if a - STRAIGHT <= q[ax] <= b + STRAIGHT and lo - STRAIGHT <= q[1 - ax] <= hi + STRAIGHT:
                new[u] = (c + d, q[1]) if ax == 0 else (q[0], c + d)
                if abs(new[u][ax] - drawn[u][ax]) > tol + STRAIGHT:
                    return None
        shapes, was = ([_poly(sh, q) for sh in floor["shells"]] for q in (new, pts))
        whole = unary_union(shapes)
        if any(s.area <= 1.0 < w.area for s, w in zip(shapes, was)):          # a slab object squeezed to nothing
            return None
        if sum(s.area for s in shapes) - whole.area > sum(w.area for w in was) - slab.area + 1.0:          # one slab object over the next
            return None
        strip = box(a, lo, b, hi) if ax == 0 else box(lo, a, hi, b)
        edge = unary_union([g.exterior for g in getattr(slab, "geoms", [slab])]).buffer(ON)          # a drawn side that leans a little ends a hair further along: no fault
        if whole.symmetric_difference(slab).difference(strip.buffer(2 * STRAIGHT, join_style=2)).difference(edge).area > 1.0:          # a side beside it leans now: a wedge between two slab objects
            return None
        return (new, whole) if ok(slab, whole) else None

    while len(moved) < MOST_MOVES:          # the smallest move first, so a mirrored floor gets the same edges
        sides, plans = _stretches(slab), []
        for s in sides:
            d = wanted(*s, sides) if s not in refused else 0.0
            if abs(d) > LEAST:
                plans.append((round(abs(d), 3), s, d))
        for _, s, d in sorted(plans):
            got = tried(*s[:4], d)
            if got is None:
                refused.add(s)
                continue
            pts, slab = got
            ax, c, lo, hi, out = s
            mid = (c + d, (lo + hi) / 2) if ax == 0 else ((lo + hi) / 2, c + d)
            moved.append((abs(d), {"kind": "SLAB", "uid": f"edge {'x' if ax == 0 else 'y'} = {c:.0f}", "x": round(mid[0], 1), "y": round(mid[1], 1),
                                   "reason": f"{hi - lo:.0f} in of slab edge moved {abs(d):.1f} in {'out' if d * out > 0 else 'in'} to a column or wall line or the edge beside it (edge tolerance {tol:g} in)"}))
            break
        else:
            break
    if not moved:
        return floor
    notes += [n for _, n in moved]
    return {**floor, "points": [{**q, "x": pts[q["uid"]][0], "y": pts[q["uid"]][1]} for q in floor["points"]]}
