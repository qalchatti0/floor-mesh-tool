"""
Walk the hand mesh into topological lines (chains of edges through opposite
sides of valence-4 nodes) and measure each line: number of edges, how far it
drifts across (max - min of the perpendicular coordinate), and how many
columns sit on it.

    python -I line_families.py <fixtures dir> p03,l04 [mesh-service dir]

With the mesh-service dir, also auto-tunes the gravity floor fed the SAME
column set the hand mesh kept, and prints its grid line counts.
"""
import json, math, os, sys, collections

FX = sys.argv[1]
STORIES = sys.argv[2].split(",")
SVC = sys.argv[3] if len(sys.argv) > 3 else None


def lines_of(points, quads):
    """points {id: (x, y)}, quads [[a, b, c, d]] -> list of chains [[node ids]]"""
    nbr = collections.defaultdict(set)
    for q in quads:
        for k in range(4):
            a, b = q[k], q[(k + 1) % 4]
            nbr[a].add(b); nbr[b].add(a)

    def straight_next(prev, cur):
        """Neighbour of cur opposite to prev (the one at angle closest to 180)."""
        px, py = points[prev]; cx, cy = points[cur]
        a0 = math.atan2(py - cy, px - cx)
        best = None
        for n in nbr[cur]:
            if n == prev:
                continue
            a = math.atan2(points[n][1] - cy, points[n][0] - cx)
            d = abs((a - a0 + math.pi) % (2 * math.pi) - math.pi)      # 0..pi, pi = straight on
            if best is None or d > best[0]:
                best = (d, n)
        if best is None or best[0] < math.radians(120) or len(nbr[cur]) not in (3, 4):
            return None
        return best[1]

    used = set(); chains = []
    edges = sorted({tuple(sorted((q[k], q[(k + 1) % 4]))) for q in quads for k in range(4)})
    for a, b in edges:
        if (a, b) in used:
            continue
        chain = [a, b]; used.add((a, b))
        for direction in (0, 1):
            seq = chain if direction == 0 else chain[::-1]
            while True:
                n = straight_next(seq[-2], seq[-1])
                if n is None:
                    break
                e = tuple(sorted((seq[-1], n)))
                if e in used:
                    break
                used.add(e); seq.append(n)
            chain = seq if direction == 0 else seq[::-1]
            chain = chain[::-1] if direction == 0 else chain
        chains.append(chain)
    return chains


def describe(points, quads, cols, label):
    chains = lines_of(points, quads)
    fam = {"X": [], "Y": []}           # X-family = runs mostly in Y (an "x line")
    for ch in chains:
        xs = [points[n][0] for n in ch]; ys = [points[n][1] for n in ch]
        if max(ys) - min(ys) >= max(xs) - min(xs):
            fam["X"].append((ch, max(xs) - min(xs), max(ys) - min(ys)))
        else:
            fam["Y"].append((ch, max(ys) - min(ys), max(xs) - min(xs)))
    colset = [(c["x"], c["y"]) for c in cols]
    out = [f"{label}: {len(quads)} elements"]
    for k in ("X", "Y"):
        L = fam[k]
        drift = sorted(d for _, d, _ in L)
        span = sorted(s for _, _, s in L)
        ncol = sorted(sum(1 for n in ch if any(math.hypot(points[n][0] - a, points[n][1] - b) < 1 for a, b in colset)) for ch, _, _ in L)
        nedg = sorted(len(ch) - 1 for ch, _, _ in L)
        pc = lambda v: [round(v[int(p * (len(v) - 1))]) for p in (0, .25, .5, .75, .9, 1)] if v else []
        out.append(f"  {k}-lines {len(L):3}  edges/line {pc(nedg)}  span {pc(span)}  drift {pc(drift)}  cols/line {pc(ncol)}")
    return "\n".join(out)


for s in STORIES:
    t = json.load(open(os.path.join(FX, "target", f"floor_{s}.json")))
    tp = {p["uid"]: (p["x"], p["y"]) for p in t["points"]}
    print(describe(tp, [sh["vertices"] for sh in t["shells"]], t["plan_columns"], f"{s} HAND"))
    if SVC:
        sys.path.insert(0, SVC)
        from app.tune import auto_tune
        g = json.load(open(os.path.join(FX, "gravity", f"floor_{s}.json")))
        g["plan_columns"] = t["plan_columns"]
        r = auto_tune(g)
        pts = {n["local_uid"]: (n["x"], n["y"]) for n in r["nodes"]}
        print(describe(pts, [e["nodes"] for e in r["elements"]], t["plan_columns"], f"{s} TOOL (hand columns), grid {len(r['grid']['x_lines'])}x{len(r['grid']['y_lines'])}"))
