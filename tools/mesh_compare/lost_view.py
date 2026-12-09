"""
Mesh one floor at a fixed (h, s) with the hand column set, list every SNAP
warning (lost column / wall end) and plot a window around each next to the
hand mesh.

    python -I lost_view.py <fixtures dir> <mesh-service dir> p03 550 206.2 <out dir>
"""
import json, math, os, sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

FX, SVC, s, H, S, OUT = sys.argv[1:7]
sys.path.insert(0, SVC)
from app.engine import Params, mesh_floor

t = json.load(open(os.path.join(FX, "target", f"floor_{s}.json")))
g = json.load(open(os.path.join(FX, "gravity", f"floor_{s}.json")))
g["plan_columns"] = t["plan_columns"]
r = mesh_floor(g, Params(target_size=float(H), snap_tol=float(S)))
m = r["metrics"]
print(f"{s} h{H} s{S}: {m['element_count']} elements, cols {m['columns_on_node']}/{m['columns_total']}, "
      f"segs {m['segments_fully_on_edges']}/{m['segments_total']}, max {m['max_angle_deg']}, min {m['min_angle_deg']}")
print("grid x:", [round(v) for v in r["grid"]["x_lines"]])
print("grid y:", [round(v) for v in r["grid"]["y_lines"]])
colxy = {str(c["uid"]): (c["x"], c["y"]) for c in t["plan_columns"]}
lost = [w for w in r["validation_warnings"] if w["kind"] == "SNAP"]
tp = {p["uid"]: (p["x"], p["y"]) for p in t["points"]}
rp = {n["local_uid"]: (n["x"], n["y"]) for n in r["nodes"]}
os.makedirs(OUT, exist_ok=True)
for k, w in enumerate(lost):
    uid = w["uid"].replace("COLUMN ", "").replace(" end", "")
    xy = colxy.get(uid)
    print(f"  lost: {w['uid']} at {tuple(round(v) for v in xy) if xy else '?'}: {w['reason']}")
    if not xy:
        continue
    cx, cy = xy
    near = sorted((math.hypot(c[0] - cx, c[1] - cy), u, c) for u, c in colxy.items() if u != uid)[:4]
    for d, u, c in near:
        print(f"      neighbour {u} at ({c[0]:.0f},{c[1]:.0f}) d {d:.0f} dx {c[0]-cx:+.0f} dy {c[1]-cy:+.0f}")
    fig, axs = plt.subplots(1, 2, figsize=(14, 7))
    for ax, pts, quads, title in ((axs[0], tp, [sh["vertices"] for sh in t["shells"]], "hand"),
                                  (axs[1], rp, [e["nodes"] for e in r["elements"]], f"tool h{H}")):
        for q in quads:
            v = [pts[u] for u in q] + [pts[q[0]]]
            xs, ys = zip(*v)
            if min(xs) > cx + 1000 or max(xs) < cx - 1000 or min(ys) > cy + 1000 or max(ys) < cy - 1000:
                continue
            ax.plot(xs, ys, color="#1f5fbf", lw=1)
        for c in colxy.values():
            ax.plot(c[0], c[1], "s", color="#1a9e3a", ms=7)
        for sg in g["plan_segments"]:
            ax.plot([sg["x1"], sg["x2"]], [sg["y1"], sg["y2"]], color="k", lw=3)
        ax.plot(cx, cy, "o", color="r", ms=16, mfc="none", mew=2)
        ax.set_xlim(cx - 900, cx + 900); ax.set_ylim(cy - 900, cy + 900); ax.set_aspect("equal"); ax.set_title(title)
    plt.tight_layout(); plt.savefig(os.path.join(OUT, f"{s}_lost{k}.png"), dpi=55); plt.close(fig)
