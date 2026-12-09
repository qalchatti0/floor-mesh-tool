"""
All-floor auto-tune summary.

usage: python -I all_floors_summary.py <mesh-service folder> <fixtures folder> [--opening-growth PERCENT]

--opening-growth (grid-bend-1.6, 0-20, default 0): the Params.opening_growth every floor is tuned with; the table
gains a "growth in" column = total inches the bare sides of the floor's openings moved outward (0 at 0 %).

For every fixtures/gravity/floor_*.json: auto_tune, then one line with elements, out-of-band count,
max / min angle, area error and broken_rules. Then the hand-column comparison (the gravity floor fed the
column set of the hand-made P3D floor, as test_against_the_hand_made_p3d_floors does): elements per floor
and the total, against the hand-made shell count.
Point <mesh-service folder> at a `git archive <commit> mesh-service` export to measure an older engine.
"""
import glob
import json
import os
import sys

args = [a for a in sys.argv[1:]]
PCT = 0.0
if "--opening-growth" in args:
    k = args.index("--opening-growth")
    PCT = float(args[k + 1])
    del args[k:k + 2]
sys.path.insert(0, os.path.abspath(args[0]))
FX = os.path.abspath(args[1])
from app.tune import auto_tune, broken_rules   # noqa: E402
import app.engine as engine                    # noqa: E402

print("engine", engine.ENGINE_VERSION, "opening growth", PCT, "%")
print(f"{'floor':10} {'elems':>5} {'oob':>4} {'maxang':>7} {'minang':>7} {'area_err':>9} {'growth in':>9}  broken_rules")
for path in sorted(glob.glob(os.path.join(FX, "gravity", "floor_*.json"))):
    st = os.path.basename(path)[6:-5]
    with open(path) as f:
        floor = json.load(f)
    r = auto_tune(floor, engine.Params(opening_growth=PCT))
    m = r["metrics"]
    grew = sum(sd["grew_in"] for o in r.get("opening_growth", {}).get("openings", []) for sd in o["sides"])
    print(f"{st:10} {m['element_count']:5d} {m['elements_outside_angle_band']:4d} {m['max_angle_deg']:7.1f} "
          f"{m['min_angle_deg']:7.1f} {m['area_error']:9.5f} {grew:9.1f}  {broken_rules(m)}")

HAND = ["p03", "p04", "l00", "l01", "l02", "l03", "l04", "l05_t1t2", "l05_t3", "l06_t3"]
print("\nhand-column comparison (tool elements vs hand-made shells)")
tot_e = tot_t = 0
for st in HAND:
    with open(os.path.join(FX, "gravity", f"floor_{st}.json")) as f:
        g = json.load(f)
    with open(os.path.join(FX, "target", f"floor_{st}.json")) as f:
        t = json.load(f)
    g["plan_columns"] = t["plan_columns"]
    r = auto_tune(g, engine.Params(opening_growth=PCT))
    n = r["metrics"]["element_count"]
    tot_e += n
    tot_t += len(t["shells"])
    print(f"{st:10} {n:5d} vs {len(t['shells']):4d} = {n / len(t['shells']):.3f}x  broken {broken_rules(r['metrics'])}")
print(f"{'TOTAL':10} {tot_e:5d} vs {tot_t:4d} = {tot_e / tot_t:.3f}x")
