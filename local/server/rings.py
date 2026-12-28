"""rings.py - a drawn mesh in Python: elements as rings of 3 or more nodes, the same answers as page/mesh.js gives.

    mesh = {"xy": {id: [x, y]}, "faces": {id: {"id", "r": [node ids], "par", "sec"}}, "rim": [[x, y], ...]}

The page does every edit. Here a step is only put in or taken out, and the finished elements go to the engine's own measure.
"""
from __future__ import annotations

import math
from dataclasses import fields

ON, FLAT = 0.6, 0.5           # in: as in page/mesh.js


def params_of(run_params):
    """The engine's Params of a stored run; what it does not know is left out."""
    import engine_bridge  # noqa: F401  (puts mesh-service on sys.path)
    from app.engine import Params
    names = {f.name for f in fields(Params)}
    return Params(**{k: v for k, v in (run_params or {}).items() if k in names and v is not None})


def seg_d(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / ((dx * dx + dy * dy) or 1)))
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy), t


def area(r):
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(r, r[1:] + r[:1])) / 2


def bend(a, u, b):
    d = abs(math.degrees(math.atan2(b[1] - u[1], b[0] - u[0]) - math.atan2(u[1] - a[1], u[0] - a[0]))) % 360
    return 360 - d if d > 180 else d


def inside(p, r):
    k = False
    for a, b in zip(r, r[1:] + r[:1]):
        if (a[1] > p[1]) != (b[1] > p[1]) and p[0] < a[0] + (p[1] - a[1]) * (b[0] - a[0]) / (b[1] - a[1]):
            k = not k
    return k


def _cross(a, b, c, d):
    r, s = (b[0] - a[0], b[1] - a[1]), (d[0] - c[0], d[1] - c[1])
    n = r[0] * s[1] - r[1] * s[0]
    if abs(n) < 1e-9:
        return None
    return ((c[0] - a[0]) * s[1] - (c[1] - a[1]) * s[0]) / n, ((c[0] - a[0]) * r[1] - (c[1] - a[1]) * r[0]) / n


def folded(r):
    n = len(r)
    if area(r) < 0.5:
        return True
    for i in range(n):
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            c = _cross(r[i], r[(i + 1) % n], r[j], r[(j + 1) % n])
            if c and .001 < c[0] < .999 and .001 < c[1] < .999:
                return True
    return False


# ---- a mesh and its steps -------------------------------------------------------------------------------------------
def make(nodes, faces, rim=()):
    return {"xy": {int(u): [float(x), float(y)] for u, x, y in nodes}, "faces": {int(f["id"]): _face(f) for f in faces}, "rim": [list(p) for p in rim]}


def _face(f):
    return {"id": int(f["id"]), "r": [int(u) for u in f["r"]], "par": f.get("par"), "sec": f.get("sec")}


def put(mesh, d, k):
    """One step into the mesh: k = 1 as after it, 0 as before it."""
    for row in d.get("n") or []:
        if row[1 + k]:
            mesh["xy"][int(row[0])] = [float(row[1 + k][0]), float(row[1 + k][1])]
        else:
            mesh["xy"].pop(int(row[0]), None)
    for row in d.get("f") or []:
        if row[1 + k]:
            mesh["faces"][int(row[0])] = _face(row[1 + k])
        else:
            mesh["faces"].pop(int(row[0]), None)
    if "rim" in (d.get("s") or {}):
        mesh["rim"] = d["s"]["rim"][k]


def whole(mesh):
    """'' when every element has its nodes and every node an element, else what is wrong."""
    used = set()
    for f in mesh["faces"].values():
        if len(set(f["r"])) < 3:
            return f"element {f['id']} has under 3 nodes"
        if any(u not in mesh["xy"] for u in f["r"]):
            return f"element {f['id']} has a node that is not there"
        used.update(f["r"])
    return "" if used == set(mesh["xy"]) else "a node stands in no element"


def of_run(run):
    """A stored run as the page loads it (page/mesh.js Mesh.ofRun): every element counter-clockwise; a run of the engine also gets the
    nodes that lie on an element side into that element (two on one side: one per round)."""
    mesh = make([(n["local_uid"], n["x"], n["y"]) for n in run["nodes"]],
                [{"id": e["local_uid"], "r": e.get("ring") or e["nodes"], "par": e.get("parent_uid"), "sec": e.get("section")} for e in run["elements"]],
                run.get("rim") or ())
    xy = mesh["xy"]
    for f in mesh["faces"].values():
        if area([xy[u] for u in f["r"]]) < 0:
            f["r"].reverse()
    for _ in range(0 if run.get("ringed") else 9):
        use = {}
        for f in mesh["faces"].values():
            for a, b in zip(f["r"], f["r"][1:] + f["r"][:1]):
                k = (min(a, b), max(a, b))
                use[k] = None if k in use else (f, a, b)
        one = [s for s in use.values() if s]
        ends, again = dict.fromkeys(u for _, a, b in one for u in (a, b)), False
        for f, i, j in one:
            a, b = xy[i], xy[j]
            length, best, first = math.hypot(b[0] - a[0], b[1] - a[1]), None, 2
            for u in ends:
                p = xy[u]
                if u in (i, j) or any(p[k] < min(a[k], b[k]) - 1 or p[k] > max(a[k], b[k]) + 1 for k in (0, 1)):
                    continue
                d, t = seg_d(p, a, b)
                if d <= FLAT and t * length > FLAT and (1 - t) * length > FLAT and t < first:
                    best, first = u, t
            if best is not None and best not in f["r"]:
                at = next((n for n, u in enumerate(f["r"]) if u == i and f["r"][(n + 1) % len(f["r"])] == j), -1)
                f["r"].insert(at + 1, best)
                again = True
        if not again:
            break
    return mesh


# ---- what is finished -----------------------------------------------------------------------------------------------
def _walls(floor):
    return [((g["x1"], g["y1"]), (g["x2"], g["y2"])) for g in floor.get("plan_segments", []) if g["kind"] == "WALL"]


def core(ring, xy, walls):
    """The ring without the nodes of mesh lines that stop on a wall: with 4 left the element is finished, as in the engine."""
    r, i = list(ring), 0
    while len(r) > 4 and i < len(r):
        n, u = len(r), xy[r[i]]
        if seg_d(u, xy[r[i - 1]], xy[r[(i + 1) % n]])[0] <= FLAT and any(seg_d(u, a, b)[0] < ON for a, b in walls):
            del r[i]
            i = 0
        else:
            i += 1
    return r


def cores(mesh, floor):
    walls = _walls(floor)
    return {k: core(f["r"], mesh["xy"], walls) for k, f in mesh["faces"].items()}


def unfinished(mesh, floor, cols=None, rings=None):
    """The list of page/mesh.js: [{"key", "p", "what", "red", "f"}]. cols = the columns that count (deleted and removed ones left out)."""
    xy, out, done = mesh["xy"], [], set()
    rings = rings or cores(mesh, floor)

    def add(key, p, what, red=False, f=None):
        if key not in done:
            done.add(key)
            out.append({"key": key, "p": [p[0], p[1]], "what": what, "red": red, "f": f})

    def mean(r):
        return [sum(p[0] for p in r) / len(r), sum(p[1] for p in r) / len(r)]
    for k, f in mesh["faces"].items():
        r = [xy[u] for u in f["r"]]
        if folded(r):
            add(f"f{k}", mean(r), "folded element", True, k)
            continue
        c = rings[k]
        n = len(c)
        if n == 4:
            continue
        q = [xy[u] for u in c]
        if n == 3:
            add(f"f{k}", mean(q), "element with 3 nodes", False, k)
            continue
        for _, i in sorted((bend(q[i - 1], q[i], q[(i + 1) % n]), i) for i in range(n))[:n - 4]:
            add(f"n{c[i]}", q[i], f"element with {n} nodes", False, k)
    count = {}
    for f in mesh["faces"].values():
        for u in set(f["r"]):
            count[u] = count.get(u, 0) + 1
    for u, n in count.items():
        if n > 4:
            add(f"n{u}", xy[u], f"{n} elements at one node")
    pts = list(xy.values())
    for c in floor.get("plan_columns", []) if cols is None else cols:
        p = (c["x"], c["y"])
        if not any(math.hypot(q[0] - p[0], q[1] - p[1]) < ON for q in pts) and _on_mesh(mesh, p):
            add(f"c{c['uid']}", p, "column with no element corner on it")
    return out


def _on_mesh(mesh, p):
    xy = mesh["xy"]
    for f in mesh["faces"].values():
        r = [xy[u] for u in f["r"]]
        inside = False
        for a, b in zip(r, r[1:] + r[:1]):
            if seg_d(p, a, b)[0] < 1:
                return True
            if (a[1] > p[1]) != (b[1] > p[1]) and p[0] < a[0] + (p[1] - a[1]) * (b[0] - a[0]) / (b[1] - a[1]):
                inside = not inside
        if inside:
            return True
    return False


# ---- the engine's measure of what is finished -------------------------------------------------------------------------
def finished(mesh, floor, rings=None):
    """(xy 1..n, quads, their element ids): the finished elements, numbered as the engine needs them."""
    rings = rings or cores(mesh, floor)
    ids = [k for k in sorted(mesh["faces"]) if len(rings[k]) == 4 and not folded([mesh["xy"][u] for u in mesh["faces"][k]["r"]])]
    new = {u: i + 1 for i, u in enumerate(sorted({u for k in ids for u in rings[k]}))}
    return {new[u]: tuple(mesh["xy"][u]) for u in new}, [[new[u] for u in rings[k]] for k in ids], ids


def coverage(mesh, ready, p, cols):
    """Slab without mesh and mesh beyond the slab, by the engine's measure, over ALL elements (it takes only 4-sided ones itself).
    ready = the level after slab.prepare. -> outline_match's dict and "area_error"."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union

    from app import mapping, post, shape_metrics
    from app.engine import column_key, segment_key
    cols, segs = sorted(cols, key=column_key), sorted(ready.get("plan_segments", []), key=segment_key)
    _, domain = mapping._slab_parts(ready, p.exclude_sections, p, cols, segs)
    target, wall_cores = mapping._target_domain(domain, segs, cols, p), post.find_cores(segs, domain, cols)
    cells = [Polygon([mesh["xy"][u] for u in f["r"]]) for f in mesh["faces"].values() if len(f["r"]) > 2]
    om = shape_metrics.outline_match(target, None, None, rim_cores=unary_union([c["poly"] for c in wall_cores]) if wall_cores else None, cells=cells)
    return {**om, "area_error": sum(c.area for c in cells) / target.area - 1}


def measure(mesh, floor, params, off=()):
    """The engine's metrics and notes of the finished elements, and how many places are not finished.
    floor = as sent to the engine (columns, openings, deleted things); off = uids of columns that do not count."""
    from app import mapping
    from app.slab import prepare
    p = params_of(params)
    off = {str(u) for u in off} | {str(u) for u in p.exclude_column_uids}
    cols = [c for c in floor.get("plan_columns", []) if str(c["uid"]) not in off and c.get("section") not in p.exclude_column_sections]
    rings = cores(mesh, floor)
    todo = unfinished(mesh, floor, cols, rings)
    xy, quads, ids = finished(mesh, floor, rings)
    if not quads:
        return {"metrics": None, "warnings": [], "finished": 0, "unfinished": todo}
    ready, notes = prepare(floor, p)
    ms, warnings, _, opened = mapping._measure(xy, quads, ready, p, (), off)
    if len(quads) < len(mesh["faces"]):          # an unfinished element is mesh too, not a hole in it
        om = coverage(mesh, ready, p, cols)
        whole_area, gaps, over = p.floor_area or om["slab_area"], om["gaps"], om["overhangs"]
        ms["metrics"].update(area_error=round(om["area_error"], 6), open_gap=round(om["open_gap"], 1),
                             outline_gap_pct=round(om["gap_area"] / whole_area * 100, 3), outline_over_pct=round(om["overhang_area"] / whole_area * 100, 3),
                             outline_widest_in=round(max([g["width"] for g in gaps + over] or [0.0]), 1),
                             outline_gap_widest_in=round(max([g["width"] for g in gaps if g["area"] > 100] or [0.0]), 1))
        warnings = [w for w in warnings if not str(w.get("reason", "")).startswith(("slab not meshed", "mesh beyond the slab edge"))]
    return {"metrics": ms["metrics"], "warnings": [*notes, *warnings], "openings": opened, "finished": len(quads), "unfinished": todo,
            "areas": {k: pe["area"] for k, pe in zip(ids, ms["per_element"])}}
