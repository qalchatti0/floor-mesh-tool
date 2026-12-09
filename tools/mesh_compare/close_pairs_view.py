"""
Close column pairs (kept in the hand mesh, < GAP in apart) and how the hand mesh
meshes around each: plot a window around every pair, hand mesh vs tool mesh.

    python -I close_pairs_view.py <fixtures dir> <mesh-service dir> p03 <out dir> [gap]
"""
import json, math, os, sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

FX, SVC, s, OUT = sys.argv[1:5]
GAP = float(sys.argv[5]) if len(sys.argv) > 5 else 120.0
sys.path.insert(0, SVC)
from app.tune import auto_tune

t = json.load(open(os.path.join(FX, "target", f"floor_{s}.json")))
g = json.load(open(os.path.join(FX, "gravity", f"floor_{s}.json")))
g["plan_columns"] = t["plan_columns"]
r = auto_tune(g)
tp = {p["uid"]: (p["x"], p["y"]) for p in t["points"]}
rp = {n["local_uid"]: (n["x"], n["y"]) for n in r["nodes"]}
cols = t["plan_columns"]
pairs = []
for a in range(len(cols)):
    for b in range(a + 1, len(cols)):
        d = math.hypot(cols[a]["x"] - cols[b]["x"], cols[a]["y"] - cols[b]["y"])
        if d < GAP:
            pairs.append((d, cols[a], cols[b]))
pairs.sort(key=lambda p: p[0])
print(f"{s}: {len(pairs)} column pairs closer than {GAP:g} in; tool {r['metrics']['element_count']} elements")
os.makedirs(OUT, exist_ok=True)
for k, (d, a, b) in enumerate(pairs):
    cx, cy = (a["x"] + b["x"]) / 2, (a["y"] + b["y"]) / 2
    print(f"  pair {k}: {a['uid']} ({a['x']:.0f},{a['y']:.0f}) - {b['uid']} ({b['x']:.0f},{b['y']:.0f})  {d:.0f} in  "
          f"dx {abs(a['x']-b['x']):.0f} dy {abs(a['y']-b['y']):.0f}")
    fig, axs = plt.subplots(1, 2, figsize=(14, 7))
    for ax, pts, quads, title in ((axs[0], tp, [sh["vertices"] for sh in t["shells"]], "hand"),
                                  (axs[1], rp, [e["nodes"] for e in r["elements"]], "tool")):
        for q in quads:
            v = [pts[u] for u in q] + [pts[q[0]]]
            xs, ys = zip(*v)
            if min(xs) > cx + 900 or max(xs) < cx - 900 or min(ys) > cy + 900 or max(ys) < cy - 900:
                continue
            ax.plot(xs, ys, color="#1f5fbf", lw=1)
        for c in cols:
            ax.plot(c["x"], c["y"], "s", color="#1a9e3a", ms=7)
        for sg in g["plan_segments"]:
            ax.plot([sg["x1"], sg["x2"]], [sg["y1"], sg["y2"]], color="k", lw=3)
        ax.plot([a["x"], b["x"]], [a["y"], b["y"]], "o", color="r", ms=10, mfc="none")
        ax.set_xlim(cx - 800, cx + 800); ax.set_ylim(cy - 800, cy + 800); ax.set_aspect("equal"); ax.set_title(f"{s} pair {k} {title}")
    plt.tight_layout(); plt.savefig(os.path.join(OUT, f"{s}_pair{k}.png"), dpi=55); plt.close(fig)
