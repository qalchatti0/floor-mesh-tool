"""evenout.py - Even out {O}: the free nodes of a picked area move to near-rectangles, with the engine's own mover (app/reshape.py).

Everything outside the area stays, and in it: nodes on columns, walls and slab corners, nodes between two thicknesses or loads, and the nodes
of unfinished elements. Here the mesh rules apply: a result that breaks one more often than the mesh did before is not shown.
"""
from __future__ import annotations

import math
from collections import defaultdict

import rings
from app import mapping, reshape
from app import shape_metrics as sm
from rings import params_of


def materials(floor):
    """{slab object: its thickness and loads as one text}: what may never be mixed."""
    thick = {s["section"]: s.get("thickness_in") for s in floor.get("slab_props", [])}
    loads = defaultdict(list)
    for q in floor.get("shell_loads", []):
        loads[str(q["shell_uid"])].append((q.get("pattern"), q.get("direction"), q.get("load_ksi")))
    return {str(s["uid"]): repr((thick.get(s["section"], s["section"]), sorted(loads[str(s["uid"])], key=repr))) for s in floor["shells"]}


def _slider(a, p, c):
    """Along the slab edge a - p - c, not onto its ends."""
    def go(x, y):
        best = None
        for u, v, lo, hi in ((a, p, .05, 1.0), (p, c, 0.0, .95)):
            t = max(lo, min(hi, rings.seg_d((x, y), u, v)[1]))
            q = (u[0] + t * (v[0] - u[0]), u[1] + t * (v[1] - u[1]))
            d = math.hypot(q[0] - x, q[1] - y)
            if best is None or d < best[0]:
                best = d, q
        return best[1]
    return go


def free_nodes(mesh, floor, nodes, cores, cols, tol):
    """({node: None, or its way along the slab edge}, {why: how many of the picked nodes stay})"""
    xy, mat, walls = mesh["xy"], materials(floor), rings._walls(floor)
    of, use, why = defaultdict(set), defaultdict(int), defaultdict(int)
    for k, f in mesh["faces"].items():
        for a, b in zip(f["r"], f["r"][1:] + f["r"][:1]):
            of[a].add(k)
            use[(min(a, b), max(a, b))] += 1
    rim = defaultdict(list)
    for (a, b), n in use.items():
        if n == 1:
            rim[a].append(b)
            rim[b].append(a)
    still = {u for k, f in mesh["faces"].items() if len(cores[k]) != 4 or rings.folded([xy[u] for u in f["r"]]) for u in f["r"]}
    for k, f in mesh["faces"].items():           # a line that stops on a wall: the two ends of that side keep the wall's line
        n = len(f["r"])
        for i, u in enumerate(f["r"]):
            if n > 4 and u not in cores[k]:
                still |= {f["r"][i - 1], f["r"][(i + 1) % n]}
    out = {}
    for u in nodes:
        if u not in xy:
            continue
        p = xy[u]
        if any(math.hypot(c["x"] - p[0], c["y"] - p[1]) < rings.ON for c in cols) or any(rings.seg_d(p, a, b)[0] < rings.ON for a, b in walls):
            why["on a column or wall"] += 1
        elif u in still:
            why["of unfinished elements or beside a line that stops on a wall"] += 1
        elif len({mat.get(str(mesh["faces"][k]["par"])) for k in of[u]}) > 1:
            why["between two thicknesses or loads"] += 1
        elif u not in rim:
            out[u] = None
        elif len(rim[u]) == 2 and rings.seg_d(p, xy[rim[u][0]], xy[rim[u][1]])[0] <= max(tol, rings.ON):
            out[u] = _slider(xy[rim[u][0]], p, xy[rim[u][1]])
        else:
            why["on a slab corner"] += 1
    return out, dict(why)


def even_out(mesh, floor, params, nodes, off=()):
    """-> {"moves": {node: [x, y]}, "stay": {why: n}, "said"}"""
    p = params_of(params)
    off = {str(u) for u in off} | {str(u) for u in p.exclude_column_uids}
    cols = [c for c in floor.get("plan_columns", []) if str(c["uid"]) not in off and c.get("section") not in p.exclude_column_sections]
    cores = rings.cores(mesh, floor)
    free, stay = free_nodes(mesh, floor, nodes, cores, cols, p.edge_tol or 0)
    if not free:
        return {"moves": {}, "stay": stay, "said": "no node in this area is free to move"}
    ids = [k for k in mesh["faces"] if len(cores[k]) == 4]
    near = set(free)
    for _ in range(2):                           # the elements around: their prices and lines count, their nodes stay
        near |= {u for k in ids if near & set(cores[k]) for u in cores[k]}
    part = [k for k in ids if near & set(cores[k])]
    quads, whole = [cores[k] for k in part], [mesh["faces"][k]["r"] for k in part]
    xy = {u: tuple(mesh["xy"][u]) for r in whole for u in r}
    at_columns = sorted(u for u, q in xy.items() if any(math.dist(q, (c["x"], c["y"])) <= 0.5 for c in cols))
    limit = min(p.max_side, p.edge_max_side)

    def state(P):
        m = rings.measure({**mesh, "xy": {**mesh["xy"], **{u: list(P[u]) for u in free if u in P}}}, floor, params, off)["metrics"]
        return mapping.broken_profile(m, p, True)

    def price(P):
        return sum(sm.bay_price([P[u] for u in q]) + max(0.0, sm.worst_corner([P[u] for u in q]) - reshape.FAIR) * reshape.SQUARE_PULL for q in quads) \
            + reshape.SQUARE_LEVEL * sum(reshape.tilted(P, a, b) for a, b in {tuple(sorted((q[k - 1], q[k]))) for q in quads for k in range(4)})
    track = {u: s for u, s in free.items() if s}
    inner = [u for u in sorted(free) if u in xy and u not in track]
    square = dict(steps=reshape.SQUARE, rounds=reshape.SQUARE_ROUNDS, pull=reshape.SQUARE_PULL, fair=reshape.SQUARE_AIM, each=reshape.SQUARE_EACH, level=reshape.SQUARE_LEVEL)
    before, was = None, price(xy)
    for some, how in ((sorted(u for u in free if u in xy), square), (inner, square), (inner, {})):
        if not some:
            continue
        P = reshape._fine(xy, quads, some, {u: track[u] for u in some if u in track}, limit, at_columns, whole, **how)
        moves = {u: [round(P[u][0], 4), round(P[u][1], 4)] for u in some if math.dist(P[u], xy[u]) > 0.05}
        if not moves or price(P) > was - 0.01:
            continue
        before = before or state(xy)
        after = state({**xy, **{u: tuple(q) for u, q in moves.items()}})
        if all(n <= before.get(k, 0) for k, n in after.items()):
            return {"moves": moves, "stay": stay, "said": ""}
    return {"moves": {}, "stay": stay, "said": "the elements here are as even as the mesh rules allow"}
