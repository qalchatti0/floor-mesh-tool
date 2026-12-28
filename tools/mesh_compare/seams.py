"""
Find non-conforming seams in a quad mesh: element edges used by ONE element
that lie inside the meshed area (not on its outer edge or a hole). Each such
edge is half of a T-junction: a node of one element sits on the side of the
next one.

    python -I seams.py <fixtures dir> p03,l04
"""
import json, math, os, sys, collections
from shapely.geometry import Polygon, LineString, Point
from shapely.ops import unary_union

FX = sys.argv[1]
for s in sys.argv[2].split(","):
    t = json.load(open(os.path.join(FX, "target", f"floor_{s}.json")))
    P = {p["uid"]: (p["x"], p["y"]) for p in t["points"]}
    quads = [sh["vertices"] for sh in t["shells"]]
    dom = unary_union([Polygon([P[u] for u in q]).buffer(0.05) for q in quads]).buffer(-0.05)
    bnd = dom.boundary
    use = collections.Counter()
    for q in quads:
        for k in range(4):
            use[tuple(sorted((q[k], q[(k + 1) % 4])))] += 1
    inner_once = []
    for (a, b), c in use.items():
        if c != 1:
            continue
        mid = Point((P[a][0] + P[b][0]) / 2, (P[a][1] + P[b][1]) / 2)
        if bnd.distance(mid) > 1.0:
            inner_once.append((a, b))
    nodes = {u for q in quads for u in q}
    # T-junction nodes: a mesh node lying on the interior of another element's edge
    edges = list(use)
    tnodes = set()
    for a, b in inner_once:
        L = LineString([P[a], P[b]])
        for u in nodes:
            if u in (a, b):
                continue
            if L.distance(Point(P[u])) < 0.5 and min(math.dist(P[u], P[a]), math.dist(P[u], P[b])) > 1:
                tnodes.add(u)
    L_tot = sum(math.dist(P[a], P[b]) for a, b in inner_once)
    print(f"{s:9} elements {len(quads):4}  one-sided edges inside the slab: {len(inner_once):3} "
          f"({L_tot/12:.0f} ft)  T-junction nodes: {len(tnodes)}")
