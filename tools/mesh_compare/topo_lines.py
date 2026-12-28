"""
Topological lines of a quad mesh: at a valence-4 node the line continues on the
edge that shares NO element with the incoming edge. A line stops at the mesh
boundary or at a node that is not valence 4. For each line: total turning
(sum of signed direction changes, deg) and where it ends.

    python -I topo_lines.py <fixtures dir> p03,l04 [mesh-service dir]
"""
import json, math, os, sys, collections

FX = sys.argv[1]; STORIES = sys.argv[2].split(","); SVC = sys.argv[3] if len(sys.argv) > 3 else None


def topo(points, quads):
    quads_of_edge = collections.defaultdict(set)
    nbr = collections.defaultdict(set)
    for qi, q in enumerate(quads):
        for k in range(4):
            e = tuple(sorted((q[k], q[(k + 1) % 4])))
            quads_of_edge[e].add(qi); nbr[q[k]].add(q[(k + 1) % 4]); nbr[q[(k + 1) % 4]].add(q[k])
    bnd_node = {n for e, qs in quads_of_edge.items() if len(qs) == 1 for n in e}

    def nxt(u, v):
        if v in bnd_node or len(nbr[v]) != 4:
            return None
        qs = quads_of_edge[tuple(sorted((u, v)))]
        for n in nbr[v]:
            if n != u and not (quads_of_edge[tuple(sorted((v, n)))] & qs):
                return n
        return None

    used = set(); lines = []
    for e in sorted(quads_of_edge):
        if e in used:
            continue
        seq = list(e); used.add(e)
        for _ in range(2):
            while True:
                n = nxt(seq[-2], seq[-1])
                if n is None or tuple(sorted((seq[-1], n))) in used:
                    break
                used.add(tuple(sorted((seq[-1], n)))); seq.append(n)
            seq.reverse()
        lines.append(seq)
    return lines


def turning(points, seq):
    tot = 0.0; mx = 0.0
    for k in range(1, len(seq) - 1):
        a, b, c = points[seq[k - 1]], points[seq[k]], points[seq[k + 1]]
        t = math.degrees(math.atan2(c[1] - b[1], c[0] - b[0]) - math.atan2(b[1] - a[1], b[0] - a[0]))
        t = (t + 180) % 360 - 180
        tot += t; mx = max(mx, abs(t))
    return tot, mx


def report(points, quads, label):
    L = topo(points, quads)
    tt = sorted(abs(turning(points, s)[0]) for s in L)
    n = len(L)
    pc = lambda v: [round(v[int(p * (len(v) - 1))]) for p in (.5, .75, .9, 1)] if v else []
    turned = sum(1 for t in tt if t > 45)
    lens = sorted(len(s) - 1 for s in L)
    print(f"{label}: {len(quads)} elements, {n} topological lines, edges/line {pc(lens)}, "
          f"total turn |deg| {pc(tt)}, lines turning > 45 deg: {turned}")


for s in STORIES:
    t = json.load(open(os.path.join(FX, "target", f"floor_{s}.json")))
    report({p["uid"]: (p["x"], p["y"]) for p in t["points"]}, [sh["vertices"] for sh in t["shells"]], f"{s:7} HAND")
    if SVC:
        sys.path.insert(0, SVC)
        from app.tune import auto_tune
        g = json.load(open(os.path.join(FX, "gravity", f"floor_{s}.json"))); g["plan_columns"] = t["plan_columns"]
        r = auto_tune(g)
        report({n["local_uid"]: (n["x"], n["y"]) for n in r["nodes"]}, [e["nodes"] for e in r["elements"]], f"{s:7} TOOL")
