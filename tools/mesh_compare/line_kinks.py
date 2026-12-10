"""Line kink statistics: tool (auto_tune on gravity) vs hand mesh (target). Analysis only."""
import json, math, os, sys, collections
ROOT = r"C:\Users\qalchatti\Documents\Claude\Projects\SpringBoard Tutor\Capstone Project\floor-mesh-tool"
sys.path.insert(0, os.path.join(ROOT, "mesh-service"))
from app.tune import auto_tune

FX = os.path.join(ROOT, "fixtures")
floors = sys.argv[1:] or ["p03", "l00", "l03", "l06_t3"]


def kinks(xy, quads):
    """At every interior node with 4 elements: deviation from straight of each line through it (2 per node)."""
    elems_of = collections.defaultdict(list)
    for q in quads:
        for k in range(4):
            elems_of[q[k]].append((q[k - 1], q[(k + 1) % 4]))
    out = []
    for n, pairs in elems_of.items():
        if len(pairs) != 4:
            continue
        nb = collections.Counter()
        for a, b in pairs:
            nb[a] += 1; nb[b] += 1
        if len(nb) != 4 or any(v != 2 for v in nb.values()):
            continue
        # opposite neighbours = never in the same element
        same = set()
        for a, b in pairs:
            same.add(frozenset((a, b)))
        ns = list(nb)
        used = set()
        for i in range(4):
            for j in range(i + 1, 4):
                if frozenset((ns[i], ns[j])) in same or i in used or j in used:
                    continue
                used |= {i, j}
                p, a, b = xy[n], xy[ns[i]], xy[ns[j]]
                v1 = (a[0] - p[0], a[1] - p[1]); v2 = (b[0] - p[0], b[1] - p[1])
                l1, l2 = math.hypot(*v1), math.hypot(*v2)
                if l1 < 1e-9 or l2 < 1e-9:
                    continue
                c = max(-1, min(1, (v1[0] * v2[0] + v1[1] * v2[1]) / (l1 * l2)))
                out.append((n, 180 - math.degrees(math.acos(c))))
    return out


def perc(v, ps=(50, 75, 90, 95, 100)):
    v = sorted(v)
    return [round(v[min(len(v) - 1, int(p / 100 * (len(v) - 1) + 0.5))], 1) for p in ps] if v else []


def summ(k):
    n = len(k)
    return {"lines_at_nodes": n, "pct50/75/90/95/max": perc(k),
            "straight<1": round(sum(1 for x in k if x < 1) / n, 2),
            ">20": sum(1 for x in k if x > 20), ">35": sum(1 for x in k if x > 35)}


for s in floors:
    g = json.load(open(os.path.join(FX, "gravity", f"floor_{s}.json")))
    t = json.load(open(os.path.join(FX, "target", f"floor_{s}.json")))
    r = auto_tune(g)
    nodes = r["nodes"]
    idk = "local_uid" if "local_uid" in nodes[0] else list(nodes[0])[0]
    xy = {n[idk]: (n["x"], n["y"]) for n in nodes}
    tkn = kinks(xy, [e["nodes"] for e in r["elements"]])
    pin = {n[idk] for n in nodes if n.get("is_original")}
    big = [(n, d) for n, d in tkn if d > 20]
    print("  kinks>20 at pinned (column/wall/corner) nodes:", sum(1 for n, d in big if n in pin), " at free nodes:", sum(1 for n, d in big if n not in pin))
    tk = [d for _, d in tkn]
    tp = {p["uid"]: (p["x"], p["y"]) for p in t["points"]}
    hq = [sh["vertices"] for sh in t["shells"] if len(sh["vertices"]) == 4]
    hk = [d for _, d in kinks(tp, hq)]
    print(s, "chosen", r["tuning"]["chosen"], "elements", len(r["elements"]), "hand", len(t["shells"]))
    print("  tool", summ(tk))
    print("  hand", summ(hk))
    sys.stdout.flush()

