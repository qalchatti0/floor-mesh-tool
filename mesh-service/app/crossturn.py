"""
crossturn.py - one element per bay (owner rule 12-14), second step: two mesh lines that are each needed on one side only become ONE line.

Where they cross, the needed half of the one and the needed half of the other are joined: the line turns there, and both spare halves go, up to the
mesh edge. No node is added. The same with two crossings X1 and X2 on one line that is needed on both outer sides but not between them.

        |     |                      |     .                 X    the crossing: a column, or any inside node
        ULc---T1---URc               ULc-------URc           T.., R..  the spare halves: removed
        |     |     |                |       /  |            the two-by-two bays around X become three: X keeps three sides
    ----L-----X-----R1---    ->  ----L-----X    |
        |     |     |                |     |    |
        |     D-----|                |     D----|

A turn is tried only when it saves elements. The free nodes around it settle first (corners toward 90 deg, lines straight), then the judge of the final
passes decides: no rule may get worse, and it must save more than BEND_COST elements per new visible bend (the same price as app/lineturn.py).
Rule M0: no column, wall end or slab corner is moved or removed, and no line along a wall; a free node on the mesh edge slides along the slab edge. Fixed order: the same mesh gives the same answer.
"""
from __future__ import annotations

import collections
import itertools
import math

from shapely.geometry import LineString, Point

from .lineturn import BEND, BEND_COST, _edges, _key, _turn
from .outline import _shape, _shape_ok

MAX_TURNS = 60
RINGS = 2           # elements around the turn whose nodes settle
STEPS = (40.0, 20.0, 10.0, 5.0)          # in: how far a free node may go in one step while it settles


class _Net:
    """The mesh as a net: who owns a side, who is next to whom, which nodes are on the mesh edge."""

    def __init__(self, quads):
        self.own = _edges(quads)
        self.nb = collections.defaultdict(set)
        for a, b in self.own:
            self.nb[a].add(b)
            self.nb[b].add(a)
        self.rim = {u for e, o in self.own.items() if len(o) == 1 for u in e}

    def ahead(self, a, b):
        """The node straight on from a through b; None at the mesh edge and at an irregular node."""
        if b in self.rim or len(self.nb[b]) != 4:
            return None
        els = set(self.own[_key(a, b)])
        n = [c for c in self.nb[b] if c != a and not els & set(self.own[_key(b, c)])]
        return n[0] if len(n) == 1 else None


def _spare(net, s, n, keep, walls):
    """The line from s through n up to the mesh edge when nothing on it has to stay, else None."""
    line = [s, n]
    while True:
        a, b = line[-2:]
        if b in keep or _key(a, b) in walls:
            return None
        if b in net.rim:
            return line if len(net.nb[b]) == 3 else None
        c = net.ahead(a, b)
        if c is None or c in line:
            return None
        line.append(c)


def _candidates(quads, keep, walls):
    """[(elements saved, crossings, elements replaced, four-sided bays, six-sided bays)], the largest saving first."""
    net = _Net(quads)
    inner = [s for s in sorted(net.nb) if s not in net.rim and len(net.nb[s]) == 4]
    spare = {(s, n): _spare(net, s, n, keep, walls) for s in inner for n in sorted(net.nb[s])}
    sets = []
    for s in inner:
        for a, b in itertools.combinations(sorted(net.nb[s]), 2):
            if net.ahead(a, s) != b and spare[s, a] and spare[s, b]:
                sets.append(((s,), [spare[s, a], spare[s, b]]))
        for n in sorted(net.nb[s]):
            line = [s, n]
            while _key(*line[-2:]) not in walls and (line[-1], line[-2]) in spare:
                e = line[-1]
                if s < e:
                    for a in sorted(net.nb[s] - {n, net.ahead(n, s)}):
                        for b in sorted(net.nb[e] - {line[-2], net.ahead(line[-2], e)}):
                            if spare[s, a] and spare[e, b] and not set(spare[s, a]) & set(spare[e, b]):
                                sets.append(((s, e), [list(line), spare[s, a], spare[e, b]]))
                c = None if e in keep else net.ahead(line[-2], e)
                if c is None or c in line:
                    break
                line.append(c)
    out = []
    for crossings, paths in sets:
        got = _merge(quads, net, crossings, paths)
        if got is not None and got[0] >= 1:
            out.append((got[0], crossings) + got[1:])
    return net, sorted(out, key=lambda t: (-t[0], t[1], sorted(t[2])))


def _merge(quads, net, crossings, paths):
    """Take these lines out: the elements on both sides of them become one bay each. (saved, elements, bays with 4 sides, bays with 6 sides) or None."""
    cut = {_key(a, b) for line in paths for a, b in zip(line, line[1:])}
    gone = {u for line in paths for u in line} - set(crossings)
    up = {}

    def top(i):
        while up.setdefault(i, i) != i:
            i = up[i]
        return i
    for e in sorted(cut):
        i, j = net.own[e]
        up[top(i)] = top(j)
    bays = collections.defaultdict(list)
    for i in sorted(up):
        bays[top(i)].append(i)
    four, six = [], []
    for els in bays.values():
        step = {}
        for i in els:
            q = quads[i]
            for k in range(4):
                a, b = q[k], q[(k + 1) % 4]
                if _key(a, b) not in cut:
                    if a in step:
                        return None
                    step[a] = b
        ring = [min(step)]
        while step.get(ring[-1]) not in (ring[0], None) and len(ring) <= len(step):
            ring.append(step[ring[-1]])
        if len(ring) != len(step) or step.get(ring[-1]) != ring[0]:
            return None
        ring = [u for u in ring if u not in gone]
        if len(ring) not in (4, 6):
            return None
        (four if len(ring) == 4 else six).append(ring)
    return len(up) - len(four) - 2 * len(six), set(up), four, six


def _corner(a, b, c):
    """The corner a-b-c of a counter-clockwise element (deg, negative when it folds over)."""
    v, w = (a[0] - b[0], a[1] - b[1]), (c[0] - b[0], c[1] - b[1])
    return math.degrees(math.atan2(w[0] * v[1] - w[1] * v[0], v[0] * w[0] + v[1] * w[1]))


def _narrowest(xy, quads):
    """The narrowest element of the mesh (in). The passes here never go below what they were given, or they undo the widen pass."""
    from .post import strip_widths
    return min(strip_widths(xy, quads), default=0.0)


def _settle(pts, quads, hot, held, limit, outline=None, wide=0.0):
    """The free nodes of the new elements and of the elements around them move, a step at a time, to where the corners are nearest 90 deg, the lines
    straightest and no side is over the limit. Nodes in `held` stay; a node on the mesh edge slides along the slab edge when the outline is given (it never
    leaves it), else it stays. wide = no element should get narrower than this (see _narrowest). Returns the new points."""
    near = {u for u in hot}
    inc = collections.defaultdict(list)
    for q in quads:
        for u in q:
            inc[u].append(q)
    zone = near
    for _ in range(RINGS):
        zone = zone | {v for u in zone for q in inc[u] for v in q}
    area = [q for q in quads if any(u in zone for u in q)]
    net = _Net(area)
    whole = {u for u in zone if sum(1 for q in area if u in q) == len(inc[u])}
    rim = {u for u in zone if sum(1 for q in inc[u]) and u in net.rim}
    track = {}
    if outline is not None:
        for u in rim - set(held):
            on = [r for r in outline.rings if r.distance(Point(pts[u])) <= 1.0]
            if len(on) == 1:
                track[u] = on[0]
    free = sorted(u for u in zone if u not in held and u in whole and (u not in rim or u in track))
    lines = {}
    for u in {v for f in free for v in net.nb[f]} | set(free):
        if u in net.rim:
            continue
        if len(net.nb[u]) == 4:
            lines[u] = sorted({_key(a, c) for a in net.nb[u] for c in [net.ahead(a, u)] if c is not None})
        elif len(net.nb[u]) == 3:
            lines[u] = None
    P = dict(pts)

    def bay(q):
        x = [P[u] for u in q]
        side = [math.dist(x[k], x[(k + 1) % 4]) for k in range(4)]
        t = sum(20.0 + (s - limit) / 5.0 for s in side if s > limit - 3.0)
        for k in range(4):
            d = abs(_corner(x[k - 1], x[k], x[(k + 1) % 4]) - 90.0)
            t += (d / 30.0) ** 2 + (50.0 + d if d > 58.0 else 0.0)
        if wide > 0.0:
            thin = wide - min(side[0] + side[2], side[1] + side[3]) / 2.0
            t += 5.0 + thin if thin > 0.01 else 0.0
        r = max(side[0] + side[2], side[1] + side[3]) / max(1e-6, min(side[0] + side[2], side[1] + side[3]))
        return t + max(0.0, r - 8.0) + 2.0 * max(0.0, max(side) / max(1e-6, min(side)) - 10.0)          # and no side shrinks to nothing (the limit is 15 to 1)

    def line(u):
        if lines[u] is None:
            g = min(_turn(P[a], P[u], P[b]) for a, b in itertools.combinations(sorted(net.nb[u]), 2))
            return 15.0 + g / 2.0 if g > 43.0 else 0.0
        t = 0.0
        for a, b in lines[u]:
            g = _turn(P[a], P[u], P[b])
            t += (g / 20.0) ** 2 + (15.0 + g / 3.0 if g > 43.0 else 4.0 if g > BEND else 0.0)
        return t
    memo = {}

    def bays(u):                  # the cost of the elements around u; an element whose corners did not move since is not measured again
        t = 0.0
        for q in inc[u]:
            k = tuple(P[v] for v in q)
            c = memo.get(k)
            if c is None:
                c = memo[k] = bay(q)
            t += c
        return t
    touch = {u: sorted(v for v in net.nb[u] | {u} if v in lines) for u in free}
    for step in STEPS:
        for _ in range(4):
            moved = False
            for u in free:
                x, y = P[u]
                best, at = bays(u) + sum(map(line, touch[u])), (x, y)
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (0.7, 0.7), (-0.7, 0.7), (0.7, -0.7), (-0.7, -0.7)):
                    P[u] = (x + dx * step, y + dy * step)
                    if u in track:
                        P[u] = track[u].interpolate(track[u].project(Point(P[u]))).coords[0]
                    c = bays(u) + sum(map(line, touch[u]))
                    if c < best - 1e-6:
                        best, at = c, P[u]
                P[u] = at
                moved = moved or at != (x, y)
            if not moved:
                break
    return P


def _ccw(q, xy):
    s = sum(xy[q[k]][0] * xy[q[(k + 1) % 4]][1] - xy[q[(k + 1) % 4]][0] * xy[q[k]][1] for k in range(4))
    return q if s > 0 else q[::-1]


def _layouts(xy, quads, cand, net, held, p, outline=None, wide=0.0):
    """Every way to split the six-sided bays in two, settled: [(worst corner, points, elements)], the best two."""
    _, _, drop, four, six = cand
    fixed = held | net.rim

    def limit(q):
        return p.edge_max_side if any(u in net.rim for u in q) else p.max_side
    rest = [q for i, q in enumerate(quads) if i not in drop]
    tries = []
    for ks in itertools.product(range(3), repeat=len(six)):
        new = four + [part for h, k in zip(six, ks) for part in (h[k:k + 4], (h + h)[k + 3:k + 7])]
        # a side between two nodes that cannot move is as long as it is: nothing can settle it
        if any(q[k] in fixed and q[(k + 1) % 4] in fixed and math.dist(xy[q[k]], xy[q[(k + 1) % 4]]) > limit(q) + 1e-6 for q in new for k in range(4)):
            continue
        new = [_ccw(q, xy) for q in new]
        tries.append((sum(_shape([xy[u] for u in q], limit(q))[1] ** 2 for q in new), ks, new))
    out = []
    for _, ks, new in sorted(tries, key=lambda t: t[:2])[:3]:
        els = rest + new
        used = {u for q in els for u in q}
        pts = _settle({u: v for u, v in xy.items() if u in used}, els, {u for q in new for u in q}, held if outline is not None else fixed, min(p.max_side, p.edge_max_side), outline, wide)
        shp = [_shape([pts[u] for u in q], limit(q)) for q in new]
        if all(_shape_ok(s) for s in shp):
            out.append((round(max(s[1] for s in shp), 2), ks, pts, els))
    return [t[2:] for t in sorted(out, key=lambda t: t[:2])[:2]]


def _part_rows(quads):
    """Two lines that run side by side over PART of their length: one of them starts (or ends) at a step of the mesh edge, the other carries on.

        B-----U - - -            B.                        U = a node of the mesh edge with three elements around it: the upper line ends there, at the
        |     |   up             |   `E-----               edge side U-E. The row between the two lines goes, U and L become one node N, and the element
        A-----L------     ->     A-----N-----              beside the step takes E as its fourth corner.

    Returns [(rungs in order, elements that go, {element beside a step: (U, E)})] for every run from a step to the mesh edge or to another step."""
    net = _Net(quads)
    around = collections.defaultdict(list)
    for i, q in enumerate(quads):
        for u in q:
            around[u].append(i)
    step = {}                # (U, L) -> (element beside the step, first element of the row, E)
    for u in sorted(net.rim):
        edge = sorted(v for v in net.nb[u] if len(net.own[_key(u, v)]) == 1)
        if len(around[u]) != 3 or len(edge) != 2:
            continue
        for b, e in (edge, edge[::-1]):
            i = net.own[_key(u, b)][0]
            for v in sorted(net.nb[u] - {b, e}):
                o = net.own[_key(u, v)]
                if i in o and len(o) == 2:
                    step[u, v] = (i, o[0] if o[1] == i else o[1], e)
    out, seen = [], set()
    for (u, v), (beside, i, e) in sorted(step.items()):
        rungs, els, r = [(u, v)], [], (u, v)
        while i is not None and i not in els and i != beside:
            q = quads[i]
            k = q.index(r[0])
            a, b = (q[k - 1], q[(k + 2) % 4]) if q[(k + 1) % 4] == r[1] else (q[(k + 1) % 4], q[(k + 2) % 4])
            els.append(i)
            r = (a, b)
            rungs.append(r)
            o = net.own[_key(a, b)]
            ends = [({}, len(o) == 1)] + [({step[w][0]: (w[0], step[w][2])}, True) for w in (r, r[::-1]) if w in step and step[w][1] == i]
            for more, stop in ends:
                sig = tuple(sorted(els))
                if stop and beside not in more and not set(more) & set(els) and sig not in seen:
                    seen.add(sig)
                    out.append((list(rungs), set(els), {beside: (u, e), **more}))
            i = next((j for j in o if j != i), None)
    return out


def merge_rows(xy, quads, keep_pts, segs, p, judge, cur, no_worse, outline=None, log=None):
    """Two lines side by side, one through a column on the left and the other through a column on the right, are ONE line of a hand mesh, a little
    sloped. Every row of elements whose two lines never both hold something at the same place goes: each pair of nodes becomes the one that has to
    stay. The same for a row that runs from a step of the mesh edge (see _part_rows). The nodes around settle, then the judge decides as in run. Returns (xy, quads, judgement, rows merged, {node gone: node it became})."""
    from .post import _chords
    lines = [LineString([(g["x1"], g["y1"]), (g["x2"], g["y2"])]) for g in segs]
    xy, quads, became = dict(xy), [list(q) for q in quads], {}
    rows, refused, wide = 0, set(), _narrowest(xy, quads)
    on = {u: {k for k, w in enumerate(lines) if w.distance(Point(q)) <= 0.5} for u, q in xy.items()}
    point = {u for u, q in xy.items() if any(math.dist(q, k) <= 0.5 for k in keep_pts)}
    held = point | {u for u in xy if on[u]}

    def clash(a, b):
        """Both have to stay. A node that only stands somewhere along a wall is not a fixed point: it may join the next node along the same wall."""
        if a not in held or b not in held:
            return False
        return (a in point and b in point) or (b not in point and not on[b] <= on[a]) or (a not in point and not on[a] <= on[b])
    while rows < MAX_TURNS:
        rim = _Net(quads).rim
        cands = []
        for rungs, els, steps in [(r, e, {}) for r, e in _chords(quads)] + _part_rows(quads):
            rungs = sorted(tuple(sorted(r)) for r in rungs)
            sig = tuple(rungs)
            if sig in refused:
                continue
            seen = [u for r in rungs for u in r]
            both = [r for r in rungs if clash(*r)]
            if both or len(set(seen)) != len(seen) or len(els) == len(quads):
                refused.add(sig)
                if log is not None:
                    log.append((len(els), "two fixed nodes in one place" if both else "row crosses itself", [tuple(round(v) for v in xy[u]) for r in both[:2] for u in r], len(both)))
                continue
            cands.append((-len(els), round(sum(math.dist(xy[a], xy[b]) for a, b in rungs) / len(rungs), 1), sig, els, steps))
        done = False
        for neg, width, sig, els, steps in sorted(cands, key=lambda t: t[:3]):
            to, pts = {}, dict(xy)
            for a, b in sig:
                if b in point or (a not in point and ((b in held) > (a in held) or ((b in held) == (a in held) and b in rim and a not in rim))):
                    a, b = b, a
                to[b] = a
                if (a in held) == (b in held) and a not in point and (a in rim) == (b in rim):          # two alike, free or on the same wall: half way; else the one on the mesh edge stays
                    pts[a] = ((xy[a][0] + xy[b][0]) / 2, (xy[a][1] + xy[b][1]) / 2)
            for _, e in steps.values():                 # the corner the element beside the step takes over stands on the slab edge
                if outline is not None and e not in held and outline.dist(xy[e]) > 1.0:
                    pts[e] = min(outline.near(xy[e]), key=lambda q: (math.dist(q, xy[e]), q), default=xy[e])
            new = []
            for i, q in enumerate(quads):
                if i not in els:
                    was, now = steps.get(i, (None, None))
                    new.append([to.get(v, v) for v in (now if u == was else u for u in q)])
            why = None
            if any(len(set(q)) != 4 for q in new):
                why = "an element folds"
            fixed = held | rim
            if why is None and any(q[k] in fixed and q[(k + 1) % 4] in fixed and math.dist(pts[q[k]], pts[q[(k + 1) % 4]]) > (p.edge_max_side if q[k] in rim or q[(k + 1) % 4] in rim else p.max_side) + 1e-6
                                   for q in new for k in range(4)):
                why = "side too long between fixed nodes"
            if why is None:
                used = {u for q in new for u in q}
                pts = _settle({u: v for u, v in pts.items() if u in used}, new, set(to.values()) & used, held if outline is not None else fixed, min(p.max_side, p.edge_max_side), outline, wide)
                st = judge(pts, new)
                bends = st["m"].get("kinks_all_over_30", 0) - cur["m"].get("kinks_all_over_30", 0)
                if no_worse(st, cur) and -neg > BEND_COST * max(0, bends) and _narrowest(pts, new) >= wide - 0.5:
                    became = {**{u: to.get(v, v) for u, v in became.items()}, **to}
                    xy, quads, cur, done = pts, new, st, True
                    rows += 1
                    break
                why = "judge " + ",".join(k for k, v in st["profile"].items() if v > cur["profile"].get(k, 0))
            refused.add(sig)
            if log is not None:
                log.append((-neg, why, width, [tuple(round(v) for v in xy[u]) for u in sig[0]]))
        if not done:
            break
    return xy, quads, cur, rows, became


def straighten(xy, quads, keep_pts, segs, p, judge, cur, no_worse, outline=None):
    """Straight lines and near-rectangles (owner 12-18). Where a line bends more than BEND or an element has a corner more than 30 deg off square, the
    free nodes there settle together. A step stays when no rule is worse and the bends and skewed corners weigh less. Returns (xy, judgement, steps)."""
    from . import shape_metrics as sm
    lines = [LineString([(g["x1"], g["y1"]), (g["x2"], g["y2"])]) for g in segs]
    net = _Net(quads)
    held = {u for u, q in xy.items() if any(math.dist(q, k) <= 0.5 for k in keep_pts) or any(w.distance(Point(q)) <= 0.5 for w in lines)} | (net.rim if outline is None else set())

    def faults(pts):
        out = [(abs(k["turn"]), (k["node"],)) for k in sm.kink_passes(pts, quads)[0] if abs(k["turn"]) > BEND]
        out += [(w, tuple(q)) for q in quads for w in [_shape([pts[u] for u in q], 1e9)[1]] if w > 30.0]
        return sorted(out, key=lambda t: (-round(t[0], 2), t[1]))

    def weight(found):
        return sum((t / 30.0) ** 2 + (4.0 if t > 45.0 and len(us) == 1 else 0.0) for t, us in found)
    xy, steps, refused, wide = dict(xy), 0, set(), _narrowest(xy, quads)
    bad = faults(xy)
    while bad and steps < MAX_TURNS:
        done = False
        for _, us in bad:
            sig = (us, tuple((round(xy[u][0], 1), round(xy[u][1], 1)) for u in us))
            if sig in refused:
                continue
            refused.add(sig)
            pts = _settle(xy, quads, set(us), held, min(p.max_side, p.edge_max_side), outline, wide)
            if pts == xy:
                continue
            new = faults(pts)
            if weight(new) >= weight(bad) - 0.05:
                continue
            st = judge(pts, quads)
            if no_worse(st, cur) and st["m"].get("kinks_all_over_30", 0) <= cur["m"].get("kinks_all_over_30", 0) and _narrowest(pts, quads) >= wide - 0.5:
                xy, cur, bad, done = pts, st, new, True
                steps += 1
                break
        if not done:
            break
    return xy, cur, steps


def run(xy, quads, keep_pts, segs, p, judge, cur, no_worse, outline=None):
    """Returns (xy, quads, judgement, lines turned, elements saved, ids of the turning nodes). keep_pts = points whose nodes must stay."""
    lines = [LineString([(g["x1"], g["y1"]), (g["x2"], g["y2"])]) for g in segs]
    xy, quads = dict(xy), [list(q) for q in quads]
    keep = {u for u, q in xy.items() if any(math.dist(q, k) <= 0.5 for k in keep_pts)}
    on = {u: {k for k, w in enumerate(lines) if w.distance(Point(q)) <= 0.5} for u, q in xy.items()}          # a node on a wall or beam never moves
    held = keep | {u for u, w in on.items() if w}
    n0, refused, at, wide = len(quads), set(), set(), _narrowest(xy, quads)
    for _ in range(MAX_TURNS):
        walls = {e for e in _edges(quads) if on[e[0]] & on[e[1]]}
        net, cands = _candidates(quads, keep, walls)
        done = False
        for cand in cands:
            sig = (cand[1], tuple(sorted(tuple(q) for q in (quads[i] for i in cand[2]))))
            if sig in refused:
                continue
            for pts, els in _layouts(xy, quads, cand, net, held, p, outline, wide):
                st = judge(pts, els)
                bends = st["m"].get("kinks_all_over_30", 0) - cur["m"].get("kinks_all_over_30", 0)
                if no_worse(st, cur) and cand[0] > BEND_COST * max(0, bends) and _narrowest(pts, els) >= wide - 0.5:
                    xy, quads, cur, done = pts, els, st, True
                    at = (at & set(xy)) | set(cand[1])
                    break
            if done:
                break
            refused.add(sig)
        if not done:
            break
    return xy, quads, cur, len(at), n0 - len(quads), at
