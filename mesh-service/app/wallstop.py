"""
wallstop.py - a mesh line may stop at a wall (owner rule 12-24, as in his hand meshes).

An all-quad mesh whose nodes all match has to take the line of a wall end on through the slab, and has to bend the line of a column to the nearest wall end or
through the core. In the hand meshes such a line stops at the wall: the end of the wall, or the node of the line, then stands on the side of one element across the
line of the wall. The wall joins the two there. Three things are tried at every node on a wall:

    TAKE OUT   the line that leaves the wall at this node goes, up to the slab edge or the next wall: the two elements beside it become one, all along

        a-----w-----b                a-----w-----b          a-w is wall, w-b goes on in the line of the wall (or is wall too). w stays the corner of the
        |     |     |                |           |          elements on the other side of the line a-b, when it has any
        +-----n-----+      ->        +           +
        |     |     |                |           |
        +-----+-----+                +-----------+

    MOVE       the line ends at another place of the wall, straight across from where it comes from

        a---------w-----b            a----v----w-----b      v = straight across from n, or on the line that comes to n from further on
        |        /      |            |    |          |
        +-------n-------+  ->        +----n----------+

    ONE        all the elements between a stretch of wall and one side across from it become one element, where a wall inside the core that ends on this stretch
               had its line squeezed in between

        w1--w2--w3--w4               w1--w2--w3--w4
        |    \\   /    |               |            |
        |     n-m     |      ->      |            |
        |    /   \\    |               |            |
        c1----------c2               c1----------c2

Run as the last step, after reshape.py. The mesh has to get cheaper by more than a stop is worth (STOP_COST), in the prices of the final pick, and no rule may be
worse (the judge of the final passes). A node on a column keeps its lines, and no wall end, column or slab corner goes without a node. Fixed order: the same mesh
gives the same answer.
"""
from __future__ import annotations

import collections
import math

from shapely.geometry import Polygon

from . import shape_metrics as sm
from .crossturn import _ccw, _narrowest, _Net, _settle
from .lineturn import BEND_COST, END_COST, _bends_and_ends, _key
from .outline import _shape, _shape_ok
from .reshape import _fine, _held, even_out, square_up
from .tune import SPLIT_COST, STOP_COST, ask

MAX_STOPS = 60
LEAST_GAIN = 0.25        # elements: a try has to make the mesh cheaper by this much, the stops counted
NODE_GAP = 12.0          # in: a new node on a wall keeps this far from the nodes that are there
STRAIGHTEN = 60.0        # in: so far a free node may go to get into the line of the wall
HOPE = 8.0               # elements: a try this much dearer than the mesh as it is, once its nodes have settled, is not looked at any closer
ROUGH = (20.0, 10.0, 5.0, 2.0), 8          # steps (in) and rounds of the shapes while the tries are weighed; the finished mesh is evened out in full
LOOK = 4                 # elements around a try that say whether it is still the same one


class _Slides:
    """The slab edge as the way for nodes to slide on (outline.track), with the line of the wall for the nodes beside a stop. lines = {(x, y): (point, point)}."""

    def __init__(self, outline, lines, fixed):
        self.outline, self.lines, self.fixed = outline, lines, fixed

    def track(self, at):
        at = tuple(at)
        if at in self.lines:
            (ax, ay), (bx, by) = self.lines[at]
            n = (bx - ax) ** 2 + (by - ay) ** 2

            def slide(x, y):
                t = min(max(((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / n, 0.0), 1.0)
                return ax + t * (bx - ax), ay + t * (by - ay)
            slide.key = self.lines[at]
            return slide
        return None if at in self.fixed or self.outline is None else self.outline.track(at)


def _rings(xy, quads, segs):
    """(the elements with the wall stops in their sides, the stops) of any mesh."""
    from .engine import _hanging_nodes
    ids = sorted(xy)
    at = {u: k + 1 for k, u in enumerate(ids)}
    rim = [(min(at[a], at[b]), max(at[a], at[b])) for (a, b), o in _Net(quads).own.items() if len(o) == 1]
    hang = _hanging_nodes([{"x": xy[u][0], "y": xy[u][1]} for u in ids], rim)
    if not hang:
        return quads, []
    rings, stops = sm.conform(xy, quads, [(ids[u - 1], tuple(sorted((ids[a - 1], ids[b - 1])))) for u, (a, b) in hang], segs)
    return rings, stops


def _off(p, a, b):
    """(how far along a-b, how far off the line) of the point p."""
    L = math.dist(a, b)
    ux, uy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
    return (p[0] - a[0]) * ux + (p[1] - a[1]) * uy, (p[0] - a[0]) * uy - (p[1] - a[1]) * ux


def _taken_out(quads, net, w, n, stays):
    """The elements after the line from w through n is taken out up to its end: (elements that go, new elements, nodes the line goes through). None when something
    on it has to stay. stays(node, the two nodes beside it at the end of the line) says whether the line may end there."""
    gone, new, line, a, b = [], [], [w], w, n
    while True:
        own = net.own[_key(a, b)]
        if len(own) != 2 or set(own) & set(gone):
            return None
        pair = []
        for i in own:                       # of each element the two nodes that are not on the line: beside a, beside b
            q = quads[i]
            k = q.index(a)
            pair.append((q[k - 1], q[(k + 2) % 4]) if q[(k + 1) % 4] == b else (q[(k + 1) % 4], q[k - 2]))
        (a1, b1), (a2, b2) = pair
        if len({a1, b1, a2, b2}) != 4:
            return None
        gone += own
        new.append([a1, a2, b2, b1])
        line.append(b)
        end = stays(b, b1, b2)
        if end is not None:
            return (gone, new, line) if end else None
        c = net.ahead(a, b)
        if c is None or c in line:
            return None
        a, b = b, c


def _stretches(xy, net, on, w, columns, free, reach):
    """From the wall node w along each wall it stands on: [(nodes in a straight line from w on, {the last one: its place in that line})], from two sides long on. All nodes
    but the first and the last stand on the wall; the last may be the next node behind the end of the wall, and gets into the line when it is free."""
    out = []
    for n in sorted(net.nb[w]):
        if not on[n] & on[w]:
            continue
        line = [w, n]
        while line[-1] not in columns and on[line[-1]] & on[w]:
            a, b, best = xy[w], xy[line[-1]], None
            L = math.dist(a, b)
            for m in sorted(net.nb[line[-1]]):
                if m in line:
                    continue
                t, d = _off(xy[m], a, b)
                if t > L + NODE_GAP and (abs(d) <= 0.5 or free(m) and abs(d) <= min(STRAIGHTEN, 0.3 * (t - L))) and (best is None or abs(d) < best[0]):
                    best = abs(d), m, (a[0] + (b[0] - a[0]) * t / L, a[1] + (b[1] - a[1]) * t / L)
            if best is None or math.dist(a, best[2]) > reach:
                break
            line.append(best[1])
            out.append((list(line), {best[1]: best[2]} if best[0] > 0.5 else {}))
            if best[0] > 0.5:
                break
    return out


def _as_one(xy, quads, net, on, w, columns, free, limit):
    """ONE at the wall node w: [(elements that go, the new element, {node: place in the line of the wall}, the last node of the stretch)]."""
    out = []
    for line, put in _stretches(xy, net, on, w, columns, free, limit):
        a, b, at = line[0], line[-1], {**xy, **put}
        for c in sorted(net.nb[a] - set(line)):
            for d in sorted(net.nb[b] - set(line)):
                if c == d or _key(c, d) not in net.own or on[c] & on[a]:
                    continue
                ring = [xy[a], *[xy[u] for u in line[1:]], xy[d], xy[c]]
                area = abs(sum(p[0] * q[1] - q[0] * p[1] for p, q in zip(ring, ring[1:] + ring[:1]))) / 2.0
                x0, x1, y0, y1 = min(p[0] for p in ring), max(p[0] for p in ring), min(p[1] for p in ring), max(p[1] for p in ring)
                box = Polygon(ring)
                if not box.is_valid or not _shape_ok(_shape([at[u] for u in _ccw([a, b, d, c], at)], limit)):
                    continue
                box = box.buffer(0.5)
                inside = [i for i, q in enumerate(quads) if all(x0 - 1 <= xy[u][0] <= x1 + 1 and y0 - 1 <= xy[u][1] <= y1 + 1 for u in q) and box.covers(Polygon([xy[u] for u in q]))]
                if len(inside) < 2 or abs(sum(Polygon([xy[u] for u in quads[i]]).area for i in inside) - area) > 0.002 * area:
                    continue
                out.append((inside, [a, b, d, c], put, b))
    return out


def _tries(xy, quads, net, on, point, held, columns, segs, limit=565.0):
    """[(what, elements that go, new elements, {node: where it goes first}, {node that slides: (point, point)}, nodes to settle)], in a fixed order."""
    out, top = [], max(xy) + 1
    free = lambda u: u not in held and u not in net.rim
    for w in sorted(u for u in xy if on[u]):
        for gone, new, put, b in _as_one(xy, quads, net, on, w, columns, free, limit):
            A, B = xy[w], put.get(b, xy[b])
            out.append(("one", gone, [new], dict(put), {b: (((A[0] + B[0]) / 2, (A[1] + B[1]) / 2), (A[0] + 3.0 * (B[0] - A[0]), A[1] + 3.0 * (B[1] - A[1])))} if free(b) else {}, set(new)))
        if w in columns:
            continue
        for n in sorted(net.nb[w]):
            own = net.own[_key(w, n)]
            if len(own) != 2 or on[n] & on[w]:
                continue
            side = []
            for i in own:                   # the neighbour of w in each of the two elements
                q = quads[i]
                k = q.index(w)
                side.append(q[k - 1] if q[(k + 1) % 4] == n else q[(k + 1) % 4])
            a, b = side
            if not on[a] & on[w] or (on[b] & on[w] and b < a):
                a, b = b, a
            if not on[a] & on[w]:           # neither of them on the wall of w
                continue
            put = {}
            t, d = _off(xy[b], xy[a], xy[w])
            if t <= math.dist(xy[a], xy[w]) + NODE_GAP:
                continue                    # the wall turns here
            if abs(d) > 0.5:                # b gets into the line of the wall when it is free to go there
                if not free(b) or abs(d) > STRAIGHTEN:
                    continue
                L = math.dist(xy[a], xy[w])
                put[b] = (xy[a][0] + (xy[w][0] - xy[a][0]) * t / L, xy[a][1] + (xy[w][1] - xy[a][1]) * t / L)
            A, B = xy[a], put.get(b, xy[b])
            L = math.dist(A, B)
            way = {b: (xy[w], (xy[w][0] + 3.0 * (B[0] - A[0]), xy[w][1] + 3.0 * (B[1] - A[1])))} if free(b) else {}

            def stays(u, u1, u2):
                """May the line that is taken out end at u, between u1 and u2? None: it goes on."""
                if u in columns:
                    return False
                if on[u] and (on[u] & on[u1] or on[u] & on[u2]):          # the next wall: straight there too
                    return math.dist(xy[u1], xy[u2]) > 1.0 and abs(_off(xy[u], xy[u1], xy[u2])[1]) <= 0.5
                if u in held:
                    return False
                if u in net.rim:
                    return len(net.nb[u]) == 3 and abs(_off(xy[u], xy[u1], xy[u2])[1]) <= 12.0
                return None
            got = _taken_out(quads, net, w, n, stays)
            if got is not None:
                out.append(("take out", got[0], got[1], dict(put), dict(way), {u for q in got[1] for u in q}))
            # MOVE: where the line would meet the wall
            spots = [_off(xy[n], A, B)[0]]
            c = net.ahead(w, n) if n not in net.rim else None
            if c is not None:
                (t0, d0), (t1, d1) = _off(xy[c], A, B), _off(xy[n], A, B)
                if abs(d0 - d1) > 1.0:
                    spots.append(t1 + (t0 - t1) * d1 / (d0 - d1) * -1.0)
            others = sorted(_off(xy[u], A, B)[0] for u in xy if u not in (a, b) and on[u] & on[w] and abs(_off(xy[u], A, B)[1]) <= 0.5 and 1.0 < _off(xy[u], A, B)[0] < L - 1.0)
            for s in list(spots):
                spots += [o for o in others if abs(o - s) < 60.0]
            seen = set()
            for s in spots:
                s = min(max(s, NODE_GAP), L - NODE_GAP)
                near = min(others, key=lambda o: abs(o - s), default=None)
                if near is not None and abs(near - s) < NODE_GAP:
                    s = near
                at = (A[0] + (B[0] - A[0]) * s / L, A[1] + (B[1] - A[1]) * s / L)
                if math.dist(at, xy[w]) < NODE_GAP or round(s, 1) in seen or not _on_wall(at, segs):
                    continue
                seen.add(round(s, 1))
                v = next((u for u in sorted(xy) if math.dist(xy[u], at) <= 0.5), None)
                if v is not None and (v in columns or v in quads[own[0]] or v in quads[own[1]]):
                    continue
                u = top if v is None else v
                els = [[u if m == w else m for m in quads[i]] for i in own]
                slide = {**way, u: (A, B)} if v is None else dict(way)
                out.append(("move", list(own), els, {**put, u: at if v is None else xy[v]}, slide, {m for q in els for m in q}))
    return out


def _on_wall(at, segs):
    for g in segs:
        if g.get("kind") == "WALL":
            a, b = (g["x1"], g["y1"]), (g["x2"], g["y2"])
            L = math.dist(a, b)
            if L > 1.0:
                t, d = _off(at, a, b)
                if abs(d) <= 0.5 and -0.5 <= t <= L + 0.5:
                    return True
    return False


def _around(xy, quads, hot):
    """What the elements within LOOK rings of these nodes look like: while that is the same, a try there comes out the same."""
    zone = set(hot)
    for _ in range(LOOK):
        zone = {u for q in quads if not zone.isdisjoint(q) for u in q} | zone
    return hash(tuple(tuple((u, xy[u]) for u in q) for q in quads if not zone.isdisjoint(q)))


def run(xy, quads, keep_pts, segs, p, judge, cur, no_worse, outline=None, cols=(), log=None):
    """Returns (xy, quads, judgement, moves made)."""
    if not p.wall_stops or not any(g.get("kind") == "WALL" for g in segs):
        return xy, quads, cur, 0
    xy, quads = dict(xy), [list(q) for q in quads]
    limit, moves = min(p.max_side, p.edge_max_side), 0
    tried = {}               # what a try came to, for the next round: None = no good, else (elements it saves, where its nodes went, its new node)

    def total(P, els):
        rings, stops = _rings(P, els, segs)
        b, e = _bends_and_ends(P, rings)
        return (len(els) + BEND_COST * b + END_COST * e + STOP_COST * len(stops) + sm.shape_costs(P, els)["shape_price"]
                + (SPLIT_COST * sm.split_bays(P, els, cols)[0] if cols else 0))
    now = total(xy, quads)
    while moves < MAX_STOPS:
        on, point, held = _held(xy, keep_pts, segs)
        net, wide, top = _Net(quads), _narrowest(xy, quads), max(xy) + 1
        columns = {u for u in xy if any(math.dist(xy[u], (c["x"], c["y"])) <= 0.5 for c in cols)}
        got = []

        def attempt(gone, new, put, slide, hot):
            """The mesh after one try: (what it saves, points, elements), or None when it is no good."""
            out = set(gone)
            els = [q for i, q in enumerate(quads) if i not in out] + new
            used = {u for q in els for u in q}
            if (point & set(xy)) - used:                       # a wall end, column or slab corner without a node
                return None
            pts = {**{u: q for u, q in xy.items() if u in used}, **{u: q for u, q in put.items() if u in used}}
            els = [q if i < len(els) - len(new) else _ccw(q, pts) for i, q in enumerate(els)]
            rings, stops = _rings(pts, els, segs)
            old = {u for _, e in stops for u in e}             # the ends of the sides with a stop stay in the line of the wall
            ways = _Slides(outline, {pts[u]: w for u, w in slide.items() if u in pts}, {pts[u] for u in old if u not in slide})
            stay = (held | old) - {u for u in slide if u not in columns and (u not in xy or not on[u]) and u not in point}
            P = _settle(pts, els, hot, stay, limit, ways)
            if now - total(P, els) < -HOPE:
                return None
            rim = _Net(els).rim
            free = sorted(u for u in {v for q in els if hot & set(q) for v in q} - stay if u not in rim or ways.track(pts[u]) is not None)
            P = _fine(P, els, free, {u: ways.track(pts[u]) for u in free if u in rim}, limit, sorted(columns & used), rings, *ROUGH)
            if not all(_shape_ok(_shape([P[u] for u in q], p.edge_max_side if any(u in rim for u in q) else p.max_side)) for q in els if hot & set(q)) \
                    or _narrowest(P, els) < min(wide, NODE_GAP) - 0.5:
                return None
            return now - total(P, els), P, els
        for k, (what, gone, new, put, slide, hot) in enumerate(_tries(xy, quads, net, on, point, held, columns, segs, limit)):
            near = {u for i in gone for u in quads[i]}
            sig = (what, tuple(gone and sorted(tuple(quads[i]) for i in gone)), tuple(sorted((round(x, 2), round(y, 2)) for x, y in put.values())), _around(xy, quads, near))
            if sig not in tried:
                r = attempt(gone, new, put, slide, hot)
                tried[sig] = None if r is None or r[0] <= LEAST_GAIN else (r[0], {u: q for u, q in r[1].items() if xy.get(u) != q}, top)
            if tried[sig] is not None:
                saves, went, was_top = tried[sig]
                name = {top: was_top, was_top: top}.get          # its new node had the number was_top then; a node that has it now is another one
                out = set(gone)
                els = [q for i, q in enumerate(quads) if i not in out] + new
                P = {u: went.get(name(u, u), xy.get(u)) for u in {u for q in els for u in q}}
                got.append((-round(saves, 3), k, what, P, [q if i < len(els) - len(new) else _ccw(q, P) for i, q in enumerate(els)], sig))
        done = False
        for w, _, what, P, els, sig in sorted(got, key=lambda g: g[:2]):
            st = ask(judge, P, els, cur)
            if no_worse(st, cur):
                if log is not None:
                    log.append((what, round(now, 1), w, len(quads), len(els), sig[2], [tuple(round(v) for v in xy[u]) for u in sig[1][0]]))
                xy, quads, cur, done = P, els, st, True
                now = total(xy, quads)
                moves += 1
                break
            tried[sig] = None
            if log is not None:
                log.append(("refused " + what, round(now, 1), w, {k: v for k, v in st["profile"].items() if v > cur["profile"].get(k, 0)}, [tuple(round(v) for v in xy[u]) for u in sig[1][0]]))
        if not done:
            break
    if moves:                # the shapes once more in small steps
        rings, ways = _ways(xy, quads, keep_pts, segs, outline)
        xy, cur = even_out(xy, quads, keep_pts, segs, p, judge, cur, no_worse, ways, cols, rings)
    rings, ways = _ways(xy, quads, keep_pts, segs, outline)
    xy, cur = square_up(xy, quads, keep_pts, segs, p, judge, cur, no_worse, ways, cols, rings)
    return xy, quads, cur, moves


def _ways(xy, quads, keep_pts, segs, outline):
    """(the elements with the stops in their sides, how their nodes may slide): the ends of a side with a stop stay in the line of its wall."""
    _, _, held = _held(xy, keep_pts, segs)
    rings, stops = _rings(xy, quads, segs)
    rim, lines = _Net(rings).rim, {}
    for w, e in stops:
        for u, v in (e, e[::-1]):
            if u not in held and u not in rim:
                far = xy[v] if v in held else xy[w]
                lines[xy[u]] = (xy[w], (xy[w][0] + 3.0 * (xy[u][0] - far[0]), xy[w][1] + 3.0 * (xy[u][1] - far[1])))
    return rings, _Slides(outline, lines, {xy[u] for _, e in stops for u in e if xy[u] not in lines})
