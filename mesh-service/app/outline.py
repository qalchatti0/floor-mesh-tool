"""
outline.py - the last final passes (called by post.run): the edge of the mesh follows the edge of the slab.

    d. nudge     an element just over the aspect limit whose short side has a node that is free (or slides on a line): that node moves a few inches to
                 make the short side long enough.
       slide     a line that kinks over 45 deg at a node because its next node sits on the slab edge a little further along (a wall end 18 in above
                 a column that stands 15 in inside the edge): that edge node slides along the slab edge until the line is straight. The wall does not
                 move: it lies on the same slab edge and is still covered by element edges from end to end (checked).
    e. follow    the mesh outline goes onto the slab outline (straight steps, notches, curves, slants, openings), in rounds of three moves:
                 move an edge node onto the outline; drop an edge element that lies mostly off the slab; fill a notch or an unmeshed edge strip
                 (edge columns stand 25-35 in inside the slab edge) with one more element. Only while the outline rule is broken: a floor that
                 passes it is left alone.

Rule M0 holds: a node on a column, a wall or a beam is never moved by "follow". Every change must keep the touched elements convex, inside the 30-150 deg
band and the side / aspect limits (or no worse than they were), must not overlap another element, and must pass the same "no worse" judge as the other
passes. Fixed order, no randomness: the same floor gives the same mesh.
"""
from __future__ import annotations

import collections
import math

from shapely.ops import unary_union
from shapely.geometry import LineString, Point, Polygon
from shapely.prepared import prep
from shapely.strtree import STRtree

from . import shape_metrics as sm
from .tune import ask

KINK_MAX = 45.0
ON_EDGE = 0.5            # a node this close to the outline / a wall is on it
MIN_STEP = 6.0           # two nodes on the outline stay at least this far apart
REACH = 160.0            # an edge node may move at most this far
MIN_GAIN = 150.0         # sq in of gap + overhang a change must remove
FILL_SHARE = 0.75        # a new element lies at least this much on the slab
ROUNDS = 6
CORNER_TURN = 30.0
SLIT = 20.0              # deg; a new side this close in direction to the side of another element at the same node leaves a slit (or a hanging node)


# ---------------------------------------------------------------- small helpers
def _edge_owner(quads):
    own = collections.defaultdict(list)
    for i, q in enumerate(quads):
        for k in range(len(q)):
            a, b = q[k], q[(k + 1) % len(q)]
            own[(a, b) if a < b else (b, a)].append(i)
    return own


def _boundary_neighbours(quads):
    """{edge node: [the nodes next to it on the mesh outline]}"""
    nb = collections.defaultdict(list)
    for (a, b), els in sorted(_edge_owner(quads).items()):
        if len(els) == 1:
            nb[a].append(b)
            nb[b].append(a)
    return nb


def _shape(q, lim):
    """(convex and counter-clockwise?, worst corner off 90, aspect, longest side over the limit)"""
    worst, turn_ok = 0.0, True
    side = [math.dist(q[k], q[(k + 1) % 4]) for k in range(4)]
    if min(side) < 1e-6:
        return False, 180.0, 1e9, 1e9
    for k in range(4):
        a, b, c = q[k - 1], q[k], q[(k + 1) % 4]
        v1, v2 = (a[0] - b[0], a[1] - b[1]), (c[0] - b[0], c[1] - b[1])
        n = math.hypot(*v1) * math.hypot(*v2)
        if (v2[0] * v1[1] - v2[1] * v1[0]) / n <= 1e-3:
            turn_ok = False
        worst = max(worst, abs(math.degrees(math.acos(max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / n)))) - 90.0))
    return turn_ok, worst, max(side) / min(side), max(0.0, max(side) - lim)


def _shape_ok(new, old=None):
    """Inside the limits (30-150 deg, aspect 15, side limit), or no worse than the element was."""
    if not new[0]:
        return False
    for k, lim in ((1, 60.0), (2, 15.0), (3, 0.0)):
        if new[k] > lim + 1e-6 and (old is None or new[k] > old[k] + 1e-6):
            return False
    return True


SETTLED = {}         # what crossturn._settle and reshape._fine found: the passes come back to the same place of a mesh again and again (see known)
MOST_SETTLED = 20000


def known(key, find):
    """find(), or what it gave for the same key before. The key holds everything the answer depends on, so the mesh is the same with and without this."""
    got = SETTLED.get(key)
    if got is None:
        if len(SETTLED) >= MOST_SETTLED:
            SETTLED.clear()
        got = SETTLED[key] = find()
    return got


class _Outline:
    def __init__(self, domain, keep_out=None):
        self.domain = domain
        self.prep = prep(domain)
        self.rings = []
        self.corners = []
        holes = [Polygon(r) for poly in getattr(domain, "geoms", [domain]) for r in getattr(poly, "interiors", ()) if Polygon(r).area >= 144.0]
        if keep_out is not None and not keep_out.is_empty:          # the slab beside this one is as closed to the mesh as an opening
            holes.append(keep_out)
        self.holes = unary_union(holes) if holes else None
        for poly in getattr(domain, "geoms", [domain]):
            for ring in [poly.exterior] + list(poly.interiors):
                if Polygon(ring).area < 144.0:            # a crack between two slab objects is not an edge
                    continue
                self.rings.append(LineString(ring.coords))
                cs = list(ring.coords)[:-1]
                for k, p in enumerate(cs):
                    a, b = cs[k - 1], cs[(k + 1) % len(cs)]
                    t = math.degrees(math.atan2(b[1] - p[1], b[0] - p[0]) - math.atan2(p[1] - a[1], p[0] - a[0]))
                    if abs((t + 180.0) % 360.0 - 180.0) >= CORNER_TURN:
                        self.corners.append(p)
        self._tracks = {}
        self.key = domain.wkb, self.holes.wkb if keep_out is not None and self.holes is not None else None          # what every answer of track depends on

    def track(self, at, reach=700.0):
        """The slab edge under a node as a way to slide on: a function (x, y) -> the nearest point of that edge. None when the node stands on no edge or on
        two. Only the sides within reach are looked at: no node goes further while it settles (crossturn.STEPS, four rounds each, at most two steps' length)."""
        at = tuple(at)
        if at in self._tracks:
            return self._tracks[at]
        P = Point(at)
        on = [r for r in self.rings if r.distance(P) <= 1.0]
        slide = None
        if len(on) == 1:
            cs = [(q[0], q[1]) for q in on[0].coords]
            near = Polygon([(at[0] + i * reach, at[1] + j * reach) for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))])
            sides = [(a[0], a[1], b[0] - a[0], b[1] - a[1], (b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2, b) for a, b in zip(cs, cs[1:])
                     if a != b and near.intersects(LineString([a, b]))]

            def slide(x, y):
                best = None
                for ax, ay, dx, dy, n, b in sides:
                    t = ((x - ax) * dx + (y - ay) * dy) / n
                    q = (ax, ay) if t <= 0.0 else b if t >= 1.0 else (ax + t * dx, ay + t * dy)
                    d = (q[0] - x) ** 2 + (q[1] - y) ** 2
                    if best is None or d < best:
                        best, to = d, q
                return to
            slide.key = self.key, at
        self._tracks[at] = slide
        return slide

    def misfit(self, poly):
        """Area off the slab minus area on it: summed over the elements it is gap + overhang less a constant."""
        if self.prep.contains(poly):
            return -poly.area
        return poly.area - 2.0 * poly.intersection(self.domain).area

    def in_hole(self, poly):
        """Area of the element over an opening."""
        return poly.intersection(self.holes).area if self.holes is not None and poly.intersects(self.holes) else 0.0

    def dist(self, p):
        P = Point(p)
        return min((r.distance(P) for r in self.rings), default=1e9)

    def near(self, p, steps=(0.0, 15.0, 30.0, 60.0, 100.0)):
        """Points of the outline around p: ring by ring its nearest point, then both ways along it; last the slab corners in reach."""
        P = Point(p)
        out = []
        for r in self.rings:
            if r.distance(P) > REACH:
                continue
            s = r.project(P)
            for d in steps:
                for sg in ((1,) if d == 0 else (1, -1)):
                    q = r.interpolate((s + sg * d) % r.length)
                    out.append((q.x, q.y))
        out += sorted((c for c in self.corners if math.dist(c, p) <= REACH), key=lambda c: (math.dist(c, p), c))
        return out


def openings(domain):
    """The drawn openings of the slab (cracks between slab objects left out)."""
    return [Polygon(r) for poly in getattr(domain, "geoms", [domain]) for r in getattr(poly, "interiors", ()) if Polygon(r).area >= 144.0]


class _Mesh:
    """The mesh being edited, with the elements around every node and an overlap check."""

    def __init__(self, xy, quads, p):
        self.xy, self.quads, self.p = dict(xy), [list(q) for q in quads], p
        self.refresh()

    def refresh(self):
        self.around = collections.defaultdict(list)
        for i, q in enumerate(self.quads):
            for u in q:
                self.around[u].append(i)
        self.nb = _boundary_neighbours(self.quads)
        self.polys = [self.poly(q) for q in self.quads]
        self.tree = STRtree(self.polys)

    def pts(self, q, moved=None):
        return [moved[u] if moved and u in moved else self.xy[u] for u in q]

    def poly(self, q, moved=None):
        return Polygon(self.pts(q, moved))

    def limit(self, q):
        return self.p.edge_max_side if any(u in self.nb for u in q) else self.p.max_side

    def slit(self, u, to, skip):
        """Would a new side from node u to the point `to` run along (or nearly along) another free side at u? Then the two elements are not joined."""
        a = math.atan2(to[1] - self.xy[u][1], to[0] - self.xy[u][0])
        for o in self.nb.get(u, ()):
            if o not in skip:
                b = math.atan2(self.xy[o][1] - self.xy[u][1], self.xy[o][0] - self.xy[u][0])
                if abs((math.degrees(a - b) + 180.0) % 360.0 - 180.0) < SLIT:
                    return True
        return False

    def overlaps(self, poly, skip):
        for i in self.tree.query(poly):
            i = int(i)
            if i not in skip and self.polys[i].intersection(poly).area > 1.0:
                return True
        return False


# ---------------------------------------------------------------- off the slab next door
def clear_neighbour(xy, quads, cols, segs, outline, keep_out, p, judge, cur, profile_no_worse, corners=False):
    """Pull the mesh back where an element reaches over the joint onto the slab beside it: the free edge nodes of that element slide along their own slab
    edge or step back from it. A small gap at the joint is the price, never another broken rule; columns and walls stay, and so
    do slab corners unless corners=True (the last resort). First the move that leaves the least slab open for what it takes off the other slab (always the longest step
    opened a gap of 200 in on l02); where no such move is left, the one that takes off the most. Returns (xy, judgement, nodes moved)."""
    m = _Mesh(xy, quads, p)
    walls = [LineString([(g["x1"], g["y1"]), (g["x2"], g["y2"])]) for g in segs]
    moved, refused = 0, set()

    def fixed(u):
        P = Point(m.xy[u])
        return any(math.dist(m.xy[u], c) <= ON_EDGE for c in cols) or any(w.distance(P) <= ON_EDGE for w in walls) \
            or (not corners and any(math.dist(m.xy[u], c) <= 1.0 for c in outline.corners))

    def over(poly):
        return poly.intersection(keep_out).area if poly.intersects(keep_out) else 0.0
    least = True
    for _ in range(300):
        bad = sorted(((round(over(g), 1), i) for i, g in enumerate(m.polys) if over(g) > 1.0), reverse=True)
        tries = []
        for _, i in bad:
            rim = [u for u in m.quads[i] if u in m.nb and not fixed(u)]
            sets = [(u,) for u in rim] + [(a, b) for k, a in enumerate(rim) for b in rim[k + 1:] if b in m.nb[a]]
            for us in sets:
                inner = {u: [v for q in m.around[u] for v in m.quads[q] if v not in m.nb or v not in m.nb[u]] for u in us}
                moves = [{us[0]: q} for q in outline.near(m.xy[us[0]])] if len(us) == 1 else []
                for d in (2.0, 5.0, 10.0, 20.0, 35.0, 60.0):          # straight back from the joint
                    back = {}
                    for u in us:
                        P = Point(m.xy[u])
                        near = keep_out.exterior.interpolate(keep_out.exterior.project(P)) if keep_out.geom_type == "Polygon" else \
                            min((g.exterior.interpolate(g.exterior.project(P)) for g in keep_out.geoms if g.geom_type == "Polygon"), key=P.distance)
                        tx, ty = [sum(m.xy[v][k] for v in inner[u]) / max(1, len(inner[u])) - m.xy[u][k] for k in (0, 1)]
                        L = math.hypot(tx, ty)
                        nx, ny = m.xy[u][0] - near.x, m.xy[u][1] - near.y
                        N = math.hypot(nx, ny)
                        if N > 1.0 and not keep_out.contains(P) and nx * tx + ny * ty > 0:
                            back[u] = (m.xy[u][0] + d * nx / N, m.xy[u][1] + d * ny / N)
                        elif L > 1.0:
                            back[u] = (m.xy[u][0] + d * tx / L, m.xy[u][1] + d * ty / L)
                    if len(back) == len(us):
                        moves.append(back)
                els = sorted({k for u in us for k in m.around[u]})
                old = [_shape(m.pts(m.quads[k]), m.limit(m.quads[k])) for k in els]
                was = sum(over(m.polys[k]) for k in els)
                for mv in moves:
                    key = tuple((u, round(q[0], 1), round(q[1], 1)) for u, q in sorted(mv.items()))
                    if key in refused or any(math.dist(q, m.xy[v]) < MIN_STEP for u, q in mv.items() for v in m.nb[u] if v not in mv):
                        continue
                    if not all(_shape_ok(_shape(m.pts(m.quads[k], mv), m.limit(m.quads[k])), o) for k, o in zip(els, old)):
                        continue
                    polys = [m.poly(m.quads[k], mv) for k in els]
                    left = sum(a for a in map(over, polys) if a > 1.0)
                    if left < was - 1.0 and not any(m.overlaps(g, set(els)) for g in polys):
                        more = sum(outline.misfit(g) for g in polys) - sum(outline.misfit(m.polys[k]) for k in els)
                        tries.append((round(more / (was - left), 2), round(left - was, 1), key, mv) if least else (round(left - was, 1) if left > 1.0 else -1e9, round(more, 1), key, mv))
            if tries and not least:
                break
        done = False
        for _, _, key, mv in sorted(tries, key=lambda t: t[:3])[:12]:
            st = judge({**m.xy, **mv}, m.quads)
            rest = lambda s: {k: n for k, n in s["profile"].items() if k not in ("outline_gap", "outline_over")}
            if st["m"]["neighbour_area"] < cur["m"]["neighbour_area"] - 0.5 and profile_no_worse(rest(st), rest(cur)):
                m.xy, cur, done = {**m.xy, **mv}, st, True
                m.refresh()
                moved += len(mv)
                break
            refused.add(key)
        if not done and not tries:
            if not least or not bad:
                break
            least = False
            refused.clear()
    return m.xy, cur, moved


def unbend(xy, quads, cols, segs, outline, p, judge, cur, no_worse):
    """A line that turns more than 45 deg because the node beside the bend stands on a corner of the slab edge: that node slides along the edge, off the corner. The
    slab left open at the corner must cost less than the bend in the final pick (tune._broken_cost), and no other rule may be worse. A node on a column or a wall stays.
    Returns (xy, judgement, bends taken out)."""
    from .tune import BROKEN_COST, KINK_COST, KINK_HARD_COST, OUTLINE_COST
    walls = [LineString([(g["x1"], g["y1"]), (g["x2"], g["y2"])]) for g in segs]
    edge = ("outline_gap", "outline_over")

    def fold(st):
        return {**st, "count": st["count"] - sum(st["profile"].get(k, 0) for k in edge), "profile": {k: n for k, n in st["profile"].items() if k not in edge}}

    def price(st):
        return (OUTLINE_COST * sum(st["profile"].get(k, 0) for k in edge) + (BROKEN_COST + KINK_HARD_COST) * st["m"].get("kinks_all_over_45", 0)
                + KINK_COST * st["m"].get("kinks_all_over_30", 0))
    xy, n = dict(xy), 0
    while cur["m"].get("kinks_all_over_45", 0):
        m, best = _Mesh(xy, quads, p), None
        for k in sm.kink_passes(xy, quads, False)[0]:
            for u in sorted({u for e in k["edges"] for u in e} - {k["node"]}) if abs(k["turn"]) > 45.0 else ():
                if u not in m.nb or any(math.dist(xy[u], (c["x"], c["y"])) <= ON_EDGE for c in cols) or any(w.distance(Point(xy[u])) <= ON_EDGE for w in walls):
                    continue
                els = m.around[u]
                old = [_shape(m.pts(m.quads[i]), m.limit(m.quads[i])) for i in els]
                for at in outline.near(xy[u], (2.0, 5.0, 10.0, 15.0, 20.0, 30.0, 45.0, 60.0)):
                    if math.dist(at, xy[u]) < 0.5 or any(math.dist(at, xy[v]) < MIN_STEP for v in m.nb[u]) \
                            or not all(_shape_ok(_shape(m.pts(m.quads[i], {u: at}), m.limit(m.quads[i])), o) for i, o in zip(els, old)):
                        continue
                    st = judge({**xy, u: at}, quads)
                    key = (price(st), round(math.dist(at, xy[u]), 1), u, at)
                    if st["m"].get("kinks_all_over_45", 0) < cur["m"]["kinks_all_over_45"] and key[0] < price(cur) and no_worse(fold(st), fold(cur)) and (best is None or key < best[0]):
                        best = key, st
        if best is None:
            break
        (_, _, u, at), cur = best
        xy[u] = at
        n += 1
    return xy, cur, n


# ---------------------------------------------------------------- d. nudge, slide
def nudge(xy, quads, geo, judge, cur, better, max_aspect=15.0):
    """Lengthen the short side of every element over the aspect limit by moving its free node (or its sliding node along its own line)."""
    moved = 0
    xy = dict(xy)
    tried = set()
    while True:
        bad = []
        for i, q in enumerate(quads):
            side = [(math.dist(xy[q[k]], xy[q[(k + 1) % 4]]), k) for k in range(4)]
            if max(side)[0] > max_aspect * min(side)[0] and i not in tried:
                bad.append((i, min(side), max(side)[0]))
        if not bad:
            return xy, cur, moved
        i, (short, k), longest = bad[0]
        tried.add(i)
        q = quads[i]
        done = False
        for u, o in ((q[k], q[(k + 1) % 4]), (q[(k + 1) % 4], q[k])):
            rank, tan = geo.kind(xy[u])
            if rank >= 2 or short < 1e-6:
                continue
            d = ((xy[u][0] - xy[o][0]) / short, (xy[u][1] - xy[o][1]) / short)
            if rank == 1:                            # only along its own wall / slab edge, and only if that is the way out
                dot = d[0] * tan[0] + d[1] * tan[1]
                if abs(dot) < 0.7:
                    continue
                d = (tan[0] * dot, tan[1] * dot)
            for extra in (1.0, 3.0, 8.0, 15.0):
                step = longest / max_aspect - short + extra
                new = {**xy, u: (xy[u][0] + step * d[0], xy[u][1] + step * d[1])}
                st = judge(new, quads)
                if better(st, cur):
                    xy, cur, done = new, st, True
                    moved += 1
                    break
            if done:
                break


def slide(xy, quads, original, cols, outline, judge, cur, better):
    moved = 0
    xy = dict(xy)
    for _ in range(20):
        passes = [ps for ps in sm.kink_passes(xy, quads, False)[0] if abs(ps["turn"]) > KINK_MAX]
        nb = _boundary_neighbours(quads)
        done = False
        for ps in sorted(passes, key=lambda s: (-abs(s["turn"]), s["node"])):
            n = ps["node"]
            ends = [k[0] if k[1] == n else k[1] for k in ps["edges"]]
            for b, far in (ends, ends[::-1]):
                if b not in nb or any(math.dist(xy[b], c) <= ON_EDGE for c in cols) or any(math.dist(xy[b], c) <= 1.0 for c in outline.corners):
                    continue
                ring = next((r for r in outline.rings if r.distance(Point(xy[b])) <= ON_EDGE), None)
                if ring is None:
                    continue
                cands = []
                for dx, dy in ((xy[n][0] - xy[far][0], xy[n][1] - xy[far][1]), (xy[b][0] - xy[n][0], 0.0), (0.0, xy[b][1] - xy[n][1])):
                    L = math.hypot(dx, dy)
                    if L < 1e-9:
                        continue
                    hit = LineString([xy[n], (xy[n][0] + dx / L * 400.0, xy[n][1] + dy / L * 400.0)]).intersection(ring)
                    for g in getattr(hit, "geoms", [hit]):
                        if g.geom_type == "Point":
                            cands.append((round(math.dist((g.x, g.y), xy[n]), 3), (g.x, g.y)))
                # all the way, or part of the way when that would make the next strip too thin
                for q in [(xy[b][0] + f * (q[0] - xy[b][0]), xy[b][1] + f * (q[1] - xy[b][1])) for f in (1.0, 0.75, 0.5, 0.25) for _, q in sorted(cands)[:3]]:
                    if ring.distance(Point(q)) > 0.01:          # a curved edge: back onto it
                        z = ring.interpolate(ring.project(Point(q)))
                        q = (z.x, z.y)
                    if any(math.dist(q, xy[o]) < MIN_STEP for o in nb[b] + [n]) or math.dist(q, xy[b]) > REACH:
                        continue
                    new = dict(xy)
                    new[b] = q
                    st = ask(judge, new, quads, cur)
                    if better(st, cur):
                        xy, cur, done = new, st, True
                        original.discard(b)
                        moved += 1
                        break
                if done:
                    break
            if done:
                break
        if not done:
            break
    return xy, cur, moved


# ---------------------------------------------------------------- square up
def square_up(xy, quads, geo, p, judge, cur, no_worse, corners=(), rounds=4, reach=100.0):
    """Straighten the mesh: a free inner node moves level with one neighbour and / or plumb with another, a node on ONE wall or slab edge slides along
    it (never a column, a wall end or a slab corner), when the elements around it then hold more near-rectangles (M15) or straight edges (M14), never fewer of either, and no element
    gets narrower than the narrowest one was (the widen pass is not undone). A round is judged as a
    whole, and node by node only when the judge refuses it. Returns (xy, judgement, nodes moved)."""
    m = _Mesh(xy, quads, p)
    nbs = collections.defaultdict(set)
    for q in m.quads:
        for k in range(4):
            nbs[q[k]].update((q[k - 1], q[(k + 1) % 4]))
    free = {}
    for u in sorted(nbs):
        rank, tan = geo.kind(m.xy[u])
        if rank == 0 and u not in m.nb:
            free[u] = None
        elif rank == 1 and not any(math.dist(m.xy[u], c) <= 1.0 for c in corners):
            free[u] = tan
    moved = 0
    from .post import strip_widths
    wide = min(strip_widths(m.xy, m.quads), default=0.0) - 0.01

    def good(u, at):
        """(near-rectangles, straight edges, -worst corner sum) around u, or None when an element leaves its limits."""
        mv = {u: at}
        rect, worst = 0, 0.0
        if at != m.xy[u] and sum(sm.bay_price(m.pts(m.quads[i], mv)) for i in m.around[u]) > sum(sm.bay_price(m.pts(m.quads[i])) for i in m.around[u]) + 1e-6:
            return None          # one straight side more is no gain when an element beside it gets a bad corner or a thin strip
        for i in m.around[u]:
            s = _shape(m.pts(m.quads[i], mv), m.limit(m.quads[i]))
            if not _shape_ok(s, _shape(m.pts(m.quads[i]), m.limit(m.quads[i]))):
                return None
            if strip_widths(dict(enumerate(m.pts(m.quads[i], mv))), [range(4)])[0] < wide:
                return None
            rect += s[1] <= sm.RECT_TOL
            worst += s[1]
        straight = 0
        for v in nbs[u]:
            a = abs(math.degrees(math.atan2(m.xy[v][1] - at[1], m.xy[v][0] - at[0]))) % 90.0
            straight += min(a, 90.0 - a) <= sm.SKEW_STRAIGHT
        return rect, straight, -worst

    def step(u):
        x, y = m.xy[u]
        now = good(u, (x, y)) or (-1, -1, -math.inf)          # an element here is bad as it is: any place where none is, is better
        best = None
        tan = free[u]
        if tan is None:
            to = [(cx, cy) for cx in sorted({x} | {m.xy[v][0] for v in nbs[u]}) for cy in sorted({y} | {m.xy[v][1] for v in nbs[u]})]
        else:
            to = []
            for v in sorted(nbs[u]):
                for k in (0, 1):
                    if abs(tan[k]) > 0.2:
                        t = (m.xy[v][k] - m.xy[u][k]) / tan[k]
                        to.append((x + t * tan[0], y + t * tan[1]))
        for cx, cy in to:
            for f in (1.0, 0.5):
                at = (x + f * (cx - x), y + f * (cy - y))
                d = math.dist(at, (x, y))
                if d < 0.5 or d > reach or any(math.dist(at, m.xy[v]) < MIN_STEP for v in nbs[u]):
                    continue
                if tan is not None and geo.kind(at)[0] != 1:           # still on its edge, and not onto a corner or a wall end
                    continue
                g = good(u, at)
                if g is None or g[0] < now[0] or g[1] < now[1] or g[0] + g[1] == now[0] + now[1]:
                    continue
                key = (g[0] + g[1], round(g[2], 3), -round(d, 3))
                if best is None or key > best[0]:
                    best = (key, at)
        return best and best[1]

    def ok(st):
        return no_worse(st, cur) and st["m"].get("kinks_all_over_30", 0) <= cur["m"].get("kinks_all_over_30", 0)
    for _ in range(rounds):
        start, n = dict(m.xy), 0
        for u in free:
            at = step(u)
            if at:
                m.xy[u] = at
                n += 1
        if not n:
            break
        st = ask(judge, m.xy, m.quads, cur)
        if not ok(st):
            m.xy, n = start, 0
            for u in free:
                at = step(u)
                if at:
                    was, m.xy[u] = m.xy[u], at
                    st = ask(judge, m.xy, m.quads, cur)
                    if ok(st):
                        cur = st
                        n += 1
                    else:
                        m.xy[u] = was
            moved += n
            break
        cur = st
        moved += n
    return m.xy, cur, moved


# ---------------------------------------------------------------- e. follow
def follow(xy, quads, original, cols, segs, outline, p, judge, cur, no_worse, rim=None):
    m = _Mesh(xy, quads, p)
    walls = [LineString([(g["x1"], g["y1"]), (g["x2"], g["y2"])]) for g in segs]
    colpts = [(c[0], c[1]) for c in cols]
    info = {"moved": 0, "dropped": 0, "filled": 0}
    rim = prep(rim) if rim is not None and not rim.is_empty else None       # the bare rim beside a core wall is accepted: never filled
    broken = lambda: bool({"outline_gap", "outline_over"} & set(cur["profile"]))
    refused = set()          # (what, where) the judge said no to: not asked again

    def fixed(u):
        P = Point(m.xy[u])
        return any(math.dist(m.xy[u], c) <= ON_EDGE for c in colpts) or any(w.distance(P) <= ON_EDGE for w in walls) \
            or any(math.dist(m.xy[u], c) <= 1.0 for c in outline.corners)

    def accept(new_xy, new_quads, key):
        nonlocal cur
        st = ask(judge, new_xy, new_quads, cur)
        if not no_worse(st, cur) or st["m"].get("kinks_all_over_30", 0) > cur["m"].get("kinks_all_over_30", 0):      # nor a new visible bend
            refused.add(key)
            return False
        m.xy, m.quads, cur = new_xy, new_quads, st
        m.refresh()
        return True

    def move_nodes():
        n = 0
        for u in sorted(m.nb):
            if u not in m.nb or fixed(u):
                continue
            els = m.around[u]
            base = sum(outline.misfit(m.polys[i]) for i in els)
            old = [_shape(m.pts(m.quads[i]), m.limit(m.quads[i])) for i in els]
            best = []
            for q in outline.near(m.xy[u]):
                key = ("move", u, round(q[0], 1), round(q[1], 1))
                if key in refused or math.dist(q, m.xy[u]) < 0.05 or any(math.dist(q, m.xy[o]) < MIN_STEP for o in m.nb[u]):
                    continue
                mv = {u: q}
                if not all(_shape_ok(_shape(m.pts(m.quads[i], mv), m.limit(m.quads[i])), o) for i, o in zip(els, old)):
                    continue
                polys = [m.poly(m.quads[i], mv) for i in els]
                if sum(outline.in_hole(pg) for pg in polys) > sum(outline.in_hole(m.polys[i]) for i in els) + 0.5:          # never further into an opening
                    continue
                gain = base - sum(outline.misfit(pg) for pg in polys)
                if gain > MIN_GAIN and not any(m.overlaps(pg, set(els)) for pg in polys):
                    best.append((-round(gain, 1), len(best), q, key))
            for _, _, q, key in sorted(best)[:3]:
                if accept({**m.xy, u: q}, m.quads, key):
                    n += 1
                    break
        return n

    def drop_elements():
        n = 0
        again = True
        while again:
            again = False
            for i in sorted(range(len(m.quads)), key=lambda i: -outline.misfit(m.polys[i])):
                if outline.misfit(m.polys[i]) <= MIN_GAIN:
                    break
                key = ("drop", tuple(sorted(m.quads[i])))
                if key in refused or not any(u in m.nb for u in m.quads[i]):
                    continue
                if accept(m.xy, [q for k, q in enumerate(m.quads) if k != i], key):
                    n += 1
                    again = True
                    break
        return n

    def round_corner(b, a, c, k):
        """A notch at a rounded slab corner: the fourth corner would be too flat (over 150 deg) where the two edge nodes stand, so they slide apart
        along the slab edge first."""
        out = []
        if fixed(a) or fixed(c):
            return out
        for r in outline.rings:
            if max(r.distance(Point(m.xy[a])), r.distance(Point(m.xy[c]))) > 1.0:
                continue
            L, ta, tc = r.length, r.project(Point(m.xy[a])), r.project(Point(m.xy[c]))
            s, gap = (1.0, (tc - ta) % L) if (tc - ta) % L <= L / 2 else (-1.0, (ta - tc) % L)          # from a to c the short way round
            for da, dc in [(x, y) for x in (0.0, 40.0, 80.0, 120.0, 160.0) for y in (0.0, 40.0, 80.0, 120.0, 160.0) if x or y]:
                at = lambda t: r.interpolate(t % L).coords[0]
                mv = {a: at(ta - s * da), c: at(tc + s * dc)}
                els = sorted(set(m.around[a]) | set(m.around[c]))
                old = [_shape(m.pts(m.quads[i]), m.limit(m.quads[i])) for i in els]
                if not all(_shape_ok(_shape(m.pts(m.quads[i], mv), m.limit(m.quads[i])), w) for i, w in zip(els, old)):
                    continue
                for f in (0.4, 0.5, 0.6):
                    dq = at(ta - s * da + s * f * (gap + da + dc))
                    ids, pts = [a, b, c], [mv[a], m.xy[b], mv[c], dq]
                    if Polygon(pts).exterior.is_ccw is False:
                        ids, pts = [c, b, a], [mv[c], m.xy[b], mv[a], dq]
                    key = ("round", b, round(da), round(dc), f)
                    if key in refused or not _shape_ok(_shape(pts, p.edge_max_side)):
                        continue
                    polys = [m.poly(m.quads[i], mv) for i in els]
                    gain = sum(outline.misfit(m.polys[i]) for i in els) - sum(outline.misfit(g) for g in polys) - outline.misfit(Polygon(pts))
                    if gain <= MIN_GAIN or outline.in_hole(Polygon(pts)) > 0.5 or any(m.overlaps(g, set(els)) for g in polys + [Polygon(pts)]):
                        continue
                    if rim is not None and rim.contains(Polygon(pts).centroid):
                        continue
                    out.append((-round(gain, 1), b, k + len(out), ids, None, dq, key, mv))
        return sorted(out, key=lambda t: t[:3])[:4]

    def trim_corners():
        """A mesh corner that stands outside a rounded slab corner comes back onto the curve; the two edge nodes beside it may slide along the edge
        to make room (a corner over 150 deg is never made)."""
        n = 0
        for b in sorted(m.nb):
            if b not in m.nb or len(m.nb[b]) != 2 or len(m.around[b]) != 1 or fixed(b) or outline.dist(m.xy[b]) < 5.0:
                continue
            a, c = sorted(m.nb[b])
            best = []
            for r in outline.rings:
                if max(r.distance(Point(m.xy[a])), r.distance(Point(m.xy[c]))) > 1.0:
                    continue
                L, ta, tc = r.length, r.project(Point(m.xy[a])), r.project(Point(m.xy[c]))
                s, gap = (1.0, (tc - ta) % L) if (tc - ta) % L <= L / 2 else (-1.0, (ta - tc) % L)
                go = (0.0, 40.0, 80.0, 120.0, 160.0)
                for da in (0.0,) if fixed(a) else go:
                    for dc in (0.0,) if fixed(c) else go:
                        for f in (0.35, 0.5, 0.65):
                            at = lambda t: r.interpolate(t % L).coords[0]
                            mv = {b: at(ta - s * da + s * f * (gap + da + dc))}
                            if da:
                                mv[a] = at(ta - s * da)
                            if dc:
                                mv[c] = at(tc + s * dc)
                            key = ("trim", b, round(mv[b][0], 1), round(mv[b][1], 1), round(da), round(dc))
                            els = sorted({i for u in mv for i in m.around[u]})
                            if key in refused or not all(_shape_ok(_shape(m.pts(m.quads[i], mv), m.limit(m.quads[i])),
                                                                   _shape(m.pts(m.quads[i]), m.limit(m.quads[i]))) for i in els):
                                continue
                            polys = [m.poly(m.quads[i], mv) for i in els]
                            gain = sum(outline.misfit(m.polys[i]) for i in els) - sum(outline.misfit(g) for g in polys)
                            if gain > MIN_GAIN and sum(map(outline.in_hole, polys)) <= sum(outline.in_hole(m.polys[i]) for i in els) + 0.5 \
                                    and not any(m.overlaps(g, set(els)) for g in polys):
                                best.append((-round(gain, 1), len(best), mv, key))
            for _, _, mv, key in sorted(best, key=lambda t: t[:2])[:4]:
                if accept({**m.xy, **mv}, m.quads, key):
                    n += 1
                    break
        return n

    def fill_notches():
        n = 0
        again = True
        while again and n < 200 and broken():
            again = False
            cands = []
            for b in sorted(m.nb):
                if len(m.nb[b]) != 2:
                    continue
                a, c = m.nb[b]
                four = (m.xy[a][0] + m.xy[c][0] - m.xy[b][0], m.xy[a][1] + m.xy[c][1] - m.xy[b][1])          # the fourth corner of the parallelogram
                mid = ((m.xy[a][0] + m.xy[c][0]) / 2, (m.xy[a][1] + m.xy[c][1]) / 2)
                for d, dq in [(None, q) for q in outline.near(four) + outline.near(mid)] \
                        + [(o, m.xy[o]) for o in sorted(set(m.nb[a]) | set(m.nb[c])) if o not in (a, b, c)]:          # or joined to a corner of the element beside it
                    ids = [a, b, c]
                    pts = [m.xy[a], m.xy[b], m.xy[c], dq]
                    if Polygon(pts).exterior.is_ccw is False:
                        ids, pts = [c, b, a], [m.xy[c], m.xy[b], m.xy[a], dq]
                    if d is None and min(math.dist(dq, m.xy[o]) for o in (a, b, c)) < MIN_STEP:
                        continue
                    if not _shape_ok(_shape(pts, p.edge_max_side)):
                        continue
                    key = ("fill", b, round(dq[0], 1), round(dq[1], 1))
                    pg = Polygon(pts)
                    gain = -outline.misfit(pg)
                    if key in refused or gain <= MIN_GAIN or (pg.area + gain) / 2 < FILL_SHARE * pg.area or m.overlaps(pg, set()):
                        continue
                    if rim is not None and rim.contains(pg.centroid):
                        continue
                    if outline.in_hole(pg) > 0.5 or any(m.slit(u, dq, {b, d}) for u in (a, c)):
                        continue
                    cands.append((-round(gain, 1), b, len(cands), ids, d, dq, key))
                cands += round_corner(b, a, c, len(cands))
            for _, _, _, ids, d, dq, key, *slid in sorted(cands, key=lambda t: t[:3])[:12]:
                new_xy = {**m.xy, **(slid[0] if slid else {})}
                if d is None:
                    d = max(new_xy) + 1
                    new_xy[d] = dq
                if accept(new_xy, m.quads + [ids + [d]], key):
                    n += 1
                    again = True
                    break
        return n

    def fill_strips():
        """One element between an edge of the mesh and the slab outline beside it (both its nodes are held off the outline by columns)."""
        n = 0
        again = True
        while again and n < 200 and broken():
            again = False
            cands = []
            for (a, b), els in sorted(_edge_owner(m.quads).items()):
                # measured at the middle of the side: a corner column may stand on the OTHER slab edge
                if len(els) != 1 or outline.dist(((m.xy[a][0] + m.xy[b][0]) / 2, (m.xy[a][1] + m.xy[b][1]) / 2)) < 10.0:
                    continue
                q = m.quads[els[0]]
                if q[(q.index(a) + 1) % 4] != b:
                    a, b = b, a                      # a -> b runs counter-clockwise on the element, so the slab edge is on the right
                dx, dy = m.xy[b][0] - m.xy[a][0], m.xy[b][1] - m.xy[a][1]
                L = math.hypot(dx, dy)
                out = []
                for u in (a, b):
                    ray = LineString([m.xy[u], (m.xy[u][0] + dy / L * 120.0, m.xy[u][1] - dx / L * 120.0)])
                    hits = []
                    for r in outline.rings:
                        h = ray.intersection(r)
                        for g in getattr(h, "geoms", [h]):
                            if g.geom_type == "Point":
                                hits.append((g.x, g.y))
                            elif g.geom_type == "LineString" and not g.is_empty:          # the ray runs along a slab edge: to its end
                                hits.append(max(g.coords, key=lambda c: math.dist(c, m.xy[u])))
                    hits = [h for h in hits if math.dist(h, m.xy[u]) >= 10.0]
                    if hits:
                        out.append(min(hits, key=lambda h: (math.dist(h, m.xy[u]), h)))
                if len(out) < 2:
                    continue
                pts = [m.xy[b], m.xy[a], out[0], out[1]]
                pg = Polygon(pts)
                key = ("strip", a, b)
                if key in refused or not _shape_ok(_shape(pts, p.edge_max_side)) or (rim is not None and rim.contains(pg.centroid)):
                    continue
                if outline.in_hole(pg) > 0.5 or m.slit(a, out[0], {b}) or m.slit(b, out[1], {a}):
                    continue
                gain = -outline.misfit(pg)
                if gain > MIN_GAIN and (pg.area + gain) / 2 >= FILL_SHARE * pg.area and not m.overlaps(pg, set()):
                    cands.append((-round(gain, 1), a, b, out, key))
            for _, a, b, out, key in sorted(cands):
                k = max(m.xy) + 1
                if accept({**m.xy, k: out[0], k + 1: out[1]}, m.quads + [[b, a, k, k + 1]], key):
                    n += 1
                    again = True
                    break
        return n

    for _ in range(ROUNDS):
        if not broken():
            break
        a, b = move_nodes() + trim_corners(), drop_elements()
        before = (m.xy, m.quads, cur)
        c = fill_notches() + fill_strips()
        if c:
            c += fill_notches()
        if c and cur["count"] >= before[2]["count"]:          # more elements must buy something: the fills of this round go again together
            (m.xy, m.quads, cur), c = before, 0
            m.refresh()
        info["moved"] += a
        info["dropped"] += b
        info["filled"] += c
        if not a + b + c:
            break
    return m.xy, m.quads, cur, info
