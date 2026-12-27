"""
reshape.py - near-rectangles (owner rule: one element per bay, straight lines, then near rectangles, then the fewest elements): the last look at the shape of the elements.

The steps before this one take lines out of the mesh. What they leave behind can be an element with a corner far off square or a thin strip, where the same
nodes joined another way, or one element less, give near-rectangles. Around every element that has a price for its shape (shape_metrics.bay_price) four
things are tried:

    FLIP       two elements side by side are six nodes in a ring; the side between them can stand in two other places
    CLOSE      two opposite corners of an element become one node: the element goes
    PASS       the node on a slab corner goes along the slab edge and the next node of the edge takes the corner: a line that ran from a column into the corner,
               aslant to both edges, then ends on one of them
    SETTLE     the free nodes around it move only

The free nodes settle after each (crossturn._settle). The try that makes the mesh cheapest is kept: elements, bends, line ends, split
bays and shapes in the prices of the final pick, no rule worse than before (the judge of the final passes). Before and after
that the free nodes around all bad shapes are evened out in small steps (even_out): a side that comes to a square corner between two others can then halve it
exactly, where the larger steps leave 43 and 47 deg.
Rule M0: no column, wall end or slab corner goes without a node, no side along a wall goes. Fixed order: the same mesh gives the same answer.
"""
from __future__ import annotations

import collections
import math

from . import shape_metrics as sm
from .crossturn import _ccw, _narrowest, _Net, _settle
from .lineturn import BEND_COST, END_COST, _bends_and_ends, _key, on_walls
from .outline import _shape, _shape_ok, known
from .tune import SPLIT_COST, ask

MAX_MOVES = 60
LEAST_GAIN = 0.25    # elements: a try has to make the mesh cheaper by this much
JUDGED = 4           # tries per element shown to the judge, the cheapest first
RINGS = 2            # elements around a try whose nodes settle
FINE = (20.0, 10.0, 5.0, 2.0, 1.0, 0.4, 0.15, 0.05, 0.02)          # in: how far a node may go in one step while the shapes are evened out
FINE_ROUNDS = 30
SQUARE, SQUARE_ROUNDS = (40.0, 20.0, 10.0, 5.0, 2.5, 1.0, 0.4), 12          # the same for the last step (square_up): fewer, larger steps
SQUARE_PULL = 0.067  # elements per deg off square there: an element 30 deg off costs one
SQUARE_AIM = 14.7    # deg: it aims a little inside FAIR: aimed at FAIR itself, one element in 40 came to rest a hair over it
SQUARE_EACH = 1.0    # elements: what every element over that costs there, so one that can become a near rectangle does, and one that cannot gives way
SQUARE_LEVEL = 0.05  # elements: what a side more than SKEW_STRAIGHT deg off the nearest axis costs there (0.02 until 12-26: l02 and l04 fell short of the hand meshes on straight sides)
SQUARE_TURNS = 8     # rounds of the last step: the whole floor first, then stretch by stretch and element by element until none gets better
SQUARE_GIVE = 0.25   # elements: so much more may the shapes cost for every near rectangle won (near rectangles come before the fewest elements)
FAIR = 15.0          # deg off square: up to here a corner is as good as square
TILT = math.tan(math.radians(sm.SKEW_STRAIGHT))
LOOK = 1.0           # elements: from this price on the four things are tried around an element ...
PRICED = 0.3         # ... and from this one on the nodes around it are evened out


def _tries(quads, net, xy, i, clash, held, walls, corner=()):
    """[(what, elements that go, new elements, {node gone: node it became}, {node: where it goes first})] around element i. corner = the nodes on a slab corner and on nothing else."""
    out = [("settle", (), [], {}, {})]
    q = quads[i]
    for u in q:
        ends = [v for v in sorted(net.nb[u]) if len(net.own[_key(u, v)]) == 1] if u in corner else []
        inner = [v for v in sorted(net.nb[u]) if v not in ends]
        if len(ends) != 2 or not inner:
            continue
        for v, w in (ends, ends[::-1]):                # v takes the corner, u goes towards w, below the nodes it is tied to
            if v in held:
                continue
            (x, y), (a, b) = xy[u], xy[w]
            n = (a - x) ** 2 + (b - y) ** 2
            t = sum(((xy[k][0] - x) * (a - x) + (xy[k][1] - y) * (b - y)) / n for k in inner) / len(inner) if n > 1.0 else 0.0
            t = min(max(t, 0.2), 0.8)
            out.append(("pass", (), [], {}, {v: xy[u], u: (x + t * (a - x), y + t * (b - y))}))
    near = sorted({j for k in range(4) for j in net.own[_key(q[k - 1], q[k])]})
    for k in range(4):
        e = _key(q[k - 1], q[k])
        own = net.own[e]
        if len(own) != 2 or e in walls:
            continue
        ring = _ring(quads[own[0]], quads[own[1]], e)
        if ring is None:
            continue
        for t in (1, 2):
            out.append(("flip", own, [ring[t:t + 4], (ring + ring)[t + 3:t + 7]], {}, {}))
    for j in near:
        q = quads[j]
        for a, c in ((q[0], q[2]), (q[1], q[3])):
            if clash(a, c) or (a in net.rim and c in net.rim):
                continue
            if c in held and a not in held or (c in held) == (a in held) and c in net.rim and a not in net.rim:
                a, c = c, a
            out.append(("close", (j,), [], {c: a}, {}))
    return out


def _ring(a, b, e):
    """The six nodes around the two elements a and b that share the side e, starting at e[0], in the order of a; None when they share more."""
    if len(set(a) | set(b)) != 6:
        return None
    s = a.index(e[0])
    a = a[s:] + a[:s]
    if a[1] == e[1]:                    # a = e0 e1 x y: walk it the other way round, e0 y x e1
        a = [a[0], a[3], a[2], a[1]]
    s = b.index(e[1])
    b = b[s:] + b[:s]
    if b[1] == e[0]:
        b = [b[0], b[3], b[2], b[1]]
    return [a[0], a[1], a[2], a[3], b[1], b[2]]


def _doublets(quads, held):
    """An inner node with two sides only stands between two elements that are one: they become one. None when that node has to stay."""
    while True:
        around = collections.defaultdict(list)
        for i, q in enumerate(quads):
            for u in q:
                around[u].append(i)
        for u, els in sorted(around.items()):
            if len(els) == 2 and len(set(quads[els[0]]) & set(quads[els[1]])) == 3:
                a, b = quads[els[0]], quads[els[1]]
                if u in held:
                    return None
                x = next(v for v in b if v not in a)
                new = [x if v == u else v for v in a]
                quads = [q for k, q in enumerate(quads) if k not in els] + [new]
                break
        else:
            return quads


def _held(xy, keep_pts, segs):
    """({node: walls it stands on}, nodes on a kept point, nodes that never move)"""
    on = on_walls(xy, segs)
    point = {u for u, q in xy.items() if any(math.dist(q, k) <= 0.5 for k in keep_pts)}
    return on, point, point | {u for u in xy if on[u]}


def tilted(P, a, b):
    """Is the side between these two nodes more than SKEW_STRAIGHT deg off the nearest axis?"""
    dx, dy = abs(P[a][0] - P[b][0]), abs(P[a][1] - P[b][1])
    return min(dx, dy) > TILT * max(dx, dy)


def _fine(xy, quads, free, track, limit, at_columns=(), rings=None, steps=FINE, rounds=FINE_ROUNDS, pull=0.02, fair=FAIR, each=0.0, slim=0.0, level=0.0):
    """The free nodes move, in ever smaller steps, to where the prices of the shapes and the bends around them are lowest. Unlike crossturn._settle, which wants every
    corner near 90 deg, this looks at the worst corner of each element only: that is what the element is priced by. No line gets a bend over 45 deg, and no column
    (at_columns = their nodes) loses its line up or across. each = what an element over fair costs on top of its price, slim = the width (in) no element
    goes below, level = the price of a side that is not straight up or across. Returns the new points."""
    from .engine import LINE_AXIS_DEG
    RECT_TOL, SKEW_FREE, SKEW_BAD, STRIP_WIDE, STRIP_COST, too_bad = sm.RECT_TOL, sm.SKEW_FREE, sm.SKEW_BAD, sm.STRIP_WIDE, sm.STRIP_COST, sm.SKEW_BAD + sm.ANGLE_TOL / 2.0
    P, own = dict(xy), collections.defaultdict(list)
    for q in quads:
        for u in q:
            own[u].append(q)
    lines = collections.defaultdict(list)
    for t in sm.kink_passes(xy, rings or quads, False)[0]:
        n = t["node"]
        a, b = ((e[0] if e[1] == n else e[1]) for e in t["edges"])
        for u in (a, n, b):
            lines[u].append((a, n, b))
    dist, atan2, deg, tilt = math.dist, math.atan2, 180.0 / math.pi, math.sin(math.radians(LINE_AXIS_DEG - 0.05))
    sides, crosses = collections.defaultdict(set), collections.defaultdict(list)
    for q in quads:
        for k in range(4):
            sides[q[k]].add(q[k - 1])
            sides[q[k - 1]].add(q[k])

    def crossed(c):
        """Has the node a side near upright and one near level?"""
        x, y = P[c]
        up = level = False
        for v in sides[c]:
            dx, dy = abs(P[v][0] - x), abs(P[v][1] - y)
            far = math.hypot(dx, dy) * tilt
            up, level = up or dx < far, level or dy < far
        return up and level
    for c in at_columns:
        if crossed(c):
            for u in sides[c]:
                crosses[u].append(c)

    around4 = {u: [tuple(q) for q in own[u]] for u in free}

    def cost(u, top):          # the prices of the elements, then the bends (written out in one piece: much of the time of a run goes here)
        t = 0.0
        for i, j, k, m in around4[u]:
            a, b, c, d = P[i], P[j], P[k], P[m]
            s0, s1, s2, s3 = dist(a, b), dist(b, c), dist(c, d), dist(d, a)
            most, least = max(s0, s1, s2, s3), min(s0, s1, s2, s3)
            if least < 1.0:
                t += 1e6
                if t >= top:
                    return t
                continue
            ux, uy, vx, vy, wx, wy, zx, zy = b[0] - a[0], b[1] - a[1], c[0] - b[0], c[1] - b[1], d[0] - c[0], d[1] - c[1], a[0] - d[0], a[1] - d[1]
            o = max(abs(atan2(uy * zx - ux * zy, -(ux * zx + uy * zy)) * deg - 90.0), abs(atan2(vy * ux - vx * uy, -(ux * vx + uy * vy)) * deg - 90.0),
                    abs(atan2(wy * vx - wx * vy, -(vx * wx + vy * wy)) * deg - 90.0), abs(atan2(zy * wx - zx * wy, -(wx * zx + wy * zy)) * deg - 90.0))
            z = 0.0
            if o > fair:
                z = each + pull * (o - fair)
                if o > RECT_TOL:
                    z += 0.02 * (o - RECT_TOL) + 0.08 * max(0.0, o - SKEW_FREE)
                    if o > too_bad:
                        z += 2.0 + 0.5 * (o - SKEW_BAD) + (50.0 if o > 59.0 else 0.0)
            w = min(s0 + s2, s1 + s3) / 2.0
            if w < STRIP_WIDE:
                z += STRIP_COST * (1.0 - w / STRIP_WIDE)
            if w < slim:
                z += 5.0 + slim - w
            if most > limit - 0.5:
                z += 20.0 + most - limit
            if most > 10.0 * least:
                z += 5.0 * (most / least - 10.0)
            t += z
            if t >= top:
                return t
        for i, n, k in lines[u]:
            (ax, ay), (x, y), (bx, by) = P[i], P[n], P[k]
            g = abs((atan2(by - y, bx - x) - atan2(y - ay, x - ax)) * deg)
            if g > 180.0:
                g = 360.0 - g
            t += g * g / 1800.0 + (3.0 if g > 29.9 else 0.0) + (50.0 if g > 44.99 else 0.0)
            if t >= top:
                return t
        for c in crosses[u]:
            if not crossed(c):
                t += 50.0
        if level:
            t += level * sum(tilted(P, u, v) for v in sides[u])
        return t
    needs = {u: sorted({v for q in own[u] for v in q} | {v for t in lines[u] for v in t} | {v for c in crosses[u] for v in sides[c]}) for u in free}

    def find():
        for step in steps:
            rests, ways = {}, [(step * math.cos(k * math.pi / 6.0), step * math.sin(k * math.pi / 6.0)) for k in range(12)]
            for _ in range(rounds):
                moved = False
                for u in free:
                    around = [P[v] for v in needs[u]]
                    if rests.get(u) == around:
                        continue
                    x, y = at = P[u]
                    best, slide = cost(u, math.inf) - 1e-9, track.get(u)
                    for dx, dy in ways:
                        P[u] = (x + dx, y + dy) if slide is None else slide(x + dx, y + dy)
                        c = cost(u, best)
                        if c < best:
                            best, at = c - 1e-9, P[u]
                    P[u] = at
                    if at == (x, y):
                        rests[u] = around
                    else:
                        moved = True
                if not moved:
                    break
        return {u: P[u] for u in free}
    key = None if any(track.get(u) is not None and not hasattr(track[u], "key") for u in free) else (
        "fine", tuple(free), tuple((u, track[u].key) for u in free if track.get(u) is not None), tuple(tuple(around4[u]) for u in free), tuple(tuple(lines[u]) for u in free),
        tuple(tuple((c, tuple(sides[c])) for c in crosses[u]) for u in free), tuple(tuple(sides[u]) for u in free) if level else None,
        tuple((v, P[v]) for v in sorted({v for u in free for v in needs[u]})), limit, tuple(steps), rounds, pull, fair, each, slim, level)
    return {**xy, **(known(key, find) if key else find())}


def even_out(xy, quads, keep_pts, segs, p, judge, cur, no_worse, outline=None, cols=(), rings=None):
    """The free nodes around every element with a price for its shape move a little (_fine), all at once, and where the judge refuses that, group by group.
    Kept only when the shapes cost less and no line bends over 30 deg that did not. Returns (xy, judgement)."""
    bad = [q for q in quads if sm.bay_price([xy[u] for u in q]) >= PRICED]
    if not bad:
        return xy, cur
    net, held, wide = _Net(quads), _held(xy, keep_pts, segs)[2], _narrowest(xy, quads)
    columns = sorted(u for u, q in xy.items() if any(math.dist(q, (c["x"], c["y"])) <= 0.5 for c in cols))
    groups = []
    for q in bad:                      # elements that share a node settle together
        mine = [g for g in groups if g & set(q)]
        groups = [g for g in groups if g not in mine] + [set(q).union(*mine)]
    groups.sort(key=min)

    def price(P):
        return sm.shape_costs(P, quads)["shape_price"]
    for some, edge in [(groups, True), (groups, False)] + ([([g], True) for g in groups] if len(groups) > 1 else []):          # edge: may nodes slide along the slab edge
        hot = set().union(*some)
        near = {u for q in quads if hot & set(q) for u in q} - held
        track = {u: outline.track(xy[u]) for u in sorted(near & net.rim)} if edge and outline is not None else {}
        free = sorted(u for u in near if u not in net.rim or track.get(u) is not None)
        P = _fine(xy, quads, free, track, min(p.max_side, p.edge_max_side), columns, rings)
        if price(P) > price(xy) - 0.05 or _narrowest(P, quads) < wide - 0.5:
            continue
        st = ask(judge, P, quads, cur)
        if no_worse(st, cur) and st["m"].get("kinks_all_over_30", 0) <= cur["m"].get("kinks_all_over_30", 0):
            xy, cur = P, st
            if some is groups:
                break
    return xy, cur


def square_up(xy, quads, keep_pts, segs, p, judge, cur, no_worse, outline=None, cols=(), rings=None):
    """The last step: no element comes or goes, but every free node may move a little so that more elements are near rectangles (every corner within FAIR of square) and the
    lines run straighter. The hand meshes have 70 % near rectangles on the tower floors, the tool had 60 %. Taken for the whole floor or for one stretch of elements at a time,
    and only when there are more near rectangles, or as many and more sides straight up or across, the shapes cost at most SQUARE_GIVE more for each near rectangle won, and there is no split bay, bad shape, thin strip or line bent over 30 deg more than before. After the first round the elements still off
    square are tried one by one. Returns (xy, judgement)."""
    def off(P):
        return [q for q in quads if sm.worst_corner([P[u] for u in q]) > FAIR]
    if not off(xy):
        return xy, cur
    net, held, wide = _Net(quads), _held(xy, keep_pts, segs)[2], _narrowest(xy, quads)
    columns = sorted(u for u, q in xy.items() if any(math.dist(q, (c["x"], c["y"])) <= 0.5 for c in cols))

    def stretches():
        """The elements off square now; those that share a node settle together."""
        out = []
        for q in off(xy):
            mine = [g for g in out if g & set(q)]
            out = [g for g in out if g not in mine] + [set(q).union(*mine)]
        return sorted(out, key=min)

    def worth(P):
        c = sm.shape_costs(P, quads)
        return (len(off(P)), sum(tilted(P, *e) for e in sorted(net.own))), c["shape_price"], (sm.split_bays(P, quads, cols)[0] if cols else 0, c["elements_skew_over_45"], c["thin_strips"])
    beside = collections.defaultdict(list)          # node on the mesh edge: the next ones along that edge
    for a, b in (e for e, o in net.own.items() if len(o) == 1):
        beside[a].append(b)
        beside[b].append(a)

    def leaves(P, u, slide):
        """How far the mesh edge on both sides of node u runs off the slab edge (in)."""
        at = [(P[u][0] + t * (P[v][0] - P[u][0]), P[u][1] + t * (P[v][1] - P[u][1])) for v in beside[u] for t in (0.25, 0.5, 0.75)]
        return max((math.dist(slide(*q), q) for q in at), default=0.0)

    def settled(hot, edge):
        """(points, judgement) when the nodes around these elements have moved, or None. A move that is refused is tried again with the nodes held that took the mesh edge
        off the slab edge: on l04 one of them lost the whole floor 13 near rectangles."""
        near, stay = {u for q in quads if hot & set(q) for u in q} - held, set()
        while True:
            track = {u: outline.track(xy[u]) for u in sorted((near & net.rim) - stay)} if edge and outline is not None else {}
            free = sorted(u for u in near if u not in net.rim or track.get(u) is not None)
            P = _fine(xy, quads, free, track, min(p.max_side, p.edge_max_side), columns, rings, SQUARE, SQUARE_ROUNDS, SQUARE_PULL, SQUARE_AIM, SQUARE_EACH, wide, SQUARE_LEVEL)
            (n, a, c), (m, b, d) = worth(P), worth(xy)
            if n >= m or a > b + 0.01 + SQUARE_GIVE * (m[0] - n[0]) or any(u > v for u, v in zip(c, d)) or _narrowest(P, quads) < wide - 0.5:
                return None
            st = ask(judge, P, quads, cur)
            if no_worse(st, cur) and st["m"].get("kinks_all_over_30", 0) <= cur["m"].get("kinks_all_over_30", 0):
                return P, st
            gone = {u for u, slide in track.items() if slide is not None and P[u] != xy[u] and leaves(P, u, slide) > leaves(xy, u, slide) + 0.5}
            if not gone:
                return None
            stay |= gone
    for turn in range(SQUARE_TURNS):
        better, groups = False, stretches()
        for some, edge in [(groups, True), (groups, False)] + ([([g], True) for g in groups] if len(groups) > 1 else []) + ([([set(q)], True) for q in off(xy)] if turn else []):
            got = settled(set().union(*some), edge)
            if got is not None:
                (xy, cur), better = got, True
                if some is groups:
                    break
        if turn and not better or not off(xy):
            break
    return xy, cur


def run(xy, quads, keep_pts, segs, p, judge, cur, no_worse, outline=None, cols=(), log=None):
    """Returns (xy, quads, judgement, moves made, {node gone, or no longer on its slab corner: the node that stands there now})."""
    xy, quads, became = dict(xy), [list(q) for q in quads], {}
    xy, cur = even_out(xy, quads, keep_pts, segs, p, judge, cur, no_worse, outline, cols)
    moves, refused, wide = 0, set(), _narrowest(xy, quads)
    limit = min(p.max_side, p.edge_max_side)

    def total(pts, els):
        b, e = _bends_and_ends(pts, els)
        return len(els) + BEND_COST * b + END_COST * e + sm.shape_costs(pts, els)["shape_price"] + (SPLIT_COST * sm.split_bays(pts, els, cols)[0] if cols else 0)
    now = total(xy, quads)
    while moves < MAX_MOVES:
        on, point, held = _held(xy, keep_pts, segs)
        net = _Net(quads)
        walls = {e for e in net.own if on[e[0]] & on[e[1]]}

        def clash(a, b):
            if a not in held or b not in held:
                return False
            return (a in point and b in point) or (b not in point and not on[b] <= on[a]) or (a not in point and not on[a] <= on[b])

        def lim(q):
            return p.edge_max_side if any(u in net.rim for u in q) else p.max_side
        corner = {u for u in net.rim if outline is not None and u in point and not on[u] and any(math.dist(xy[u], k) <= 0.5 for k in outline.corners)
                  and not any(math.dist(xy[u], (c["x"], c["y"])) <= 0.5 for c in cols)}
        bad = sorted(((-round(sm.bay_price([xy[u] for u in q]), 3), i) for i, q in enumerate(quads)))
        done = False
        for w, i in bad:
            if w > -LOOK:
                break
            sig = tuple((round(xy[u][0], 1), round(xy[u][1], 1)) for u in quads[i])
            if sig in refused:
                continue
            got = []
            for n, (what, gone, new, to, put) in enumerate(_tries(quads, net, xy, i, clash, held, walls, corner)):
                els = [[to.get(u, u) for u in q] for k, q in enumerate(quads) if k not in gone] + new
                if to:
                    els = _doublets(els, held)
                if not els or any(len(set(q)) != 4 for q in els):
                    continue
                used = {u for q in els for u in q}
                hot = set(quads[i]) & used | {u for q in new for u in q} | set(to.values()) | set(put)
                pts = {u: v for u, v in xy.items() if u in used}
                for c, a in to.items():
                    if a not in held and a not in net.rim:
                        pts[a] = ((xy[a][0] + xy[c][0]) / 2, (xy[a][1] + xy[c][1]) / 2)
                els = [q if k < len(els) - len(new) else _ccw(q, pts) for k, q in enumerate(els)]
                stay, hand = held, to
                if put:
                    slide = outline.track(xy[next(u for u in put if u in corner)])
                    if slide is None:
                        continue
                    for u, at in put.items():
                        pts[u] = slide(*at) if u in corner else at
                    stay = held - set(put) | {u for u in put if u not in corner}
                    hand = {u: v for u in put if u in corner for v in put if v != u}          # the node that takes the corner is the original one now
                P = _settle(pts, els, hot, stay if outline is not None else held | net.rim, limit, outline, 0.0, RINGS)
                mine = [q for q in els if hot & set(q)]
                if not all(_shape_ok(_shape([P[u] for u in q], lim(q))) for q in mine) or _narrowest(P, els) < wide - 0.5:
                    continue
                t = total(P, els)
                if t < now - LEAST_GAIN:
                    got.append((round(t, 3), n, what, P, els, hand))
            for t, _, what, P, els, hand in sorted(got, key=lambda g: g[:2])[:JUDGED]:
                st = ask(judge, P, els, cur)
                if no_worse(st, cur):
                    if log is not None:
                        log.append((what, round(now, 1), t, len(quads), len(els), [tuple(round(v) for v in xy[u]) for u in quads[i]]))
                    became = {**{u: hand.get(v, v) for u, v in became.items()}, **hand}
                    xy, quads, cur, now, done = P, els, st, t, True
                    moves += 1
                    break
                if log is not None:
                    log.append(("refused " + what, round(now, 1), t, {k: v for k, v in st["profile"].items() if v > cur["profile"].get(k, 0)}, [tuple(round(v) for v in xy[u]) for u in quads[i]]))
            if done:
                break
            refused.add(sig)
        if not done:
            break
    if moves:
        xy, cur = even_out(xy, quads, keep_pts, segs, p, judge, cur, no_worse, outline, cols)
    return xy, quads, cur, moves, became
