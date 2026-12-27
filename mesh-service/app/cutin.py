"""
cutin.py - openings are cut into the finished mesh of the solid slab.

A hand mesh is laid out on the columns and walls first, one element per bay, and an opening is drawn into it. Meshed the other way round every side of
every opening is a grid line of its own from one end of the floor to the other, and the columns are matched to those lines. Here:

    1. the slab is meshed without the openings (engine.py, tune.py);
    2. side by side, every opening gets a mesh line on its sides: a line of free nodes close by moves onto the side (MOVE), else the row of elements
       there is split along it, up to the mesh edge both ways;
    3. the elements inside the openings go;
    4. the line steps (post.py) end the new lines at the opening again: nothing beyond it needs them.

All openings are cut before any line is ended, so a line that two of them need is one line from the start. The best mesh without the openings is not always the
best one with them, and which sides are cut first matters too: tune.py cuts the openings into several meshes and picks afterwards.

Rule M0: no node on a column, a wall end or a slab corner moves; a node on a wall only slides along it.
"""
from __future__ import annotations

import math

from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

from .crossturn import _across, _half, _Net
from .lineturn import _key, hard_ends, on_lines
from .tune import ask

MOVE = 60.0          # in: a mesh line this close to a side of the opening moves onto it
FAR = 250.0          # in: the same where the side crosses that line, so that the row beside it cannot be split along the side
BEYOND = 300.0      # in: how far past the corners of the opening a new line stays exactly on the line of its side
ROUNDS = 3           # times the line steps go round
BESIDE = 15.0        # in: a mesh edge this far off the corner of an opening takes a new node at the corner
LANES = 10           # lanes tried per round (the whole floor gets its full share afterwards)
CORNER = 45.0        # in: how far a free node may go to stand on a corner of the opening
OFF = 0.04           # a side drawn this much off square (rise over run) still gets one straight mesh line
LEAST = 6.0          # in: a side closer than this to the next mesh line is not a line of its own (the smallest node spacing)
SMALLEST = 144.0     # sq in: smaller openings stay solid (the engine's size for a real opening), with a warning
ON = 1.0             # in: a line this close is on the side


def _sides(poly):
    """The axis-aligned sides of an opening: [(axis, coordinate, from, to)], the upright ones first."""
    from .engine import _clean_ring
    out = []
    for ring in [poly.exterior, *poly.interiors]:
        cs = _clean_ring(list(ring.coords)[:-1])
        for a, b in zip(cs, cs[1:] + cs[:1]):
            for k in (0, 1):
                if abs(a[k] - b[k]) <= max(ON, OFF * abs(a[1 - k] - b[1 - k])) and abs(a[1 - k] - b[1 - k]) > 6.0:
                    out.append((k, (a[k] + b[k]) / 2, min(a[1 - k], b[1 - k]), max(a[1 - k], b[1 - k])))
    return sorted(set(out))


def _path_near(xy, net, k, c, lo, hi, reach):
    """The mesh line that runs along the side (coordinate k = c, from lo to hi) within reach: its nodes, or None. The one that is nearest."""
    o, mid, best = 1 - k, (lo + hi) / 2, None
    for a, b in sorted(net.own):
        if xy[a][o] > xy[b][o]:
            a, b = b, a
        if not (xy[a][o] <= mid < xy[b][o]) or abs(xy[a][o] - xy[b][o]) < abs(xy[a][k] - xy[b][k]):
            continue
        f = (mid - xy[a][o]) / (xy[b][o] - xy[a][o])
        if abs(xy[a][k] + f * (xy[b][k] - xy[a][k]) - c) > reach:
            continue
        path = [a, b]
        for head, stop in ((True, lo), (False, hi)):
            while True:
                u, v = (path[1], path[0]) if head else (path[-2], path[-1])
                if (xy[v][o] <= stop + ON) if head else (xy[v][o] >= stop - ON):
                    break
                n = net.ahead(u, v)
                if n is None:                      # along the mesh edge the line goes on where the edge does
                    n = next((w for w in sorted(net.nb[v]) if w != u and abs(xy[w][k] - xy[v][k]) <= ON and (xy[w][o] < xy[v][o]) == head), None)
                if n is None or n in path:
                    path = None
                    break
                path.insert(0, n) if head else path.append(n)
            if path is None:
                break
        if path is None:
            continue
        off = max(abs(xy[u][k] - c) for u in path)
        if off <= reach and (best is None or (off, path) < best):
            best = (off, path)
    return best


def _fold(xy, quads, nodes):
    for q in quads:
        if nodes & set(q):
            P = Polygon([xy[u] for u in q])
            x = [xy[u] for u in q]
            t = [(x[i][0] - x[i - 1][0]) * (x[(i + 1) % 4][1] - x[i][1]) - (x[i][1] - x[i - 1][1]) * (x[(i + 1) % 4][0] - x[i][0]) for i in range(4)]
            if not P.is_valid or P.area < 100.0 or not (all(v > 0 for v in t) or all(v < 0 for v in t)):
                return True
    return False


def _split(xy, quads, net, k, c, lo, hi, edge, strict=True):
    """Split the row of elements that edge crosses along the line k = c. Off the opening the new line keeps its share of the row. (xy, quads) or None."""
    o = 1 - k
    at, cells, missed = {}, {}, []

    def share(e, was):
        a, b = e
        span = xy[b][k] - xy[a][k]
        x = (xy[a][o] + xy[b][o]) / 2
        if abs(span) > 1e-6 and lo - BEYOND <= x <= hi + BEYOND:          # and at the next line past each corner, so that the corner itself is exact
            f = (c - xy[a][k]) / span
            if 0.0 < f < 1.0 and min(f, 1.0 - f) * abs(span) >= LEAST:
                return f, a
            if lo - ON <= x <= hi + ON:
                missed.append(e)
                return min(0.94, max(0.06, f)), a
        return was
    a, b = edge
    at[edge] = share(edge, (0.5, a))
    todo = [edge]
    while todo:
        e = todo.pop(0)
        f, first = at[e]
        for i in net.own[e]:
            q = quads[i]
            second = e[1] if e[0] == first else e[0]
            a2, b2 = _across(q, first, second)
            e2 = _key(a2, b2)
            if i in cells:
                if {e, e2} != cells[i]:
                    return None                    # the row crosses itself
                continue
            cells[i] = {e, e2}
            if e2 not in at:
                got = share((a2, b2), (f, a2))
                at[e2] = got
                todo.append(e2)
    if missed and strict:                      # the side leaves this row: a mesh line crosses it
        return None
    new, pts, m = {}, dict(xy), max(xy)
    for e in sorted(at):
        f, first = at[e]
        second = e[1] if e[0] == first else e[0]
        m += 1
        new[e] = m
        pts[m] = (xy[first][0] + f * (xy[second][0] - xy[first][0]), xy[first][1] + f * (xy[second][1] - xy[first][1]))
    out = []
    for i, q in enumerate(quads):
        if i not in cells:
            out.append(list(q))
            continue
        j = next(j for j in range(4) if _key(q[j], q[(j + 1) % 4]) in cells[i])
        a, b, d, e = q[j], q[(j + 1) % 4], q[(j + 2) % 4], q[(j + 3) % 4]
        u, v = new[_key(a, b)], new[_key(d, e)]
        out += [[a, u, v, e], [u, b, d, v]]
    return pts, out


def _drop_lines(xy, quads, keep_pts, segs, judge, cur, no_worse):
    """A line that was split over the whole floor is needed on one side of the opening only: every line that runs from one mesh edge to the other
    and holds nothing (no column, wall, slab or opening corner) goes, when the judge agrees. Returns (xy, quads, judgement)."""
    walls = [LineString([(g["x1"], g["y1"]), (g["x2"], g["y2"])]).buffer(0.5) for g in segs]
    refused = set()
    while True:
        net = _Net(quads)
        point = {u for u, q in xy.items() if any(math.dist(q, k) <= 0.5 for k in keep_pts)}
        lines = []
        for s in sorted(net.rim - point):
            inner = [n for n in net.nb[s] if n not in net.rim or len(net.own[_key(s, n)]) == 2]
            if len(net.nb[s]) != 3 or len(inner) != 1:
                continue
            line = [s, inner[0]]
            while line[-1] not in net.rim:
                c = None if line[-1] in point else net.ahead(*line[-2:])
                if c is None or c in line:
                    line = None
                    break
                line.append(c)
            if line is None or line[-1] in point or len(net.nb[line[-1]]) != 3 or line[-1] < s:
                continue
            if tuple(line) in refused or any(w.covers(LineString([xy[a], xy[b]])) for a, b in zip(line, line[1:]) for w in walls):
                continue
            lines.append((-len(line), line))
        for _, line in sorted(lines):
            gone, new = set(), []
            for a, b in zip(line, line[1:]):
                i, j = net.own[_key(a, b)]
                q, t = quads[i], quads[j]
                k = q.index(a)
                q = q[k:] + q[:k] if q[(k + 1) % 4] == b else q[k - 1:] + q[:k - 1]                    # the line is the first side of q
                h = t.index(q[1])
                t = t[h:] + t[:h]                                                                          # and of t, the other way round
                if t[1] != q[0]:
                    break
                gone |= {i, j}
                new.append([t[2], t[3], q[2], q[3]])
            if len(new) < len(line) - 1 or len(gone) != 2 * len(new):
                refused.add(tuple(line))
                continue
            els = [q for i, q in enumerate(quads) if i not in gone] + new
            pts = {u: q for u, q in xy.items() if u not in line}
            if not _fold(pts, new, {u for q in new for u in q}):
                got = ask(judge, pts, els, cur)
                if no_worse(got, cur):
                    xy, quads, cur = pts, els, got
                    break
            refused.add(tuple(line))
        else:
            return xy, quads, cur


def cut(xy, quads, removed, keep_pts, segs, log=None, edge_moves=True, flip=False, reach=MOVE):
    """removed = the openings (one polygon each) to cut out of the mesh. edge_moves: as the last way out a plain node of the mesh edge may move onto a
    side (cheap, but slab at the edge may stay open). flip: the level sides of each opening first, not the upright ones.
    reach: how far a mesh line moves onto a side (0 = every side gets a line of its own). Returns (xy, quads)."""
    lines = [LineString([(g["x1"], g["y1"]), (g["x2"], g["y2"])]) for g in segs]
    xy, quads = dict(xy), [list(q) for q in quads]
    lay = sorted(removed, key=lambda g: g.bounds)
    keep_pts = list(keep_pts)
    for n, poly in enumerate(lay):
        keep_pts += [q for g in lay[:n][-1:] for q in g.exterior.coords]              # the corners of the openings before it have their nodes
        for k, c, lo, hi in sorted(_sides(poly), key=lambda s: (-s[0],) + s[1:]) if flip else _sides(poly):
            net, o = _Net(quads), 1 - k

            def moved(far):
                """The mesh line within far put onto the side: (points, already there), or None. A plain node of the mesh edge moves only as the last way out (FAR)."""
                got = _path_near(xy, net, k, c, lo, hi, far)
                if got is None:
                    return None
                pts = dict(xy)
                for u in got[1]:
                    to = [xy[u][0], xy[u][1]]
                    to[k] = c
                    if abs(xy[u][k] - c) > 1e-6 and ((u in net.rim and (far < FAR or not edge_moves)) or any(math.dist(xy[u], q) <= 0.5 for q in keep_pts)
                                                     or any(w.distance(Point(xy[u])) <= 0.5 < w.distance(Point(to)) for w in lines)):
                        return (xy, True) if got[0] <= ON else None
                    pts[u] = tuple(to)
                return None if _fold(pts, quads, set(got[1])) else (pts, got[0] <= ON)
            got = moved(reach)
            how = None if got is None else "on" if got[1] else "moved"
            if got is None:
                # the row that the side runs through, found where the side crosses the most elements
                best = None
                for e in sorted(net.own):
                    a, b = e
                    if min(xy[a][k], xy[b][k]) + ON < c < max(xy[a][k], xy[b][k]) - ON and abs(xy[a][k] - xy[b][k]) > abs(xy[a][o] - xy[b][o]):
                        x = xy[a][o] + (c - xy[a][k]) / (xy[b][k] - xy[a][k]) * (xy[b][o] - xy[a][o])
                        d = max(lo - x, x - hi, 0.0)
                        if best is None or (d, abs(x - (lo + hi) / 2), e) < best:
                            best = (d, abs(x - (lo + hi) / 2), e)
                near = best is not None and best[0] < 600.0
                r = _split(xy, quads, net, k, c, lo, hi, best[2]) if near else None
                how = "split"
                if r is None:
                    got = moved(FAR)
                    how = "moved far"
                    if got is None:
                        r = _split(xy, quads, net, k, c, lo, hi, best[2], False) if near else None
                        how = "split beside" if r is not None else "no row"
                if r is not None:
                    xy, quads = r
            if got is not None:
                xy = got[0]
            if log is not None:
                log.append(("xy"[k], round(c), round(lo), round(hi), how))
        for at in sorted({(q[0], q[1]) for q in poly.exterior.coords}):          # every corner gets its node: a free one next to it moves there
            near = sorted((math.dist(q, at), u) for u, q in xy.items() if math.dist(q, at) <= CORNER)
            if near and near[0][0] <= ON:
                continue
            rim = _Net(quads).rim
            for _, u in near:
                if u in rim or any(math.dist(xy[u], q) <= 0.5 for q in keep_pts) or any(w.distance(Point(xy[u])) <= 0.5 for w in lines):
                    continue
                pts = {**xy, u: tuple(at)}
                if not _fold(pts, quads, {u}):
                    xy = pts
                    break
        quads = [q for q in quads for P in [Polygon([xy[u] for u in q])] if P.intersection(poly).area < 0.5 * P.area]
    used = {u for q in quads for u in q}
    return {u: v for u, v in xy.items() if u in used}, quads


def _cut_what_opens(xy, quads, near, *a, **k):
    """cut, without the lines of an opening that stays solid all the same (slanted sides): they would only split the elements around it."""
    got = cut(xy, quads, near, *a, **k)
    cells = [Polygon([got[0][u] for u in q]) for q in got[1]]
    opened = [g for g in near if sum(c.intersection(g).area for c in cells if c.intersects(g)) <= 0.9 * g.area]
    if len(opened) == len(near):
        return got
    return _cut_what_opens(xy, quads, opened, *a, **k) if opened else (dict(xy), [list(q) for q in quads])


def run(xy, quads, solid, ops, cols, segs, p, measure, rim=None, log=None, flip=False, once=False):
    """All openings of the slab: cut them in, then end their lines (app/lanes.py, app/crossturn.py, app/lineturn.py).
    measure(xy, quads, slab, rim, pairs) -> metrics. flip: see cut. Returns (xy, quads, slab without the openings), or None when once is set and the
    other order of the sides (flip) gives the same start: then the result is the same too."""
    from . import outline, post
    from .engine import slab_beside
    fixed = _fixed(cols, segs)
    ops = list({g.wkb: g for g in ops}.values())          # the openings of one shaft are all the whole shaft (openings.whole_shafts)
    fewer = post.for_fewer(post._no_worse)
    # per slab part: rows of elements end where the slab ends, so an opening across a joint is cut on each side of it
    ops = [h for g in ops for s in getattr(solid, "geoms", [solid]) for h in ([g] if s.contains(g) else _parts(g.intersection(s)))]
    near = [g for g in sorted(ops, key=lambda g: (g.bounds, g.wkb)) if g.area >= SMALLEST]
    if not near:
        return None if once else (xy, quads, solid)
    hold = fixed + list(outline._Outline(solid).corners)
    if once and all(_cut_what_opens(xy, quads, near, hold, segs, None, e, flip) == _cut_what_opens(xy, quads, near, hold, segs, None, e, not flip) for e in (True, False)) \
            and _cut_what_opens(xy, quads, near, hold, segs, None, False, flip, 0.0) == _cut_what_opens(xy, quads, near, hold, segs, None, False, not flip, 0.0):
        return None
    slab = solid.difference(unary_union(near))
    n1, best = len(quads), None
    ol = outline._Outline(slab, slab_beside(p))
    after = fixed + list(ol.corners)
    for edge_moves, reach in ((True, MOVE), (False, MOVE), (False, 0.0)):
        if not reach and not best[1][2]["profile"].get("kinks45"):          # a line that is pulled over to an opening may bend too much: then every side gets its own line
            break
        steps = []
        start = _cut_what_opens(xy, quads, near, hold, segs, steps, edge_moves, flip, reach)
        if not start[1]:                       # nothing is left of the slab
            return {}, [], slab
        if best is not None and start == best[3]:
            continue
        got = _settle(start, near, after, cols, segs, p, measure, slab, rim, fewer, ol)
        key = (_worth(got[2]), len(got[1]))
        if best is None or key < best[0]:
            best = (key, got, steps, start)
    (xy, quads, cur), steps, start = best[1:]
    if log is not None:
        log.append(([[round(v) for v in g.bounds] for g in near], n1, len(start[1]), len(quads), cur["profile"], [(s[0], s[1], s[4]) for s in steps]))
    return xy, quads, slab


def _parts(g):
    return [h for h in getattr(g, "geoms", [g]) if h.geom_type == "Polygon" and h.area > 0]


def _worth(st):
    """What a mesh costs, in elements: as in the final pick of the tuning, a rule broken weighs more than any element here (the final pick prices most rules instead), the fit at the slab edge does not."""
    from .tune import OUTLINE_COST
    prof = st["profile"]
    edge = prof.get("outline_gap", 0) + prof.get("outline_over", 0)
    rules = sum(v for k, v in prof.items() if k not in ("outline_gap", "outline_over"))
    return rules, st["m"]["element_count"] + OUTLINE_COST * edge


def _settle(start, near, hold, cols, segs, p, measure, slab, rim, fewer, ol):
    """The line steps after the openings are cut in. Whole lines that merge come first: a line that has ended inside the mesh is no longer part of a whole one.
    Returns (xy, quads, judgement)."""
    from . import crossturn, lanes, lineturn, post
    clean = not measure(*start, slab, rim, True).get("overlapping_elements", 0)
    for pairs in (False, True):            # elements on top of each other are looked for only when the quick way made some
        xy, quads = start

        judge = post.judge_of(lambda x, q, t, r, stop=None: measure(x, q, t, r, pairs, stop=stop), p, slab, rim)
        cur = judge(xy, quads)
        for _ in range(ROUNDS):
            n = len(quads)
            xy, quads, cur, _, _ = crossturn.merge_rows(xy, quads, hold, segs, p, judge, cur, fewer, ol)
            xy, quads, cur = _drop_lines(xy, quads, hold, segs, judge, cur, fewer)
            xy, quads, cur, _, _, _ = lanes.run(xy, quads, hold, segs, p, judge, cur, fewer, ol, tries=LANES, cols=cols)
            xy, quads, cur, _, _, _ = crossturn.run(xy, quads, hold, segs, p, judge, cur, fewer, ol, cols)
            xy, quads, cur, _, _, _ = lineturn.run(xy, quads, hold, segs, p, judge, cur, fewer, cols)
            if len(quads) == n:
                break
        if not clean or not measure(xy, quads, slab, rim, True).get("overlapping_elements", 0):
            break
    for poly in near:
        xy, quads, cur = _sides_and_corners(xy, quads, poly, slab, hold, segs, judge, cur, ol)
    return xy, quads, cur


def _node_at(xy, quads, at):
    """A node at the point: the one that is there, or a new one on the mesh edge, its row split from there to the other end. (xy, quads, node) or None."""
    u = min(xy, key=lambda n: (math.dist(xy[n], at), n))
    if math.dist(xy[u], at) <= ON:
        return xy, quads, u
    net, pt = _Net(quads), Point(at)
    for (a, b), own in sorted(net.own.items()):
        if len(own) != 1 or LineString([xy[a], xy[b]]).distance(pt) > BESIDE or min(math.dist(xy[a], at), math.dist(xy[b], at)) < 12.0:
            continue
        got = _half(net, quads, None, a, b, set())
        if got is None:
            return None
        f = math.dist(xy[a], at) / math.dist(xy[a], xy[b])
        pts, m, mids = dict(xy), max(xy), []
        for c, d in got[0]:
            m += 1
            mids.append(m)
            pts[m] = (xy[c][0] + f * (xy[d][0] - xy[c][0]), xy[c][1] + f * (xy[d][1] - xy[c][1]))
        pts[mids[0]] = tuple(at)
        els = [q for i, q in enumerate(quads) if i not in got[1]]
        for i, (c, d), (e, g), u, v in zip(got[1], got[0], got[0][1:], mids, mids[1:]):
            two = [[c, u, v, e], [u, d, g, v]]
            q = quads[i]
            els += two if q[(q.index(c) + 1) % 4] == d else [t[::-1] for t in two]
        return None if _fold(pts, els, set(mids)) else (pts, els, mids[0])
    return None


def _close_sides(xy, quads, poly, slab, judge, cur, ol):
    """Slab beside the opening that lost its elements with it (a narrow strip between the opening and the slab edge): one element on the side of the
    opening, when that is worth it (_worth)."""
    from .engine import _clean_ring
    ring = _clean_ring(list(poly.exterior.coords)[:-1])
    for c, d in zip(ring, ring[1:] + ring[:1]):
        L = math.dist(c, d)
        if L < 12.0:
            continue
        out = min((((c[0] + d[0]) / 2 + s * (d[1] - c[1]) / L * 6.0, (c[1] + d[1]) / 2 - s * (d[0] - c[0]) / L * 6.0) for s in (1, -1)),
                  key=lambda t: poly.contains(Point(t)))
        if not slab.contains(Point(out)) or any(Polygon([xy[u] for u in q]).covers(Point(out)) for q in quads):
            continue
        n = (out[0] - (c[0] + d[0]) / 2, out[1] - (c[1] + d[1]) / 2)
        best = None
        got = _node_at(xy, quads, c)
        got = got and _node_at(got[0], got[1], d) and (*_node_at(got[0], got[1], d), got[2])
        if not got:
            continue
        pts, els, v, u = got
        net = _Net(els)
        for a, b in ((u, v), (v, u)):              # a has a neighbour w on the mesh edge outside the opening, the fourth corner is beside b
            for w in sorted(net.nb[a]):
                if w not in net.rim or len(net.own[_key(a, w)]) != 1 or (pts[w][0] - pts[a][0]) * n[0] + (pts[w][1] - pts[a][1]) * n[1] < 6.0 * 6.0:
                    continue
                four = (pts[b][0] + pts[w][0] - pts[a][0], pts[b][1] + pts[w][1] - pts[a][1])
                for at in [pts[k] for k in sorted(net.nb[b]) if k not in (a, w)] + list(ol.near(four)):
                    k = next((k for k in sorted(pts) if math.dist(pts[k], at) <= ON), None)
                    more = pts if k is not None else {**pts, max(pts) + 1: tuple(at)}
                    q = [a, b, max(more) if k is None else k, w]
                    if len(set(q)) < 4 or _fold(more, [q], set(q)) or (k is None and min(math.dist(at, o) for o in pts.values()) < BESIDE):
                        continue
                    P = Polygon([more[t] for t in q])
                    if any(P.intersection(Polygon([pts[t] for t in o])).area > 1.0 for o in els if min(math.dist(pts[t], pts[a]) for t in o) < 2000.0):
                        continue
                    if not Polygon([more[t] for t in q]).exterior.is_ccw:
                        q = q[::-1]
                    st = judge(more, els + [q])
                    if _worth(st) < _worth(cur) and (best is None or _worth(st) < _worth(best[2])):
                        best = (more, els + [q], st)
        if best is not None:
            xy, quads, cur = best
    return xy, quads, cur


def _corner_back(xy, quads, poly, hold, segs, judge, cur):
    """An element that reaches across a corner of the opening: its node on the far side is given up for the next node along the opening, and the node
    beside the corner goes onto it, when that is worth it (_worth).

        w ---.                w ----+          a, b, w = nodes on the mesh edge one behind the other, C = the corner of the opening.
        |     |  opening      |     |          The element o t a b becomes o t w b and t goes to C. The element below keeps its side t-a:
        b     C          ->   b     |          that is the side of the opening now.
        |  `.                 |     |
        o --t--a--            o --- t --a--

    Only a free node inside the mesh goes to C. One that stands on a point to hold (column, wall end, slab corner), on a wall or beam or on the mesh edge
    stays, whatever the move would repair: the judge weighs rules against each other, so it is no guard for that."""
    from .engine import _clean_ring
    stays = {u for u, w in on_lines(xy, segs).items() if w or any(math.dist(xy[u], h) <= ON for h in hold)}
    for c in sorted(_clean_ring(list(poly.exterior.coords)[:-1])):
        if min(math.dist(q, c) for q in xy.values()) <= ON:
            continue
        net, best = _Net(quads), None
        for i, q in enumerate(quads):
            if Polygon([xy[u] for u in q]).intersection(poly).area <= 1.0:
                continue
            for k in range(4):
                for a, b, t in ((q[k], q[(k + 1) % 4], q[k - 1]), (q[k], q[k - 1], q[(k + 1) % 4])):
                    if t in stays or t in net.rim or len(net.own[_key(a, b)]) != 1 or len(net.own[_key(a, t)]) != 2 or math.dist(xy[t], c) > CORNER:
                        continue
                    for w in sorted(net.nb[b]):
                        if w in q or len(net.own[_key(b, w)]) != 1:
                            continue
                        els = [[w if u == a else u for u in e] if j == i else e for j, e in enumerate(quads)]
                        pts = {**xy, t: tuple(c)}
                        if _fold(pts, els, {t, w}):
                            continue
                        st = judge(pts, els)
                        if _worth(st) < _worth(cur) and (best is None or _worth(st) < _worth(best[2])):
                            best = (pts, els, st)
        if best is not None:
            xy, quads, cur = best
    return xy, quads, cur


def _sides_and_corners(xy, quads, poly, slab, hold, segs, judge, cur, ol):
    xy, quads, cur = _close_sides(xy, quads, poly, slab, judge, cur, ol)
    return _corner_back(xy, quads, poly, hold, segs, judge, cur)


def _fixed(cols, segs):
    """The points whose nodes hold a mesh line: columns and the corners, tees and free ends of walls and beams."""
    return [(c["x"], c["y"]) for c in cols] + hard_ends(segs)


def solid_floor(floor):
    return {**floor, "openings": []}


def finish(floor, p, r, grid=False, flip=False, once=False):
    """r = the result for the solid floor (made with keep_target). The same kind of result with floor["openings"] cut out. grid: they are cut into the grid that
    mesh was made from (r["plain"], before its lines were ended), not into the finished mesh. flip: see cut. once: see run (None = the same as with the other flip)."""
    from shapely import from_wkb
    from shapely.prepared import prep
    from . import outline, post, reshape, seams, wallstop
    from .engine import _parent_of, _rejected, _suggest_exclusions, column_key, measure_mesh, segment_key, shell_key, slab_beside
    from .openings import opening_polys, pieces
    from .shape_metrics import Kept
    if r["status"] != "SUCCEEDED":
        return r
    pts = {q["uid"]: (float(q["x"]), float(q["y"])) for q in floor["points"]}
    shells = []
    for sh in sorted(floor["shells"], key=shell_key(pts)):
        c = [pts[u] for u in (sh.get("vertices") or sh.get("corners")) if u in pts]
        if sh.get("section") not in p.exclude_sections and len(c) >= 3 and Polygon(c).buffer(0).area > 0:
            q = Polygon(c).buffer(0)
            shells.append({"rec": sh, "poly": q, "prep": prep(q)})
    ex = {str(u) for u in p.exclude_column_uids}
    cols = sorted((c for c in floor.get("plan_columns", []) if c.get("section") not in p.exclude_column_sections and str(c["uid"]) not in ex), key=column_key)
    segs = sorted(floor.get("plan_segments", []), key=segment_key)
    solid, target = from_wkb(r["target"]["slab"]), from_wkb(r["target"]["wkb"])
    bare = solid.difference(target)                       # grown openings and empty cores: solid slab that is left without mesh on purpose
    cores = post.find_cores(segs, solid, cols)
    rim = unary_union([c["poly"] for c in cores]) if cores else None
    _, ops, report = pieces([s["poly"] for s in shells], floor, p, cols, segs)
    ops = ops[:len(opening_polys(floor))]                 # behind them come the openings between slab objects: the solid mesh has those
    warnings = list(r["validation_warnings"][:r["target"]["warnings"]])
    for o in report:
        w = moved_note(o)
        if w not in warnings:
            warnings.append(w)

    goal_of = Kept(lambda slab: slab.difference(bare))

    def measure(a, b, slab, rim_cores, pairs=False, stop=None):
        x, q, _ = post.compact(a, b)
        return measure_mesh(x, q, slab, cols, segs, p, [], area_domain=goal_of(slab), rim_cores=rim_cores, pairs=pairs, stop=stop)["metrics"]
    xy = {n["local_uid"]: (n["x"], n["y"]) for n in r["nodes"]}
    quads = [list(e["nodes"]) for e in r["elements"]]
    first, log = {n["local_uid"] for n in r["nodes"] if n["is_original"]}, []
    if grid:
        at = [xy[u] for u in first]
        xy, quads = r["plain"]
        first = {u for u, q in xy.items() if any(math.dist(q, h) <= 0.01 for h in at)}
    got = run(xy, quads, solid, ops, cols, segs, p, measure, rim, log, flip, once)
    if got is None:
        return None
    xy, quads, slab = got
    goal = goal_of(slab)
    if not quads or goal.area < SMALLEST:
        return _rejected("the openings take away the whole slab: untick some of them")
    hold = _fixed(cols, segs) + list(outline._Outline(slab).corners)
    original = {u for u, q in xy.items() if u in first and any(math.dist(q, h) <= 0.5 for h in hold)} | {u for u, q in xy.items() if any(math.dist(q, h) <= 0.01 for h in hold)}

    judge = post.judge_of(lambda x, q, t, c, stop=None: measure(x, q, slab, c, stop=stop), p, goal, rim)
    if p.post_passes:
        a, b, o2, _, _ = post._lines_and_edge(xy, quads, original, p, judge, judge(xy, quads), post.Geo(cols, segs, goal), slab, goal, cols, segs, rim, False,
                                               lambda x, q, t, c, pairs: measure(x, q, slab, c, pairs))
        if measure(a, b, slab, rim, True).get("overlapping_elements", 0) <= measure(xy, quads, slab, rim, True).get("overlapping_elements", 0):
            xy, quads, original = a, b, o2
        ol, st = outline._Outline(slab, slab_beside(p)), judge(xy, quads)
        for poly in sorted({g.wkb: g for g in ops}.values(), key=lambda g: (g.bounds, g.wkb)):          # again, now that the mesh edge has settled
            xy, quads, st = _sides_and_corners(xy, quads, poly, slab, hold, segs, judge, st, ol)
        judge, no_worse = post.keep_out(judge, xy, quads, slab, slab_beside(p))
        xy, quads, st, _, became = reshape.run(xy, quads, hold, segs, p, judge, judge(xy, quads), no_worse, ol, cols)
        original = {became.get(u, u) for u in original}
        if p.line_turns:
            xy, quads, st, _ = wallstop.run(xy, quads, hold, segs, p, judge, st, no_worse, ol, cols)
            xy, quads, original, st, _, _ = seams.last(xy, quads, original, hold, segs, p, judge, st, no_worse, ol, cols)
    xy, quads, ids = post.compact(xy, quads)
    original = {ids[u] for u in original if u in ids}
    n_pre = len(warnings)                                 # what comes after this is measured again when the slabs of a floor are joined
    state, said = opening_report(floor, ops, solid, xy, quads, cols)
    warnings += said
    if p.opening_growth:
        warnings.append({"kind": "OPENING", "uid": "opening tolerance", "reason": "the % tolerance counts only for holes between slab objects, not for the openings of the text model"})
    parents = [_parent_of(shells, Point(sum(xy[u][0] for u in q) / 4, sum(xy[u][1] for u in q) / 4)) for q in quads]
    ms = measure_mesh(xy, quads, slab, cols, segs, p, warnings, area_domain=goal, parents=parents, original=original, rim_cores=rim)
    out = dict(r)
    out.update(nodes=ms["nodes"], metrics=ms["metrics"], validation_warnings=warnings, suggested_column_exclusions=_suggest_exclusions(floor, p, slab),
               elements=[{"local_uid": i + 1, "nodes": list(q), "area": pe["area"], "parent_uid": pa["rec"]["uid"], "section": pa["rec"].get("section"),
                          "min_angle": pe["min_angle"], "aspect": pe["aspect"]} for i, (q, pa, pe) in enumerate(zip(quads, parents, ms["per_element"]))],
               openings={**state, "elements_solid": len(r["elements"]),
                         "steps": [{"at": l[0], "elements": l[3] - l[1]} for l in log]})
    solid_apart(out)
    if out.get("slabs"):
        mid = [Point(sum(xy[u][0] for u in q) / 4, sum(xy[u][1] for u in q) / 4) for q in quads]
        areas = {tuple(round(v, 1) for v in g.bounds): prep(g.buffer(1.0)) for g in getattr(solid, "geoms", [solid])}
        out["slabs"] = [{**r0, "elements": sum(areas[tuple(r0["bounds"])].contains(m) for m in mid)} if tuple(r0["bounds"]) in areas else r0 for r0 in out["slabs"]]
    out["target"] = {"wkb": goal.wkb, "slab": slab.wkb, "warnings": n_pre}
    out.pop("plain", None)
    if not p.keep_target:
        out.pop("target")
    return out


def solid_apart(out):
    """What the solid mesh reports about itself is no longer true of the mesh with the openings: it goes into out["solid"]."""
    out["solid"] = {k: out.pop(k) for k in ("post", "grid", "grid_lines") if k in out}


def opening_report(floor, ops, solid, xy, quads, cols):
    """({"cut", "partly", "not_cut": uids}, warnings) of a finished mesh. ops = the outlines that were cut, in the order of openings.outlines."""
    from .openings import outlines
    state = _opened(floor, ops, solid, [Polygon([xy[u] for u in q]) for q in quads])
    said = [{"kind": "OPENING", "uid": u, "reason": why} for u, (_, why) in state.items() if why]
    for (uid, _, _), g in zip(outlines(floor), ops):
        for c in cols:
            if g.contains(Point(c["x"], c["y"])) and not any(math.dist(q, (c["x"], c["y"])) <= 0.5 for q in xy.values()):
                said.append({"kind": "OPENING", "uid": uid, "reason": f"column {c.get('label') or c['uid']} stands in it and is on no node: there is no slab around it. Untick the opening to keep the column"})
    return {k: [u for u, (how, _) in state.items() if how == k] for k in ("cut", "partly", "not_cut")}, said


def _opened(floor, ops, solid, cells):
    """{uid: ("cut" | "partly" | "not_cut", what to tell the user or None)}: measured on the finished mesh, so nothing is called cut that is not."""
    from .openings import outlines
    out = {}
    for uid in dict.fromkeys(str(o["uid"]) for o in sorted(floor["openings"], key=lambda q: str(q["uid"]))):
        mine = [g.intersection(solid) for (u, _, _), g in zip(outlines(floor), ops) if u == uid]
        area = sum(g.area for g in mine)
        left = sum(c.intersection(g).area for g in mine for c in cells if c.intersects(g))
        if area < SMALLEST:
            out[uid] = ("not_cut", f"stays solid: only {area:.0f} sq in of it is on the slab" if mine else "stays solid: it has no area")
        elif left > 0.9 * area:
            out[uid] = ("not_cut", "stays solid: no mesh line could follow its sides (slanted sides are not cut)")
        elif left > max(0.05 * area, SMALLEST):
            out[uid] = ("partly", f"only partly open: {left / area * 100:.0f} % of it is still covered by elements")
        else:
            out[uid] = ("cut", None)
    return out


def moved_note(o):
    if o.get("shaft"):
        return {"kind": "OPENING", "uid": "shaft at " + ", ".join(f"{v:.0f}" for v in o["at"][:2]),
                "reason": f"the whole shaft is open: {o['shaft']} sq ft of slab between its openings is left out"}
    if o.get("straight"):
        return {"kind": "OPENING", "uid": "opening at " + ", ".join(f"{v:.0f}" for v in o["at"][:2]),
                "reason": f"drawn a little off square: sides put straight, outward by up to {o['straight']:g} in"}
    moves = [v for v in o["moved_in"] if v > 0]
    return {"kind": "OPENING", "uid": "opening at " + ", ".join(f"{v:.0f}" for v in o["at"][:2]),
            "reason": ("sides moved out to a column or wall line by " + ", ".join(f"{v:g}" for v in moves) + " in" if moves else "drawn as a rectangle") + " - the opening is larger than drawn"}
