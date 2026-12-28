"""
lanes.py - one element per bay (owner rule 12-14), third step: three rows side by side become ONE where the two lines between them are not needed.

The two edges of a strip of slab between openings, or the two corners of an opening, need a line each. Beyond that place the columns stand on fewer
rows, but every line still runs on and picks up a column somewhere, so no line looks spare. A hand mesh ends the two lines together:

        t ---- t' ---- t"          t ----- T ----- T'         station: the four nodes t s e d of the three rows, one behind the other
        s ---- s' ---- s"          s -.    |       |          at every station that goes, the four nodes become two (T, D): a column, a wall end
        e ---- e' ---- e"    ->    e --`-- |       |          or a slab corner among them stays where it is, so at most one of these may fall on
        d ---- d' ---- d"          d ----- D ----- D'         T and one on D. Which of the four go up and which go down is chosen station by station.

At an end inside the mesh the three rows close in the first bay (four elements around two new nodes, or two where its corners allow it); at the mesh edge
nothing is left over. The nodes around settle, then the
judge of the final passes decides. Three rows never become one at the price of a new visible bend for fewer elements alone: straight lines come first. One element per bay comes before
both, so a bend may be paid for (lineturn.pays) when a column bay that was split becomes one element. Which of two lanes goes first decides what is left to
join after it: see _better and post._join_lines.
Of a few lanes that cost no bend the one worth most in the prices of the final pick goes first (lineturn.worth).
Rule M0: no column, wall end or slab corner is moved or removed, and no line along a wall. Fixed order: the same mesh gives the same answer.
"""
from __future__ import annotations

import itertools
import math

from .crossturn import RINGS, _across, _ccw, _narrowest, _Net, _settle, again
from .lineturn import BEND_COST, _key, new_bends, on_walls, pays, worth, BEST_OF
from .outline import _shape, _shape_ok
from .tune import ask
from . import shape_metrics as sm

MAX_LANES = 40
TRIES = 30           # lanes judged per round, the largest saving first
GROUPS = ((1, 3), (2, 2), (3, 1))          # how many of t s e d become T, and how many D


def _ladders(net, quads):
    """Every run of three rows side by side: [(stations (t, s, e, d), cells [(i, j, k)], starts at the mesh edge, ends at the mesh edge)]."""
    def ahead(st, was):
        cells = []
        for a, b in zip(st, st[1:]):
            n = [i for i in net.own.get(_key(a, b), ()) if i not in was]
            if len(n) != 1:
                return None, len(n) == 0
            cells.append(n[0])
        if len(set(cells)) != 3:
            return None, False
        (t, s1), (s2, e1), (e2, d) = (_across(quads[i], a, b) for i, a, b in zip(cells, st, st[1:]))
        if s1 != s2 or e1 != e2 or len({t, s1, e1, d}) != 4:
            return None, False
        return ((t, s1, e1, d), tuple(cells)), False

    def edge(st):
        return all(len(net.own[_key(a, b)]) == 1 for a, b in zip(st, st[1:]))
    out, seen = [], set()
    for (s, e), own in sorted(net.own.items()):
        for i in own:                    # the middle element of a cell of the ladder: its neighbours over the two sides that lead on
            a, b = _across(quads[i], s, e)
            up = [j for j in net.own[_key(s, a)] if j != i]
            dn = [j for j in net.own[_key(e, b)] if j != i]
            if len(up) != 1 or len(dn) != 1 or up == dn:
                continue
            t, d = _across(quads[up[0]], s, a)[0], _across(quads[dn[0]], e, b)[0]
            st = (t, s, e, d)
            if len(set(st)) != 4:
                continue
            first = (up[0], i, dn[0])
            key = min(first, first[::-1])
            if key in seen:
                continue
            stations, cells, cur, was = [st], [], st, set()
            for turn in (0, 1):          # one way to the end, then from the start the other way
                while True:
                    nxt, _ = ahead(cur, was) if (cells or turn) else ahead(cur, (set(net.own[_key(t, s)]) | set(net.own[_key(s, e)]) | set(net.own[_key(e, d)])) - set(first))
                    if nxt is None or set(nxt[1]) & {c for q in cells for c in q}:
                        break
                    cur, was = nxt[0], set(nxt[1])
                    stations.append(cur)
                    cells.append(nxt[1])
                if not turn:
                    if not cells:
                        break
                    stations.reverse()
                    cells.reverse()
                    cur, was = stations[-1], set(cells[-1])
            if not cells:
                continue
            seen |= {min(c, c[::-1]) for c in cells}
            out.append((stations, cells, edge(stations[0]), edge(stations[-1])))
    return out


def _choose(xy, stations, clash):
    """Per station the way to split its four nodes over T and D that keeps the two lines straightest, or None where two fixed nodes would meet."""
    opts = []
    for st in stations:
        o = []
        for up, dn in GROUPS:
            sides = st[:up], st[up:]
            if not any(clash(a, b) for g in sides for a, b in itertools.combinations(g, 2)):
                o.append(sides)
        opts.append(o)
    return opts


def _path(xy, opts, at):
    """The choice per station with the least bending between them (shortest path). at(group) = where the group's node will stand."""
    best = [(0.0, (k,)) for k in range(len(opts[0]))]
    for i in range(1, len(opts)):
        nxt = []
        for k, (T, D) in enumerate(opts[i]):
            c = []
            for cost, path in best:
                U, E = opts[i - 1][path[-1]]
                a, b, u, v = at(T), at(D), at(U), at(E)
                along = max(1.0, (math.dist(a, u) + math.dist(b, v)) / 2)
                w = (a[0] - b[0], a[1] - b[1])
                n = max(1e-6, math.hypot(*w))
                slip = [((p[0] - q[0]) * w[0] + (p[1] - q[1]) * w[1]) / n / along for p, q in ((a, u), (b, v))]
                c.append((cost + sum(z * z for z in slip) + (1.0 if n < 60.0 else 0.0), path + (k,)))
            nxt.append(min(c))
        best = nxt
    return min(best)[1]


def _better(new, old):
    """Is this lane better than one that may save more? Lanes are (elements saved, new bends where a line goes on, split bays left, ...). One element per bay comes
    first, then straight lines: it leaves no more bays split and bends less, and each bend of the other one buys no more than BEND_COST elements."""
    return new[2] <= old[2] and new[1] < old[1] and old[0] - new[0] <= BEND_COST * (old[1] - new[1])


def run(xy, quads, keep_pts, segs, p, judge, cur, no_worse, outline=None, log=None, tries=TRIES, cols=(), passed=None):
    """cols = the columns, to see which bays are one element (without them a new bend is never accepted). The lane worth most (lineturn.worth) goes first. passed = a list: then a
    straighter lane goes before it when it is the better one (_better), and the lanes passed over that way are put on the list. If it stays empty, both ways give the same mesh.
    Returns (xy, quads, judgement, lanes joined, {node gone: node it became}, ids of the nodes where two lines end)."""
    xy, quads, became, at_end = dict(xy), [list(q) for q in quads], {}, set()
    on = on_walls(xy, segs)
    point = {u for u, q in xy.items() if any(math.dist(q, k) <= 0.5 for k in keep_pts)}
    held = point | {u for u in xy if on[u]}
    wide, refused, done_n = _narrowest(xy, quads), set(), 0

    def clash(a, b):
        if a not in held or b not in held:
            return False
        return (a in point and b in point) or (b not in point and not on[b] <= on[a]) or (a not in point and not on[a] <= on[b])

    def note(*what):
        if log is not None:
            log.append(what)

    def worth_a_bend(pts, els):
        return bool(cols) and sm.split_bays(pts, els, cols)[0] < sm.split_bays(xy, quads, cols)[0] and pays(len(quads) - len(els), pts, els, xy, quads)

    while done_n < MAX_LANES:
        net = _Net(quads)
        rim, fixed = net.rim, held | net.rim

        def stays(g):
            return min(g, key=lambda u: (u not in point, u not in held, u not in rim, u))

        def where(g):
            u = stays(g)
            return xy[u] if u in fixed else (sum(xy[v][0] for v in g) / len(g), sum(xy[v][1] for v in g) / len(g))
        cands = []
        for stations, cells, e0, e1 in _ladders(net, quads):
            opts = _choose(xy, stations, clash)
            n = len(stations)
            k = 0
            while k < n:
                if not opts[k]:
                    k += 1
                    continue
                j = k
                while j + 1 < n and opts[j + 1]:
                    j += 1
                for a in range(k, min(k + 3, j + 1)):
                    for b in range(j, max(j - 3, a - 1), -1):
                        if (a == 0 and not e0) or (b == n - 1 and not e1):          # the ladder stops inside the mesh: the last station has to stay
                            continue
                        save = 2 * (b - a) + (a > 0) + (b < n - 1)              # at most; the bay at an end may need four elements
                        if save > 0:
                            cands.append((-save, tuple(stations[a:b + 1]), a > 0 and stations[a - 1], b < n - 1 and stations[b + 1], cells[max(0, a - 1):b + 1], opts[a:b + 1]))
                k = j + 1
        best, tried, more = None, 0, []          # more: the lanes that cost no bend and leave no more bays split than the first one found, that one first
        for neg, sts, before, after, cells, opts in sorted(cands, key=lambda c: c[:2]):
            sig = (sts, before, after)
            if sig in refused:
                continue
            tried += 1
            if tried > tries or (len(more) >= BEST_OF or best[0] + neg > BEST_OF - 1 if more else best is not None and best[0] + neg > BEND_COST * best[1]):
                break          # this one and all after it save too little
            if best is None:
                refused.add(sig)
            pick = [opts[i][k] for i, k in enumerate(_path(xy, opts, where))]
            to, pts = {}, dict(xy)
            crossed = False
            for T, D in pick:
                for g in (T, D):
                    u = stays(g)
                    pts[u] = where(g)
                    for v in g:
                        crossed = crossed or to.get(v, u) != u
                        to[v] = u
            if crossed:
                note(-neg, "lane crosses itself", sts[0])
                continue
            pairs = [(to[T[0]], to[D[0]]) for T, D in pick]
            gone = {c for q in cells for c in q}
            rest = [[to.get(u, u) for u in q] for i, q in enumerate(quads) if i not in gone]
            mid = [[a, b, d, c] for (a, b), (c, d) in zip(pairs, pairs[1:])]
            six = [[*st, pr[1], pr[0]] for st, pr in ((before, pairs[0]), (after, pairs[-1])) if st]
            if any(len(set(q)) != 4 for q in rest + mid) or any(len(set(h)) != 6 for h in six):
                note(-neg, "an element folds", sts[0])
                continue
            ways = []
            m = max(xy)
            for n, (t, s, e, d, D, T) in enumerate(six):           # two nodes inside the bay at an end, opposite s and e
                for z, u in enumerate((s, e)):
                    f = math.dist(pts[t], pts[u]) / max(1e-6, math.dist(pts[t], pts[u]) + math.dist(pts[u], pts[d]))
                    far = (pts[T][0] + f * (pts[D][0] - pts[T][0]), pts[T][1] + f * (pts[D][1] - pts[T][1]))
                    pts[m + 2 * n + z + 1] = (pts[u][0] + 0.6 * (far[0] - pts[u][0]), pts[u][1] + 0.6 * (far[1] - pts[u][1]))

            def end(n, k):
                h = six[n]
                if k:                       # split from s to D or from e to T: only where t s e d do not stand in one line
                    return h[k:k + 4], (h + h)[k + 3:k + 7]
                t, s, e, d, D, T = h
                a, b = m + 2 * n + 1, m + 2 * n + 2
                return [t, s, a, T], [s, e, b, a], [e, d, D, b], [a, b, D, T]
            for ks in itertools.product((0, 1, 2), repeat=len(six)):
                new = [_ccw(q, pts) for q in mid + [part for n, k in enumerate(ks) for part in end(n, k)]]
                if len(rest) + len(new) >= len(quads):
                    continue
                ways.append((sum(_shape([pts[u] for u in q], 1e9)[1] ** 2 for q in new), ks, new))
            why, got = None, None
            for _, _, new in sorted(ways, key=lambda w: w[:2])[:3]:
                els = rest + new
                used = {u for q in els for u in q}
                if any(q[k - 1] in fixed and q[k] in fixed and math.dist(pts[q[k - 1]], pts[q[k]]) > (p.edge_max_side if q[k] in rim or q[k - 1] in rim else p.max_side) + 1e-6
                       for q in new for k in range(4)):
                    why = "side too long between fixed nodes"
                    continue
                for rings in range(RINGS, -1, -1):          # refused by the judge: perhaps once more with fewer nodes moving
                    P = _settle({u: v for u, v in pts.items() if u in used}, els, {u for q in new for u in q}, held if outline is not None else fixed,
                                min(p.max_side, p.edge_max_side), outline, wide, rings)
                    if not all(_shape_ok(_shape([P[u] for u in q], p.max_side)) for q in new):
                        why = "a bad corner"
                        break
                    if _narrowest(P, els) < wide - 0.5:
                        why = "too thin"
                        break
                    st = ask(judge, P, els, cur)
                    bends = st["m"].get("kinks_all_over_30", 0) - cur["m"].get("kinks_all_over_30", 0)
                    why = f"judge {','.join(k for k, v in st['profile'].items() if v > cur['profile'].get(k, 0))} bends {bends}"
                    if no_worse(st, cur):
                        if bends <= 0 or worth_a_bend(P, els):
                            got = (len(quads) - len(els), max(0, new_bends(P, els, xy, quads)) if bends > 0 else 0, sm.split_bays(P, els, cols)[0] if cols else 0,
                                   sig, (P, els, st, to, used, before, after))
                        break
                    if not again(st, cur):
                        break
                if got:
                    break
            if more:
                if got is not None and not got[1] and got[2] <= more[0][2]:
                    more.append(got)
            elif got is None:
                note(-neg, why, [tuple(round(v) for v in xy[u]) for u in sts[0]], len(sts))
            elif best is None:
                best = got
            elif _better(got, best):
                passed.append(best[:3])
                refused.discard(best[3])          # it may still go later
                refused.add(sig)
                best = got
            if not more and best is not None and (passed is None or not best[1]):
                if best[1]:
                    break
                more = [best]
        if more:
            best = min(enumerate(more), key=lambda t: (-worth(t[1][0], *t[1][4][:2], xy, quads, cols, p.spokes), t[0]))[1]
            refused.discard(more[0][3])
            refused.add(best[3])
        if best is None:
            break
        P, els, st, to, used, before, after = best[4]
        became = {**{u: to.get(v, v) for u, v in became.items()}, **{u: v for u, v in to.items() if u != v}}
        at_end = ({to.get(u, u) for u in at_end} | {u for s in (before, after) if s for u in s[1:3]}) & used
        xy, quads, cur = P, els, st
        done_n += 1
    return xy, quads, cur, done_n, became, at_end
