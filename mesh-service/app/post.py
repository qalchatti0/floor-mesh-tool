"""
post.py - the final passes on a finished mesh (grid-bend-1.8, ported from the v4b prototype post_v4.py).

Input is (xy, quads) straight from engine._grid_to_mesh; the engine measures the result again afterwards.
Rule M0 holds throughout: a column, wall, beam, opening or slab corner never moves and is never dropped. Only free mesh
nodes move; a node on a wall / beam / slab edge slides only along its own segment. Every pass keeps a change only if
tune.hard_checks (the one hard-check function) does not get worse: no more broken things, and no kind of broken rule that
was not already there. One exception (for_fewer): where the mesh does not fit the slab edge anyway, the passes that take a line out may pay for it there.

    a. core slab    Params.mesh_core_slab. A core = a face of the closed wall / beam polygonization smaller than 15 % of the
                    slab area (touching faces are one core). OFF: the slab elements of a core that holds NO wall, beam
                    or column are removed; a core with anything inside keeps its slab. ON: nothing is removed; the unmeshed
                    rim between an opening and the core walls is not counted as an outline gap (see shape_metrics.outline_match).
    b. collapse     remove a whole strip (chord) of quads narrower than 0.75 x max_side, narrowest first; elements on the
                    mesh boundary may keep sides up to edge_max_side, interior ones max_side.
    c. widen        Params.widen: slide free nodes to widen strips narrower than Params.min_strip.
    line turns      Params.line_turns: one element per bay, a line needed only up to a column stops there (app/lineturn.py).
                    Before it lines side by side become one, after the edge passes crossing lines become one (app/crossturn.py).
    d. nudge, slide, e. follow   Params.outline_follow: the edge of the mesh follows the edge of the slab (app/outline.py).
"""
from __future__ import annotations

import collections
import math

from shapely.geometry import LineString, Point, Polygon
from shapely.ops import polygonize, unary_union

from . import shape_metrics as sm
from .tune import ask, best_first, broken_count, broken_kinds, broken_profile, profile_no_worse


def _over(poly, holes):
    from .engine import over_opening       # late import: engine imports this module lazily
    return over_opening(poly, holes)

CORE_SHARE = 0.15        # a core is a wall / beam loop smaller than this share of the slab area
COLLAPSE_FRAC = 0.75     # a strip is a collapse candidate when narrower than this x max_side
EXTRA_KINKS_PER_STRIP = 2   # a collapse may add this many all-node kinks over 30 deg
WIDTH_WEIGHT = 4.0       # widen cost terms (prototype settings)
SQUARE_WEIGHT = 12.0
SQUARE_FREE_DEG = 4.0
WIDEN_STEPS = (48.0, 24.0, 12.0, 6.0)
WIDEN_ROUNDS = 1         # the prototype widens once; more rounds only repeat the sweeps
SEG_TOL = 0.5            # a node this close to a wall / outline segment is on it
END_TOL = 1.0            # ... to its end point: fixed
COL_TOL = 0.5            # ... to a column: fixed
MAX_LINE_ROUNDS = 4      # rows joined, then crossings turned, again while it saves elements
MAX_COLLAPSES = 60       # strip-collapse restarts per floor (each restart re-ranks every chord)


# ---------------------------------------------------------------- scoring
def _score(measure, params, xy, quads, target, rim, shape=True):
    m = measure(xy, quads, target, rim)
    return {"m": m, "count": broken_count(m, params, shape), "kinds": broken_kinds(m, params, shape), "profile": broken_profile(m, params, shape)}


def judge_of(measure, params, target, rim, shape=True):
    """The judge of the passes: judge(xy, quads) -> judgement of a mesh. judge.against(xy, quads, cur) is the same for a trial move that cur has to lose to:
    the slab edge, the slow part, is not measured when another rule is worse already (tune.ask)."""
    def judge(xy, quads):
        return _score(measure, params, xy, quads, target, rim, shape)

    def against(xy, quads, cur):
        def lost(m):
            return not profile_no_worse(broken_profile(m, params, shape), cur["profile"])
        return _score(lambda *a: measure(*a, stop=lost), params, xy, quads, target, rim, shape)
    judge.against = against
    return judge


OPEN_GAP_STEP = 500.0      # sq in: slab beside an opening that may lose its mesh with one move (a corner cut short)


def _no_worse(new, cur):
    """No more broken things in total AND none of the hard rules more broken than before (a trade between two rules is refused), and no strip of slab
    beside an opening left without mesh: the edge rule counts such a strip by its width only, so a long one looked no worse than a short one."""
    return (new["count"] <= cur["count"] and profile_no_worse(new["profile"], cur["profile"])
            and new["m"].get("open_gap", 0.0) <= cur["m"].get("open_gap", 0.0) + OPEN_GAP_STEP)


def edge_as_one(no_worse):
    """The same judge with gap and overhang at the slab edge taken as ONE sum: a strip that hangs over the edge may become a smaller piece left open."""
    def fold(s):
        prof = dict(s["profile"])
        edge = prof.pop("outline_gap", 0) + prof.pop("outline_over", 0)
        return {**s, "profile": {**prof, **({"outline_gap": edge} if edge else {})}}
    return lambda new, old: no_worse(fold(new), fold(old))


def for_fewer(no_worse):
    """The judge of the passes that take a line out (owner's order 12-18: one element per bay comes before the fit at the slab edge). Gap and overhang are
    one sum; where the edge of the mesh does not fit the slab anyway, the sum may grow by less than the elements saved are worth (OUTLINE_COST a piece, as
    in the final pick). A mesh that passes the edge rule still has to pass it, and every other rule is as strict as before."""
    from .tune import OUTLINE_COST
    plain = edge_as_one(no_worse)

    def edge(s):
        return s["profile"].get("outline_gap", 0) + s["profile"].get("outline_over", 0)

    def judge(new, old):
        if plain(new, old):
            return True
        more, saved = edge(new) - edge(old), old["m"]["element_count"] - new["m"]["element_count"]
        if edge(old) == 0 or more <= 0 or OUTLINE_COST * more >= saved:
            return False
        rest = {k: n for k, n in new["profile"].items() if k != "outline_over"}
        return plain({**new, "count": new["count"] - more, "profile": {**rest, "outline_gap": edge(old)}}, old)
    return judge


def compact(xy, quads):
    """Renumber the nodes in use 1..n (in order of first use). Returns (xy, quads, old id -> new id)."""
    ids = {}
    for q in quads:
        for u in q:
            if u not in ids:
                ids[u] = len(ids) + 1
    return {ids[u]: tuple(xy[u]) for u in ids}, [[ids[u] for u in q] for q in quads], ids


# ---------------------------------------------------------------- cores
def find_cores(segs, domain, cols=()):
    """Cores = faces of the closed wall / beam polygonization smaller than CORE_SHARE of the slab, touching faces merged.
    Returns [{"poly", "inner": True when a wall, beam or column lies inside it (not on its boundary)}]."""
    lines = [LineString([(g["x1"], g["y1"]), (g["x2"], g["y2"])]) for g in segs]
    lines = [l for l in lines if l.length > 0]
    if not lines or domain.is_empty:
        return []
    faces = [f for f in polygonize(unary_union(lines)) if f.area < CORE_SHARE * domain.area]
    if not faces:
        return []
    merged = unary_union(faces)
    out = []
    for poly in getattr(merged, "geoms", [merged]):
        inside = poly.buffer(-0.5)
        inner = any(l.intersection(inside).length > 1.0 for l in lines) or \
            any(inside.contains(Point(c["x"], c["y"])) for c in cols)
        out.append({"poly": poly, "inner": inner})
    return out


def _remove_cores(xy, quads, cores):
    """Drop the elements whose representative point lies in a core that has nothing inside it."""
    empty = [c["poly"] for c in cores if not c["inner"]]
    if not empty:
        return quads, None
    gone = unary_union(empty)
    keep = []
    for q in quads:
        if not gone.contains(Polygon([xy[u] for u in q]).representative_point()):
            keep.append(q)
    return keep, gone


# ---------------------------------------------------------------- where a node may go
class Geo:
    """Where a node may go: kind(p) = (rank, tangent); 3 column, 2 fixed point, 1 slides along tangent, 0 free."""

    def __init__(self, cols, segs, domain):
        self.cols = [(c["x"], c["y"]) for c in cols]
        self.segs = []
        self.ends = []
        for g in segs:
            a, b = (g["x1"], g["y1"]), (g["x2"], g["y2"])
            if a != b:
                self.segs.append(LineString([a, b]))
        from .lineturn import hard_ends
        self.ends += hard_ends(segs)
        for poly in getattr(domain, "geoms", [domain]):
            for ring in [poly.exterior] + list(poly.interiors):
                cs = list(ring.coords)[:-1]
                for i, q in enumerate(cs):
                    self.segs.append(LineString([q, cs[(i + 1) % len(cs)]]))
                    a, b = cs[i - 1], cs[(i + 1) % len(cs)]
                    t = math.atan2(b[1] - q[1], b[0] - q[0]) - math.atan2(q[1] - a[1], q[0] - a[0])
                    if abs(math.degrees((t + math.pi) % (2 * math.pi) - math.pi)) >= 10:
                        self.ends.append(q)
        self._cache = {}

    @staticmethod
    def _tangent(g):
        (x1, y1), (x2, y2) = g.coords[0], g.coords[-1]
        n = math.hypot(x2 - x1, y2 - y1)
        if abs(x2 - x1) <= 0.01:          # an axis-aligned segment slides exactly along its axis
            return (0.0, 1.0 if y2 >= y1 else -1.0)
        if abs(y2 - y1) <= 0.01:
            return (1.0 if x2 >= x1 else -1.0, 0.0)
        return ((x2 - x1) / n, (y2 - y1) / n)

    def kind(self, p):
        key = (round(p[0], 4), round(p[1], 4))
        hit = self._cache.get(key)
        if hit is not None:
            return hit
        out = self._kind(p)
        self._cache[key] = out
        return out

    def _kind(self, p):
        if any(math.dist(p, c) <= COL_TOL for c in self.cols):
            return 3, None
        if any(math.dist(p, c) <= END_TOL for c in self.ends):
            return 2, None
        tan = []
        P = Point(p)
        for g in self.segs:
            if g.distance(P) <= SEG_TOL:
                t = self._tangent(g)
                if all(abs(t[0] * u[1] - t[1] * u[0]) > 0.05 for u in tan):
                    tan.append(t)
        if not tan:
            return 0, None
        return (1, tan[0]) if len(tan) == 1 else (2, None)


def _boundary_nodes(elems):
    cnt = collections.Counter(frozenset((e[i], e[i - 1])) for e in elems for i in range(len(e)))
    return {n for k, v in cnt.items() if v == 1 for n in k}


# ---------------------------------------------------------------- b. strip collapse
def _chords(elems):
    """Every chord of quads: the set of opposite-edge 'rungs' you reach by crossing quads, and the quads crossed."""
    owner = collections.defaultdict(list)
    for i, e in enumerate(elems):
        for k in range(4):
            owner[frozenset((e[k], e[(k + 1) % 4]))].append(i)
    seen, out = set(), []
    for start in sorted(owner, key=sorted):
        if start in seen:
            continue
        rungs, quads, stack = [], set(), [start]
        seen.add(start)
        while stack:
            r = stack.pop()
            rungs.append(r)
            for i in owner[r]:
                quads.add(i)
                e = elems[i]
                for k in range(4):
                    if frozenset((e[k], e[(k + 1) % 4])) == r:
                        o = frozenset((e[(k + 2) % 4], e[(k + 3) % 4]))
                        if o not in seen:
                            seen.add(o)
                            stack.append(o)
        out.append((rungs, quads))
    return out


def _collapse_one(pts, elems, p, geo, cur, judge):
    cand = []
    for rungs, quads in _chords(elems):
        ln = [math.dist(pts[a], pts[b]) for a, b in map(sorted, rungs)]
        cand.append((round(sum(ln) / len(ln), 2), sorted(tuple(sorted(r)) for r in rungs), quads))
    cand.sort(key=lambda c: c[:2])
    for width, rungs, quads in cand:
        if width > p.max_side * COLLAPSE_FRAC:
            break
        newp, rep, ok = dict(pts), {}, True
        for a, b in rungs:
            if a in rep or b in rep:
                ok = False
                break
            (ka, _), (kb, _) = geo.kind(pts[a]), geo.kind(pts[b])
            if ka >= 2 and kb >= 2:
                ok = False
                break
            if kb > ka:
                a, b, ka, kb = b, a, kb, ka
            if ka == kb:
                newp[a] = ((pts[a][0] + pts[b][0]) / 2, (pts[a][1] + pts[b][1]) / 2)
            rep[b] = a
        if not ok:
            continue
        new = [[rep.get(n, n) for n in e] for i, e in enumerate(elems) if i not in quads]
        if not new or any(len(set(e)) != 4 for e in new):
            continue
        if any(not Polygon([newp[n] for n in e]).is_valid for e in new):
            continue
        st = ask(judge, newp, new, cur)
        if _no_worse(st, cur) and st["m"]["kinks_all_over_30"] <= cur["m"]["kinks_all_over_30"] + EXTRA_KINKS_PER_STRIP:
            used = {n for e in new for n in e}
            return {n: newp[n] for n in used}, new, st, rep
    return None


# ---------------------------------------------------------------- c. widen
def _widen(pts, elems, p, geo, holes, sweeps=25):
    pts = dict(pts)
    passes = sm.kink_passes(pts, elems)[0]
    near_e, near_k = collections.defaultdict(list), collections.defaultdict(list)
    for i, e in enumerate(elems):
        for n in e:
            near_e[n].append(i)
    trip = []
    for ps in passes:
        ka, kb = ps["edges"]
        n = ps["node"]
        t = (n, ka[0] if ka[1] == n else ka[1], kb[0] if kb[1] == n else kb[1])
        for m in set(t):
            near_k[m].append(len(trip))
        trip.append(t)
    bnodes = _boundary_nodes(elems)
    w_min = float(p.min_strip)

    def covers(n):
        """How many elements around node n cover an opening (study R13), and the area over openings in sq in. A move may never raise either."""
        if not holes:
            return 0, 0.0
        polys = [Polygon([pts[m] for m in elems[i]]) for i in near_e[n]]
        polys = [q if q.is_valid else q.buffer(0) for q in polys]
        return sum(_over(q, holes) for q in polys), sum(q.intersection(h).area for q in polys for h in holes if q.intersects(h))

    def cost(n):
        c = 0.0
        for i in near_e[n]:
            q = [pts[m] for m in elems[i]]
            side = [math.dist(q[k], q[(k + 1) % 4]) for k in range(4)]
            wa, wb = (side[0] + side[2]) / 2, (side[1] + side[3]) / 2
            short = min(wa, wb)
            c += WIDTH_WEIGHT * (max(0.0, w_min - short) / w_min) ** 2 + 0.3 * max(0.0, max(wa, wb) / max(short, 1.0) - 2.5)
            lim = p.edge_max_side if bnodes.intersection(elems[i]) else p.max_side
            c += sum(100 + x - lim for x in side if x > lim)
            turn = []
            for k in range(4):
                a, b, d = q[k - 1], q[k], q[(k + 1) % 4]
                v1, v2 = (a[0] - b[0], a[1] - b[1]), (d[0] - b[0], d[1] - b[1])
                ang = math.degrees(math.acos(max(-1, min(1, (v1[0] * v2[0] + v1[1] * v2[1]) / (math.hypot(*v1) * math.hypot(*v2) + 1e-12)))))
                turn.append((b[0] - a[0]) * (d[1] - b[1]) - (b[1] - a[1]) * (d[0] - b[0]))
                c += SQUARE_WEIGHT * (max(0.0, abs(ang - 90) - SQUARE_FREE_DEG) / 30) ** 2 + (100 if ang < 32 or ang > 148 else 0)
            if not (all(t > 0 for t in turn) or all(t < 0 for t in turn)):
                c += 1e4
        for j in near_k[n]:
            m, a, b = trip[j]
            vin = (pts[m][0] - pts[a][0], pts[m][1] - pts[a][1])
            vout = (pts[b][0] - pts[m][0], pts[b][1] - pts[m][1])
            t = abs(sm._turn_deg(vin, vout))
            if t >= sm.CORNER_TURN and a in bnodes and b in bnodes and m in bnodes:
                continue                      # slab corner
            c += (max(0.0, t - 8) / 20) ** 2 + (20 if t > 44 else 0)
        return c

    kinds = {n: geo.kind(pts[n]) for n in pts}
    own = {n: [g for g in geo.segs if g.distance(Point(pts[n])) <= SEG_TOL] for n in pts if kinds[n][0] == 1}   # the segments a sliding node stays on
    for step in WIDEN_STEPS:
        for _ in range(sweeps):
            moved = False
            for n in sorted(pts):
                k, t = kinds[n]
                if k >= 2 or (k == 0 and n in bnodes):
                    continue
                dirs = [t, (-t[0], -t[1])] if k == 1 else [(0, 1), (0, -1), (1, 0), (-1, 0)]
                p0, c0, o0 = pts[n], cost(n), covers(n)
                for dx, dy in dirs:
                    q = (p0[0] + step * dx, p0[1] + step * dy)
                    if k == 1 and not any(g.distance(Point(q)) <= SEG_TOL for g in own[n]):
                        continue
                    pts[n] = q
                    o1 = covers(n)
                    if o1[0] > o0[0] or o1[1] > o0[1] + 0.5:               # hard refusal: no move takes the mesh further over an opening
                        pts[n] = p0
                        continue
                    c1 = cost(n)
                    if c1 < c0 - 0.02:
                        c0, p0, o0, moved = c1, q, o1, True
                    else:
                        pts[n] = p0
            if not moved:
                break
    return pts


def strip_widths(xy, quads):
    """Narrowest mean opposite-side width of every element."""
    out = []
    for e in quads:
        side = [math.dist(xy[e[k]], xy[e[(k + 1) % 4]]) for k in range(4)]
        out.append(min((side[0] + side[2]) / 2, (side[1] + side[3]) / 2))
    return out


def keep_out(plain_judge, xy, quads, domain, beside):
    """(judge, no_worse) for a pass that moves nodes at the slab edge: as plain_judge and _no_worse, and the mesh never reaches further into an opening as drawn (not
    as grown), or into the slab beside this one, than it does now."""
    from . import outline
    from .engine import over_openings
    drawn = outline.openings(domain) + ([beside] if beside is not None else [])
    start = over_openings(xy, quads, drawn)

    def judge_edge(pts, els):
        st = plain_judge(pts, els)
        st["in_holes"] = over_openings(pts, els, drawn)
        return st

    def against(pts, els, old):
        st = ask(plain_judge, pts, els, old)
        st["in_holes"] = over_openings(pts, els, drawn) if profile_no_worse({k: n for k, n in st["profile"].items() if k not in ("outline_gap", "outline_over")}, old["profile"]) else [math.inf] * len(drawn)
        return st
    judge_edge.against = against
    return judge_edge, lambda new, old: _no_worse(new, old) and all(n <= s + 0.5 for n, s in zip(new["in_holes"], start))


def _lines_and_edge(xy, quads, original, p, judge_edge, cur, geo, domain, target, cols, segs, rim, pay, measure):
    """Passes d, e and the two one-element-per-bay steps. pay = the first of those steps, before the edge passes ran, may already pay for fewer elements
    with the fit at the slab edge (for_fewer). measure: as in run. Returns (xy, quads, original, judgement, info)."""
    info = {}
    from . import outline
    from .engine import slab_beside
    beside = slab_beside(p)
    judge_edge, edge_no_worse = keep_out(judge_edge, xy, quads, domain, beside)
    # one element per bay: a line needed only up to a column turns out of the row there (app/lineturn.py)
    if p.line_turns:
        from . import crossturn, lineturn
        hold = [(c["x"], c["y"]) for c in cols] + lineturn.hard_ends(segs) + list(outline._Outline(target).corners)
        # two lines that pass through neighbouring columns a little apart are one line first (app/crossturn.py)
        fewer = for_fewer(edge_no_worse) if pay else edge_as_one(edge_no_worse)
        n0 = len(quads)
        xy, quads, cur, info["rows_merged"], became = crossturn.merge_rows(xy, quads, hold, segs, p, judge_edge, judge_edge(xy, quads), fewer, outline._Outline(target, beside))
        info["rows_merged_saved"] = n0 - len(quads)
        original = {became.get(u, u) for u in original}
        xy, quads, cur, info["line_turns"], info["line_turns_saved"], turn_nodes = lineturn.run(xy, quads, hold, segs, p, judge_edge, cur, fewer, cols)
    # d. nudge and slide, e. follow: the edge of the mesh follows the edge of the slab (app/outline.py)
    if p.outline_follow:
        ol = outline._Outline(target, beside)
        at = [(c["x"], c["y"]) for c in cols]
        cur = judge_edge(xy, quads)

        def better(new, old):
            return edge_no_worse(new, old) and new["count"] < old["count"]
        xy, cur, info["nodes_nudged"] = outline.nudge(xy, quads, geo, judge_edge, cur, better)
        xy, cur, info["edge_nodes_slid"] = outline.slide(xy, quads, original, at, ol, judge_edge, cur, better)
        xy, quads, cur, info["outline"] = outline.follow(xy, quads, original, at, segs, ol, p, judge_edge, cur, edge_as_one(edge_no_worse), rim)
        xy, cur, info["squared_up"] = outline.square_up(xy, quads, geo, p, judge_edge, cur, edge_no_worse, ol.corners)
    if not p.line_turns:
        return xy, quads, original, cur, info
    # one element per bay, second step. The lane that saves most can bend a line that a straighter one would leave straight, but which way is better shows only
    # in the finished mesh. So a mesh with such a choice is finished both ways and the better one stays (the order of the final pick; at the same score the one
    # with fewer split bays, then bends, then skewed elements, else the one where the lane that saves most went first).
    shape, passed = outline._Outline(target, beside), []
    mesh = xy, quads, original, turn_nodes, judge_edge(xy, quads), info
    straight = _join_lines(*mesh, hold, p, judge_edge, edge_no_worse, geo, cols, segs, shape, passed)
    if not passed:
        return straight
    ways = []
    for w in (_join_lines(*mesh, hold, p, judge_edge, edge_no_worse, geo, cols, segs, shape, None), straight):
        ways.append((measure(w[0], w[1], target, rim, True), w))
    ways.sort(key=lambda w: [w[0][k] for k in ("split_bays", "kinks_all_over_30", "skewed_elements")])
    return ways[best_first([m for m, _ in ways], p)[0]][1]


def _join_lines(xy, quads, original, turn_nodes, cur, info, hold, p, judge_edge, edge_no_worse, geo, cols, segs, shape, passed):
    """Two lines each needed on one side only become one line (app/crossturn.py), three rows become one (app/lanes.py); last, when the edge has settled. A line that
    turned can leave two lines side by side, so the three steps go on until none of them saves anything. passed: see lanes.run. Returns (xy, quads, original, judgement, info)."""
    from . import crossturn, lanes, lineturn, outline, seams
    info, fewer, changed = dict(info), for_fewer(edge_no_worse), False
    info["crossing_turns"] = info["crossing_turns_saved"] = 0
    for k in range(MAX_LINE_ROUNDS):
        n0 = len(quads)
        xy, quads, cur, n, became = crossturn.merge_rows(xy, quads, hold, segs, p, judge_edge, cur, fewer, shape)
        info["rows_merged"] += n
        info["rows_merged_saved"] += n0 - len(quads)
        original = {became.get(u, u) for u in original}
        turn_nodes = {became.get(u, u) for u in turn_nodes} & {u for q in quads for u in q}
        if p.row_shift:
            n1 = len(quads)
            xy, quads, cur, more, became = seams.run(xy, quads, hold, segs, p, judge_edge, cur, fewer, shape, cols)
            n += more
            info["rows_merged"] += more
            info["rows_merged_saved"] += n1 - len(quads)
            original = {became.get(u, u) for u in original}
            turn_nodes = {became.get(u, u) for u in turn_nodes} & {u for q in quads for u in q}
        xy, quads, cur, joined, became, ends = lanes.run(xy, quads, hold, segs, p, judge_edge, cur, fewer, shape, cols=cols, passed=passed) if p.row_shift else (xy, quads, cur, 0, {}, set())
        info["lanes_joined"] = info.get("lanes_joined", 0) + joined
        original = {became.get(u, u) for u in original}
        turn_nodes = ({became.get(u, u) for u in turn_nodes} & {u for q in quads for u in q}) | ends
        if k and not n and not joined:
            break
        xy, quads, cur, n, saved, at_x = crossturn.run(xy, quads, hold, segs, p, judge_edge, cur, fewer, shape, cols)
        info["crossing_turns"] += n
        info["crossing_turns_saved"] += saved
        info["line_turns"] += n
        info["line_turns_saved"] += saved
        turn_nodes = (turn_nodes & {u for q in quads for u in q}) | at_x
        changed = changed or len(quads) < n0
        if len(quads) == n0 or not (n or joined):
            break
    if changed and p.outline_follow:
        xy, cur, again = outline.square_up(xy, quads, geo, p, judge_edge, cur, edge_no_worse, shape.corners)
        info["squared_up"] += again
    xy, cur, info["straightened"] = crossturn.straighten(xy, quads, hold, segs, p, judge_edge, cur, edge_no_worse, shape)
    xy, cur, info["corner_bends"] = outline.unbend(xy, quads, cols, segs, shape, p, judge_edge, cur, edge_no_worse)
    info["line_turn_bends"] = lineturn.bends_at(xy, quads, turn_nodes)
    return xy, quads, original, cur, info


# ---------------------------------------------------------------- the passes
def run(xy, quads, original, p, domain, area_domain, cols, segs, measure, warnings):
    """
    The final passes in order a, b, c. measure(xy, quads, target_domain, rim_cores) -> the metrics of any mesh
    (engine.measure_mesh through a renumbering wrapper). original = ids of the input-feature nodes (columns, wall ends, slab
    corners). Returns (xy, quads, original, target_domain, info); xy / quads / original are renumbered 1..n, original by
    identity (a node that started on an input point stays one; such nodes never move).
    """
    info = {"core_elements_removed": 0, "strips_collapsed": 0, "widened": False, "cores": 0, "cores_without_inner_walls": 0}
    target = area_domain if area_domain is not None else domain
    xy = dict(xy)
    quads = [list(q) for q in quads]
    cores = find_cores(segs, domain, cols)
    info["cores"] = len(cores)
    info["cores_without_inner_walls"] = sum(1 for c in cores if not c["inner"])
    rim = unary_union([c["poly"] for c in cores]) if cores else None

    judge = judge_of(measure, p, target, rim, False)
    cur = judge(xy, quads)

    # a. core slab
    if not p.mesh_core_slab:
        kept, gone = _remove_cores(xy, quads, cores)
        if gone is not None and len(kept) < len(quads):
            new_target = target.difference(gone)
            judge = judge_of(measure, p, new_target, rim, False)
            st = judge(xy, kept)
            info["core_elements_removed"] = len(quads) - len(kept)
            if not _no_worse(st, cur):
                warnings.append({"kind": "CORE", "uid": "-",
                                 "reason": "removing the slab inside the cores leaves: " + ", ".join(sorted(st["kinds"] - cur["kinds"]) or ["more broken things"])})
            quads, target, cur = kept, new_target, st

    judge_edge = judge_of(measure, p, target, rim)          # the edge passes are judged with the shape rules too (30-150 deg corners, a line through every column)
    geo = Geo(cols, segs, target)

    # b. strip collapse
    original = set(original)
    while info["strips_collapsed"] < MAX_COLLAPSES:
        r = _collapse_one(xy, quads, p, geo, cur, judge)
        if not r:
            break
        xy, quads, cur, rep = r
        original = {rep.get(n, n) for n in original}
        info["strips_collapsed"] += 1

    # c. widen
    if p.widen:
        from .engine import real_openings
        holes = real_openings(domain)
        for _ in range(WIDEN_ROUNDS):
            w = _widen(xy, quads, p, geo, holes)
            if all(w[n] == xy[n] for n in w):
                break
            st = judge(w, quads)
            if not _no_worse(st, cur):
                break
            info["widened"] = True
            xy, cur = w, st
    # d, e and the line steps. Paying with the slab edge before the edge passes ran can end coarser or leave a gap they cannot close, so a mesh that breaks the
    # edge rule is finished both ways and the better one stays (the order of the final pick); one that passes it is done.
    start, done = (xy, quads, original, cur), []
    info["plain"] = compact(xy, quads)[:2]          # the grid before its lines are ended: the openings can be cut into this one too (tune.py)
    for pay in (False,) if p.draft else (False, True):
        done.append(_lines_and_edge(*start[:3], p, judge_edge, start[3], geo, domain, target, cols, segs, rim, pay, measure))
        if not p.line_turns or not {"outline_gap", "outline_over"} & set(done[-1][3]["profile"]):
            break
    first = done[0]
    if len(done) > 1:          # the full measure: split bays, skewed elements and elements on top of each other count here, the passes leave them out to save time
        first = done[best_first([measure(d[0], d[1], target, rim, True) for d in done], p)[0]]
    xy, quads, original, cur, more = first
    info.update(more)
    if p.line_turns and not p.draft:          # last the shapes; a mesh that still gets its openings has this done after they are cut (app/cutin.py)
        from . import lineturn, outline, reshape, wallstop
        from .engine import slab_beside
        hold = [(c["x"], c["y"]) for c in cols] + lineturn.hard_ends(segs) + list(outline._Outline(target).corners)
        judge, no_worse = keep_out(judge_edge, xy, quads, domain, slab_beside(p))
        xy, quads, cur, info["reshaped"], became = reshape.run(xy, quads, hold, segs, p, judge, judge(xy, quads), no_worse,
                                                               outline._Outline(target, slab_beside(p)), cols)
        original = {became.get(u, u) for u in original}
        xy, quads, cur, info["wall_moves"] = wallstop.run(xy, quads, hold, segs, p, judge, cur, no_worse, outline._Outline(target, slab_beside(p)), cols)
        from . import seams
        xy, quads, original, cur, rows, more = seams.last(xy, quads, original, hold, segs, p, judge, cur, no_worse, outline._Outline(target, slab_beside(p)), cols)
        info["rows_merged"], info["wall_moves"] = info.get("rows_merged", 0) + rows, info["wall_moves"] + more
    xy, quads, ids = compact(xy, quads)
    original = {ids[n] for n in original if n in ids}
    return xy, quads, original, target, info
