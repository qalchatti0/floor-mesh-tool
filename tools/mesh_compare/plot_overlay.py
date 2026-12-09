import json, os, sys, math
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from shapely.geometry import Polygon
from shapely.ops import unary_union

FX, s, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
bounds = [float(v) for v in sys.argv[4].split(",")] if len(sys.argv) > 4 else None
g = json.load(open(os.path.join(FX, "gravity", f"floor_{s}.json")))
t = json.load(open(os.path.join(FX, "target", f"floor_{s}.json")))
gp = {p["uid"]: (p["x"], p["y"]) for p in g["points"]}
tp = {p["uid"]: (p["x"], p["y"]) for p in t["points"]}
fig, ax = plt.subplots(figsize=(22, 18))
for sh in g["shells"]:
    v = [gp[u] for u in sh["vertices"]]
    xs, ys = zip(*(v + [v[0]]))
    ax.fill(xs, ys, color="#ffe9b0", alpha=0.6, zorder=0)
    ax.plot(xs, ys, color="#d08a00", lw=2.5, zorder=1)
for sh in t["shells"]:
    v = [tp[u] for u in sh["vertices"]]
    xs, ys = zip(*(v + [v[0]]))
    ax.plot(xs, ys, color="#1f5fbf", lw=0.9, zorder=2)
tcol = {(round(c["x"]), round(c["y"])) for c in t["plan_columns"]}
for c in g["plan_columns"]:
    k = (round(c["x"]), round(c["y"]))
    hit = any(abs(k[0]-a) <= 1 and abs(k[1]-b) <= 1 for a, b in tcol)
    col = "#1a9e3a" if hit else ("#999999" if c.get("section") == "DriftRecorder" else "#e0201b")
    ax.plot(c["x"], c["y"], "s", ms=6, color=col, zorder=4)
for sg in g["plan_segments"]:
    ax.plot([sg["x1"], sg["x2"]], [sg["y1"], sg["y2"]], color="k" if sg["kind"] == "WALL" else "#a020f0", lw=3.5, zorder=3)
for sg in t["plan_segments"]:
    ax.plot([sg["x1"], sg["x2"]], [sg["y1"], sg["y2"]], color="#00c0c0", lw=1.2, ls="--", zorder=3)
ax.set_aspect("equal")
if bounds:
    ax.set_xlim(bounds[0], bounds[2]); ax.set_ylim(bounds[1], bounds[3])
ax.set_title(f"{s}: orange=gravity slab, blue=hand mesh, green=kept col, red=dropped col, grey=drift rec, black=wall, purple=beam, cyan dash=target segs")
plt.tight_layout(); plt.savefig(OUT, dpi=60)
