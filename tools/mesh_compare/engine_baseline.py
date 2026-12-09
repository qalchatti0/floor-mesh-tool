"""Run the current engine (auto-tune) on gravity fixtures; print metrics + same quality stats as the hand mesh."""
import json, math, os, sys
sys.path.insert(0, sys.argv[1])
from app.tune import auto_tune
from app.engine import Params
FX = sys.argv[2]
STORIES = sys.argv[3].split(",")
def pct(v, ps=(0, .05, .25, .5, .75, .95, 1)):
    v = sorted(v); return [round(v[int(p*(len(v)-1))], 1) for p in ps] if v else []
for s in STORIES:
    f = json.load(open(os.path.join(FX, "gravity", f"floor_{s}.json")))
    r = auto_tune(f)
    m = r["metrics"]; nodes = {n["local_uid"]: (n["x"], n["y"]) for n in r["nodes"]}
    mx, mn, emax, emin, kinks = [], [], [], [], []
    for e in r["elements"]:
        q = [nodes[k] for k in e["nodes"]]
        angs = []; ed = []
        for k in range(4):
            p0, p1, p2 = q[k-1], q[k], q[(k+1) % 4]
            v1 = (p0[0]-p1[0], p0[1]-p1[1]); v2 = (p2[0]-p1[0], p2[1]-p1[1])
            l1, l2 = math.hypot(*v1), math.hypot(*v2); ed.append(l2)
            if l1 < 1e-9 or l2 < 1e-9: continue
            angs.append(math.degrees(math.acos(max(-1, min(1, (v1[0]*v2[0]+v1[1]*v2[1])/(l1*l2))))))
        mx.append(max(angs)); mn.append(min(angs)); emax.append(max(ed)); emin.append(min(ed))
    print(f"{s}: chosen {r['tuning']['chosen']} pass={r['tuning']['passed_all_rules']} elems={m['element_count']} "
          f"xlines={len(r['grid']['x_lines'])} ylines={len(r['grid']['y_lines'])} cols {m['columns_on_node']}/{m['columns_total']} "
          f"segs {m['segments_fully_on_edges']}/{m['segments_total']} bad={m['bad_elements']} area_err={m['area_error']}")
    print("   max angle", pct(mx), " min angle", pct(mn))
    print("   max edge", pct(emax), " min edge", pct(emin))
