"""
seams.py - one element per bay with at most four elements at a node (owner rules 12-14 and 12-26): a row of elements goes that is not the same row all the way.

A line of a hand mesh passes through a column of one row and, a bay further, through a column of the next row. Nearly no line ends inside the slab. So a row may go even
where both its lines hold a column at some place: there the row that goes steps up or down to a row that is free, as often as it has to.

        L0 ---- R0            L0 ---- R0        the way through: from the rung L1-L2 straight on would be R1-R2, but both hold a column. It steps to R2-R3:
        L1 ---- R1      ->    L* -.   R1        L1 = L2 = L*, R2 = R3 = R*, and the two elements between become one: L*, R1, R*, L3.
        L2 ---- R2            L3   `- R*
        L3 ---- R3

Every way starts and ends on the mesh edge. No node gets more elements than it had, no line ends, no element is added. The cheapest way from every side of the mesh edge
is looked for (Dijkstra; the price is what the shapes around it cost more), the nodes around settle, the judge of the final passes decides, and a row goes only when it is
worth more than it costs (lineturn.worth). Rule M0: columns, wall ends and slab corners stay. Fixed order: the same mesh gives the same answer.
"""
from __future__ import annotations

import collections
import heapq
import math

from .crossturn import RINGS, _Net, _across, _ccw, _narrowest, _settle, _too_sharp, again
from .lineturn import _edges, _key, on_walls, worth
from .shape_metrics import bay_price
from .tune import ask

STEP = 3            # rows a way may step over at one place
STEP_COST = 0.4     # elements: what each such step costs, so that a straight row goes first
LONG = 0.02         # ... and every bay of the way, so that no way is free
FOLD = 25.0         # ... and an element that would fold over before its nodes have settled
TRIES = 14          # ways judged per round, the best first
MOST = 80           # ... and as many when none of those is accepted
BEST_OF = 3         # of the first ones accepted this many are weighed against each other
MAX_ROWS = 40
LAST = 3            # rounds of last()


def _price(c, limit, firm=(False,) * 4):
    """What an element with these corners costs, before its free nodes have settled; inf when nothing can settle it: a side over the limit between two nodes that
    cannot move (firm), or a corner between three of them that is far off square."""
    for k in range(4):
        if firm[k - 1] and firm[k]:
            if math.dist(c[k - 1], c[k]) > limit:
                return math.inf
            if firm[(k + 1) % 4] and not 28.0 < _corner_of(c[k - 1], c[k], c[(k + 1) % 4]) < 152.0:
                return math.inf
    area = sum(c[k - 1][0] * c[k][1] - c[k][0] * c[k - 1][1] for k in range(4))
    turns = [(c[k][0] - c[k - 1][0]) * (c[(k + 1) % 4][1] - c[k][1]) - (c[k][1] - c[k - 1][1]) * (c[(k + 1) % 4][0] - c[k][0]) for k in range(4)]
    if any(t * area <= 0 for t in turns):
        return FOLD
    return min(FOLD, bay_price(c) + sum(max(0.0, math.dist(c[k - 1], c[k]) - limit) for k in range(4)) / 40.0)


def _corner_of(a, b, c):
    v, w = (a[0] - b[0], a[1] - b[1]), (c[0] - b[0], c[1] - b[1])
    return math.degrees(abs(math.atan2(v[0] * w[1] - v[1] * w[0], v[0] * w[0] + v[1] * w[1])))


def _ways(xy, quads, held, point, on, walls, limit):
    """The cheapest ways from every side of the mesh edge to others: [(price, rungs, elements that go, {element: its new corners})], the best saving first."""
    net = _Net(quads)

    def clash(a, b):
        if a not in held or b not in held:
            return False
        return (a in point and b in point) or (b not in point and not on[b] <= on[a]) or (a not in point and not on[a] <= on[b])

    def one(a, b):
        """Where the node stands that a and b become."""
        if b in point or (a not in point and ((b in held) > (a in held) or ((b in held) == (a in held) and b in net.rim and a not in net.rim))):
            a, b = b, a
        if (a in held) == (b in held) and a not in point and (a in net.rim) == (b in net.rim):
            return (xy[a][0] + xy[b][0]) / 2, (xy[a][1] + xy[b][1]) / 2
        return xy[a]
    fixed = held | net.rim
    was = [_price([xy[u] for u in q], limit) for q in quads]
    at, memo = {}, {}

    def spot(r):
        k = _key(*r)
        if k not in at:
            # a side through the slab from one mesh edge to another cannot become a point: the slab would be cut in two there
            at[k] = None if clash(*k) or (k[0] in net.rim and k[1] in net.rim and len(net.own[k]) == 2) else (one(*k), k[0] in fixed or k[1] in fixed)          # (where, can it not move)
        return at[k]

    def beyond(i, a, b, pa, pb):
        """What the element on the other side of a-b costs more when a and b go to pa and pb."""
        o = [j for j in net.own[_key(a, b)] if j != i]
        return _price([pa[0] if u == a else pb[0] if u == b else xy[u] for u in quads[o[0]]], limit,
                      [pa[1] if u == a else pb[1] if u == b else u in fixed for u in quads[o[0]]]) - was[o[0]] if o else 0.0

    def steps(r, i):
        """From rung r = (u, v) into element i: [(price, next rung, element after it, elements that go, {element: corners})]."""
        if (r, i) in memo:
            return memo[r, i]
        u, v = r
        left, out = spot(r), []
        a, b = _across(quads[i], u, v)
        right = spot((a, b))
        if right is not None:
            out.append((max(0.0, beyond(i, v, b, left, right) + beyond(i, u, a, left, right) - was[i]) + LONG, (a, b), i, (i,), {}))
        for up in (True, False):
            lo, hi = (u, v) if up else (v, u)
            c, d = (a, b) if up else (b, a)          # lo-c is the side of i away from the step, hi-d the one it steps over
            j, cells, cost, first = i, {}, STEP_COST - was[i], True
            for _ in range(STEP):
                if _key(hi, d) in walls:
                    break
                nxt = [k for k in net.own[_key(hi, d)] if k != j]
                if not nxt or nxt[0] in cells:
                    break
                k = nxt[0]
                w, e = _across(quads[k], hi, d)
                goal = spot((d, e))
                # element j: its corners after the step are hi (one with lo in the first), c, d, w
                here = left if first else (xy[hi], hi in fixed)
                cells = {**cells, j: (hi, c, d, w)}
                cost += STEP_COST - was[k]
                if goal is not None:
                    more = _price([here[0], xy[c], goal[0], xy[w]], limit, [here[1], c in fixed, goal[1], w in fixed]) \
                        + beyond(k, w, e, (xy[w], w in fixed), goal) + beyond(i, lo, a if up else b, left, (xy[a if up else b], (a if up else b) in fixed))
                    out.append((max(0.0, cost + more) + LONG, (d, e) if up else (e, d), k, tuple([k]), dict(cells)))
                cost += _price([here[0], xy[c], xy[d], xy[w]], limit, [here[1], c in fixed, d in fixed, w in fixed])
                if cost == math.inf:
                    break
                hi, c, d, j, first = w, d, e, k, False
        out = [t for t in out if t[0] < math.inf]
        memo[r, i] = out
        return out
    found, seen = [], set()
    for start in sorted(e for e, o in net.own.items() if len(o) == 1):
        if spot(start) is None:
            continue
        i0 = net.own[start][0]
        best, back, heap, n, ends = {(start, i0): 0.0}, {}, [(0.0, 0, (start, i0))], 0, []
        while heap:
            c, _, s = heapq.heappop(heap)
            if c > best.get(s, math.inf):
                continue
            r, i = s
            for cost, to, last, gone, cells in steps(r, i):
                o = [k for k in net.own[_key(*to)] if k != last]
                t = (to, o[0] if o else None)
                if c + cost < best.get(t, math.inf) - 1e-9:
                    best[t], back[t] = c + cost, (s, gone, cells)
                    if o:
                        n += 1
                        heapq.heappush(heap, (c + cost, n, t))
                    else:
                        ends.append(t)
        for t in sorted(set(ends)):
            rungs, gone, cells, s, ok = [t[0]], set(), {}, t, True
            while s in back:
                s, g, more = back[s]
                rungs.append(s[0])
                ok = ok and not (gone & set(g)) and not (set(more) & set(cells))
                gone |= set(g)
                cells.update(more)
            nodes = [u for r in rungs for u in r]
            sig = tuple(sorted(_key(*r) for r in rungs))
            if ok and not gone & set(cells) and len(set(nodes)) == len(nodes) and len(gone) < len(quads) and sig not in seen:
                seen.add(sig)
                found.append((best[t], sig, gone, cells))
    return sorted(found, key=lambda t: (round(t[0] - len(t[2]), 6), t[1]))


def last(xy, quads, original, hold, segs, p, judge, cur, no_worse, outline, cols):
    """The very end of the final passes. Lines have ended at walls by now, so another row may be spare: rows go, the shapes settle and lines stop at walls again, as long
    as that takes a row. Returns (xy, quads, original, judgement, rows gone, moves at walls)."""
    from . import reshape, wallstop
    rows, moves, refused = 0, 0, set()
    for _ in range(LAST if p.row_shift and p.line_turns else 0):
        xy, quads, cur, n, became = run(xy, quads, hold, segs, p, judge, cur, no_worse, outline, cols, refused=refused)          # what was refused is not tried in every round again
        if not n:
            break
        original = {became.get(u, u) for u in original}
        xy, quads, cur, _, became = reshape.run(xy, quads, hold, segs, p, judge, cur, no_worse, outline, cols)
        original = {became.get(u, u) for u in original}
        xy, quads, cur, m = wallstop.run(xy, quads, hold, segs, p, judge, cur, no_worse, outline, cols)
        rows, moves = rows + n, moves + m
    return xy, quads, original, cur, rows, moves


def run(xy, quads, keep_pts, segs, p, judge, cur, no_worse, outline=None, cols=(), log=None, refused=None):
    """refused = the ways that need no other try; those refused here are added. Returns (xy, quads, judgement, rows gone, {node gone: node it became})."""
    xy, quads, became, rows = dict(xy), [list(q) for q in quads], {}, 0
    on = on_walls(xy, segs)
    point = {u for u, q in xy.items() if any(math.dist(q, k) <= 0.5 for k in keep_pts)}
    held = point | {u for u in xy if on[u]}
    wide, refused = _narrowest(xy, quads), set() if refused is None else refused
    limit = min(p.max_side, p.edge_max_side)
    while rows < MAX_ROWS:
        walls = {e for e in _edges(quads) if on.get(e[0], set()) & on.get(e[1], set())}
        rim = _Net(quads).rim
        fixed = held | rim
        found, tried = [], 0
        for price, sig, gone, cells in _ways(xy, quads, held, point, on, walls, limit):
            if tried >= TRIES and found or tried >= MOST or len(found) >= BEST_OF:
                break
            mark = (sig, tuple(sorted(cells.values())))
            if mark in refused:
                continue
            to, pts = {}, dict(xy)
            for a, b in sig:
                if b in point or (a not in point and ((b in held) > (a in held) or ((b in held) == (a in held) and b in rim and a not in rim))):
                    a, b = b, a
                to[b] = a
                if (a in held) == (b in held) and a not in point and (a in rim) == (b in rim):
                    pts[a] = ((xy[a][0] + xy[b][0]) / 2, (xy[a][1] + xy[b][1]) / 2)
            new = [[to.get(v, v) for v in cells.get(i, q)] for i, q in enumerate(quads) if i not in gone]
            why = None
            if any(len(set(q)) != 4 for q in new):
                why = "an element folds"
            elif any(q[k] in fixed and q[(k + 1) % 4] in fixed and math.dist(pts[q[k]], pts[q[(k + 1) % 4]]) > (p.edge_max_side if q[k] in rim or q[(k + 1) % 4] in rim else p.max_side) + 1e-6
                     for q in new for k in range(4)):
                why = "side too long between fixed nodes"
            elif _too_sharp([[to.get(v, v) for v in c] for c in cells.values()], fixed, pts):
                why = "corner between fixed nodes too sharp"
            if why is None:
                tried += 1
                new = [_ccw(q, pts) for q in new]
                used = {u for q in new for u in q}
                start = {u: v for u, v in pts.items() if u in used}
                for rings in range(RINGS, -1, -1):
                    pts = _settle(start, new, set(to.values()) & used, held if outline is not None else fixed, limit, outline, wide, rings)
                    thin = _narrowest(pts, new) < wide - 0.5
                    st = cur if thin else ask(judge, pts, new, cur)
                    if thin or no_worse(st, cur) or not again(st, cur):
                        break
                if thin:
                    why = "too thin"
                elif not no_worse(st, cur):
                    why = "judge " + ",".join(k for k, v in st["profile"].items() if v > cur["profile"].get(k, 0))
                else:
                    w = worth(len(gone), pts, new, xy, quads, cols, p.spokes)
                    if w > 0:
                        found.append((-w, len(found), pts, new, st, to))
                    else:
                        why = f"not worth it {w}"
            if why:
                refused.add(mark)
                if log is not None:
                    log.append((round(price, 1), len(gone), len(cells), [tuple(round(v) for v in xy[u]) for r in (sig[0], sig[-1]) for u in r], why))
        if not found:
            break
        w, _, xy, quads, cur, to = min(found, key=lambda t: t[:2])
        if log is not None:
            log.append(("TAKEN", w, len(quads)))
        became = {**{u: to.get(v, v) for u, v in became.items()}, **to}
        rows += 1
    return xy, quads, cur, rows, became
