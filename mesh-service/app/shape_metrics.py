"""
shape_metrics.py - how "stacked-rectangle" a quad mesh is, and how well it follows the slab outline
(grid-bend-1.7, rules M13-M16 in P3D_Floor_Mesh_Rules.md).

The same functions measure the tool's mesh and the hand-made P3D mesh, so every limit in the rules
comes from one ruler. Inputs are plain data: xy = {node id: (x, y)}, quads = [[id, id, id, id], ...].

    kink_passes     all-node kinks (grid-bend-1.8): every line through every node, T and outline nodes included
    line_kinks      M9 / M13  how far a mesh line turns at a node (0 = straight)
    edge_skew       M14       how far an element edge leans off the nearest axis (0 = horizontal / vertical)
    rect_share      M15       share of elements whose four corners are all within 90 +- RECT_TOL
    outline_match   M16       slab not meshed + mesh off the slab, measured as areas, not netted
"""
from __future__ import annotations

import collections
import functools
import math

import numpy as np
import shapely
from shapely.geometry import Polygon

RECT_TOL = 15.0          # M15: a "rectangle" has every corner within 75-105 deg
SKEW_STRAIGHT = 5.0      # M14: an edge within this of an axis counts as straight
CORNER_TURN = 30.0       # an outline turn this large or more is a slab corner, not a kink
ZIGZAG_MIN = 10.0        # two adjacent kinks on one line count as a zig-zag when both turn at least this, opposite ways


class Kept:
    """What make(g) gave for the last few outlines g. The trial moves measure hundreds of meshes against the same slab, so what depends on the slab alone
    is worked out once. By object, not by shape: a shapely outline never changes."""

    def __init__(self, make, size=8):
        self.make, self.size, self.have = make, size, []

    def __call__(self, g):
        for o, v in self.have:
            if o is g:
                return v
        v = self.make(g)
        self.have = self.have[1 - self.size:] + [(g, v)]
        return v


def line_kinks(xy, quads):
    """[(node, kink deg)] at every interior node with exactly 4 elements; 2 lines per node."""
    elems_of = collections.defaultdict(list)
    for q in quads:
        n = len(q)
        for k in range(n):
            elems_of[q[k]].append((q[k - 1], q[(k + 1) % n]))
    out = []
    for nd in sorted(elems_of, key=str):
        pairs = elems_of[nd]
        if len(pairs) != 4:
            continue
        nb = collections.Counter()
        for a, b in pairs:
            nb[a] += 1
            nb[b] += 1
        if len(nb) != 4 or any(v != 2 for v in nb.values()):
            continue
        same = {frozenset(pr) for pr in pairs}
        ns = sorted(nb, key=str)
        used = set()
        for i in range(4):
            for j in range(i + 1, 4):
                if frozenset((ns[i], ns[j])) in same or i in used or j in used:
                    continue
                used |= {i, j}
                p, a, b = xy[nd], xy[ns[i]], xy[ns[j]]
                v1 = (a[0] - p[0], a[1] - p[1])
                v2 = (b[0] - p[0], b[1] - p[1])
                l1, l2 = math.hypot(*v1), math.hypot(*v2)
                if l1 < 1e-9 or l2 < 1e-9:
                    continue
                c = max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (l1 * l2)))
                out.append((nd, 180.0 - math.degrees(math.acos(c))))
    return out


def _turn_deg(vin, vout):
    return math.degrees(math.atan2(vin[0] * vout[1] - vin[1] * vout[0], vin[0] * vout[0] + vin[1] * vout[1]))


@functools.lru_cache(maxsize=50000)
def _pairs_at(arms):
    """The lines through one node. arms = ((dx, dy, on the mesh edge), ...), its edges. Returns [(arm, arm, turn in deg, kind)]; kind None = a slab corner.
    A trial move changes a few nodes, so nearly every node is looked up, not worked out again."""
    prs = []
    if len(arms) == 4 and not any(a[2] for a in arms):
        ang = sorted(range(4), key=lambda i: math.atan2(arms[i][1], arms[i][0]))
        prs += [(ang[0], ang[2]), (ang[1], ang[3])]
    else:
        pool = list(range(len(arms)))
        while len(pool) >= 2:
            best = None
            for i in range(len(pool)):
                for j in range(i + 1, len(pool)):
                    va, vb = arms[pool[i]], arms[pool[j]]
                    c = (va[0] * vb[0] + va[1] * vb[1]) / (math.hypot(va[0], va[1]) * math.hypot(vb[0], vb[1]) + 1e-12)
                    if best is None or c < best[0]:
                        best = (c, i, j)
            _, i, j = best
            prs.append((pool[i], pool[j]))
            pool = [p for q, p in enumerate(pool) if q not in (i, j)]
    out = []
    for i, j in prs:
        va, vb = arms[i], arms[j]
        t = _turn_deg((-va[0], -va[1]), vb)
        both_b = va[2] and vb[2]
        out.append((i, j, t, None if both_b and abs(t) >= CORNER_TURN else "outline" if both_b else "T" if len(arms) == 3 else "interior"))
    return tuple(out)


WALL_RUN = 12.0          # in: so much of the side of an element has to lie along the wall whose end or node stands on it


def conform(xy, quads, hanging, segs, tol=0.5):
    """Where mesh lines stop at a wall (owner rule 12-24, as in the hand meshes): the end of a wall, or a node on it, may stand on the side of the element across
    the line of that wall when the side runs along the wall from there. hanging = engine._hanging_nodes: [(node, (a, b))].
    Returns (the elements with those nodes put into their sides, [(node, (a, b))] = the stops). Every other node on a side stays what it is: a broken connection."""
    walls = [((g["x1"], g["y1"]), (g["x2"], g["y2"])) for g in segs if g.get("kind") == "WALL"]
    stops = []
    for u, (a, b) in hanging:
        (ax, ay), (bx, by) = xy[a], xy[b]
        L = math.hypot(bx - ax, by - ay)
        ux, uy = (bx - ax) / L, (by - ay) / L

        def along(q):
            return (q[0] - ax) * ux + (q[1] - ay) * uy, abs((q[0] - ax) * uy - (q[1] - ay) * ux)
        t, spans = along(xy[u])[0], []
        for w in walls:
            (t0, d0), (t1, d1) = along(w[0]), along(w[1])
            if t0 > t1:
                (t0, d0), (t1, d1) = (t1, d1), (t0, d0)
            lo, hi = max(t0, 0.0), min(t1, L)
            if hi - lo > tol and all(d0 + (d1 - d0) * (s - t0) / (t1 - t0) <= 2.0 * tol for s in (lo, hi)):
                spans.append((lo, hi))
        lo, hi = t, t                    # the stretch of wall around the node: pieces that touch are one wall
        for _ in spans:
            for s0, s1 in spans:
                if s0 <= hi + tol and s1 >= lo - tol:
                    lo, hi = min(lo, s0), max(hi, s1)
        if hi - lo >= min(WALL_RUN, 0.5 * L):
            stops.append((u, (a, b)))
    if not stops:
        return quads, []
    put = collections.defaultdict(list)
    for u, e in stops:
        put[e].append(u)
    out = []
    for q in quads:
        r = []
        for k in range(len(q)):
            a, b = q[k], q[(k + 1) % len(q)]
            r += [a, *sorted(put.get((a, b) if a < b else (b, a), ()), key=lambda u: math.dist(xy[u], xy[a]))]
        out.append(r)
    return out, stops


def kink_passes(xy, quads, zigzags=True):
    """
    All-node kinks (ported from the study ruler demo_lib.kink_passes). Returns (passes, corners, zigzags).
    pass = {node, turn (signed deg, 0 = straight), kind in interior / T / outline, edges (a, b)}.
    Pairing at a node: interior with 4 edges = the two opposite pairs; a T node (3 edges) or a boundary node pairs
    the most-opposite edges (the stem of a T ends there). An outline turn of CORNER_TURN deg or more is a slab corner:
    listed in corners, never a pass. zigzags = [(node, node, turn1, turn2)]: adjacent passes on one line that turn
    opposite ways, both at least ZIGZAG_MIN deg (zigzags=False: not looked for, the list stays empty).
    """
    edge_n = collections.defaultdict(int)
    for e in quads:
        for i in range(len(e)):
            a, b = e[i], e[(i + 1) % len(e)]
            if a != b:
                edge_n[(a, b) if a < b else (b, a)] += 1
    inc = collections.defaultdict(list)
    for k in edge_n:
        inc[k[0]].append(k)
        inc[k[1]].append(k)

    passes = []
    corners = []
    for n in inc:
        es = inc[n]
        if len(es) < 2:
            continue
        x, y = xy[n]
        arms = []
        for k in es:
            ox, oy = xy[k[1] if k[0] == n else k[0]]
            arms.append((ox - x, oy - y, edge_n[k] == 1))
        for i, j, t, kind in _pairs_at(tuple(arms)):
            if kind is None:
                corners.append(n)
            else:
                passes.append({"node": n, "turn": t, "kind": kind, "edges": (es[i], es[j])})
    if not zigzags:
        return passes, corners, []
    # chains -> zig-zags
    by_edge = collections.defaultdict(list)
    for i, p in enumerate(passes):
        for k in p["edges"]:
            by_edge[k].append(i)

    def other(i, e):
        ks = passes[i]["edges"]
        return ks[1] if ks[0] == e else ks[0]

    seen = set()
    zig = []
    for i0 in range(len(passes)):
        if i0 in seen:
            continue
        cur = i0
        ein = passes[i0]["edges"][0]
        guard = 0
        while guard < 100000:        # walk back to an end of the chain this pass belongs to
            guard += 1
            nx = [j for j in by_edge[ein] if j != cur]
            if not nx or nx[0] == i0:
                break
            cur_next = nx[0]
            ein = other(cur_next, ein)
            cur = cur_next
        order = []
        ein_f = ein
        cur = cur
        while cur is not None and cur not in seen:
            seen.add(cur)
            pp = passes[cur]
            t = pp["turn"] if ein_f == pp["edges"][0] else -pp["turn"]
            order.append((cur, t))
            eout = other(cur, ein_f)
            nx = [j for j in by_edge[eout] if j != cur]
            cur = nx[0] if nx else None
            ein_f = eout
        for (i1, t1), (i2, t2) in zip(order[:-1], order[1:]):
            if abs(t1) >= ZIGZAG_MIN and abs(t2) >= ZIGZAG_MIN and t1 * t2 < 0:
                zig.append((passes[i1]["node"], passes[i2]["node"], t1, t2))
    return passes, corners, zig


def grid_edge_share(xy, quads, dirs=(0.0,), tol=SKEW_STRAIGHT):
    """Share (0-1) of distinct element edges within tol deg of a grid axis. dirs = grid direction(s) in deg (default: the global axes)."""
    seen = set()
    n_ok = 0
    n = 0
    for q in quads:
        m = len(q)
        for k in range(m):
            key = frozenset((q[k], q[(k + 1) % m]))
            if key in seen:
                continue
            seen.add(key)
            (x1, y1), (x2, y2) = xy[q[k]], xy[q[(k + 1) % m]]
            if abs(x2 - x1) + abs(y2 - y1) < 1e-9:
                continue
            d = math.degrees(math.atan2(y2 - y1, x2 - x1)) % 90.0
            dev = min(min((d - g) % 90.0, 90.0 - (d - g) % 90.0) for g in dirs)
            n += 1
            n_ok += dev <= tol
    return n_ok / n if n else 1.0


def all_node_summary(xy, quads, trial=False):
    """The all-node numbers in one dict: kinks_all_over_30 / _45, kink_all_max_deg, zigzags, edges_grid5_pct. trial = only the kinks, for the trial moves."""
    passes, _, zig = kink_passes(xy, quads, not trial)
    k = [abs(p["turn"]) for p in passes]
    if trial:
        return {"kinks_all_over_30": sum(1 for d in k if d > 30.0), "kinks_all_over_45": sum(1 for d in k if d > 45.0)}
    return {
        "kinks_all_over_30": sum(1 for d in k if d > 30.0),
        "kinks_all_over_45": sum(1 for d in k if d > 45.0),
        "kink_all_max_deg": round(max(k), 1) if k else 0.0,
        "zigzags": len(zig),
        "edges_grid5_pct": round(100.0 * grid_edge_share(xy, quads), 1),
    }


def edge_skew(xy, quads):
    """Angle of every distinct element edge off its nearest axis (deg, 0-45)."""
    seen = set()
    out = []
    for q in quads:
        n = len(q)
        for k in range(n):
            key = frozenset((q[k], q[(k + 1) % n]))
            if key in seen:
                continue
            seen.add(key)
            (x1, y1), (x2, y2) = xy[q[k]], xy[q[(k + 1) % n]]
            dx, dy = abs(x2 - x1), abs(y2 - y1)
            if dx + dy < 1e-9:
                continue
            a = math.degrees(math.atan2(min(dx, dy), max(dx, dy)))
            out.append(a)
    return out


def _corners(q):
    n = len(q)
    out = []
    for k in range(n):
        p0, p1, p2 = q[k - 1], q[k], q[(k + 1) % n]
        v1 = (p0[0] - p1[0], p0[1] - p1[1])
        v2 = (p2[0] - p1[0], p2[1] - p1[1])
        l1, l2 = math.hypot(*v1), math.hypot(*v2)
        if l1 < 1e-9 or l2 < 1e-9:
            out.append(0.0)
            continue
        c = max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (l1 * l2)))
        out.append(math.degrees(math.acos(c)))
    return out


SKEW_FREE = 30.0         # deg off square: here a corner costs one element; from RECT_TOL (a near rectangle, no price) the price rises evenly to it
SKEW_BAD = 45.0          # ... from here on it is a bad shape: one side that comes to a square corner between two others can always halve it, so more than this is never needed there
SKEW_COSTS = 1.0, 3.0    # elements an element is worth whose worst corner stands just over SKEW_FREE, and at SKEW_BAD (evenly between them)
BAD_COST = 3.0           # ... that much more just over SKEW_BAD
BAD_STEP = 3.0           # ... and one more for every step of this many deg further
STRIP_WIDE = 60.0        # in: an element narrower than this is a thin strip
STRIP_COST = 3.0         # elements a strip of no width would be worth: the price grows evenly from 0 at STRIP_WIDE
ANGLE_TOL = 0.05         # deg: a corner this little over SKEW_BAD is not over it


def corner_price(worst):
    """What an element costs, in elements, whose worst corner stands this many deg off square."""
    if worst <= SKEW_FREE:
        return SKEW_COSTS[0] * max(0.0, worst - RECT_TOL) / (SKEW_FREE - RECT_TOL)
    if worst <= SKEW_BAD + ANGLE_TOL:
        return SKEW_COSTS[0] + (SKEW_COSTS[1] - SKEW_COSTS[0]) * (worst - SKEW_FREE) / (SKEW_BAD - SKEW_FREE)
    return SKEW_COSTS[1] + BAD_COST + (worst - SKEW_BAD) / BAD_STEP


def width_of(q):
    """The mean width of an element across its narrow way (q = its corners)."""
    s = [math.dist(q[k - 1], q[k]) for k in range(len(q))]
    return min(s[0] + s[2], s[1] + s[3]) / 2.0 if len(q) == 4 else min(s)


def worst_corner(q):
    """How far the worst corner of an element is off square (deg)."""
    return max(abs(a - 90.0) for a in _corners(q))


def bay_price(q):
    """What the shape of one element costs, in elements (q = its corners): the worst corner off square, and a narrow strip."""
    return corner_price(worst_corner(q)) + STRIP_COST * max(0.0, 1.0 - width_of(q) / STRIP_WIDE)


@functools.lru_cache(maxsize=100000)
def _form(q):
    """(worst corner off square, width) of the element with these corners. A trial move changes a few elements, so nearly every one is looked up."""
    return worst_corner(q), width_of(q)


def shape_costs(xy, quads):
    """The metrics about bad shapes: what all shapes cost in elements, the elements with a corner over SKEW_BAD off square, the thin strips."""
    price, bad, thin = 0.0, 0, 0
    for q in quads:
        worst, wide = _form(tuple([xy[u] for u in q]))
        price += corner_price(worst) + STRIP_COST * max(0.0, 1.0 - wide / STRIP_WIDE)
        bad += worst > SKEW_BAD + ANGLE_TOL
        thin += wide < STRIP_WIDE
    return {"shape_price": round(price, 2), "elements_skew_over_45": bad, "thin_strips": thin}


LEAN_MAX = 30.0          # deg: a mesh line leaves a slab corner along the slab edge or square to it, or leaning less than this
LEAN_LEAST = 60.0        # in: a column nearer to the corner than this leaves no room for two lines


BIG_HOLE = 565.0         # in: the longest side an element may have. A hole longer than this has a mesh line on its side anyway


HAIRLINE = 0.25          # in: a hole narrower than twice this is where two slab parts meet, not an opening


def slab_corners(domain, turn=CORNER_TURN, small=False):
    """[(x, y, way of the slab edge before it, way of the edge after it)] of the slab corners (deg), those of a hole longer than BIG_HOLE too. Around a smaller opening one
    side from each corner to a column of the bay is the mesh with the fewest elements, and those sides may lean (Params.spokes): small = its corners only."""
    out = []
    for poly in getattr(domain, "geoms", [domain]):
        big = [r for r in poly.interiors if max(r.bounds[2] - r.bounds[0], r.bounds[3] - r.bounds[1]) > BIG_HOLE]
        big = [r for r in big if not Polygon(r).buffer(-HAIRLINE).is_empty]          # a gap between two slab parts with no width has no corners
        for ring in [r for r in poly.interiors if r not in big and not Polygon(r).buffer(-HAIRLINE).is_empty] if small else [poly.exterior, *big]:
            cs = [c for k, c in enumerate(ring.coords[:-1]) if k == 0 or math.dist(c, ring.coords[k - 1]) > 1.0]
            for k, p in enumerate(cs):
                a, b = cs[k - 1], cs[(k + 1) % len(cs)]
                w, v = (math.degrees(math.atan2(t[1] - s[1], t[0] - s[0])) for s, t in ((a, p), (p, b)))
                if abs((v - w + 180.0) % 360.0 - 180.0) >= turn:
                    out.append((p[0], p[1], w, v))
    return sorted(set(out))


def leans(c, corner):
    """Does a side from the point c to this slab corner (see slab_corners) lean over LEAN_MAX off both slab edges there?"""
    dx, dy = corner[0] - c[0], corner[1] - c[1]
    if max(abs(dx), abs(dy)) <= LEAN_LEAST:
        return False
    way = math.degrees(math.atan2(dy, dx))
    return min(min((way - w) % 90.0, (w - way) % 90.0) for w in corner[2:]) > LEAN_MAX


LEAN_SIDES = 4           # so many sides a line may have from the slab corner to the column


def leaning_lines(xy, sides, cols, corners):
    """Mesh lines that lean from a slab corner to a column (owner 12-24; the 12 hand meshes have none): both ends are fixed, so no step can put such a line straight,
    and it makes thin triangles of everything beside it. The line of the column goes straight on to the slab edge and the corner has a line of its own.
    sides = {(node, node): elements on it}. corners: see slab_corners. A line runs straight on through nodes that are neither. [(node of the corner, node of the column)]"""
    if not corners or not cols:
        return []
    cell = collections.defaultdict(list)
    for u, q in xy.items():
        cell[int(q[0] // 4), int(q[1] // 4)].append(u)

    def at(x, y):
        i, j = int(x // 4), int(y // 4)
        near = [(math.dist(xy[u], (x, y)), u) for a in (-1, 0, 1) for b in (-1, 0, 1) for u in cell.get((i + a, j + b), ())]
        return min(near)[1] if near and min(near)[0] <= 1.0 else None
    corner = {}
    for c in corners:
        u = at(c[0], c[1])
        if u is not None:
            corner[u] = c
    column = {at(c["x"], c["y"]) for c in cols} - corner.keys()
    arms = collections.defaultdict(list)
    for a, b in sides:
        arms[a].append(b)
        arms[b].append(a)

    def on(a, n):
        """The node after n on the line that comes from a, None when the line ends at n."""
        es = arms[n]
        x, y = xy[n]
        for i, j, _, kind in _pairs_at(tuple((xy[o][0] - x, xy[o][1] - y, sides[(n, o) if n < o else (o, n)] == 1) for o in es)):
            if kind is not None and a in (es[i], es[j]):
                return es[j] if es[i] == a else es[i]
        return None
    out = set()
    for c, k in corner.items():
        for n in arms[c]:
            was = c
            for _ in range(LEAN_SIDES):
                if n is None or n in corner:
                    break
                if n in column:
                    if leans(xy[n], k):
                        out.add((c, n))
                    break
                was, n = n, on(was, n)
    return sorted(out)


def skewed_elements(xy, quads, tol=30.0):
    """Elements with a corner more than tol off 90 deg."""
    n = 0
    for q in quads:
        for k in range(len(q)):
            a, b, c = xy[q[k - 1]], xy[q[k]], xy[q[(k + 1) % len(q)]]
            v, w = (a[0] - b[0], a[1] - b[1]), (c[0] - b[0], c[1] - b[1])
            d = math.hypot(*v) * math.hypot(*w)
            if d < 1e-9 or abs(math.degrees(math.acos(max(-1.0, min(1.0, (v[0] * w[0] + v[1] * w[1]) / d)))) - 90.0) > tol:
                n += 1
                break
    return n


BAY_MIN, BAY_MAX, BAY_TILT, BAY_CLEAR, BAY_OFF = 120.0, 565.0, 15.0, 40.0, 60.0


def _off_line(p, a, b, L):
    """Distance of p from the straight line a-b, measured inside its length L."""
    t = ((p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])) / L
    return abs((p[0] - a[0]) * (b[1] - a[1]) - (p[1] - a[1]) * (b[0] - a[0])) / L if 0.0 <= t <= L else min(math.dist(p, a), math.dist(p, b))


@functools.lru_cache(maxsize=16)
def _bays(pts):
    """The bays between these columns: [(column, column, distance)]. They do not change while the mesh does."""
    tan, out = math.tan(math.radians(BAY_TILT)), []
    for i, a in enumerate(pts):
        for b in pts[i + 1:]:
            if b[0] - a[0] > BAY_MAX:
                break
            dx, dy = abs(b[0] - a[0]), abs(b[1] - a[1])
            L = math.hypot(dx, dy)
            if BAY_MIN <= L <= BAY_MAX and min(dx, dy) <= tan * max(dx, dy) \
                    and not any(c != a and c != b and _off_line(c, a, b, L) < BAY_CLEAR for c in pts if a[0] - BAY_CLEAR <= c[0] <= b[0] + BAY_CLEAR):
                out.append((a, b, L))
    return out


MAX_AT_NODE = 4          # elements that may share one node (owner 12-26: five at one node is an error, his hand meshes have four)


def crowded_nodes(quads):
    """How many elements too many meet at the nodes: 0 when no node has more than MAX_AT_NODE elements."""
    at = collections.Counter(u for q in quads for u in set(q))
    return sum(n - MAX_AT_NODE for n in at.values() if n > MAX_AT_NODE)


def split_bays(xy, quads, cols):
    """One element per bay (owner rule 12-14). A bay = two neighbouring columns 120 to 565 in apart, in line within 15 deg of x or y, with no column
    between them. Returns (bays whose two columns are joined by two or more sides instead of one, bays looked at)."""
    pts = sorted({(round(c["x"], 2), round(c["y"], 2)) for c in cols})
    cell = collections.defaultdict(list)
    for u in sorted({u for q in quads for u in q}):
        cell[int(xy[u][0] // 4), int(xy[u][1] // 4)].append(u)

    def at(p):
        i, j = int(p[0] // 4), int(p[1] // 4)
        near = [(math.dist(xy[u], p), u) for a in (-1, 0, 1) for b in (-1, 0, 1) for u in cell.get((i + a, j + b), ()) if math.dist(xy[u], p) <= 2.0]
        return min(near)[1] if near else None
    node = {p: at(p) for p in pts}
    nb = collections.defaultdict(set)
    for q in quads:
        for k in range(len(q)):
            nb[q[k]].add(q[k - 1])
            nb[q[k - 1]].add(q[k])
    split = total = 0
    for a, b, L in _bays(tuple(pts)):
        if node[a] is None or node[b] is None:
            continue
        total += 1
        cur, n, seen = node[a], 0, {node[a]}
        while cur != node[b] and n < 12:
            if node[b] in nb[cur]:
                cur = node[b]
            else:
                go = [(_off_line(xy[v], a, b, L), v) for v in nb[cur] if v not in seen and math.dist(xy[v], b) < math.dist(xy[cur], b) and _off_line(xy[v], a, b, L) < BAY_OFF]
                if not go:
                    n = 0
                    break
                cur = min(go)[1]
                seen.add(cur)
            n += 1
        split += n >= 2
    return split, total


def rect_share(xy, quads, tol=RECT_TOL):
    """Share of 4-node elements whose every corner is within 90 +- tol."""
    qs = [q for q in quads if len(q) == 4]
    if not qs:
        return 1.0
    good = sum(1 for q in qs if all(abs(a - 90.0) <= tol for a in _corners([xy[u] for u in q])))
    return good / len(qs)


def perc(values, p):
    v = sorted(values)
    if not v:
        return 0.0
    return v[min(len(v) - 1, int(p / 100 * (len(v) - 1) + 0.5))]


RIM_MAX_WIDTH = 46.0     # a rim between an opening and the core walls is 22-44 in wide (owner, 2026-12-14); +2 in = the ruler's measuring step
RIM_IN_CORE = 0.9        # ... and lies at least this share inside a core
OUTLINE_BUF = 0.25       # gap / overhang are measured with this tolerance, as the study ruler does


def inscribed_width(pc, limit=400.0):
    """Largest inscribed width of a piece: twice the deepest shrink that leaves something (the study ruler's wid(), by bisection)."""
    if pc.is_empty:
        return 0.0
    lo, hi = 0.0, min(limit, 0.5 * max(pc.bounds[2] - pc.bounds[0], pc.bounds[3] - pc.bounds[1]) + 1.0)
    while hi - lo > 0.5:
        mid = (lo + hi) / 2
        if pc.buffer(-mid).is_empty:
            hi = mid
        else:
            lo = mid
    return 2.0 * lo


def cells_of(xy, quads):
    """The elements as an array of shapely polygons."""
    if any(len(q) != 4 for q in quads):          # a hand mesh may hold triangles
        return np.array([Polygon([xy[u] for u in q]) for q in quads], dtype=object)
    return shapely.polygons(np.array([[xy[u] for u in q] for q in quads], dtype=float).reshape(-1, 4, 2))


_slab_edges = Kept(lambda slab: (slab.buffer(-OUTLINE_BUF), slab.buffer(OUTLINE_BUF)))
OPEN_MIN = 144.0         # sq in: a hole of this size or more is an opening
OPEN_GAP_MIN = 100.0     # sq in: a smaller piece without mesh beside an opening is not counted
_holes = Kept(lambda slab: shapely.union_all([Polygon(r).buffer(1.0) for g in getattr(slab, "geoms", [slab]) for r in getattr(g, "interiors", ()) if Polygon(r).area >= OPEN_MIN]))
_widths = {}          # inscribed width by piece: the pieces away from a trial move stay the same
WIDTHS_MAX = 20000


def _width(pc):
    key = pc.wkb
    w = _widths.get(key)
    if w is None:
        if len(_widths) >= WIDTHS_MAX:
            _widths.clear()
        w = _widths[key] = inscribed_width(pc)
    return w


def _together(polys):
    """The union of the elements. Elements that share their sides and do not overlap need no general union (15 times slower): the result is taken when it is
    sound and as large as the elements together."""
    if not len(polys):
        return Polygon()
    try:
        got = shapely.coverage_union_all(polys)
        if got.is_valid and abs(got.area - float(shapely.area(polys).sum())) <= 1e-3:
            return got
    except shapely.GEOSException:
        pass
    return shapely.union_all(polys)


def outline_match(slab, xy, quads, min_piece=1.0, rim_cores=None, cells=None):
    """
    Slab not meshed and mesh off the slab, as areas (never netted against each other) and the widest piece.
    slab = shapely (Multi)Polygon of the region the mesh must cover (slab minus openings). As in the study ruler the
    two are taken with a 0.25 in tolerance and pieces under min_piece sq in are ignored; a piece's width is its largest
    INSCRIBED width (shrink until empty; 2 x area / perimeter for pieces under 100 sq in).
    rim_cores (grid-bend-1.8) = shapely geometry of the wall cores: a piece of unmeshed slab that is at most
    RIM_MAX_WIDTH (44 in) wide and lies at least 90 % inside a core is the rim between an opening and the core walls -
    it is not a gap and is left out of the gap numbers. A wider piece in a core is a real gap.
    open_gap = the part of gap_area that touches an opening: slab that lost its mesh because no element reaches the side of the opening.
    Also returns mesh (the union of the elements) for the other measures. cells = cells_of(xy, quads) when the caller has them.
    """
    polys = np.array(cells_of(xy, quads) if cells is None else cells)
    odd = ~shapely.is_valid(polys)
    if odd.any():
        polys[odd] = shapely.buffer(polys[odd], 0)
    polys = polys[shapely.area(polys) > 0]
    mesh = _together(polys)
    inner, outer = _slab_edges(slab)
    gap = inner.difference(mesh.buffer(OUTLINE_BUF))
    over = mesh.buffer(-OUTLINE_BUF).difference(outer)

    def pieces(g, rim=None):
        out = []
        skipped = 0.0
        for pc in getattr(g, "geoms", [g]):
            if pc.is_empty or pc.area < min_piece:
                continue
            w = _width(pc) if pc.area >= 100.0 else (2.0 * pc.area / pc.length if pc.length > 0 else 0.0)
            if rim is not None and w <= RIM_MAX_WIDTH and pc.intersection(rim).area >= RIM_IN_CORE * pc.area:
                skipped += pc.area
                continue
            c = pc.representative_point()
            out.append({"area": pc.area, "width": w, "x": c.x, "y": c.y, "piece": pc})
        out.sort(key=lambda d: -d["area"])
        return out, skipped

    gaps, _ = pieces(gap, rim_cores)
    holes = _holes(slab)
    overs, _ = pieces(over)
    gap_area = sum(d["area"] for d in gaps)
    over_area = sum(d["area"] for d in overs)
    return {"slab_area": slab.area, "gap_area": gap_area, "overhang_area": over_area,
            "mismatch": (gap_area + over_area) / slab.area if slab.area > 0 else 0.0,
            "open_gap": sum(d["area"] for d in gaps if d["area"] >= OPEN_GAP_MIN and not holes.is_empty and d["piece"].intersects(holes)),
            "gaps": gaps, "overhangs": overs, "mesh": mesh}


def shape_summary(xy, quads, rings=None):
    """The M13-M15 numbers in one dict (rounded), for metrics and comparison scripts. rings = the elements with the wall stops in their sides (conform)."""
    k = [d for _, d in line_kinks(xy, rings or quads)]
    sk = edge_skew(xy, quads)
    return {
        "kink_max_deg": round(max(k), 1) if k else 0.0,
        "kink_p95_deg": round(perc(k, 95), 1),
        "kinks_over_30": sum(1 for d in k if d > 30.0),
        "kinks_over_45": sum(1 for d in k if d > 45.0),
        "edge_skew_p95_deg": round(perc(sk, 95), 1),
        "edges_straight_share": round(sum(1 for a in sk if a <= SKEW_STRAIGHT) / len(sk), 3) if sk else 1.0,
        "rect_share": round(rect_share(xy, quads), 3),
    }
