"""Node roles, dropped columns, dropped slab area, element-vs-bay relation."""
import json, math, os, sys, collections
from shapely.geometry import Polygon, Point, LineString
from shapely.ops import unary_union

FX = sys.argv[1]
STORIES = sys.argv[2].split(",")

def load(kind, s):
    return json.load(open(os.path.join(FX, kind, f"floor_{s}.json")))

for s in STORIES:
    g = load("gravity", s); t = load("target", s)
    tp = {p["uid"]: (p["x"], p["y"]) for p in t["points"]}
    gp = {p["uid"]: (p["x"], p["y"]) for p in g["points"]}
    gdom = unary_union([Polygon([gp[u] for u in sh["vertices"]]).buffer(0) for sh in g["shells"]])
    tdom = unary_union([Polygon([tp[u] for u in sh["vertices"]]).buffer(0) for sh in t["shells"]])
    mnodes = sorted({u for sh in t["shells"] for u in sh["vertices"]})
    print(f"\n######## {s}: target {len(t['shells'])} elem, {len(mnodes)} nodes")
    # --- columns kept / dropped
    tcol = {(round(c["x"]), round(c["y"])) for c in t["plan_columns"]}
    kept = collections.Counter(); dropped = collections.Counter()
    dropped_list = []
    for c in g["plan_columns"]:
        k = (round(c["x"]), round(c["y"]))
        hit = any(abs(k[0]-a) <= 1 and abs(k[1]-b) <= 1 for a, b in tcol)
        (kept if hit else dropped)[c.get("section")] += 1
        if not hit: dropped_list.append(c)
    print("kept col sections:", dict(kept.most_common(12)))
    print("dropped col sections:", dict(dropped.most_common(12)))
    # dropped column: inside target domain? distance to nearest target mesh node
    mxy = [tp[u] for u in mnodes]
    inside = sum(1 for c in dropped_list if tdom.contains(Point(c["x"], c["y"])))
    print(f"dropped inside target slab: {inside}/{len(dropped_list)}")
    # target columns not in gravity (new)
    gcol = {(round(c["x"]), round(c["y"])) for c in g["plan_columns"]}
    newc = [c for c in t["plan_columns"] if not any(abs(round(c['x'])-a) <= 1 and abs(round(c['y'])-b) <= 1 for a, b in gcol)]
    print("target columns not in gravity:", len(newc), collections.Counter(c.get("section") for c in newc).most_common(5))
    # --- slab sections and area diff
    print("gravity slab sections:", collections.Counter(sh.get("section") for sh in g["shells"]).most_common())
    print("target slab sections:", collections.Counter(sh.get("section") for sh in t["shells"]).most_common())
    gonly = gdom.difference(tdom); tonly = tdom.difference(gdom)
    def parts(geom):
        gs = getattr(geom, "geoms", [geom])
        return sorted([(round(x.area/144), [round(v) for v in x.bounds]) for x in gs if x.area > 144*20], reverse=True)[:8]
    print("gravity-only regions (ft2, bounds):", parts(gonly))
    print("target-only regions:", parts(tonly))
    # --- node roles
    feats_col = [(c["x"], c["y"]) for c in t["plan_columns"]]
    segs = t["plan_segments"]
    seg_lines = [LineString([(sg["x1"], sg["y1"]), (sg["x2"], sg["y2"])]) for sg in segs]
    seg_ends = [(sg["x1"], sg["y1"]) for sg in segs] + [(sg["x2"], sg["y2"]) for sg in segs]
    bnd = tdom.boundary
    gbnd = gdom.boundary
    gcorners = set()
    for sh in g["shells"]:
        for u in sh["vertices"]: gcorners.add(gp[u])
    roles = collections.Counter()
    free_nodes = []
    for u in mnodes:
        x, y = tp[u]; P = Point(x, y)
        r = []
        if any(math.hypot(x-a, y-b) < 1 for a, b in feats_col): r.append("col")
        if any(math.hypot(x-a, y-b) < 1 for a, b in seg_ends): r.append("wallend")
        elif any(L.distance(P) < 1 for L in seg_lines): r.append("wallmid")
        if bnd.distance(P) < 1: r.append("bnd")
        if any(math.hypot(x-a, y-b) < 1 for a, b in gcorners): r.append("gcorner")
        key = "+".join(r) if r else "FREE"
        roles[key] += 1
        if not r: free_nodes.append((x, y))
    print("node roles:", dict(roles.most_common()))
    # free nodes: distance to nearest column / where
    if free_nodes:
        d = sorted(min(math.hypot(x-a, y-b) for a, b in feats_col) for x, y in free_nodes)
        print("FREE node dist to nearest column pct:", [round(d[int(p*(len(d)-1))]) for p in (0, .25, .5, .75, 1)])
    # --- element <-> column bay: how many target columns per element corner set
    col_nodes = 0; elem_with_k_featnodes = collections.Counter()
    featset = set()
    for u in mnodes:
        x, y = tp[u]
        if any(math.hypot(x-a, y-b) < 1 for a, b in feats_col + seg_ends): featset.add(u)
    for sh in t["shells"]:
        elem_with_k_featnodes[sum(1 for u in sh["vertices"] if u in featset)] += 1
    print("elements by # corner nodes that are column/wall-end:", dict(sorted(elem_with_k_featnodes.items())))
    # boundary edges: do mesh boundary nodes sit on gravity slab boundary?
    bnodes = [u for u in mnodes if bnd.distance(Point(*tp[u])) < 1]
    on_g = sum(1 for u in bnodes if gbnd.distance(Point(*tp[u])) < 1)
    print(f"mesh boundary nodes on gravity slab edge: {on_g}/{len(bnodes)}")
    # straightness of mesh lines: for each node with valence 4 interior, turning angle between opposite edges
    edges = collections.defaultdict(set)
    for sh in t["shells"]:
        v = sh["vertices"]
        for k in range(4):
            edges[v[k]].add(v[(k+1) % 4]); edges[v[(k+1) % 4]].add(v[k])
    turns = []
    for u, nb in edges.items():
        if len(nb) != 4: continue
        x, y = tp[u]
        dirs = sorted(math.degrees(math.atan2(tp[n][1]-y, tp[n][0]-x)) % 360 for n in nb)
        # pair opposite: 0-2, 1-3
        for a, b in ((dirs[0], dirs[2]), (dirs[1], dirs[3])):
            turns.append(abs(180 - (b - a)))
    turns.sort()
    if turns:
        print("line kink at interior nodes (deg) pct 50/75/90/95/max:", [round(turns[int(p*(len(turns)-1))], 1) for p in (.5, .75, .9, .95, 1)],
              " share straight(<2deg):", round(sum(1 for t_ in turns if t_ < 2)/len(turns), 2))
    # orientation of edges: axis-aligned share
    al = 0; tot = 0
    for u, nb in edges.items():
        for n in nb:
            if n < u: continue
            dx = tp[n][0]-tp[u][0]; dy = tp[n][1]-tp[u][1]
            ang = math.degrees(math.atan2(abs(dy), abs(dx)))
            tot += 1
            if ang < 1 or ang > 89: al += 1
    print(f"axis-aligned edges: {al}/{tot}")
