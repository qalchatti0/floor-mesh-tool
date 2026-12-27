"""
lineturn.py - one element per bay (owner rule 12-14): a mesh line that is needed only up to a column stops there.

A line of an all-quad mesh cannot just end. It can TURN: in the bay after its last needed node the two elements become three around one new node, and
the line leaves through the top (or bottom) of that bay to the nearest mesh edge. All the bays further along the row go from two elements to one.

        TL----M----TR                S      the last node the line is needed for (a column, or any node with nothing to hold after it)
        |     |     |                N1..E  the rest of the line, up to the mesh edge: removed
        S-----X     |    <- N1       M, X   new nodes; from M the line goes on across the strip of elements above, to the mesh edge
        |       \\   |
        BL---------BR

A turn is tried only when it saves elements. It is kept only when the judge of the final passes says no rule is worse and it saves more than BEND_COST elements per new visible bend.
Rule M0: no column, wall end or slab corner node is ever removed (the caller names them), and no line along a wall is removed. Fixed order: the same
mesh gives the same answer.
"""
from __future__ import annotations

import collections
import functools
import math

import shapely

from .outline import _shape, _shape_ok
from .tune import ask

MAX_TURNS = 200
BEND = 29.0          # deg; a line turning more than this at a node shows as a bend (the metric counts over 30)
BEND_COST = 2        # a visible bend (30 to 45 deg) must buy more than this many elements, as in auto_tune (KINK_COST); over 45 deg is never accepted
END_COST = 1         # a line that ends inside the mesh must buy more than this many: the node there has three sides and always bends, and the hand meshes end lines too
SAME_WAY = 0.035     # rise over run: two pieces of wall this close to one direction are one straight wall
TRIES = 12           # candidates judged per round, the largest saving first
WHOLE_BAY = 3        # Params.spokes: elements a bay that becomes one element counts for in worth, else tune.SPLIT_COST. With that the first such move wins over all others,
                     # and a small opening in the middle of a bay ended with 40 elements and 5 split bays instead of 33 and none
BEST_OF = 3          # of the first moves the judge accepts this many are weighed against each other (worth); the best one goes first


def _edges(quads):
    own = collections.defaultdict(list)
    for i, q in enumerate(quads):
        for k in range(4):
            a, b = q[k], q[(k + 1) % 4]
            own[(a, b) if a < b else (b, a)].append(i)
    return own


def _key(a, b):
    return (a, b) if a < b else (b, a)


@functools.lru_cache(maxsize=64)
def _straight(pieces, tol=0.5):
    """The number of the straight wall each piece belongs to: pieces that touch and go on in the same direction are one wall."""
    lines = shapely.linestrings([[p[:2], p[2:]] for p in pieces])
    ways = [(x2 - x1, y2 - y1, math.hypot(x2 - x1, y2 - y1)) for x1, y1, x2, y2 in pieces]
    wall = list(range(len(pieces)))

    def top(i):
        while wall[i] != i:
            i = wall[i]
        return i
    for i, k in zip(*(shapely.distance(lines[:, None], lines[None, :]) <= tol).nonzero()):
        (ax, ay, a), (bx, by, b) = ways[i], ways[k]
        if i < k and a > tol and b > tol and abs(ax * by - ay * bx) <= SAME_WAY * a * b:
            i, k = sorted((top(int(i)), top(int(k))))
            wall[k] = i
    return tuple(top(i) for i in range(len(pieces)))


def on_lines(xy, segs, tol=0.5):
    """{node: numbers of the wall / beam pieces it stands on}."""
    on = {u: set() for u in xy}
    if segs and xy:
        ids = list(xy)
        lines = shapely.linestrings([[(g["x1"], g["y1"]), (g["x2"], g["y2"])] for g in segs])
        for k, i in zip(*(shapely.distance(lines[:, None], shapely.points([xy[u] for u in ids])[None, :]) <= tol).nonzero()):
            on[ids[i]].add(int(k))
    return on


def on_walls(xy, segs, tol=0.5):
    """{node: the walls / beams it stands on}. A wall drawn in pieces, one behind the other, is one wall."""
    wall = _straight(tuple((g["x1"], g["y1"], g["x2"], g["y2"]) for g in segs)) if segs else ()
    return {u: {wall[k] for k in ks} for u, ks in on_lines(xy, segs, tol).items()}


def hard_ends(segs, tol=0.5):
    """The ends of walls and beams that hold a mesh line: corners, tees and free ends. Where two pieces only go on in one straight line there is a joint in
    the drawing and nothing in the building: the wall still lies along mesh lines there, but no line has to cross it."""
    out = []
    for at in sorted({(g[a], g[b]) for g in segs for a, b in (("x1", "y1"), ("x2", "y2"))}):
        ways = []                    # the directions in which walls leave this point
        for g in segs:
            (x1, y1), (x2, y2) = (g["x1"], g["y1"]), (g["x2"], g["y2"])
            L = math.hypot(x2 - x1, y2 - y1)
            if L <= tol:
                continue
            ux, uy = (x2 - x1) / L, (y2 - y1) / L
            t, off = (at[0] - x1) * ux + (at[1] - y1) * uy, abs((at[0] - x1) * uy - (at[1] - y1) * ux)
            if off <= tol and -tol <= t <= L + tol:
                ways += [w for w, on in (((-ux, -uy), t > tol), ((ux, uy), t < L - tol)) if on]
        if len(ways) >= 2 and all(abs(w[0] * ways[0][1] - w[1] * ways[0][0]) <= SAME_WAY for w in ways) and any(w[0] * ways[0][0] + w[1] * ways[0][1] < 0 for w in ways):
            continue
        out.append(at)
    return out


def _bends_and_ends(xy, quads, over=30.0):
    """(bends over 30 deg where a line goes on, places where a line ends inside the mesh: inner nodes with three sides)"""
    from . import shape_metrics as sm
    own = _edges(quads)
    sides = collections.Counter(u for e in own for u in e)
    rim = {u for e, o in own.items() if len(o) == 1 for u in e}
    three = {u for u, n in sides.items() if n == 3 and u not in rim}
    return sum(1 for q in sm.kink_passes(xy, quads, False)[0] if q["node"] not in three and abs(q["turn"]) > over), len(three)


def pays(saved, xy, quads, was_xy, was_quads):
    """Is it worth it to save this many elements for the bends and line ends of the new mesh?"""
    (b1, e1), (b0, e0) = _bends_and_ends(xy, quads), _bends_and_ends(was_xy, was_quads)
    return saved > BEND_COST * max(0, b1 - b0) + END_COST * max(0, e1 - e0)


def worth(saved, xy, quads, was_xy, was_quads, cols=(), spokes=False):
    """What an accepted move is worth, in elements and in the prices of the final pick (tune.py): the elements saved, less new bends and line ends and what the
    shapes cost more, and the column bays that become one element. It puts moves in order; whether a move is accepted is for pays and the judge."""
    from . import shape_metrics as sm
    from .tune import SPLIT_COST
    whole_bay = WHOLE_BAY if spokes else SPLIT_COST
    (b1, e1), (b0, e0) = _bends_and_ends(xy, quads), _bends_and_ends(was_xy, was_quads)
    now, was = ({tuple(sorted(P[u] for u in q)): [P[u] for u in q] for q in els} for P, els in ((xy, quads), (was_xy, was_quads)))
    shapes = sum(sm.bay_price(now[k]) for k in sorted(now.keys() - was.keys())) - sum(sm.bay_price(was[k]) for k in sorted(was.keys() - now.keys()))
    whole = sm.split_bays(was_xy, was_quads, cols)[0] - sm.split_bays(xy, quads, cols)[0] if cols else 0
    return round(saved - BEND_COST * (b1 - b0) - END_COST * (e1 - e0) - shapes + whole_bay * whole, 3)


def new_bends(xy, quads, was_xy, was_quads):
    """How many more bends over 30 deg the new mesh has where a line goes on. The node where a line ends always bends: it is no bend of a line and has its own price (END_COST)."""
    return _bends_and_ends(xy, quads)[0] - _bends_and_ends(was_xy, was_quads)[0]


def _walk(s, n, own, inc):
    """The mesh line from node s through its neighbour n up to the mesh edge: [s, n, ..., e], or None when it ends inside (an irregular node)."""
    line = [s, n]
    while True:
        a, b = line[-2], line[-1]
        els = set(own[_key(a, b)])
        if len(els) != 2:
            return None
        nxt = [c for c in inc[b] if c != a and not els & set(own[_key(b, c)])]
        edge = any(len(own[_key(b, c)]) == 1 for c in inc[b])
        if edge:
            return line if len(inc[b]) == 3 else None          # a plain edge node: the line ends square on the mesh edge
        if len(inc[b]) != 4 or len(nxt) != 1 or nxt[0] in line:
            return None
        line.append(nxt[0])


def _other_side(q, a, b):
    """The two nodes of q that are not a, b: (the one beside a, the one beside b)."""
    k = q.index(a)
    if q[(k + 1) % 4] == b:
        return q[k - 1], q[(k + 2) % 4]
    return q[(k + 1) % 4], q[k - 2]


def _strip(quads, own, e0, a, b, banned):
    """The elements crossed going from edge (a, b) away from element e0 to the mesh edge: [(element, a, b, a2, b2)], or None."""
    out, cur = [], e0
    while True:
        nxt = [i for i in own[_key(a, b)] if i != cur]
        if not nxt:
            return out
        i = nxt[0]
        if i in banned or any(i == t[0] for t in out):
            return None
        a2, b2 = _other_side(quads[i], a, b)
        out.append((i, a, b, a2, b2))
        cur, a, b = i, a2, b2


def _ccw(q, xy):
    s = sum(xy[q[k]][0] * xy[q[(k + 1) % 4]][1] - xy[q[(k + 1) % 4]][0] * xy[q[k]][1] for k in range(4))
    return q if s > 0 else q[::-1]


def _turn(a, b, c):
    """How far the line a-b-c turns at b (deg)."""
    t = math.atan2(c[1] - b[1], c[0] - b[0]) - math.atan2(b[1] - a[1], b[0] - a[0])
    return abs((math.degrees(t) + 180.0) % 360.0 - 180.0)


def _candidates(xy, quads, keep, on_wall, limit_in, limit_edge):
    own = _edges(quads)
    inc = collections.defaultdict(set)
    for a, b in own:
        inc[a].add(b)
        inc[b].add(a)
    rim = {u for e, els in own.items() if len(els) == 1 for u in e}
    out = []
    for s in sorted(inc):
        if s in rim and len(inc[s]) != 4:          # a line may start at a corner that points into the slab (four sides meet there), not at a plain edge node
            continue
        for n in sorted(inc[s]):
            line = _walk(s, n, own, inc)
            if line is None or len(line) < 4 or any(u in keep for u in line[1:]) or any(on_wall(a, b) for a, b in zip(line, line[1:])):
                continue
            pairs = [own[_key(a, b)] for a, b in zip(line, line[1:])]
            for side in (0, 1):
                up, lo = pairs[0][side], pairs[0][1 - side]
                tl, tr = _other_side(quads[up], s, n)
                bl, br = _other_side(quads[lo], s, n)
                gone = {i for p in pairs for i in p}
                st = _strip(quads, own, up, tl, tr, gone)
                if st is None:
                    continue
                save = len(line) - 2 - 1 - len(st)
                if save < 1:
                    continue
                new, ok = [], True
                for (a, b), (p, q) in list(zip(zip(line, line[1:]), pairs))[1:]:
                    a1, b1 = _other_side(quads[p], a, b)
                    a2, b2 = _other_side(quads[q], a, b)
                    new.append([a1, a2, b2, b1])
                # the new nodes M (and the ones across the strip after it), then X
                m = max(xy) + 1
                M, X = m, m + len(st) + 1
                for k, (i, a, b, a2, b2) in enumerate(st):
                    new += [[a, m + k, m + k + 1, a2], [m + k, b, b2, m + k + 1]]
                rungs = [(tl, tr)] + [(a2, b2) for _, _, _, a2, b2 in st]
                own_s = set(own[_key(s, n)])
                before = [c for c in inc[s] if c != n and not own_s & set(own[_key(s, c)])] if len(inc[s]) == 4 and s not in rim else []
                best = None
                right = ((xy[tr][0] + xy[br][0]) / 2, (xy[tr][1] + xy[br][1]) / 2)
                for fm in (0.5, 0.4, 0.6, 0.3, 0.7):          # where the line crosses the bays above, then where X stands: fewest visible bends, then the best corners
                    nxy = dict(xy)
                    for k, (a, b) in enumerate(rungs):
                        nxy[m + k] = (xy[a][0] + fm * (xy[b][0] - xy[a][0]), xy[a][1] + fm * (xy[b][1] - xy[a][1]))
                    up_line = [nxy[m + k] for k in range(len(rungs))]
                    bends = sum(_turn(*up_line[k:k + 3]) > BEND for k in range(len(up_line) - 2))
                    for fx in (0.35, 0.4, 0.45, 0.5, 0.55, 0.6):
                        for fy in (-0.2, -0.1, 0.0, 0.1, 0.2, 0.3):
                            px = xy[s][0] + fx * (right[0] - xy[s][0]) + fy * ((xy[bl][0] + xy[br][0]) / 2 - nxy[M][0]) / 2
                            py = xy[s][1] + fx * (right[1] - xy[s][1]) + fy * ((xy[bl][1] + xy[br][1]) / 2 - nxy[M][1]) / 2
                            nxy[X] = (px, py)
                            tri = [_ccw(q, nxy) for q in ([s, bl, br, X], [X, br, tr, M], [M, tl, s, X])]
                            shp = [_shape([nxy[u] for u in q], 1e9) for q in tri]
                            if all(t[0] for t in shp):
                                nb = bends + (len(up_line) > 1 and _turn(nxy[X], up_line[0], up_line[1]) > BEND) \
                                    + (len(before) == 1 and _turn(xy[before[0]], xy[s], nxy[X]) > BEND)
                                w = (nb, round(max(t[1] for t in shp), 3), round(abs(fy), 3), round(abs(fm - 0.5), 3), fx, fm)
                                if best is None or w < best[0]:
                                    best = (w, dict(nxy), tri)
                if best is None:
                    continue
                nxy = best[1]
                new = best[2] + [_ccw(q, nxy) for q in new]
                for q in new:
                    lim = limit_edge if any(u in rim for u in q) else limit_in
                    if not _shape_ok(_shape([nxy[u] for u in q], lim)):
                        ok = False
                        break
                if ok:
                    drop = gone | {t[0] for t in st}
                    out.append((-save, best[0][:2], len(out), s, nxy, [q for i, q in enumerate(quads) if i not in drop] + new))
    return sorted(out, key=lambda t: t[:3])


def run(xy, quads, keep_pts, segs, p, judge, cur, no_worse, cols=()):
    """Returns (xy, quads, judgement, turns made, elements saved, ids of the turning nodes X still in the mesh). keep_pts = points whose nodes must stay (columns, wall ends, slab corners)."""
    xy, quads = dict(xy), [list(q) for q in quads]
    turns, n0, refused, at = 0, len(quads), set(), set()
    while turns < MAX_TURNS:
        keep = {u for u, q in xy.items() if any(math.dist(q, k) <= 0.5 for k in keep_pts)}
        on = on_walls(xy, segs)

        def on_wall(a, b):
            return bool(on[a] & on[b])
        done = False
        tried, found = 0, []
        for neg, _, _, s, nxy, nq in _candidates(xy, quads, keep, on_wall, p.max_side, p.edge_max_side):
            sig = (round(xy[s][0], 1), round(xy[s][1], 1), neg, round(sum(v[0] for v in nxy.values()), 1), round(sum(v[1] for v in nxy.values()), 1), len(nq))
            if sig in refused:
                continue
            tried += 1
            if tried > TRIES:
                break
            used = {u for q in nq for u in q}
            nxy = {u: v for u, v in nxy.items() if u in used}
            st = ask(judge, nxy, nq, cur)
            if no_worse(st, cur) and pays(-neg, nxy, nq, xy, quads):
                found.append((-worth(-neg, nxy, nq, xy, quads, cols, p.spokes), len(found), nxy, nq, st, used))
                if len(found) >= BEST_OF:
                    break
                continue
            refused.add(sig)
        if found:
            _, _, nxy, nq, st, used = min(found, key=lambda t: t[:2])
            at = (at & set(xy) & used) | {max(nxy)}           # X has the highest number; an earlier X may be gone with a later turn
            xy, quads, cur, done = nxy, nq, st, True
            turns += 1
        if not done:
            if tried > TRIES:
                continue             # the next ones in line
            break
    return xy, quads, cur, turns, n0 - len(quads), at


def bends_at(xy, quads, nodes, over=30.0):
    """How many of the bends over 30 deg stand at these turning nodes. Three edges meet there, so the straightest pair always bends (a corner over
    150 deg would be needed not to): this bend IS the turn. A node that has four sides by now is no turn any more and counts as usual. Owner 12-17: the cap on visible bends leaves these out, and only these."""
    from . import shape_metrics as sm
    sides = collections.Counter(u for e in _edges(quads) for u in e)
    return sum(1 for q in sm.kink_passes(xy, quads, False)[0] if q["node"] in nodes and sides[q["node"]] == 3 and abs(q["turn"]) > over)
