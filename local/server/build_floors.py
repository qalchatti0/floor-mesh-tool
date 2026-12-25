"""build_floors.py - ETABS tables -> one floor JSON per story. Port of backend/src/parser/buildFloors.js.

The plan reduction: floor object -> polygon, column -> 1 plan point, wall / beam -> 2 plan points. Z is carried only.
Every object that cannot be reduced goes into `rejections` with a named reason; every one that looks wrong into
`validation_warnings`. Nothing is dropped silently. Pure: tables in, plain objects out.
"""
from __future__ import annotations

import math

from jsnum import jsround, num, text

PARSE_ENGINE_VERSION = "accdb-2.0"
SCHEMA_VERSION = "2.0"
AXIS_TOL = 0.01          # in: walls and beams this close to the X or Y axis are snapped onto it
ON_SLAB_TOL = 1.0        # in: a column or wall this close to a slab edge is still on the slab
AREA_WARN_REL = 0.01


def _uid(row) -> str:
    v = row.get("Unique Name")
    if v is None:
        v = row.get("UniqueName")
    return "" if v is None else text(v)


def _round6(v):
    return jsround(v * 1e6) / 1e6


def shoelace_area(pts) -> float:
    a = 0.0
    n = len(pts)
    for i in range(n):
        p, q = pts[i], pts[(i + 1) % n]
        a += p["x"] * q["y"] - q["x"] * p["y"]
    return a / 2


def _perimeter(pts) -> float:
    n = len(pts)
    return sum(math.hypot(pts[(i + 1) % n]["x"] - pts[i]["x"], pts[(i + 1) % n]["y"] - pts[i]["y"]) for i in range(n))


def _dist_to_segment(px, py, ax, ay, bx, by) -> float:
    dx, dy = bx - ax, by - ay
    len2 = dx * dx + dy * dy
    t = 0 if len2 == 0 else ((px - ax) * dx + (py - ay) * dy) / len2
    t = max(0, min(1, t))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _point_in_polygon(x, y, pts) -> bool:
    inside = False
    j = len(pts) - 1
    for i in range(len(pts)):
        a, b = pts[i], pts[j]
        if (a["y"] > y) != (b["y"] > y):
            if x < ((b["x"] - a["x"]) * (y - a["y"])) / (b["y"] - a["y"]) + a["x"]:
                inside = not inside
        j = i
    return inside


def on_any_slab(x, y, polygons) -> bool:
    """Boundary-tolerant: is this plan point on any slab of the story."""
    for pts in polygons:
        if _point_in_polygon(x, y, pts):
            return True
        for i in range(len(pts)):
            a, b = pts[i], pts[(i + 1) % len(pts)]
            if _dist_to_segment(x, y, a["x"], a["y"], b["x"], b["y"]) <= ON_SLAB_TOL:
                return True
    return False


def collect_floor_objects(rows) -> dict:
    """The multi-row floor table -> one record per floor object (first row: story, label, area; then 4 corners a row)."""
    out = {}
    for r in sorted(rows, key=lambda r: (_uid(r), float(r.get("Order") or 0))):
        uid = _uid(r)
        rec = out.get(uid)
        if rec is None:
            rec = out[uid] = {"uid": uid, "story": None, "label": None, "vertexUids": [], "area": None, "perimeter": None}
        if r.get("Story"):
            rec["story"] = text(r["Story"])
            rec["label"] = text(r["FloorBay"]) if r.get("FloorBay") is not None else None
            rec["area"] = num(float(r["Area"])) if r.get("Area") is not None else None
            rec["perimeter"] = num(float(r["Perimeter"])) if r.get("Perimeter") is not None else None
        for k in ("UniquePt1", "UniquePt2", "UniquePt3", "UniquePt4"):
            if r.get(k) is not None and r.get(k) != "":
                rec["vertexUids"].append(text(r[k]))
    return out


def _by_story(rows) -> dict:
    m = {}
    for r in rows or []:
        m.setdefault(text(r.get("Story")), []).append(r)
    return m


def build_floors(tables, meta=None, stories=None, all_columns=False) -> dict:
    """-> {"stories": [floor JSON], "fileErrors": [..]}. all_columns keeps the columns with no slab of THIS file under them."""
    meta = meta or {}
    errors = []
    for t in ("Point Object Connectivity", "Floor Object Connectivity"):
        if not tables.get(t):
            errors.append(f'table "{t}" is missing or empty - re-export from ETABS with this table ticked')
    if errors:
        return {"stories": [], "fileErrors": errors}

    points_by_story, point_story = {}, {}
    for r in tables["Point Object Connectivity"]:
        story, uid = text(r.get("Story")), _uid(r)
        points_by_story.setdefault(story, {})[uid] = {
            "uid": uid, "label": text(r["PointBay"]) if r.get("PointBay") is not None else None,
            "x": num(float(r.get("X") or 0)), "y": num(float(r.get("Y") or 0)), "z": num(float(r.get("Z") or 0)),
        }
        point_story[uid] = story

    section_by_area = {_uid(r): {"section": text(r.get("Section Property")), "type": text(r.get("Property Type"))}
                       for r in tables.get("Area Assignments - Section Properties") or []}
    diaphragm_by_area = {_uid(r): text(r["Diaphragm"]) for r in tables.get("Area Assignments - Summary") or [] if r.get("Diaphragm")}
    loads_by_area = {}
    for r in tables.get("Area Load Assignments - Uniform") or []:
        uid = _uid(r)
        loads_by_area.setdefault(uid, []).append({
            "shell_uid": uid, "pattern": text(r.get("Load Pattern")), "direction": text(r.get("Direction")),
            "load_ksi": num(float(r.get("Load") or 0))})
    frame_section = {_uid(r): text(r.get("Section Property")) for r in tables.get("Frame Assignments - Section Properties") or []}
    slab_props = [{"section": text(r.get("Name")), "thickness_in": num(float(r.get("Slab Thickness") or 0)),
                   "material": text(r.get("Material")),
                   "modeling_type": text(r["Modeling Type"]) if r.get("Modeling Type") is not None else None}
                  for r in tables.get("Slab Property Definitions") or []]

    floor_objects = collect_floor_objects(tables["Floor Object Connectivity"])

    # area objects assigned as openings that the export gives no geometry for, counted per story
    with_shape = set(floor_objects) | {_uid(r) for r in tables.get("Wall Object Connectivity") or []}
    unshaped = {}
    for r in tables.get("Area Assignments - Section Properties") or []:
        if text(r.get("Property Type")) != "Opening" or _uid(r) in with_shape:
            continue
        unshaped.setdefault(text(r.get("Story")), set()).add(_uid(r))

    walls = _by_story(tables.get("Wall Object Connectivity"))
    cols = _by_story(tables.get("Column Object Connectivity"))
    beams = _by_story(tables.get("Beam Object Connectivity"))
    floors = {}
    for f in floor_objects.values():
        if f["story"]:
            floors.setdefault(f["story"], []).append(f)

    order = [text(r.get("Name")) for r in tables.get("Story Definitions") or []]
    names = sorted(floors, key=lambda s: order.index(s) if s in order else -1)
    if stories:
        names = [s for s in names if s in stories]

    out = []
    for story in names:
        out.append(_one_story(story, points_by_story.get(story, {}), floors.get(story, []), walls.get(story, []),
                              cols.get(story, []), beams.get(story, []), section_by_area, diaphragm_by_area, loads_by_area,
                              slab_props, point_story, frame_section, meta, all_columns, len(unshaped.get(story, ()))))
    return {"stories": out, "fileErrors": []}


def _one_story(story, pts, floor_objs, walls, cols, beams, section_by_area, diaphragm_by_area, loads_by_area, slab_props,
               point_story, frame_section, meta, all_columns, unshaped_openings) -> dict:
    rejections, warnings = [], []
    used = {}                                   # an ordered set of point uids

    shells, polygons = [], []
    for f in floor_objs:
        assign = section_by_area.get(f["uid"])
        if assign and assign["type"] != "Slab":
            rejections.append({"kind": "SHELL", "uid": f["uid"], "reason": f"property type {assign['type']} - not a slab, not meshed"})
            continue
        missing = [u for u in f["vertexUids"] if u not in pts]
        if missing:
            elsewhere = [u for u in missing if u in point_story]
            reason = (f"{len(missing)} vertex point(s) belong to another story - a sloped slab (ramp?), out of plan-view scope"
                      if len(elsewhere) == len(missing) else f"{len(missing)} vertex point(s) not found in the point table")
            rejections.append({"kind": "SHELL", "uid": f["uid"], "reason": reason})
            continue
        uids = []
        for u in f["vertexUids"]:
            if not uids or uids[-1] != u:
                uids.append(u)
        if len(uids) > 1 and uids[0] == uids[-1]:
            uids.pop()
        if len(uids) < 3:
            rejections.append({"kind": "SHELL", "uid": f["uid"], "reason": f"only {len(uids)} distinct vertices - not a polygon"})
            continue
        poly = [pts[u] for u in uids]
        computed = abs(shoelace_area(poly))
        if computed <= 0:
            rejections.append({"kind": "SHELL", "uid": f["uid"], "reason": "zero enclosed area"})
            continue
        area = f["area"]
        if area and abs(computed - area) / area > AREA_WARN_REL:
            pct = f"{abs(computed - area) / area * 100:.1f}"
            warnings.append({"kind": "SHELL", "uid": f["uid"],
                             "reason": f"reported area {area:.1f} in2 but its vertices enclose {computed:.1f} in2 - {pct}% apart"})
        for u in uids:
            used[u] = True
        polygons.append(poly)
        shells.append({"uid": f["uid"], "label": f["label"], "vertices": uids,
                       "section": assign["section"] if assign else None,
                       "diaphragm": diaphragm_by_area.get(f["uid"]) or None,
                       "area": area, "computed_area": num(_round6(computed)),
                       "perimeter": f["perimeter"] if f["perimeter"] is not None else num(_round6(_perimeter(poly)))})
        if not assign:
            warnings.append({"kind": "SHELL", "uid": f["uid"], "reason": "no section assignment found - export the Area Assignments table"})

    plan_columns = []
    for r in cols:
        uid = _uid(r)
        i, j = text(r.get("UniquePtI")), text(r.get("UniquePtJ"))
        here = [u for u in (i, j) if u in pts]
        if len(here) != 1:
            rejections.append({"kind": "COLUMN", "uid": uid, "reason": "neither end joint is at this story" if not here
                               else "both end joints at this story - sloped or zero-height column, out of scope"})
            continue
        p = pts[here[0]]
        if not all_columns and not on_any_slab(p["x"], p["y"], polygons):
            rejections.append({"kind": "COLUMN", "uid": uid, "reason": "no slab under this column at this story (another tower?) - not a mesh constraint"})
            continue
        used[here[0]] = True
        plan_columns.append({"uid": uid, "label": text(r["ColumnBay"]) if r.get("ColumnBay") is not None else None,
                             "section": frame_section.get(uid) or None, "x": p["x"], "y": p["y"], "pt_i_uid": i, "pt_j_uid": j})

    segments = []

    def add(kind, uid, label, a, b, pt_uids):
        dx, dy = abs(a["x"] - b["x"]), abs(a["y"] - b["y"])
        if dx < 1e-9 and dy < 1e-9:
            rejections.append({"kind": kind, "uid": uid, "reason": "both plan points coincide - sloped or zero-length, out of scope"})
            return
        off = min(dx, dy)
        if off > AXIS_TOL:
            rejections.append({"kind": kind, "uid": uid, "reason": f"skewed - off axis by {off:.4f} in, out of MVP scope"})
            return
        x1, y1, x2, y2 = a["x"], a["y"], b["x"], b["y"]
        if dx <= dy:
            x2 = x1
        else:
            y2 = y1
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        if not (on_any_slab(x1, y1, polygons) or on_any_slab(x2, y2, polygons) or on_any_slab(mx, my, polygons)):
            rejections.append({"kind": kind, "uid": uid, "reason": "no slab along this segment at this story - not a mesh constraint"})
            return
        segments.append({"uid": uid, "kind": kind, "label": label, "x1": x1, "y1": y1, "x2": x2, "y2": y2, "pt_uids": pt_uids})

    for r in walls:
        uid = _uid(r)
        corners = [text(r.get(k)) for k in ("UniquePt1", "UniquePt2", "UniquePt3", "UniquePt4")]
        here = [u for u in corners if u in pts]
        if len(here) != 2:
            rejections.append({"kind": "WALL", "uid": uid, "reason": f"{len(here)} of 4 corners at this story (expected 2)"})
            continue
        for u in here:
            used[u] = True
        add("WALL", uid, text(r["WallBay"]) if r.get("WallBay") is not None else None, pts[here[0]], pts[here[1]], corners)
    for r in beams:
        uid = _uid(r)
        i, j = text(r.get("UniquePtI")), text(r.get("UniquePtJ"))
        if i not in pts or j not in pts:
            rejections.append({"kind": "BEAM", "uid": uid, "reason": "an end joint is not at this story"})
            continue
        used[i] = used[j] = True
        add("BEAM", uid, text(r["BeamBay"]) if r.get("BeamBay") is not None else None, pts[i], pts[j], [i, j])

    def key(p):
        try:
            return float(p["uid"])
        except ValueError:
            return math.inf
    points = sorted((pts[u] for u in used), key=key)
    bbox = None
    for poly in polygons:
        for p in poly:
            if bbox is None:
                bbox = {"x_min": p["x"], "x_max": p["x"], "y_min": p["y"], "y_max": p["y"]}
            bbox["x_min"] = min(bbox["x_min"], p["x"])
            bbox["x_max"] = max(bbox["x_max"], p["x"])
            bbox["y_min"] = min(bbox["y_min"], p["y"])
            bbox["y_max"] = max(bbox["y_max"], p["y"])
    zc = {}
    for p in pts.values():
        zc[p["z"]] = zc.get(p["z"], 0) + 1
    elev, best = 0, -1
    for z, n in zc.items():
        if n > best:
            best, elev = n, z

    used_sections = {s["section"] for s in shells}
    return {
        "schema_version": SCHEMA_VERSION,
        "source_filename": meta.get("source_filename") or None,
        "source_sha256": meta.get("source_sha256") or None,
        "parse_engine_version": PARSE_ENGINE_VERSION,
        "story_label": story,
        "story_elev_z": elev,
        "st_col": None,
        "bbox": bbox,
        "points": points,
        "shells": shells,
        "shell_loads": [l for s in shells for l in loads_by_area.get(s["uid"], [])],
        "slab_props": [p for p in slab_props if p["section"] in used_sections],
        "plan_columns": plan_columns,
        "plan_segments": segments,
        "p3d_groups": [],
        "unshaped_openings": unshaped_openings,
        "rejections": rejections,
        "validation_warnings": warnings,
    }
