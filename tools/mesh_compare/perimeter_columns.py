import json, math, os, sys, collections
from shapely.geometry import Polygon, Point, LineString
from shapely.ops import unary_union
FX = sys.argv[1]
for s in sys.argv[2].split(","):
    g = json.load(open(os.path.join(FX, "gravity", f"floor_{s}.json")))
    t = json.load(open(os.path.join(FX, "target", f"floor_{s}.json")))
    gp = {p["uid"]: (p["x"], p["y"]) for p in g["points"]}
    gdom = unary_union([Polygon([gp[u] for u in sh["vertices"]]).buffer(0) for sh in g["shells"]])
    walls = [sg for sg in g["plan_segments"] if sg["kind"] == "WALL"]
    perim = [LineString([(w["x1"], w["y1"]), (w["x2"], w["y2"])]) for w in walls
             if gdom.boundary.distance(Point((w["x1"]+w["x2"])/2, (w["y1"]+w["y2"])/2)) < 6]
    tcol = {(round(c["x"]), round(c["y"])) for c in t["plan_columns"]}
    tab = collections.Counter()
    for c in g["plan_columns"]:
        if c.get("section") == "DriftRecorder": continue
        P = Point(c["x"], c["y"]); k = (round(c["x"]), round(c["y"]))
        hit = any(abs(k[0]-a) <= 1 and abs(k[1]-b) <= 1 for a, b in tcol)
        d = min((L.distance(P) for L in perim), default=9e9)
        band = "<=60" if d <= 60 else "60-200" if d <= 200 else ">200"
        tab[(band, "kept" if hit else "dropped")] += 1
    print(s, "perimeter walls:", len(perim), dict(sorted(tab.items())))
