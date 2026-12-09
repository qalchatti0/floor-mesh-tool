"""
Auto-tune a gravity floor and show every wall/beam that is not fully on mesh
edges: the warnings, the segment, its chain, and a plot around it.

    python -I wall_fail_view.py <fixtures dir> <mesh-service dir> p01 <out dir>
"""
import json, os, sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

FX, SVC, s, OUT = sys.argv[1:5]
sys.path.insert(0, SVC)
from app.tune import auto_tune

g = json.load(open(os.path.join(FX, "gravity", f"floor_{s}.json")))
r = auto_tune(g)
print(s, r["tuning"]["chosen"], r["metrics"]["element_count"])
segs = {str(sg["uid"]): sg for sg in g["plan_segments"]}
for w in r["validation_warnings"]:
    if w["kind"] in ("SNAP", "WALL", "BEAM") or "wall" in w["reason"] or "beam" in w["reason"]:
        print("  ", w["kind"], w["uid"], "-", w["reason"])
bad = [w for w in r["validation_warnings"] if w["kind"] in ("WALL", "BEAM") and "mesh edges" in w["reason"]]
pts = {n["local_uid"]: (n["x"], n["y"]) for n in r["nodes"]}
os.makedirs(OUT, exist_ok=True)
for k, w in enumerate(bad):
    sg = segs[str(w["uid"])]
    print(f"   seg {w['uid']} {sg['kind']} ({sg['x1']:.1f},{sg['y1']:.1f})-({sg['x2']:.1f},{sg['y2']:.1f})")
    cx, cy = (sg["x1"] + sg["x2"]) / 2, (sg["y1"] + sg["y2"]) / 2
    fig, ax = plt.subplots(figsize=(8, 8))
    for e in r["elements"]:
        v = [pts[u] for u in e["nodes"]] + [pts[e["nodes"][0]]]
        xs, ys = zip(*v)
        if min(xs) > cx + 700 or max(xs) < cx - 700 or min(ys) > cy + 700 or max(ys) < cy - 700:
            continue
        ax.plot(xs, ys, color="#1f5fbf", lw=1)
    for o in g["plan_segments"]:
        ax.plot([o["x1"], o["x2"]], [o["y1"], o["y2"]], color="k" if o["kind"] == "WALL" else "#a020f0", lw=3)
    ax.plot([sg["x1"], sg["x2"]], [sg["y1"], sg["y2"]], color="r", lw=5)
    for c in g["plan_columns"]:
        ax.plot(c["x"], c["y"], "s", color="#1a9e3a", ms=6)
    ax.set_xlim(cx - 600, cx + 600); ax.set_ylim(cy - 600, cy + 600); ax.set_aspect("equal")
    ax.set_title(f"{s} {sg['kind']} {w['uid']}")
    plt.tight_layout(); plt.savefig(os.path.join(OUT, f"{s}_wall{k}.png"), dpi=60); plt.close(fig)
