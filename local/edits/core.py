"""core.py - a mesh on its floor, measured by the engine (mapping._measure + tune.hard_items), and the verdict on an edit.

No rule is written here: an edit is refused when the engine's own measure says something is broken that was not before.
"""
from __future__ import annotations

import math
from dataclasses import fields

import engine_bridge  # noqa: F401  (puts mesh-service on sys.path)
from app import mapping, tune
from app import shape_metrics as sm
from app.engine import NODE_TOL, Params, column_key, segment_key

NEAR = 0.05      # in: two coordinates that are the same place


class Refused(ValueError):
    """An edit that may not be made. The text goes to the command line; nothing moves."""


def params_of(run_params):
    names = {f.name for f in fields(Params)}
    return Params(**{k: v for k, v in (run_params or {}).items() if k in names and v is not None})


def on_segment(pt, a, b, tol=NEAR):
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    if length < 1e-9:
        return math.dist(pt, a) <= tol
    t = ((pt[0] - a[0]) * dx + (pt[1] - a[1]) * dy) / length
    return -tol <= t <= length + tol and abs((pt[0] - a[0]) * dy - (pt[1] - a[1]) * dx) / length <= tol


class Floor:
    """What the edits need of the floor: kept columns, walls, the slab, its corners."""

    def __init__(self, floor, run_params=None):
        self.floor = floor
        self.p = params_of(run_params)
        self.off = {str(u) for u in self.p.exclude_column_uids}
        self.cols = sorted((c for c in floor.get("plan_columns", [])
                            if c.get("section") not in self.p.exclude_column_sections and str(c["uid"]) not in self.off), key=column_key)
        self.segs = sorted(floor.get("plan_segments", []), key=segment_key)
        self.walls = [g for g in self.segs if g["kind"] == "WALL"]
        self.shells, self.domain = mapping._slab_parts(floor, self.p.exclude_sections, self.p, self.cols, self.segs)
        self.corners = [(c[0], c[1]) for small in (False, True) for c in sm.slab_corners(self.domain, small=small)]
        self.edges = []          # every straight piece of the slab outline and of its openings
        for poly in getattr(self.domain, "geoms", [self.domain]):
            for ring in (poly.exterior, *poly.interiors):
                cs = list(ring.coords)
                self.edges += [((a[0], a[1]), (b[0], b[1])) for a, b in zip(cs, cs[1:])]

    def column_at(self, pt):
        return any(math.dist(pt, (c["x"], c["y"])) <= NEAR for c in self.cols)

    def corner_at(self, pt):
        return any(math.dist(pt, c) <= NEAR for c in self.corners)

    def wall_end_at(self, pt):
        return any(min(math.dist(pt, (g["x1"], g["y1"])), math.dist(pt, (g["x2"], g["y2"]))) <= NEAR for g in self.walls)

    def walls_at(self, pt):
        return [((g["x1"], g["y1"]), (g["x2"], g["y2"])) for g in self.segs if on_segment(pt, (g["x1"], g["y1"]), (g["x2"], g["y2"]))]

    def on_wall(self, *pts):
        return any(g["kind"] == "WALL" and all(on_segment(q, (g["x1"], g["y1"]), (g["x2"], g["y2"])) for q in pts) for g in self.segs)


class Mesh:
    """xy {id: (x, y)}, quads [[4 ids]], original = the ids that are input features."""

    def __init__(self, xy, quads, original=()):
        self.xy, self.quads, self.original = dict(xy), [list(q) for q in quads], set(original)

    @classmethod
    def of_run(cls, run):
        nodes = run["nodes"]
        return cls({n["local_uid"]: (float(n["x"]), float(n["y"])) for n in nodes},
                   [e["nodes"] for e in sorted(run["elements"], key=lambda e: e["local_uid"])],
                   {n["local_uid"] for n in nodes if n.get("is_original")})

    def copy(self):
        return Mesh(self.xy, self.quads, self.original)

    def tidy(self):
        """Nodes renumbered 1..n in the old order, unused ones dropped (the engine's measure needs 1..n)."""
        used = sorted({u for q in self.quads for u in q})
        new = {u: i + 1 for i, u in enumerate(used)}
        return Mesh({new[u]: self.xy[u] for u in used}, [[new[u] for u in q] for q in self.quads], {new[u] for u in self.original if u in new})

    def new_id(self):
        return max(self.xy) + 1

    def add_node(self, pt):
        u = self.new_id()
        self.xy[u] = (float(pt[0]), float(pt[1]))
        return u

    def edge_use(self):
        """{(low id, high id): [element indexes]}"""
        use = {}
        for i, q in enumerate(self.quads):
            for k in range(4):
                use.setdefault(tuple(sorted((q[k], q[(k + 1) % 4]))), []).append(i)
        return use

    def neighbours(self):
        out = {u: set() for u in self.xy}
        for a, b in self.edge_use():
            out[a].add(b)
            out[b].add(a)
        return out


def measure(fl: Floor, mesh: Mesh):
    """The engine's measure of a tidy mesh: {"ms", "warnings", "parents", "broken" {kind: n}, "texts" {kind: text}, "corners", "sides"}."""
    ms, warnings, parents, opened = mapping._measure(mesh.xy, mesh.quads, fl.floor, fl.p, mesh.original, fl.off)
    items = tune.hard_items(ms["metrics"], fl.p)
    bad_corners = 0
    for q in mesh.quads:
        angles = sm._corners([mesh.xy[u] for u in q])
        bad_corners += min(angles) < tune.MIN_ANGLE or max(angles) > tune.MAX_ANGLE
    m = ms["metrics"]
    return {"ms": ms, "warnings": warnings, "parents": parents, "openings": opened,
            "broken": {k: n for k, n, _ in items}, "texts": {k: t for k, _, t in items},
            "corners": bad_corners, "sides": m["elements_side_interior_over"] + m["elements_side_edge_over"]}


def reasons(fl: Floor, before: Mesh, was, after: Mesh, now):
    """Why the edit may not be made ([] = it may)."""
    out = [now["texts"][k] for k, n in now["broken"].items() if n > was["broken"].get(k, 0)]
    # the engine names corners and sides once however many break them: count the elements too
    if now["corners"] > was["corners"] and not {"min_angle", "max_angle"} & {k for k, n in now["broken"].items() if n > was["broken"].get(k, 0)}:
        out.append(f"another element with a corner under {tune.MIN_ANGLE:g} or over {tune.MAX_ANGLE:g} deg")
    if now["sides"] > was["sides"] and not {"side_interior", "side_edge"} & {k for k, n in now["broken"].items() if n > was["broken"].get(k, 0)}:
        out.append(f"another element with a side over {max(fl.p.max_side, fl.p.edge_max_side):g} in")
    have = list(after.xy.values())
    for what, at in (("slab corner", fl.corner_at), ("wall end", fl.wall_end_at)):
        for pt in (q for q in before.xy.values() if at(q)):
            if not any(math.dist(pt, q) <= NODE_TOL for q in have):
                out.append(f"the {what} at {pt[0]:.0f}, {pt[1]:.0f} would lose its node")
    return out


def cost(now):
    """The engine's price of a finished mesh: fewer is better (split bays first, then bends, shapes, element count)."""
    return tune._shape_score(now["ms"]["metrics"])


def summary(was, now):
    a, b = was["ms"]["metrics"], now["ms"]["metrics"]
    rows = (("elements", "element_count"), ("split bays", "split_bays"), ("bends over 30 deg", "kinks_all_over_30"),
            ("bad corners", "elements_outside_angle_band"))
    return {name: [a.get(key, 0), b.get(key, 0)] for name, key in rows}


def judge(fl: Floor, before: Mesh, candidates, was=None):
    """Of the candidate meshes, the cheapest one that breaks nothing new -> (mesh, measure, before measure). Refused if none does."""
    was = was or measure(fl, before)
    best, why = None, None
    for cand in candidates:
        cand = cand.tidy()
        now = measure(fl, cand)
        bad = reasons(fl, before, was, cand, now)
        if bad:
            why = why if why is not None and len(why) <= len(bad) else bad
        elif best is None or cost(now) < cost(best[1]):
            best = (cand, now)
    if best is None:
        raise Refused("; ".join(why) if why else "no mesh of 4-sided elements can be made this way")
    return best[0], best[1], was

