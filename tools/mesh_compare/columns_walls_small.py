"""Why columns were dropped; which walls are off-edge; what makes small elements; bay vs element."""
import json, math, os, sys, collections
from shapely.geometry import Polygon, Point, LineString
from shapely.ops import unary_union

FX = sys.argv[1]
STORIES = sys.argv[2].split(",")
def load(kind, s): return json.load(open(os.path.join(FX, kind, f"floor_{s}.json")))
def pct(v, ps=(0, .1, .25, .5, .75, .9, 1)):
    v = sorted(v); return [round(v[int(p*(len(v)-1))]) for p in ps] if v else []

# column presence per story (gravity), to test "stack continues" hypothesis
allg = {s: load("gravity", s) for s in ["p1m","p01","p02","p03","p04","l00","l01","l02","l03","l04","l05_t1t2","l05_t3","l06_t3"]}
def colkeys(f): return {(round(c["x"]), round(c["y"])) for c in f["plan_columns"]}
above_sets = {k: colkeys(v) for k, v in allg.items()}
for s in STORIES:
    g = allg[s]; t = load("target", s)
    tp = {p["uid"]: (p["x"], p["y"]) for p in t["points"]}
    tdom = unary_union([Polygon([tp[u] for u in sh["vertices"]]).buffer(0) for sh in t["shells"]])
    walls = [LineString([(sg["x1"], sg["y1"]), (sg["x2"], sg["y2"])]) for sg in g["plan_segments"] if sg["kind"] == "WALL"]
    tcol = {(round(c["x"]), round(c["y"])) for c in t["plan_columns"]}
    kd, dd, kb, db = [], [], [], []
    kin_l00 = collections.Counter()
    for c in g["plan_columns"]:
        if c.get("section") == "DriftRecorder": continue
        P = Point(c["x"], c["y"]); k = (round(c["x"]), round(c["y"]))
        hit = any(abs(k[0]-a) <= 1 and abs(k[1]-b) <= 1 for a, b in tcol)
        dw = min((w.distance(P) for w in walls), default=9e9)
        dbd = tdom.boundary.distance(P) if tdom.contains(P) else -1
        (kd if hit else dd).append(dw); (kb if hit else db).append(dbd)
        up = any(abs(k[0]-a) <= 1 and abs(k[1]-b) <= 1 for a, b in above_sets["l04"])
        kin_l00[("kept" if hit else "dropped", "continues to L04" if up else "stops below L04")] += 1
    print(f"\n#### {s}")
    print("dist to nearest wall  kept:", pct(kd), " dropped:", pct(dd))
    print("dist to target slab edge  kept:", pct(kb), " dropped:", pct(db))
    print("stack:", dict(kin_l00))
    # columns per element and mesh density
    tcols = t["plan_columns"]
    print(f"elements {len(t['shells'])}  target cols {len(tcols)}  elem/col {len(t['shells'])/max(1,len(tcols)):.2f}  area/elem ft2 {tdom.area/144/len(t['shells']):.0f}")
    # nearest-neighbour spacing between kept columns (bay size)
    xy = [(c["x"], c["y"]) for c in tcols]
    nn = [min(math.hypot(a-x, b-y) for (x, y) in xy if (x, y) != (a, b)) for a, b in xy] if len(xy) > 1 else []
    print("column nearest-neighbour spacing (in):", pct(nn))
    # target segments off edges
    edges = set()
    for sh in t["shells"]:
        v = sh["vertices"]
        for k in range(4): edges.add(tuple(sorted((v[k], v[(k+1) % 4]))))
    elines = [(tp[a], tp[b]) for a, b in edges]
    def cov(sg):
        x1, y1, x2, y2 = sg["x1"], sg["y1"], sg["x2"], sg["y2"]; L = math.hypot(x2-x1, y2-y1)
        ux, uy = (x2-x1)/L, (y2-y1)/L; sp = []
        for a, b in elines:
            if abs((a[0]-x1)*uy-(a[1]-y1)*ux) < 1 and abs((b[0]-x1)*uy-(b[1]-y1)*ux) < 1:
                s0 = (a[0]-x1)*ux+(a[1]-y1)*uy; s1 = (b[0]-x1)*ux+(b[1]-y1)*uy; sp.append((min(s0, s1), max(s0, s1)))
        c = 0; cur = 0
        for s0, s1 in sorted(sp):
            if s1 <= cur or s0 > cur+1: continue
            c += min(s1, L)-cur; cur = min(s1, L)
        return c/L
    off = []
    for sg in t["plan_segments"]:
        cv = cov(sg)
        if cv < 0.99:
            L = math.hypot(sg["x2"]-sg["x1"], sg["y2"]-sg["y1"])
            mid = Point((sg["x1"]+sg["x2"])/2, (sg["y1"]+sg["y2"])/2)
            where = "outside slab" if not tdom.buffer(1).contains(mid) else ("on slab edge" if tdom.boundary.distance(mid) < 2 else "inside slab")
            off.append((sg["kind"], sg.get("label"), round(L), where, round(cv, 2)))
    print("target segs NOT on edges:", off)
    # segment kinds and lengths on edges
    # small elements: min edge < 60 in -> what's near
    feats = [(c["x"], c["y"], "col") for c in tcols] + [(sg["x1"], sg["y1"], "wend") for sg in t["plan_segments"]] + [(sg["x2"], sg["y2"], "wend") for sg in t["plan_segments"]]
    small = []
    for sh in t["shells"]:
        v = [tp[u] for u in sh["vertices"]]
        e = [math.hypot(v[(k+1) % 4][0]-v[k][0], v[(k+1) % 4][1]-v[k][1]) for k in range(4)]
        if min(e) < 60:
            k = e.index(min(e)); a, b = v[k], v[(k+1) % 4]
            fa = [f[2] for f in feats if math.hypot(f[0]-a[0], f[1]-a[1]) < 1]
            fb = [f[2] for f in feats if math.hypot(f[0]-b[0], f[1]-b[1]) < 1]
            ba = "bnd" if tdom.boundary.distance(Point(a)) < 1 else ""; bb = "bnd" if tdom.boundary.distance(Point(b)) < 1 else ""
            small.append((round(min(e)), "/".join(sorted(set(fa))) + ba or "free", "/".join(sorted(set(fb))) + bb or "free", round(max(e))))
    print(f"elements with an edge < 60 in: {len(small)}")
    print("   (short edge, node A role, node B role, long edge):", sorted(small)[:25])
