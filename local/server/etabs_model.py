"""etabs_model.py - a stored mesh run -> a csi-model/1 file (target "etabs") for the CSI bridge, which writes it into a COPY of the
model. Port of backend/src/export/etabsModel.js and meshExport.js (build/etabs-model-export). Nothing here talks to ETABS.
STATUS: NOT tried in ETABS.

One area per element, corners counter-clockwise; "replaces" = the parent slab as the run stores it; uniform area loads of that slab;
sections, diaphragms and load patterns by name only. A node on a joint of the story reuses that joint ("existing").
The corners written are the element's "ring" when the run stores one (a drawn mesh: with the nodes of mesh lines that stop on a wall),
else its "nodes". So two elements that share such a node stay connected; an area then has more than 4 corners.

Unlike the JS, nothing is refused: what it refused is a line of the check (problems). An element that cannot be written at all (no
area, under 3 different corners) is left out, and so is a load that is neither Gravity nor Z.
"""
from __future__ import annotations

import math
import re
from decimal import ROUND_HALF_UP, Decimal

from build_floors import ON_SLAB_TOL, on_any_slab, shoelace_area
from jsnum import jsround, num, text
from opening_list import area_on_slab

MATCH_TOL = 0.01
MIN_AREA = 1                  # sq in: below this an element has no area
OVER_AREA, OVER_SHARE = 144, 0.01       # the engine's own measure of "covers an opening"


def corners(e) -> list:
    return e.get("ring") or e["nodes"]


def joint_finder(floor):
    """(x, y) -> the joint of this story within MATCH_TOL, or None."""
    z, bucket = floor["story_elev_z"], {}
    for p in floor["points"]:
        if abs(p["z"] - z) <= 1e-6:
            bucket.setdefault((jsround(p["x"]), jsround(p["y"])), []).append(p)

    def find(x, y):
        rx, ry = jsround(x), jsround(y)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for p in bucket.get((rx + dx, ry + dy), []):
                    if abs(p["x"] - x) <= MATCH_TOL and abs(p["y"] - y) <= MATCH_TOL:
                        return p
        return None
    return find


def prepare_mesh(floor, run):
    """-> (nodes {local_uid: (node, name, joint)}, elements [{"element", "name", "loads", "diaphragm"}])"""
    prefix, find = f"FM{run['id']}-", joint_finder(floor)
    nodes = {}
    for n in run["nodes"]:
        j = find(n["x"], n["y"])
        nodes[n["local_uid"]] = (n, j["uid"] if j else f"{prefix}P{n['local_uid']}", j)
    loads = {}
    for l in floor["shell_loads"]:
        loads.setdefault(l["shell_uid"], []).append(l)
    diaphragm = {s["uid"]: s.get("diaphragm") for s in floor["shells"]}
    return nodes, [{"element": e, "name": f"{prefix}F{e['local_uid']}", "loads": loads.get(e.get("parent_uid"), []),
                    "diaphragm": diaphragm.get(e.get("parent_uid")) or None} for e in run["elements"]]


def shape(el, nodes) -> dict:
    """The element as it is written: repeated corners dropped, corners counter-clockwise. "written" = it can be."""
    all_ = [u for u in corners(el["element"]) if u in nodes]
    ids = [u for i, u in enumerate(all_) if u != all_[(i + 1) % len(all_)]]
    pts = [nodes[u][0] for u in ids]
    if shoelace_area(pts) < 0:
        ids = [ids[0], *ids[1:][::-1]]
        pts = [nodes[u][0] for u in ids]
    return {**el, "ids": ids, "pts": pts, "written": len(set(ids)) >= 3 and abs(shoelace_area(pts)) >= MIN_AREA}


def _shapes(floor, run):
    nodes, elements = prepare_mesh(floor, run)
    return nodes, [shape(e, nodes) for e in elements]


def _cross(o, a, b):
    return (a["x"] - o["x"]) * (b["y"] - o["y"]) - (a["y"] - o["y"]) * (b["x"] - o["x"])


def _segments_meet(a, b, c, d) -> bool:
    eps = 1e-9
    d1, d2, d3, d4 = _cross(c, d, a), _cross(c, d, b), _cross(a, b, c), _cross(a, b, d)
    if ((d1 > eps and d2 < -eps) or (d1 < -eps and d2 > eps)) and ((d3 > eps and d4 < -eps) or (d3 < -eps and d4 > eps)):
        return True

    def within(p, q, r):
        return min(p["x"], q["x"]) - eps <= r["x"] <= max(p["x"], q["x"]) + eps and min(p["y"], q["y"]) - eps <= r["y"] <= max(p["y"], q["y"]) + eps
    return ((abs(d1) <= eps and within(c, d, a)) or (abs(d2) <= eps and within(c, d, b))
            or (abs(d3) <= eps and within(a, b, c)) or (abs(d4) <= eps and within(a, b, d)))


def _bow_tie(pts) -> bool:
    """Do two sides that share no corner meet?"""
    n = len(pts)
    return any(_segments_meet(pts[i], pts[i + 1], pts[k], pts[(k + 1) % n])
               for i in range(n) for k in range(i + 2, n) if not (i == 0 and k == n - 1))


def _segment_dist(x, y, ax, ay, bx, by) -> float:
    dx, dy = bx - ax, by - ay
    t = max(0, min(1, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy or 1)))
    return math.hypot(x - ax - t * dx, y - ay - t * dy)


def _inside_opening(x, y, openings) -> bool:
    """Strictly inside an opening, more than ON_SLAB_TOL from its sides: no slab is meant to be there."""
    for o in openings:
        v, inside, near = o["vertices"], False, math.inf
        for i in range(len(v)):
            (ax, ay), (bx, by) = v[i - 1], v[i]
            if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
                inside = not inside
            near = min(near, _segment_dist(x, y, ax, ay, bx, by))
        if inside and near > ON_SLAB_TOL:
            return True
    return False


def _load_dir(d):
    d = str(d)
    return "gravity" if re.fullmatch("gravity", d, re.I) else "Z" if re.fullmatch("(global[- ]?)?z", d, re.I) else None


def _feature_ends(floor, run) -> list:
    """The column and wall ends to check. joint = the column's own joint at this story."""
    params = run.get("params") or {}
    skip_sections = params.get("exclude_column_sections")
    skip_sections = ["DriftRecorder"] if skip_sections is None else skip_sections
    skip_uids = {str(u) for u in params.get("exclude_column_uids") or []}
    # P3D joint names mean nothing in this model: those columns are checked by position only
    at = {} if (params.get("columns") or {}).get("source") == "P3D" else {p["uid"]: p for p in floor["points"]}
    ends = []
    for c in floor.get("plan_columns") or []:
        if c.get("section") in skip_sections or str(c["uid"]) in skip_uids:
            continue
        ends.append({"what": f"column {text(c['uid'] if c.get('label') is None else c['label'])}", "x": c["x"], "y": c["y"],
                     "joint": at.get(c.get("pt_i_uid")) or at.get(c.get("pt_j_uid")), "wall": False, "key": ("c", str(c["uid"]))})
    for g in floor.get("plan_segments") or []:
        if g["kind"] != "WALL":
            continue
        name = text(g["uid"] if g.get("label") is None else g["label"])
        for k in (1, 2):
            ends.append({"what": f"wall {name} end {k}", "x": g[f"x{k}"], "y": g[f"y{k}"], "joint": None, "wall": True, "key": None})
    return ends


def _fix2(v):
    """+v.toFixed(2) as JavaScript prints it."""
    return num(float(Decimal(float(v)).quantize(Decimal("0.01"), ROUND_HALF_UP))) or 0


def problems(floor, run, newer=None) -> list:
    """[(text, [x, y] or None, key or None)]: what the JS refuses a run for. key = ("f", element) / ("c", column uid)."""
    out = []

    def add(message, p=None, key=None):
        out.append((message, None if p is None else [p[0], p[1]], key))

    def at(x, y):
        return f"({_fix2(x)}, {_fix2(y)})"
    if newer:
        add(f"The mesh was made on an older version of {floor['story_label']}: {newer} was uploaded after it. Run the mesh on the new upload.")
    nodes, elements = _shapes(floor, run)
    openings = floor.get("openings") or []
    points = {p["uid"]: p for p in floor["points"]}
    parents = {e["element"].get("parent_uid") for e in elements}
    slabs = [{"uid": s["uid"], "pts": [points[u] for u in s["vertices"] if u in points]} for s in floor["shells"]]
    replaced = [s for s in slabs if s["uid"] in parents]
    kept = [s for s in slabs if s["uid"] not in parents]
    slab_uids = {s["uid"] for s in slabs}

    for e in elements:
        name, pts, element = e["name"], e["pts"], e["element"]
        key = ("f", element["local_uid"])
        centre = (sum(p["x"] for p in pts) / len(pts), sum(p["y"] for p in pts) / len(pts)) if pts else None
        # a bow-tie with equal halves also sums to zero area: name it what it is
        tie = len(pts) > 3 and _bow_tie(pts)
        if tie or len(pts) < 3 or abs(shoelace_area(pts)) < MIN_AREA:
            add(f"Element {name} {'is a bow-tie: two of its sides cross' if tie else 'has no area'}.", centre, key)
            continue
        if not element.get("section"):
            add(f"Element {name} has no slab section: its parent slab has no section assignment.", centre)
        if element.get("parent_uid") not in slab_uids:
            add(f"Element {name} has no parent slab on this level.", centre)
        for l in e["loads"]:
            if not _load_dir(l["direction"]):
                add(f"Slab {element.get('parent_uid')}: load {l['pattern']} acts in \"{l['direction']}\"; only Gravity and Z can be written.", centre)
        area = abs(shoelace_area(pts))
        flat = [[p["x"], p["y"]] for p in pts]
        for o in openings:
            if area_on_slab(flat, [o["vertices"]]) > max(OVER_AREA, OVER_SHARE * area):
                add(f"Element {name} lies over opening {o['uid']}.", centre)
        if not on_any_slab(*centre, [s["pts"] for s in slabs]):
            add(f"Element {name} at {at(*centre)} lies over a hole or off the slab.", centre)
        for s in kept:
            if area_on_slab(flat, [[[p["x"], p["y"]] for p in s["pts"]]]) > max(OVER_AREA, OVER_SHARE * area):
                add(f"Element {name} lies over slab {s['uid']}, which no element replaces: the copy would hold two slabs there.", centre)

    # two nodes at one place, among the nodes the file would write
    used = [nodes[u] for u in dict.fromkeys(u for e in elements for u in e["ids"])]
    order = sorted(used, key=lambda u: u[0]["x"])
    for i, (a, _, _) in enumerate(order):
        for b, _, _ in order[i + 1:]:
            if b["x"] - a["x"] > MATCH_TOL:
                break
            if abs(b["y"] - a["y"]) <= MATCH_TOL:
                add(f"Two nodes at one place {at(a['x'], a['y'])}: mesh nodes {a['local_uid']} and {b['local_uid']}.", (a["x"], a["y"]))
    joints = set()
    for n, name, joint in used:
        if not joint:
            continue
        if name in joints:
            add(f"Two nodes reuse joint {name}.", (n["x"], n["y"]))
        joints.add(name)

    # every column on a replaced slab needs a node; every wall end a node or an element side
    node_at = joint_finder({"story_elev_z": 0, "points": [{"uid": name, "x": n["x"], "y": n["y"], "z": 0} for n, name, _ in used]})
    reused = {name for _, name, joint in used if joint}
    under = [s["pts"] for s in replaced]
    for f in _feature_ends(floor, run):
        x, y = f["x"], f["y"]
        if not on_any_slab(x, y, under) or _inside_opening(x, y, openings):
            continue
        here = node_at(x, y)
        if not here and f["wall"] and any(_segment_dist(x, y, a["x"], a["y"], b["x"], b["y"]) <= MATCH_TOL
                                          for e in elements for a, b in zip(e["pts"], e["pts"][1:] + e["pts"][:1])):
            continue
        if not here:
            add(f"The {f['what']} at {at(x, y)} has no mesh node: it would not connect to the slab.", (x, y), f["key"])
        elif f["joint"] and f["joint"]["uid"] not in reused:
            add(f"The {f['what']} at {at(x, y)}: its joint {f['joint']['uid']} is at another elevation than the story, so the mesh node would not connect to it.", (x, y))
    return out


def check_etabs_model(floor, run, newer=None) -> list:
    """Why the JS would not export this run; newer = file name of a later upload of this level."""
    return list(dict.fromkeys(m for m, _, _ in problems(floor, run, newer)))


def build_etabs_model(floor, run) -> dict:
    nodes, elements = _shapes(floor, run)
    elements = [e for e in elements if e["written"]]
    z, story = floor["story_elev_z"], floor["story_label"]
    out_nodes, id_of = [], {}
    for u in dict.fromkeys(u for e in elements for u in e["ids"]):
        node, _, joint = nodes[u]
        i = id_of[u] = f"FM{run['id']}-P{u}"
        out_nodes.append({"id": i, "x": joint["x"], "y": joint["y"], "z": joint["z"], "existing": joint["uid"]} if joint
                         else {"id": i, "x": node["x"], "y": node["y"], "z": z})
    areas, loads = [], []
    for e in elements:
        areas.append({"id": e["name"], "nodes": [id_of[u] for u in e["ids"]], "section": e["element"].get("section"), "opening": False,
                      "diaphragm": e["diaphragm"] or "", "story": story, "replaces": e["element"].get("parent_uid")})
        loads += [{"area": e["name"], "pattern": l["pattern"], "dir": _load_dir(l["direction"]), "v": l["load_ksi"]} for l in e["loads"] if _load_dir(l["direction"])]
    sections = {s["section"]: s for s in floor.get("slab_props") or []}
    return {
        "format": "csi-model/1", "target": "etabs", "units": "kip_in_F",
        "source": {"tool": "floor-mesh-tool", "version": run.get("engine_version"), "project": floor.get("source_filename") or "",
                   "modelHash": floor.get("source_sha256") or ""},
        "activeDOF": [1, 1, 1, 1, 1, 1], "materials": [], "frameSections": [],
        "areaSections": [{"name": name, "material": (sections.get(name) or {}).get("material") or "", "kind": "existing",
                          "t": (sections.get(name) or {}).get("thickness_in")} for name in dict.fromkeys(e["element"].get("section") for e in elements)],
        "nodes": out_nodes, "frames": [], "areas": areas, "patterns": [], "loads": {"node": [], "frame": [], "area": loads},
        "combos": [], "run": False, "want": [],
    }
