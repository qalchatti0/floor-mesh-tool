"""
Stacked-rectangle and outline numbers (rules M13-M16): tool vs the hand-made P3D mesh.

usage: python shape_compare.py <mesh-service folder> <fixtures folder> [floor ...] [--hand-cols] [--json OUT]

Tool = auto_tune on fixtures/gravity/floor_<s>.json (with --hand-cols: fed the hand floor's column set,
the "P3D kept-column list" decision). Hand = fixtures/target/floor_<s>.json (outline not compared: the
P3D model's slab outline is not the gravity model's).
"""
import json
import os
import sys

args = sys.argv[1:]
HAND_COLS = "--hand-cols" in args
OUT = None
if "--json" in args:
    k = args.index("--json")
    OUT = args[k + 1]
    del args[k:k + 2]
args = [a for a in args if a != "--hand-cols"]
sys.path.insert(0, os.path.abspath(args[0]))
FX = os.path.abspath(args[1])
floors = args[2:] or ["p03", "p04", "l00", "l01", "l02", "l03", "l04", "l05_t1t2", "l05_t3", "l06_t3"]

from shapely.geometry import Polygon          # noqa: E402
from shapely.ops import unary_union           # noqa: E402
from app.tune import auto_tune, broken_rules  # noqa: E402
from app import shape_metrics as sm           # noqa: E402
import app.engine as engine                   # noqa: E402

print("engine", engine.ENGINE_VERSION, "hand columns" if HAND_COLS else "gravity columns")
hdr = f"{'floor':9} {'who':5} {'elem':>5} {'kmax':>5} {'k95':>5} {'k>30':>5} {'k>45':>5} {'sk95':>5} {'str%':>5} {'rect%':>6} {'gap%':>6} {'over%':>6}  broken"
print(hdr)
rows = []
for s in floors:
    g = json.load(open(os.path.join(FX, "gravity", f"floor_{s}.json")))
    t = json.load(open(os.path.join(FX, "target", f"floor_{s}.json")))
    if HAND_COLS:
        g["plan_columns"] = t["plan_columns"]
    r = auto_tune(g)
    xy = {n["local_uid"]: (n["x"], n["y"]) for n in r["nodes"]}
    quads = [e["nodes"] for e in r["elements"]]
    ts = sm.shape_summary(xy, quads)
    pts = {p["uid"]: (p["x"], p["y"]) for p in g["points"]}
    slab = unary_union([Polygon([pts[u] for u in sh["vertices"]]).buffer(0) for sh in g["shells"]])
    om = sm.outline_match(slab, xy, quads)
    tp = {p["uid"]: (p["x"], p["y"]) for p in t["points"]}
    hq = [sh["vertices"] for sh in t["shells"] if all(u in tp for u in sh["vertices"])]
    hs = sm.shape_summary(tp, hq)
    m = r["metrics"]
    for who, n, sx, o, br in (("tool", m["element_count"], ts, om, broken_rules(m)), ("hand", len(t["shells"]), hs, None, "")):
        print(f"{s:9} {who:5} {n:5d} {sx['kink_max_deg']:5.0f} {sx['kink_p95_deg']:5.0f} {sx['kinks_over_30']:5d} {sx['kinks_over_45']:5d} "
              f"{sx['edge_skew_p95_deg']:5.1f} {sx['edges_straight_share'] * 100:5.0f} {sx['rect_share'] * 100:6.0f} "
              + (f"{o['gap_area'] / o['slab_area'] * 100:6.2f} {o['overhang_area'] / o['slab_area'] * 100:6.2f}" if o else f"{'':6} {'':6}")
              + f"  {br}")
        rows.append({"floor": s, "who": who, "elements": n, **sx,
                     **({"gap_pct": o["gap_area"] / o["slab_area"] * 100, "over_pct": o["overhang_area"] / o["slab_area"] * 100,
                         "widest_gap": max([p["width"] for p in o["gaps"]] or [0]), "widest_over": max([p["width"] for p in o["overhangs"]] or [0])} if o else {})})
    sys.stdout.flush()
if OUT:
    json.dump(rows, open(OUT, "w"), indent=1)
