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

from .lineturn import BEND, BEND_COST, _edges, BEST_OF, _key, on_lines, on_walls, pays, worth
from .outline import _shape, _shape_ok, known
from .shape_metrics import SKEW_BAD, STRIP_WIDE
from .tune import ask

MAX_TURNS = 60
RINGS = 2           # elements around the turn whose nodes settle
AGAIN = {"kinks45", "outline_gap", "outline_over"}          # the rules for which a second try with fewer nodes moving can help, see again()
SHIFT = 4           # rows: how far apart the two halves of a shifted row may be (see _shifted_rows)
SHIFT_TRIES = 25    # shifted rows judged per round, the largest saving first
STEPS = (40.0, 20.0, 10.0, 5.0)          # in: how far a free node may go in one step while it settles
BAD = SKEW_BAD - 1.0                       # deg off square from which a corner costs BAD_COSTS (at once, per deg more); a little early, for the steps are coarse
BAD_COSTS = 1.0, 0.4
STRIP = 3.0                                # ... and a strip of no width; it falls evenly to 0 at STRIP_WIDE
DEG = 180.0 / math.pi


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
    # The corner of an opening (or of a notch in the slab edge) needs no line beyond it: both its lines end there.
    corner = [s for s in sorted(net.rim) if len(net.nb[s]) == 4]
    ends = {**spare, **{(s, n): _spare(net, s, n, keep, walls) for s in corner for n in sorted(net.nb[s]) if len(net.own[_key(s, n)]) == 2}}
    for s in corner:
        both = [n for n in sorted(net.nb[s]) if ends.get((s, n))]
        if len(both) == 2:
            sets.append(((s,), [ends[s, n] for n in both]))
    # Two lines side by side that are needed up to s and e only (two corners of an opening, both edges of a strip between openings) end together:
    # the three rows beyond become one, and the bay at s-e is split in two.
    for (s, e), own in sorted(net.own.items()):
        for i in own:
            a, b = _across(quads[i], s, e)
            if ends.get((s, a)) and ends.get((e, b)) and not set(ends[s, a]) & set(ends[e, b]):
                sets.append(((s, e), [ends[s, a], ends[e, b]]))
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


def again(st, cur):
    """A move was refused. Is another try with fewer nodes moving worth it? Only when a single rule is worse and the nodes around the move decide it. Where a
    move breaks two rules, or takes the line away from a column or a wall, no other place of these nodes helps (0 of about 1,000 tries on 7 floors)."""
    worse = {k for k, n in st["profile"].items() if n > cur["profile"].get(k, 0)}
    return len(worse) == 1 and worse <= AGAIN


def _settle(pts, quads, hot, held, limit, outline=None, wide=0.0, rings=RINGS):
    """The free nodes of the new elements and of the elements around them move, a step at a time, to where the corners are nearest 90 deg, the lines
    straightest and no side is over the limit. Nodes in `held` stay; a node on the mesh edge slides along the slab edge when the outline is given (it never
    leaves it), else it stays. wide = no element should get narrower than this (see _narrowest). Returns the new points."""
    inc = collections.defaultdict(list)
    for q in quads:
        for u in q:
            inc[u].append(q)
    zone = set(hot)
    for _ in range(rings):
        zone = zone | {v for u in zone for q in inc[u] for v in q}
    net = _Net([q for q in quads if any(u in zone for u in q)])
    rim = {u for u in zone if inc[u] and u in net.rim}
    track = {}
    if outline is not None:
        for u in rim - set(held):
            t = outline.track(pts[u])
            if t is not None:
                track[u] = t
    free = sorted(u for u in zone if u not in held and (u not in rim or u in track))
    lines = {}
    for u in {v for f in free for v in net.nb[f]} | set(free):
        if u in net.rim:
            continue
        if len(net.nb[u]) == 4:
            lines[u] = sorted({_key(a, c) for a in net.nb[u] for c in [net.ahead(a, u)] if c is not None})
        elif len(net.nb[u]) == 3:
            lines[u] = None
    near = tuple(tuple(q) for q in quads if any(u in zone for u in q))
    here = tuple((u, pts[u]) for u in sorted({u for q in near for u in q}))
    return {**pts, **known((tuple((u, t.key) for u, t in sorted(track.items())), near, here, tuple(free), limit, wide), lambda: _settled(pts, inc, net, free, track, lines, limit, wide))}


def _settled(pts, inc, net, free, track, lines, limit, wide):
    """{free node: where it goes} of _settle."""
    P = dict(pts)
    dist, atan2, low = math.dist, math.atan2, limit - 3.0
    (jump, slope), strip = BAD_COSTS, 2.0 * STRIP_WIDE

    def turn(a, u, b):
        (ax, ay), (x, y), (bx, by) = P[a], P[u], P[b]
        g = abs((atan2(by - y, bx - x) - atan2(y - ay, x - ax)) * DEG)
        return 360.0 - g if g > 180.0 else g

    def three(u):                 # a node with three sides: the straightest pair is the line, the third one ends there
        a, b, c = net.nb[u]
        g = min(turn(a, u, b), turn(a, u, c), turn(b, u, c))
        return 15.0 + g / 2.0 if g > 43.0 else 0.0
    # of the lines at and around u only those that have u in them change when u moves
    straight = {u: [(a, v, b) for v in sorted(net.nb[u] | {u}) if lines.get(v) is not None for a, b in lines[v] if u in (a, v, b)] for u in free}
    ends = {u: [v for v in sorted(net.nb[u] | {u}) if v in lines and lines[v] is None] for u in free}
    # everything the cost at u depends on: when none of it moved since u found no better place with this step, it finds none again
    needs = {u: sorted({v for q in inc[u] for v in q} | {w for t in straight[u] for w in t} | {w for v in ends[u] for w in net.nb[v] | {v}}) for u in free}

    around4 = {u: [tuple(q) for q in inc[u]] for u in free}

    def cost(u, top):             # as soon as it is over the best so far the rest does not matter: no part is below zero (bay and turn are written out here: most of the time of a run goes here)
        t = 0.0
        for i, j, k, m in around4[u]:
            (ax, ay), (bx, by), (cx, cy), (dx, dy) = a, b, c, d = P[i], P[j], P[k], P[m]
            s0, s1, s2, s3 = dist(a, b), dist(b, c), dist(c, d), dist(d, a)
            most, least = max(s0, s1, s2, s3), min(s0, s1, s2, s3)
            z = 0.0
            if most > low:
                for s in (s0, s1, s2, s3):
                    if s > low:
                        z += 20.0 + (s - limit) / 5.0
                if t + z >= top:
                    return t + z
            ux, uy, vx, vy, wx, wy, zx, zy = bx - ax, by - ay, cx - bx, cy - by, dx - cx, dy - cy, ax - dx, ay - dy          # the four sides, one after the other
            for ox, oy, nx, ny in ((zx, zy, ux, uy), (ux, uy, vx, vy), (vx, vy, wx, wy), (wx, wy, zx, zy)):
                e = abs(atan2(ny * ox - nx * oy, -(nx * ox + ny * oy)) * DEG - 90.0)
                z += e * e / 900.0
                if e > BAD:
                    z += jump + (e - BAD) * slope
                    if e > 58.0:
                        z += 50.0 + e
                    if t + z >= top:
                        return t + z
            p, r = s0 + s2, s1 + s3
            if p > r:
                p, r = r, p
            if wide > 0.0 and wide - p / 2.0 > 0.01:
                z += 5.0 + wide - p / 2.0
            if p < strip:
                z += STRIP * (1.0 - p / strip)
            if r > 8.0 * p:
                z += r / max(1e-6, p) - 8.0
            if most > 10.0 * least:
                z += 2.0 * (most / max(1e-6, least) - 10.0)          # and no side shrinks to nothing (the limit is 15 to 1)
            t += z
            if t >= top:
                return t
        for i, v, k in straight[u]:
            (ax, ay), (x, y), (bx, by) = P[i], P[v], P[k]
            g = abs((atan2(by - y, bx - x) - atan2(y - ay, x - ax)) * DEG)
            if g > 180.0:
                g = 360.0 - g
            t += g * g / 400.0 + (15.0 + g / 3.0 if g > 43.0 else 4.0 if g > BEND else 0.0)
            if t >= top:
                return t
        for v in ends[u]:
            t += three(v)
        return t
    for step in STEPS:
        rests, ways = {}, [(dx * step, dy * step) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (0.7, 0.7), (-0.7, 0.7), (0.7, -0.7), (-0.7, -0.7))]
        for _ in range(4):
            moved = False
            for u in free:
                around = [P[v] for v in needs[u]]
                if rests.get(u) == around:
                    continue
                x, y = at = P[u]
                best = cost(u, math.inf) - 1e-6
                slide = track.get(u)
                for dx, dy in ways:
                    P[u] = (x + dx, y + dy) if slide is None else slide(x + dx, y + dy)
                    c = cost(u, best)
                    if c < best:
                        best, at = c - 1e-6, P[u]
                P[u] = at
                if at == (x, y):
                    rests[u] = around
                else:
                    moved = True
            if not moved:
                break
    return {u: P[u] for u in free}


def _ccw(q, xy):
    s = sum(xy[q[k]][0] * xy[q[(k + 1) % 4]][1] - xy[q[(k + 1) % 4]][0] * xy[q[k]][1] for k in range(4))
    return q if s > 0 else q[::-1]


def _too_sharp(cells, fixed, xy):
    """Is there a corner between three fixed nodes that no settling can open to 28-152 deg? The same answer whichever way round an element is listed."""
    return any({q[k - 1], q[k], q[(k + 1) % 4]} <= fixed and not 28.0 < _corner(xy[q[k - 1]], xy[q[k]], xy[q[(k + 1) % 4]]) < 152.0
               for q in (_ccw(c, xy) for c in cells) for k in range(4))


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


def _half(net, quads, i, a, b, banned):
    """The part of a row of elements that leaves element i through its side (a, b), up to the mesh edge: (rungs, elements), or None."""
    rungs, els = [(a, b)], []
    while True:
        i = next((j for j in net.own[_key(a, b)] if j != i), None)
        if i is None:
            return rungs, els
        if i in banned or i in els:
            return None
        a, b = _across(quads[i], a, b)
        els.append(i)
        rungs.append((a, b))


def _across(q, a, b):
    """The two nodes of q opposite its side a-b: (the one beside a, the one beside b)."""
    k = q.index(a)
    return (q[k - 1], q[(k + 2) % 4]) if q[(k + 1) % 4] == b else (q[(k + 1) % 4], q[(k + 2) % 4])


def _shifted_rows(quads, clash, walls):
    """The number of rows changes between two columns lines, and the rows were joined to the wrong ones: row 2 on the left runs up to row 1 on the right
    where a hand mesh takes it down to row 2, and an extra line crosses the floor for it.

        L0 ---- R0            L0 ---- R0        V = the strip of elements between the left and the right nodes. Row s ends at V from the left, row t
        L1 -.   R1            L1 ---- R1        from the right: their halves go, and the elements of V between them are joined one row over.
        L2 -.`- R2      ->    L2 ---- R2'
             `- R3

    Returns [(rungs that become one node, elements that go, {element of V: its new corners})]."""
    net = _Net(quads)
    out, seen = [], set()
    for start in sorted(e for e, o in net.own.items() if len(o) == 1):
        left, right, strip, i = [start[0]], [start[1]], [], net.own[start][0]
        while i is not None and i not in strip:
            strip.append(i)
            a, b = _across(quads[i], left[-1], right[-1])
            left.append(a)
            right.append(b)
            i = next((j for j in net.own[_key(a, b)] if j != i), None)
        if i is not None or _key(left[-1], right[-1]) in seen:
            continue
        seen.add(start)
        halves = {}
        for k, i in enumerate(strip):
            for side, u in (("L", left), ("R", right)):
                h = _half(net, quads, i, u[k], u[k + 1], set(strip))
                halves[side, k] = h if h is not None and not any(clash(*r) for r in h[0]) else None
        for s in range(len(strip)):
            for t in range(max(0, s - SHIFT), min(len(strip), s + SHIFT + 1)):
                a, b = halves["L", s], halves["R", t]
                if s == t or a is None or b is None or set(a[1]) & set(b[1]):
                    continue
                lo, hi = min(s, t), max(s, t)
                if any(_key(left[k], right[k]) in walls for k in range(lo + 1, hi + 1)):
                    continue
                cells = {}
                for k in range(lo, hi):
                    cells[strip[k]] = [left[k + 1], right[k], right[k + 1], left[k + 2]] if t > s else [left[k], right[k + 1], right[k + 2], left[k + 1]]
                out.append((a[0] + b[0], set(a[1]) | set(b[1]) | {strip[hi]}, cells))
    return out


def merge_rows(xy, quads, keep_pts, segs, p, judge, cur, no_worse, outline=None, log=None):
    """Two lines side by side, one through a column on the left and the other through a column on the right, are ONE line of a hand mesh, a little
    sloped. Every row of elements whose two lines never both hold something at the same place goes: each pair of nodes becomes the one that has to
    stay. The same for a row that runs from a step of the mesh edge (see _part_rows). The nodes around settle, then the judge decides as in run. Returns (xy, quads, judgement, rows merged, {node gone: node it became})."""
    from .post import _chords
    xy, quads, became = dict(xy), [list(q) for q in quads], {}
    rows, refused, wide = 0, set(), _narrowest(xy, quads)
    on = on_walls(xy, segs)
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
        lined = {e for e in _edges(quads) if on.get(e[0], set()) & on.get(e[1], set())}
        whole = [(r, e, {}, {}) for r, e in _chords(quads)] + [(r, e, s, {}) for r, e, s in _part_rows(quads)]
        for rungs, els, steps, cells in whole + ([(r, e, {}, c) for r, e, c in _shifted_rows(quads, clash, lined)] if p.row_shift else []):
            rungs = sorted(tuple(sorted(r)) for r in rungs)
            sig = (tuple(rungs), tuple(sorted(tuple(q) for q in cells.values())))
            if sig in refused:
                continue
            seen = [u for r in rungs for u in r]
            both = [r for r in rungs if clash(*r)]
            if both or len(set(seen)) != len(seen) or len(els) == len(quads):
                refused.add(sig)
                if log is not None:
                    log.append((len(els), "two fixed nodes in one place" if both else "row crosses itself", [tuple(round(v) for v in xy[u]) for r in both[:2] for u in r], len(both)))
                continue
            cands.append((-len(els), round(sum(math.dist(xy[a], xy[b]) for a, b in rungs) / len(rungs), 1), sig, els, steps, cells))
        done, tried = False, 0
        for neg, width, sig, els, steps, cells in sorted(cands, key=lambda t: (bool(t[5]),) + t[:3]):          # whole rows first
            to, pts = {}, dict(xy)
            for a, b in sig[0]:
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
                if i in cells:
                    new.append(_ccw([to.get(v, v) for v in cells[i]], pts) if len({to.get(v, v) for v in cells[i]}) == 4 else [0, 0, 0, 0])
                elif i not in els:
                    was, now = steps.get(i, (None, None))
                    new.append([to.get(v, v) for v in (now if u == was else u for u in q)])
            why = None
            if any(len(set(q)) != 4 for q in new):
                why = "an element folds"
            fixed = held | rim
            if why is None and any(q[k] in fixed and q[(k + 1) % 4] in fixed and math.dist(pts[q[k]], pts[q[(k + 1) % 4]]) > (p.edge_max_side if q[k] in rim or q[(k + 1) % 4] in rim else p.max_side) + 1e-6
                                   for q in new for k in range(4)):
                why = "side too long between fixed nodes"
            if why is None and cells:
                tight = _too_sharp([[to.get(v, v) for v in c] for c in cells.values()], fixed, pts)
                tried += 1
                why = "corner between fixed nodes too sharp" if tight else "over the tries" if tried > SHIFT_TRIES else None
                if tight:
                    tried -= 1
                if why == "over the tries":
                    break
            if why is None:
                used = {u for q in new for u in q}
                start = {u: v for u, v in pts.items() if u in used}
                for rings in range(RINGS, -1, -1):
                    pts = _settle(start, new, set(to.values()) & used, held if outline is not None else fixed, min(p.max_side, p.edge_max_side), outline, wide, rings)
                    thin = _narrowest(pts, new) < wide - 0.5
                    st = cur if thin else ask(judge, pts, new, cur)
                    if thin or no_worse(st, cur) or not again(st, cur):
                        break
                bends = st["m"].get("kinks_all_over_30", 0) - cur["m"].get("kinks_all_over_30", 0)
                if not thin and no_worse(st, cur) and (bends <= 0 or (not cells and -neg > BEND_COST * bends)):          # rows joined one over never add a visible bend
                    became = {**{u: to.get(v, v) for u, v in became.items()}, **to}
                    xy, quads, cur, done = pts, new, st, True
                    rows += 1
                    break
                why = "too thin" if thin else "judge " + ",".join(k for k, v in st["profile"].items() if v > cur["profile"].get(k, 0))
            refused.add(sig)
            if log is not None:
                log.append((-neg, why, width, [tuple(round(v) for v in xy[u]) for u in sig[0][0]]))
        if not done:
            break
    return xy, quads, cur, rows, became


def straighten(xy, quads, keep_pts, segs, p, judge, cur, no_worse, outline=None):
    """Straight lines and near-rectangles (owner 12-18). Where a line bends more than BEND or an element has a corner more than 30 deg off square, the
    free nodes there settle together. A step stays when no rule is worse and the bends and skewed corners weigh less. Returns (xy, judgement, steps)."""
    from . import shape_metrics as sm
    net = _Net(quads)
    held = {u for u, w in on_lines(xy, segs).items() if w or any(math.dist(xy[u], k) <= 0.5 for k in keep_pts)} | (net.rim if outline is None else set())

    def faults(pts):
        out = [(abs(k["turn"]), (k["node"],)) for k in sm.kink_passes(pts, quads, False)[0] if abs(k["turn"]) > BEND]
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
            if weight(new) >= weight(bad) - 0.05 or _narrowest(pts, quads) < wide - 0.5:
                continue
            st = ask(judge, pts, quads, cur)
            if no_worse(st, cur) and st["m"].get("kinks_all_over_30", 0) <= cur["m"].get("kinks_all_over_30", 0):
                xy, cur, bad, done = pts, st, new, True
                steps += 1
                break
        if not done:
            break
    return xy, cur, steps


def run(xy, quads, keep_pts, segs, p, judge, cur, no_worse, outline=None, cols=()):
    """Returns (xy, quads, judgement, lines turned, elements saved, ids of the turning nodes). keep_pts = points whose nodes must stay."""
    xy, quads = dict(xy), [list(q) for q in quads]
    keep = {u for u, q in xy.items() if any(math.dist(q, k) <= 0.5 for k in keep_pts)}
    on = on_lines(xy, segs)          # a node on a wall or beam never moves
    held = keep | {u for u, w in on.items() if w}
    n0, refused, at, wide = len(quads), set(), set(), _narrowest(xy, quads)
    for _ in range(MAX_TURNS):
        walls = {e for e in _edges(quads) if on[e[0]] & on[e[1]]}
        net, cands = _candidates(quads, keep, walls)
        done, found = False, []
        for cand in cands:
            sig = (cand[1], tuple(sorted(tuple(q) for q in (quads[i] for i in cand[2]))))
            if sig in refused:
                continue
            some = len(found)
            for pts, els in _layouts(xy, quads, cand, net, held, p, outline, wide):
                if _narrowest(pts, els) < wide - 0.5:
                    continue
                st = ask(judge, pts, els, cur)
                if no_worse(st, cur) and pays(cand[0], pts, els, xy, quads):
                    found.append((-worth(cand[0], pts, els, xy, quads, cols, p.spokes), len(found), pts, els, st, cand[1]))
            if len(found) >= BEST_OF:
                break
            if len(found) == some:
                refused.add(sig)
        if found:
            _, _, xy, quads, cur, x = min(found, key=lambda t: t[:2])
            at, done = (at & set(xy)) | set(x), True
        if not done:
            break
    return xy, quads, cur, len(at), n0 - len(quads), at
