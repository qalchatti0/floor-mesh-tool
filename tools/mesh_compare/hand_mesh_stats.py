"""Compare gravity input (coarse slabs + all columns/walls) with hand-made P3D mesh."""
import json, math, os, sys, collections
from shapely.geometry import Polygon, Point
from shapely.ops import unary_union

FX = sys.argv[1]
STORIES = ["p1m","p01","p02","p03","p04","l00","l01","l02","l03","l04","l05_t1t2","l05_t3","l06_t3"]

def load(kind, s):
    f = os.path.join(FX, kind, f"floor_{s}.json")
    return json.load(open(f)) if os.path.exists(f) else None

def quad_stats(q):
    angs = []; edges = []
    for k in range(4):
        p0, p1, p2 = q[k-1], q[k], q[(k+1) % 4]
        v1 = (p0[0]-p1[0], p0[1]-p1[1]); v2 = (p2[0]-p1[0], p2[1]-p1[1])
        l1, l2 = math.hypot(*v1), math.hypot(*v2)
        edges.append(l2)
        if l1 < 1e-9 or l2 < 1e-9: return None
        c = max(-1, min(1, (v1[0]*v2[0]+v1[1]*v2[1])/(l1*l2)))
        angs.append(math.degrees(math.acos(c)))
    return angs, edges

def classify(angs, q):
    # rectangle: all ~90; axis aligned?
    if all(abs(a-90) < 2 for a in angs):
        ax = all(abs(q[k][0]-q[(k+1)%4][0]) < 0.5 or abs(q[k][1]-q[(k+1)%4][1]) < 0.5 for k in range(4))
        return "rect_axis" if ax else "rect_rot"
    # count parallel edge pairs
    def d(k): return (q[(k+1)%4][0]-q[k][0], q[(k+1)%4][1]-q[k][1])
    def par(a, b):
        cr = a[0]*b[1]-a[1]*b[0]; return abs(cr) < 0.03*math.hypot(*a)*math.hypot(*b)
    p1 = par(d(0), d(2)); p2 = par(d(1), d(3))
    if p1 and p2: return "parallelogram"
    if p1 or p2: return "trapezoid"
    return "general"

def perc(v, ps=(0,5,25,50,75,95,100)):
    v = sorted(v)
    if not v: return []
    return [round(v[min(len(v)-1, int(p/100*(len(v)-1)+0.5))], 1) for p in ps]

out = {}
for s in STORIES:
    g = load("gravity", s); t = load("target", s)
    if not g or not t: continue
    tp = {p["uid"]: (p["x"], p["y"]) for p in t["points"]}
    gp = {p["uid"]: (p["x"], p["y"]) for p in g["points"]}
    # gravity domain
    gpolys = [Polygon([gp[u] for u in sh["vertices"] if u in gp]).buffer(0) for sh in g["shells"]]
    gdom = unary_union([p for p in gpolys if p.area > 0])
    tquads = []
    nsides = collections.Counter()
    for sh in t["shells"]:
        v = [tp[u] for u in sh["vertices"] if u in tp]
        nsides[len(v)] += 1
        tquads.append((sh, v))
    tdom = unary_union([Polygon(v).buffer(0) for _, v in tquads if len(v) >= 3])
    angs_min = []; angs_max = []; emin = []; emax = []; ar = []; areas = []; cls = collections.Counter()
    for sh, v in tquads:
        if len(v) != 4: continue
        st = quad_stats(v)
        if not st: cls["degenerate"] += 1; continue
        a, e = st
        angs_min.append(min(a)); angs_max.append(max(a)); emin.append(min(e)); emax.append(max(e))
        ar.append(max(e)/min(e)); areas.append(Polygon(v).area/144.0)
        cls[classify(a, v)] += 1
    # mesh node set
    mnodes = set()
    for sh, v in tquads:
        for u in sh["vertices"]: mnodes.add(u)
    mxy = [tp[u] for u in mnodes]
    def nearest(x, y):
        return min(math.hypot(x-a, y-b) for a, b in mxy) if mxy else 1e9
    # mesh edges (for wall-on-edge check)
    edges = collections.Counter()
    for sh, v in tquads:
        vs = sh["vertices"]
        for k in range(len(vs)):
            edges[tuple(sorted((vs[k], vs[(k+1) % len(vs)])))] += 1
    valence = collections.Counter()
    for (a, b) in edges: valence[a] += 1; valence[b] += 1
    bnd_nodes = set()
    for (a, b), c in edges.items():
        if c == 1: bnd_nodes |= {a, b}
    interior_val = collections.Counter(valence[u] for u in mnodes if u not in bnd_nodes)
    elines = [(tp[a], tp[b]) for (a, b) in edges if a in tp and b in tp]
    def seg_cov(sg):
        x1, y1, x2, y2 = sg["x1"], sg["y1"], sg["x2"], sg["y2"]
        L = math.hypot(x2-x1, y2-y1)
        if L < 1e-6: return 1.0
        ux, uy = (x2-x1)/L, (y2-y1)/L
        spans = []
        for (a, b) in elines:
            da = abs((a[0]-x1)*uy-(a[1]-y1)*ux); db = abs((b[0]-x1)*uy-(b[1]-y1)*ux)
            if da < 1.0 and db < 1.0:
                s0 = (a[0]-x1)*ux+(a[1]-y1)*uy; s1 = (b[0]-x1)*ux+(b[1]-y1)*uy
                spans.append((min(s0, s1), max(s0, s1)))
        cov = 0; cur = 0
        for s0, s1 in sorted(spans):
            if s1 <= cur: continue
            if s0 > cur + 1: continue
            cov += min(s1, L) - cur; cur = min(s1, L)
        return min(cov/L, 1)
    def col_stats(cols):
        d = [nearest(c["x"], c["y"]) for c in cols if gdom.buffer(1).contains(Point(c["x"], c["y"])) or True]
        return {"n": len(d), "on_node(<1in)": sum(1 for x in d if x < 1), "<6in": sum(1 for x in d if x < 6),
                "<24in": sum(1 for x in d if x < 24), "dist_pct": perc(d)}
    def seg_stats(segs):
        cv = [seg_cov(sg) for sg in segs]
        ends = []
        for sg in segs:
            ends += [nearest(sg["x1"], sg["y1"]), nearest(sg["x2"], sg["y2"])]
        return {"n": len(segs), "full_on_edges": sum(1 for c in cv if c > 0.99), "partial": sum(1 for c in cv if 0.01 < c <= 0.99),
                "none": sum(1 for c in cv if c <= 0.01), "end_on_node": sum(1 for e in ends if e < 1), "ends": len(ends),
                "end_dist_pct": perc(ends)}
    # unique coordinate lines in target mesh (x within 1in)
    def lines(vals):
        vals = sorted(vals); out_ = []
        for v in vals:
            if not out_ or v - out_[-1] > 1: out_.append(v)
        return len(out_)
    # node spacing: closest pair of mesh nodes
    pts = sorted(mxy); close = []
    for i in range(len(pts)):
        for j in range(i+1, len(pts)):
            if pts[j][0] - pts[i][0] > 12: break
            d = math.hypot(pts[j][0]-pts[i][0], pts[j][1]-pts[i][1])
            if d < 12: close.append(round(d, 2))
    # slab edge conformity: target domain vs gravity domain
    sym = gdom.symmetric_difference(tdom).area
    # gravity column count inside target domain
    gcols_in = [c for c in g["plan_columns"] if tdom.buffer(6).contains(Point(c["x"], c["y"]))]
    out[s] = {
        "gravity": {"shells": len(g["shells"]), "cols": len(g["plan_columns"]), "segs": len(g["plan_segments"]),
                    "area_ft2": round(gdom.area/144)},
        "target": {"elements": len(t["shells"]), "nsides": dict(nsides), "nodes": len(mnodes),
                   "area_ft2": round(tdom.area/144), "area_symdiff_ft2": round(sym/144, 1),
                   "cols": len(t["plan_columns"]), "segs": len(t["plan_segments"]),
                   "distinct_x_lines": lines([p[0] for p in mxy]), "distinct_y_lines": lines([p[1] for p in mxy])},
        "shape_classes": dict(cls),
        "min_angle_pct": perc(angs_min), "max_angle_pct": perc(angs_max),
        "min_edge_pct": perc(emin), "max_edge_pct": perc(emax), "aspect_pct": perc(ar), "area_ft2_pct": perc(areas),
        "interior_valence": dict(sorted(interior_val.items())),
        "close_node_pairs_<12in": sorted(close)[:15], "n_close_<6": sum(1 for c in close if c < 6),
        "gravity_cols_vs_target_mesh": col_stats(gcols_in),
        "target_cols_vs_target_mesh": col_stats(t["plan_columns"]),
        "gravity_segs_vs_target_mesh": seg_stats(g["plan_segments"]),
        "target_segs_vs_target_mesh": seg_stats(t["plan_segments"]),
    }
json.dump(out, open(sys.argv[2], "w"), indent=1)
for s, r in out.items():
    print("=====", s); print(json.dumps(r))
