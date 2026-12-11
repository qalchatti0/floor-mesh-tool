"""
shape_metrics.py - how "stacked-rectangle" a quad mesh is, and how well it follows the slab outline
(grid-bend-1.7, rules M13-M16 in P3D_Floor_Mesh_Rules.md).

The same functions measure the tool's mesh and the hand-made P3D mesh, so every limit in the rules
comes from one ruler. Inputs are plain data: xy = {node id: (x, y)}, quads = [[id, id, id, id], ...].

    line_kinks      M9 / M13  how far a mesh line turns at a node (0 = straight)
    edge_skew       M14       how far an element edge leans off the nearest axis (0 = horizontal / vertical)
    rect_share      M15       share of elements whose four corners are all within 90 +- RECT_TOL
    outline_match   M16       slab not meshed + mesh off the slab, measured as areas, not netted
"""
from __future__ import annotations

import collections
import math

from shapely.geometry import Polygon
from shapely.ops import unary_union

RECT_TOL = 15.0          # M15: a "rectangle" has every corner within 75-105 deg
SKEW_STRAIGHT = 5.0      # M14: an edge within this of an axis counts as straight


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


def outline_match(slab, xy, quads, min_piece=1.0):
    """
    Slab not meshed and mesh off the slab, as areas (never netted against each other) and the widest piece.
    slab = shapely (Multi)Polygon of the region the mesh must cover (slab minus openings).
    """
    polys = []
    for q in quads:
        pg = Polygon([xy[u] for u in q])
        if not pg.is_valid:
            pg = pg.buffer(0)
        if pg.area > 0:
            polys.append(pg)
    mesh = unary_union(polys) if polys else Polygon()
    gap = slab.difference(mesh)
    over = mesh.difference(slab)

    def pieces(g):
        out = []
        for pc in getattr(g, "geoms", [g]):
            if pc.is_empty or pc.area < min_piece:
                continue
            # width of a sliver = 2 x area / perimeter (exact for a long strip, a lower bound otherwise)
            w = 2.0 * pc.area / pc.length if pc.length > 0 else 0.0
            c = pc.representative_point()
            out.append({"area": pc.area, "width": w, "x": c.x, "y": c.y})
        out.sort(key=lambda d: -d["area"])
        return out

    return {"slab_area": slab.area, "gap_area": gap.area, "overhang_area": over.area,
            "mismatch": (gap.area + over.area) / slab.area if slab.area > 0 else 0.0,
            "gaps": pieces(gap), "overhangs": pieces(over)}


def shape_summary(xy, quads):
    """The M13-M15 numbers in one dict (rounded), for metrics and comparison scripts."""
    k = [d for _, d in line_kinks(xy, quads)]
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
