"""service.py - everything the tool does with a project. Port of the web app's controllers (backend/src/controllers)
without accounts or a database. No HTTP here."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import threading
import time
import uuid
from shapely.geometry import LineString, Point, Polygon

import accdb
import build_floors as bf
import column_list as cl
import engine_bridge as eng
import etabs_text as et
import etabs_model
import export_etabs
import opening_list as ol
from app.slab import REACH                  # engine_bridge above put mesh-service on the path
from project import Project, Refused, recovery_info

lock = threading.RLock()               # project files are written by one thread at a time

SUSPECT = re.compile(r"driftrecorder|dummy", re.I)
DEFAULTS = {"auto_tune": True, "column_source": None, "target_size": 400, "snap_tol": 150, "wall_snap_tol": 40,
            "opening_growth": 0, "opening_snap": 0, "mesh_core_slab": True, "edge_max_side": 565, "min_strip": 200,
            "exclude_slab_sections": [], "mesh_dummy_sections": [], "slab_edge_tol": 12, "wall_stops": True, "column_choices": {},
            "job": "", "title": "", "export_dir": ""}
ON_SLAB = 1.0                        # in: a column this close to a slab outline stands on it (the engine's edge tolerance)
LIMITS = {"opening_growth": (0, 20, "percent"), "opening_snap": (0, 60, "inches"), "edge_max_side": (300, 1000, "inches"),
          "min_strip": (50, 400, "inches"), "slab_edge_tol": (0, 120, "inches")}


def _number(k, v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        raise Refused(f"{k} must be a number") from None
    if not math.isfinite(v):
        raise Refused(f"{k} must be a number")
    if k in LIMITS:
        lo, hi, unit = LIMITS[k]
        if not lo <= v <= hi:
            raise Refused(f"{k} must be a number from {lo} to {hi} ({unit})")
    return int(v) if v.is_integer() else v


# ---- settings -----------------------------------------------------------------------------------------------------
def is_dummy_slab(section) -> bool:
    return "dummy" in str(section or "").lower()


def slabs_left_out(s: dict, floor: dict) -> list:
    """The slab types of this level that are not meshed: the ones unticked, and every Dummy type that was not ticked in."""
    dummy = {str(x["section"]) for x in floor["shells"] if is_dummy_slab(x.get("section"))} - set(s["mesh_dummy_sections"])
    return sorted(set(s["exclude_slab_sections"]) | dummy)


def settings(p: Project) -> dict:
    return {**DEFAULTS, **p.meta().get("settings", {})}


def set_settings(p: Project, changes: dict) -> dict:
    with lock:
        meta = p.meta()
        s = dict(meta.get("settings", {}))
        for k, v in changes.items():
            if k not in DEFAULTS:
                raise Refused(f"unknown setting: {k}")
            if k in ("auto_tune", "mesh_core_slab", "wall_stops"):
                if not isinstance(v, bool):
                    raise Refused(f"{k} must be true or false")
            elif k == "column_source":
                if v not in (None, "GRAVITY", "P3D"):
                    raise Refused("column_source must be GRAVITY or P3D")
            elif k in ("exclude_slab_sections", "mesh_dummy_sections"):
                if not isinstance(v, list):
                    raise Refused(f"{k} must be a list")
                v = sorted({str(x) for x in v})
            elif k == "column_choices":
                if not isinstance(v, dict) or not all(isinstance(x, bool) for x in v.values()):
                    raise Refused(f"{k} must be a map of column to true / false")
                v = {**s.get("column_choices", {}), **v}
            elif k in ("job", "title", "export_dir"):
                v = str(v or "").strip()
            else:
                v = _number(k, v)
            s[k] = v
        meta["settings"] = s
        p.save(meta)
        return settings(p)


# ---- loading files ------------------------------------------------------------------------------------------------
def _read_file(path: str) -> bytes:
    if not path or not os.path.isfile(path):
        raise Refused(f"file not found: {path}")
    with open(path, "rb") as f:
        return f.read()


def _tables(data: bytes):
    try:
        return accdb.read_access_tables(data)
    except accdb.BadFile as e:
        raise Refused(str(e)) from None


def load_model(p: Project, path: str, stories=None) -> dict:
    """Upload the Gravity model export: one level per story. All stories or none."""
    data = _read_file(path)
    sha, name = hashlib.sha256(data).hexdigest(), os.path.basename(path)
    got = bf.build_floors(_tables(data), {"source_filename": name, "source_sha256": sha}, stories=stories)
    if got["fileErrors"]:
        raise Refused("the file is not a usable ETABS export: " + "; ".join(got["fileErrors"]), extra={"details": got["fileErrors"]})
    if not got["stories"]:
        raise Refused("no stories with floor objects were found in this file")
    return add_floors(p, got["stories"])


def add_floors(p: Project, floors: list) -> dict:
    with lock:
        have = {(f["source_sha256"], f["story_label"]) for f in map(p.floor, p.floor_ids()) if f.get("source_sha256")}
        dup = [f["story_label"] for f in floors if (f.get("source_sha256"), f["story_label"]) in have]
        if dup:
            raise Refused(f"this file is already loaded in the project ({', '.join(dup)})", 409)
        ids = [p.add_floor(f) for f in floors]
    return {"floors": [{"id": i, "story_label": f["story_label"], "shells": len(f["shells"]), "columns": len(f["plan_columns"]),
                        "segments": len(f["plan_segments"]), "rejections": len(f["rejections"]), "warnings": len(f["validation_warnings"])}
                       for i, f in zip(ids, floors)]}


def load_openings(p: Project, path: str) -> dict:
    """The ETABS text model as the source of the slab openings: only those are kept, per story."""
    if not re.search(r"\.(\$et|e2k)$", path or "", re.I):
        raise Refused("the openings come from the ETABS text model: a .$et or .e2k file")
    data = _read_file(path)
    got = et.parse_etabs_text(data.decode("utf-8", errors="replace"))
    if got["fileErrors"]:
        raise Refused("the file is not a usable ETABS text model: " + "; ".join(got["fileErrors"]), extra={"details": got["fileErrors"]})
    if not any(e["openings"] for e in got["stories"].values()):
        raise Refused("no slab opening with a shape was found in this file")
    with lock:
        p.add_list("openings", os.path.basename(path), hashlib.sha256(data).hexdigest(), got["stories"])
    return {"opening_list": opening_info(p)}


def load_columns(p: Project, path: str) -> dict:
    """The P3D model export as the source of the column list: only its columns are kept, per story."""
    data = _read_file(path)
    got = bf.build_floors(_tables(data), {"source_filename": os.path.basename(path)}, all_columns=True)
    if got["fileErrors"]:
        raise Refused("the file is not a usable ETABS export: " + "; ".join(got["fileErrors"]), extra={"details": got["fileErrors"]})
    by = {f["story_label"]: e for f in got["stories"] if (e := cl.list_entry(f))["columns"]}
    if not by:
        raise Refused("no level with columns was found in this file")
    with lock:
        p.add_list("columns", os.path.basename(path), hashlib.sha256(data).hexdigest(), by)
    return {"column_list": column_info(p)}


def column_info(p: Project):
    lst = p.list_of("columns")
    return lst and {"id": lst["id"], "source_filename": lst["source_filename"], "uploaded_at": lst["uploaded_at"], "levels": len(lst["stories"])}


def opening_info(p: Project):
    return ol.list_info(p.list_of("openings"), [p.floor(i)["story_label"] for i in p.floor_ids()])


# ---- the project and one level --------------------------------------------------------------------------------------
def rename(p: Project, name: str):
    with lock:
        m = p.meta()
        m["name"] = str(name or "").strip() or m["name"]
        p.save(m)


def project_view(p: Project) -> dict:
    floors = []
    for i in p.floor_ids():
        f = p.floor(i)
        floors.append({"id": i, "story_label": f["story_label"], "story_elev_z": f["story_elev_z"], "source_filename": f["source_filename"],
                       "shells": len(f["shells"]), "columns": len(f["plan_columns"]), "runs": len(p.run_ids(i))})
    return {"folder": p.folder, "name": p.meta()["name"], "settings": settings(p), "floors": floors,
            "column_list": column_info(p), "opening_list": opening_info(p),
            "engine": {"version": eng.ENGINE_VERSION, "edge_tol_param": eng.edge_tol_name()}}


def _floor_lists(p: Project, floor: dict):
    clist = p.list_of("columns")
    column_list = None
    if clist:
        entry = clist["stories"].get(floor["story_label"])
        column_list = {"id": clist["id"], "source_filename": clist["source_filename"], "uploaded_at": clist["uploaded_at"], "has_story": bool(entry)}
        if entry:
            column_list.update(cl.entry_for_floor(entry, floor))
            column_list["compare"] = cl.compare_columns(floor["plan_columns"], column_list["columns"])
    olist = p.list_of("openings")
    opening_list = None
    if olist:
        entry = olist["stories"].get(floor["story_label"])
        opening_list = {"id": olist["id"], "source_filename": olist["source_filename"], "uploaded_at": olist["uploaded_at"], "has_story": bool(entry),
                        **(ol.entry_for_floor(entry, floor) if entry else {"openings": [], "not_used": []})}
    return column_list, opening_list


def floor_view(p: Project, floor_id) -> dict:
    floor = p.floor(floor_id)
    column_list, opening_list = _floor_lists(p, floor)
    return {"floor": floor, "column_list": column_list, "opening_list": opening_list,
            "runs": list_runs(p, floor_id), "map_sources": map_sources(p, floor_id)}


def thicknesses(p: Project) -> list:
    """Every slab thickness of the project, thinnest first: the same thickness has the same colour on every floor."""
    key = (p.folder, tuple(p.floor_ids()))
    if key not in _thick:
        out = set()
        for i in p.floor_ids():
            f = p.floor(i)
            used = {s.get("section") for s in f["shells"]}
            out |= {s["thickness_in"] for s in f.get("slab_props", []) if s["section"] in used and s["thickness_in"] is not None}
        _thick.clear()
        _thick[key] = sorted(out)
    return _thick[key]


_thick: dict = {}


def _psf(ksi) -> str:
    return f"{round(float(ksi) * 144000, 1):.1f}".removesuffix(".0")


def load_names(floor: dict) -> dict:
    """{shell uid: its loads in words, "SDL 35 + LL 100 psf"}; the live load stands last."""
    by: dict = {}
    for q in floor.get("shell_loads", []):
        by.setdefault(str(q["shell_uid"]), []).append(q)
    out = {}
    for s in floor["shells"]:
        got = sorted(by.get(str(s["uid"]), []), key=lambda q: ("live" in q["pattern"].lower() or q["pattern"].upper() == "LL", q["pattern"], str(q["direction"])))
        words = [f"{q['pattern']} {_psf(q['load_ksi'])}" + ("" if str(q["direction"]).lower() in ("", "gravity") else f" {q['direction']}") for q in got]
        out[str(s["uid"])] = " + ".join(words) + " psf" if words else "No load"
    return out


def project_loads(p: Project) -> dict:
    """{"sets": every load set of the project in one fixed order (lightest first), "usual": the one most of the slab area has}.
    The same set has the same hatch on every floor; the usual one has none."""
    key = (p.folder, tuple(p.floor_ids()))
    if key not in _loads:
        area: dict = {}
        for i in p.floor_ids():
            f = p.floor(i)
            pts = {q["uid"]: (float(q["x"]), float(q["y"])) for q in f["points"]}
            names = load_names(f)
            for s in f["shells"]:
                xy = [pts[u] for u in (s.get("vertices") or s.get("corners") or []) if u in pts]
                a = abs(sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(xy, xy[1:] + xy[:1]))) / 2 if len(xy) > 2 else 0.0
                n = names[str(s["uid"])]
                area[n] = area.get(n, 0.0) + (0.0 if is_dummy_slab(s.get("section")) else a)
        order = sorted(area, key=lambda n: (sum(float(x) for x in re.findall(r" (\d+(?:\.\d+)?)(?= |$)", n)), n))
        _loads.clear()
        _loads[key] = {"sets": order, "usual": max(order, key=lambda n: area[n]) if order else None}
    return _loads[key]


_loads: dict = {}


def delete_floor(p: Project, floor_id):
    with lock:
        p.delete_floor(floor_id)


# ---- what a run is made with ----------------------------------------------------------------------------------------
def column_source(p: Project, floor: dict, wanted=None) -> str:
    """P3D when the project's column list has this level, unless the settings or the request say otherwise."""
    source = wanted or settings(p)["column_source"]
    if source is None:
        lst = p.list_of("columns")
        source = "P3D" if lst and lst["stories"].get(floor["story_label"]) else "GRAVITY"
    if source not in ("GRAVITY", "P3D"):
        raise Refused("column_source must be GRAVITY or P3D")
    return source


def choose_columns(p: Project, floor: dict, source: str):
    if source != "P3D":
        return floor, {"source": "GRAVITY", "count": len(floor["plan_columns"])}
    lst = p.list_of("columns")
    if not lst:
        raise Refused("no P3D model export is loaded in this project")
    entry = lst["stories"].get(floor["story_label"])
    if not entry:
        raise Refused(f"the P3D export {lst['source_filename']} has no columns on {floor['story_label']}")
    entry = cl.entry_for_floor(entry, floor)
    return cl.with_columns(floor, entry), {"source": "P3D", "list_id": lst["id"], "source_filename": lst["source_filename"], "count": len(entry["columns"])}


def suspects(floor_with_columns: dict, source: str, choices: dict) -> list:
    """Columns whose section or label says DriftRecorder or Dummy. remove = the user's answer, None = not asked yet."""
    out = []
    for c in floor_with_columns["plan_columns"]:
        if SUSPECT.search(str(c.get("section") or "")) or SUSPECT.search(str(c.get("label") or "")):
            # by column label, which ETABS keeps up the building: one answer covers the column line on every level
            key = f"{source}:{c.get('label') or c['uid']}:{c.get('section') or ''}"
            out.append({"key": key, "uid": c["uid"], "label": c.get("label"), "section": c.get("section"), "x": c["x"], "y": c["y"],
                        "remove": choices.get(key)})
    return out


def check_columns(p: Project, floor_id, source=None) -> dict:
    floor = p.floor(floor_id)
    source = column_source(p, floor, source)
    with_cols, record = choose_columns(p, floor, source)
    s = settings(p)
    gone = {str(c["uid"]) for c in on_left_out(with_cols, slabs_left_out(s, floor), deleted_now(p, floor_id)["slab"], s["slab_edge_tol"])[0]}
    found = [c for c in suspects(with_cols, source, s["column_choices"]) if str(c["uid"]) not in gone]
    return {"columns": {**record, "count": record["count"] - len(gone)}, "suspects": found}


def choose_openings(p: Project, floor: dict, uids, list_id=None):
    """uids None = the ones that start ticked."""
    lst = p.list_of("openings")
    entry = lst and lst["stories"].get(floor["story_label"])
    if uids is None:
        uids = [o["uid"] for o in ol.entry_for_floor(entry, floor)["openings"] if o["default_on"]] if entry else []
    if not isinstance(uids, list):
        raise Refused("openings must be a list of opening names")
    wanted = list(dict.fromkeys(str(u) for u in uids))
    if not wanted:
        return [], None
    if not lst:
        raise Refused("no ETABS text model is loaded in this project, so there is no opening to cut out")
    if list_id is not None and str(list_id) != str(lst["id"]):
        raise Refused("another ETABS text model was loaded meanwhile: check the ticked openings again", 409)
    offered = {o["uid"]: o for o in (ol.entry_for_floor(entry, floor)["openings"] if entry else [])}
    unknown = [u for u in wanted if u not in offered]
    if unknown:
        raise Refused(f"not an opening of {floor['story_label']} in {lst['source_filename']}: {', '.join(unknown)}")
    return [offered[u] for u in wanted], {"list_id": lst["id"], "source_filename": lst["source_filename"], "uids": wanted}


def openings_of_run(p: Project, floor: dict, run: dict) -> list:
    o = (run.get("params") or {}).get("openings")
    if not o or not o.get("uids"):
        return []
    lst = p.list_of("openings", o["list_id"])
    entry = lst and lst["stories"].get(floor["story_label"])
    by = {q["uid"]: q for q in (entry or {}).get("openings", [])}
    if not all(u in by for u in o["uids"]):
        raise Refused("the opening list of this run is gone", 409)
    return [by[u] for u in o["uids"]]


def floor_of_run(p: Project, floor_id, run: dict) -> dict:
    """The level with the columns and openings a stored run was made with."""
    stored = p.floor(floor_id)
    cut = (run.get("params") or {}).get("deleted") or {}
    floor = with_cut_openings(stored, openings_of_run(p, stored, run), cut)
    c = (run.get("params") or {}).get("columns")
    if not c or c.get("source") != "P3D":
        return without(floor, cut)
    lst = p.list_of("columns", c["list_id"])
    entry = lst and lst["stories"].get(floor["story_label"])
    if not entry:
        raise Refused("the P3D column list of this run is gone", 409)
    return without(cl.with_columns(floor, cl.entry_for_floor(entry, floor)), cut)


# ---- what the user deleted on a level (drawn.py keeps it) --------------------------------------------------------------
def deleted_now(p: Project, floor_id) -> dict:
    """{"col", "wall", "slab": uids, "holes": rings of deleted elements that stay openings}"""
    import drawn
    v = drawn.level(p, floor_id).view()
    return {**{k: list(v["out"].get(k) or []) for k in ("col", "wall", "slab")}, "holes": [h["ring"] for h in v["holes"] if h.get("on")]}


def without(floor: dict, cut: dict) -> dict:
    """The level without the columns and walls the user deleted; the stored level is not changed."""
    cols, walls = ({str(u) for u in cut.get(k) or []} for k in ("col", "wall"))
    if not cols and not walls:
        return floor
    return {**floor, "plan_columns": [c for c in floor["plan_columns"] if str(c["uid"]) not in cols],
            "plan_segments": [g for g in floor["plan_segments"] if g["kind"] != "WALL" or str(g["uid"]) not in walls]}


def with_cut_openings(floor: dict, openings: list, cut: dict) -> dict:
    """The openings of a run, with the deleted elements that stay open; elements side by side are one opening."""
    rings = [Polygon(r).buffer(0) for r in cut.get("holes") or []]
    if not rings:
        return ol.with_openings(floor, openings)
    from shapely.ops import unary_union
    u = unary_union(rings)
    hand = [{"uid": f"Deleted {i + 1}", "vertices": [[x, y] for x, y in list(g.exterior.coords)[:-1]]} for i, g in enumerate(getattr(u, "geoms", [u])) if g.area > 1]
    return ol.with_openings(floor, [*openings, *hand])


def _record_openings(params: dict, record, result: dict) -> dict:
    rest = {k: v for k, v in params.items() if k != "openings"}
    if not record:
        return rest
    o = result.get("openings") or {}
    return {**rest, "openings": {**record, "partly": o.get("partly") or [], "not_cut": o.get("not_cut") or []}}


def columns_on_dummy_only(floor: dict, left_out) -> list:
    """Columns that stand on a Dummy slab that is not meshed and on no meshed slab: they have no floor left to be a node of."""
    pts = {q["uid"]: (float(q["x"]), float(q["y"])) for q in floor["points"]}
    gone, kept = [], []
    for sh in floor["shells"]:
        xy = [pts[u] for u in (sh.get("vertices") or sh.get("corners") or []) if u in pts]
        if len(xy) < 3:
            continue
        if sh.get("section") not in left_out:
            kept.append(Polygon(xy).buffer(0))
        elif is_dummy_slab(sh.get("section")):
            gone.append(Polygon(xy).buffer(0))
    on = lambda polys, c: any(q.distance(Point(c["x"], c["y"])) <= ON_SLAB for q in polys)
    return [c for c in floor["plan_columns"] if on(gone, c) and not on(kept, c)]


def _reach(tol) -> tuple:
    """(column, wall): how far from the slab that stays the engine may still go out to one (app/slab.py)."""
    near = max(ON_SLAB, float(tol or 0.0))
    return (max(near, REACH) if tol else near), near


def _slab_shapes(floor: dict, sections, uids) -> tuple:
    """(the slab that stays, the slab that is left out), each one shape."""
    from shapely.ops import unary_union
    pts = {q["uid"]: (float(q["x"]), float(q["y"])) for q in floor["points"]}
    sections, uids, keep, gone = set(sections), {str(u) for u in uids}, [], []
    for sh in floor["shells"]:
        xy = [pts[u] for u in (sh.get("vertices") or sh.get("corners") or []) if u in pts]
        if len(xy) >= 3:
            (gone if sh.get("section") in sections or str(sh["uid"]) in uids else keep).append(Polygon(xy).buffer(0))
    return unary_union(keep), unary_union(gone)


def on_left_out(floor: dict, sections, uids, tol) -> tuple:
    """(columns, walls) that stand only on left-out slab: the run does not use them, so nothing asks about them or counts them."""
    stays, goes = _slab_shapes(floor, sections, uids)
    if goes.is_empty:
        return [], []
    col, wall = _reach(tol)
    off = lambda g, near: goes.distance(g) <= ON_SLAB and (stays.is_empty or stays.distance(g) > near)
    return ([c for c in floor["plan_columns"] if off(Point(c["x"], c["y"]), col)],
            [g for g in floor["plan_segments"] if g["kind"] == "WALL" and off(LineString([(g["x1"], g["y1"]), (g["x2"], g["y2"])]), wall)])


def left_out_report(floor: dict, params: dict, tol, result: dict, dummy: list) -> dict:
    """Names, for the run report: {"columns", "walls"} gone with the left-out slab, {"not_reached"} columns beside it that the edge did not go out to."""
    by = {str(c["uid"]): c for c in floor["plan_columns"]}
    seg = {str(g["uid"]): g for g in floor["plan_segments"]}
    stays, _ = _slab_shapes(floor, params.get("exclude_sections") or [], params.get("exclude_slab_uids") or [])
    out = {"columns": list(dummy), "walls": [], "not_reached": []}
    for w in result.get("validation_warnings") or []:
        if not str(w.get("reason", "")).startswith("stands on slab that is left out"):
            continue
        uid = str(w["uid"])
        if w["kind"] == "COLUMN":
            c = by.get(uid, {})
            near = bool(c) and not stays.is_empty and stays.distance(Point(c["x"], c["y"])) <= _reach(tol)[0]
            out["not_reached" if near else "columns"].append(str(c.get("label") or uid))
        else:
            out["walls"].append(str(seg.get(uid, {}).get("label") or uid))
    return out if any(out.values()) else {}


def _leave_out(params: dict, floor: dict) -> list:
    """Add the dummy-slab-only columns to the excluded ones; their labels, for the report."""
    gone = columns_on_dummy_only(floor, params["exclude_sections"])
    params["exclude_column_uids"] = sorted(set(params["exclude_column_uids"]) | {str(c["uid"]) for c in gone})
    return [str(c.get("label") or c["uid"]) for c in gone]


def _name_dummy_columns(result: dict, labels: list):
    """Never removed silently: the run says which columns it left out and why."""
    if labels:
        more = f" and {len(labels) - 12} more" if len(labels) > 12 else ""
        result["validation_warnings"] = [{"kind": "COLUMN", "uid": ", ".join(labels[:12]) + more,
                                          "reason": f"{len(labels)} column(s) stand only on a dummy slab that is not meshed: left out of the mesh"},
                                         *(result.get("validation_warnings") or [])]


def request_params(p: Project, req: dict, floor: dict):
    """(MeshParams as a dict, auto, extras recorded on the run). Settings, overridden by the request."""
    s = settings(p)
    get = lambda k: req[k] if k in req and req[k] not in (None, "") else s[k]
    values = {k: _number(k, get(k)) for k in ("target_size", "snap_tol", "wall_snap_tol", "opening_growth", "opening_snap", "edge_max_side", "min_strip")}
    values["mesh_core_slab"] = bool(get("mesh_core_slab"))
    values["wall_stops"] = bool(get("wall_stops"))
    values["exclude_sections"] = slabs_left_out(s, floor)
    name = eng.edge_tol_name()
    if name:
        values[name] = s["slab_edge_tol"]
    edits = req.get("line_edits") or []
    if not isinstance(edits, list):
        raise Refused("line_edits must be a list")
    for e in edits:
        if e.get("axis") not in ("X", "Y") or e.get("edit_type") not in ("ADD", "REMOVE"):
            raise Refused("each line edit needs axis X|Y, edit_type ADD|REMOVE and a numeric coordinate")
    values["line_edits"] = [{"axis": e["axis"], "edit_type": e["edit_type"], "coordinate": _number("coordinate", e.get("coordinate"))} for e in edits]
    return values, bool(get("auto_tune"))


def prepare(p: Project, floor_id, req: dict) -> dict:
    """Everything about a requested run that can be refused, checked before any work starts."""
    stored = p.floor(floor_id)
    values, auto = request_params(p, req, stored)
    parent = req.get("parent_run_id")
    if parent:
        if p.floor_of_run(parent) != int(floor_id):
            raise Refused("parent run belongs to another floor")
    openings, record = choose_openings(p, stored, req.get("openings"), req.get("opening_list_id"))
    source = column_source(p, stored, req.get("column_source"))
    floor, columns = choose_columns(p, stored, source)
    cut = deleted_now(p, floor_id)
    floor = without(floor, cut)
    tol = settings(p)["slab_edge_tol"]
    gone = {str(c["uid"]) for c in on_left_out(floor, values["exclude_sections"], cut["slab"], tol)[0]}
    columns = {**columns, "count": columns["count"] - len(gone)}
    found = [c for c in suspects(floor, source, settings(p)["column_choices"]) if str(c["uid"]) not in gone]
    open_ = [c for c in found if c["remove"] is None]
    if open_:
        raise Refused(f"{len(open_)} column(s) look like recorders or dummies: say which to remove before the run", 409, {"suspects": found})
    values["exclude_column_sections"] = []          # nothing is removed by its name alone: only what the user ticked
    values["exclude_column_uids"] = [c["uid"] for c in found if c["remove"]]
    values["exclude_slab_uids"] = cut["slab"]
    dummy = _leave_out(values, floor)
    return {"floor_id": int(floor_id), "columns_on_dummy": dummy, "floor": with_cut_openings(floor, openings, cut), "columns": columns, "openings": record,
            "params": eng.mesh_params(values), "auto": auto, "parent": int(parent) if parent else None,
            "extra": {**({"slab_edge_tol": tol} if eng.edge_tol_name() else {}), "wall_stops": values["wall_stops"], **({"deleted": cut} if any(cut.values()) else {})}}


def stored_run(floor: dict, result: dict, params: dict, auto: bool, parent, line_edits) -> dict:
    """The run as the database kept it (meshRunModel.insertRun)."""
    status = result.get("status") or "FAILED"
    thick = {s["section"]: s["thickness_in"] for s in floor.get("slab_props", [])}
    shell = {s["uid"] for s in floor["shells"]}
    ok = status == "SUCCEEDED"
    return {
        "parent_run_id": parent, "status": status, "rejection_reason": result.get("rejection_reason"), "auto_tuned": bool(auto),
        "engine_version": result.get("engine_version") or "unknown", "params": params, "metrics": result.get("metrics"),
        "tuning": result.get("tuning"), "validation_warnings": result.get("validation_warnings") or [], "line_edits": line_edits,
        "nodes": [{"local_uid": n["local_uid"], "x": n["x"], "y": n["y"], "is_original": bool(n.get("is_original"))} for n in result["nodes"]] if ok else [],
        "elements": [{"local_uid": e["local_uid"], "nodes": e["nodes"], "area": e.get("area"), "section": e.get("section"),
                      "thickness_in": thick.get(e.get("section")), "parent_uid": str(e["parent_uid"]) if str(e.get("parent_uid")) in shell else None}
                     for e in result["elements"]] if ok else [],
    }


# ---- runs in the background: one at a time -------------------------------------------------------------------------
jobs: dict[str, dict] = {}


def job_view(j: dict) -> dict:
    return {k: j.get(k) for k in ("id", "floor_id", "story_label", "auto_tune", "state", "last_seconds", "run_id", "error")} | {
        "elapsed_s": round((j.get("ended") or time.time()) - j["started"])}


def active_job():
    return next((j for j in jobs.values() if j["state"] == "RUNNING"), None)


def last_run_seconds(p: Project, floor_id, auto: bool):
    for rid in reversed(p.run_ids(floor_id)):
        r = p.run(rid, floor_id)
        if r.get("auto_tuned") == bool(auto) and r["status"] == "SUCCEEDED" and "run_seconds" in (r.get("params") or {}):
            return r["params"]["run_seconds"]
    return None


def mesh_and_store(p: Project, q: dict, job: dict | None = None):
    """Run the engine and store the run; None when it was cancelled (nothing is stored)."""
    t0 = time.time()
    result = eng.mesh(job["id"] if job else uuid.uuid4().hex, q["floor"], q["params"], q["auto"])
    with lock:
        if job:
            if job["state"] != "RUNNING" or result.get("status") == "CANCELLED":
                return None
            job["storing"] = True
        params = _record_openings({**(result.get("params") or q["params"]), **q["extra"], "columns": q["columns"],
                                   "run_seconds": round((time.time() - t0) * 10) / 10}, q["openings"], result)
        left = left_out_report(q["floor"], q["params"], settings(p)["slab_edge_tol"], result, q["columns_on_dummy"])
        if left:
            params["left_out"] = left
        _name_dummy_columns(result, q["columns_on_dummy"])
        run = stored_run(q["floor"], result, params, q["auto"], q["parent"], params.get("line_edits") or [])
        return p.add_run(q["floor_id"], run)


def start_job(p: Project, floor_id, req: dict) -> dict:
    with lock:
        busy = active_job()
        if busy:
            raise Refused(f"{busy['story_label']} is still being meshed. Wait for it or cancel it first.", 409)
        q = prepare(p, floor_id, req)
        job = {"id": uuid.uuid4().hex, "floor_id": q["floor_id"], "story_label": q["floor"]["story_label"], "auto_tune": q["auto"],
               "state": "RUNNING", "started": time.time(), "last_seconds": last_run_seconds(p, floor_id, q["auto"])}
        jobs[job["id"]] = job
        for k in list(jobs)[:-50]:
            jobs.pop(k)

    def work():
        try:
            rid = mesh_and_store(p, q, job)
            if job["state"] == "RUNNING":
                job.update(state="DONE" if rid else "CANCELLED", run_id=rid)
        except Refused as e:
            job.update(state="FAILED", error=str(e))
        except Exception as e:                                   # shown to the user; the trace goes to the window
            import traceback
            traceback.print_exc()
            job.update(state="FAILED", error=f"the run could not be stored: {e}")
        finally:
            job.setdefault("ended", time.time())
    threading.Thread(target=work, daemon=True).start()
    return job_view(job)


def job(job_id: str) -> dict:
    j = jobs.get(job_id)
    if not j:
        raise Refused("mesh job not found", 404)
    return job_view(j)


def cancel_job(job_id: str) -> dict:
    with lock:
        j = jobs.get(job_id)
        if not j:
            raise Refused("mesh job not found", 404)
        if j["state"] == "RUNNING" and not j.get("storing"):
            j.update(state="CANCELLED", ended=time.time())
            eng.cancel(j["id"])
    return job_view(j)


# ---- history, compare, copy, export ---------------------------------------------------------------------------------
def _summary(r: dict) -> dict:
    keep = ("id", "parent_run_id", "status", "rejection_reason", "auto_tuned", "engine_version", "created_at", "metrics", "params", "kind", "source_run_id")
    m = r.get("metrics") or {}
    return {**{k: r.get(k) for k in keep}, "element_count": m.get("element_count"), "area_error": m.get("area_error"),
            "warning_count": len(r.get("validation_warnings") or []), "edit_count": len(r.get("edits") or [])}


def list_runs(p: Project, floor_id) -> list:
    """Newest first."""
    return [_summary(p.run(i, floor_id)) for i in reversed(p.run_ids(floor_id))]


def full_run(p: Project, run_id) -> dict:
    """A stored run plus the P3D columns it was made with, what they leave out, and the openings it cut."""
    fid = p.floor_of_run(run_id)
    r = p.run(run_id, fid)
    if "steps" in r:                             # the page needs the mesh it stands on, not every step
        r["can_undo"], r["can_redo"] = r["at"] > 0, r["at"] < len(r["steps"]) - 1
        r.pop("steps")
    params = r.get("params") or {}
    if (params.get("columns") or {}).get("source") == "P3D":
        r["plan_columns"] = floor_of_run(p, fid, r)["plan_columns"]
        r["column_compare"] = cl.compare_columns(p.floor(fid)["plan_columns"], r["plan_columns"])
    return r


def delete_run(p: Project, run_id):
    with lock:
        p.delete_run(run_id)


def compare(p: Project, a, b) -> dict:
    fa, fb = p.floor_of_run(a), p.floor_of_run(b)
    if fa != fb:
        raise Refused("both runs must be on the same floor")
    return {"a": _summary(p.run(a, fa)), "b": _summary(p.run(b, fb))}


def map_sources(p: Project, floor_id) -> list:
    """For every OTHER level, its newest successful run."""
    out = []
    for fid in p.floor_ids():
        if fid == int(floor_id):
            continue
        for rid in reversed(p.run_ids(fid)):
            r = p.run(rid, fid)
            if r["status"] == "SUCCEEDED":
                out.append({"floor_id": fid, "story_label": p.floor(fid)["story_label"], "run_id": rid,
                            "element_count": len(r["elements"]), "created_at": r["created_at"]})
                break
    return out


def _matching_openings(p: Project, floor: dict, source_openings: list):
    lst = p.list_of("openings")
    entry = lst and lst["stories"].get(floor["story_label"])
    openings = ol.match_openings(source_openings, (entry or {}).get("openings", []))
    used = {o["uid"] for o in openings}
    solid = [o["uid"] for o in ol.entry_for_floor(entry, floor)["openings"] if o["uid"] not in used] if entry else []
    record = {"list_id": lst["id"], "source_filename": lst["source_filename"], "uids": [o["uid"] for o in openings]} if openings else None
    return openings, solid, record


def _map_pair(p: Project, floor_id, run_id):
    """The source run with its level, and the target level dressed the same way."""
    source_fid = p.floor_of_run(run_id)
    if source_fid == int(floor_id):
        raise Refused("pick another level to copy from")
    source = p.run(run_id, source_fid)
    floor_a = floor_of_run(p, source_fid, source)
    target = p.floor(floor_id)
    cols = ((source.get("params") or {}).get("columns") or {}).get("source")
    with_cols, columns = choose_columns(p, target, cols)
    cut = {"holes": ((source.get("params") or {}).get("deleted") or {}).get("holes") or []}          # holes are part of the mesh and go along
    openings, solid, record = _matching_openings(p, target, [o for o in floor_a.get("openings") or [] if not str(o["uid"]).startswith("Deleted ")])
    floor_b = with_cut_openings(with_cols, openings, cut)
    # the removed columns are the ones the user ticked, on this level as on the source level
    params = dict(source.get("params") or {})
    found = suspects(with_cols, cols or "GRAVITY", settings(p)["column_choices"])
    params["exclude_column_uids"] = [c["uid"] for c in found if c["remove"]]
    params["exclude_sections"] = sorted(set(params.get("exclude_sections") or []) | set(slabs_left_out(settings(p), floor_b)))
    dummy = _leave_out(params, floor_b)
    return source_fid, source, floor_a, floor_b, params, columns, solid, record, found, dummy


def layout_check(p: Project, floor_id, source_floor_id=None, source_run_id=None) -> dict:
    if source_run_id:
        source_floor_id, _, floor_a, floor_b, *_ = _map_pair(p, floor_id, source_run_id)
    else:
        if int(source_floor_id) == int(floor_id):
            raise Refused("pick another level to copy from")
        floor_a, floor_b = ol.with_openings(p.floor(source_floor_id)), ol.with_openings(p.floor(floor_id))
    out = eng.layout(floor_a, floor_b)
    if out.get("status") == "FAILED":
        raise Refused(out.get("rejection_reason"), 502)
    return {"source_floor_id": int(source_floor_id), "source_story": floor_a["story_label"], **out}


def copy_from(p: Project, floor_id, source_run_id) -> dict:
    """Copy the mesh of a run on another level onto this level (same layout only)."""
    source_fid, source, floor_a, floor_b, params, columns, solid, record, found, dummy = _map_pair(p, floor_id, source_run_id)
    open_ = [c for c in found if c["remove"] is None]
    if open_:
        raise Refused(f"{len(open_)} column(s) of this level look like recorders or dummies: say which to remove before the copy", 409, {"suspects": found})
    if source["status"] != "SUCCEEDED":
        raise Refused("only a succeeded run can be copied")
    result = eng.copy_mesh(floor_a, {"nodes": source["nodes"], "elements": source["elements"]}, floor_b, params)
    if result.get("status") == "FAILED":
        raise Refused(result.get("rejection_reason"), 502)
    if result.get("status") != "SUCCEEDED":
        raise Refused(result.get("rejection_reason") or "the mesh cannot be copied", 409, {"mapping": result.get("mapping")})
    if solid:
        result["validation_warnings"] = [*(result.get("validation_warnings") or []), {
            "kind": "OPENING", "uid": ", ".join(solid), "reason": "opening(s) of this level that the copied run does not cut out: the slab is solid there"}]
    _name_dummy_columns(result, dummy)
    out = {**_record_openings(result.get("params") or {}, record, result), "columns": columns,
           "mapping": {"source_run_id": int(source_run_id), "source_floor_id": source_fid, **(result.get("mapping") or {})}}
    with lock:
        rid = p.add_run(int(floor_id), stored_run(floor_b, result, out, False, None, out.get("line_edits") or []))
    return full_run(p, rid)


def export_xlsx(p: Project, run_id, path: str | None = None) -> dict:
    import check_export
    lines = check_export.check(p, run_id)        # first: it puts what was drawn last into the run file
    fid = p.floor_of_run(run_id)
    run = p.run(run_id, fid)
    floor = floor_of_run(p, fid, run)
    path = _target(p, floor, path, f"run{run_id}", ".xlsx", "Excel")
    return _write(path, export_etabs.build_workbook(floor, run, lines), "Excel")


def export_model(p: Project, run_id, path: str | None = None) -> dict:
    """The csi-model/1 file for the CSI bridge."""
    import check_export
    floor, run = check_export.checked(p, run_id)
    path = _target(p, floor, path, f"run{run_id}", ".json", "model")
    return _write(path, json.dumps(etabs_model.build_etabs_model(floor, run), indent=1, allow_nan=False).encode("utf-8"), "a program")


def _target(p: Project, floor: dict, path, tail: str, ext: str, what: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9]+", "_", floor["story_label"])
    folder = settings(p)["export_dir"]
    if not folder:                       # beside the saved project file; the recovery folder is no place for a deliverable
        q = recovery_info(p.folder)
        if q and not q["file"] and not path:
            raise Refused(f"save the project first, or type the {what} file path")
        folder = os.path.join(os.path.dirname(q["file"]) if q and q["file"] else p.folder, "exports")
    name = f"mesh_{safe}_{tail}{ext}" if ext == ".xlsx" else f"{safe}_{tail}{ext}"
    path = path or os.path.join(folder, name)
    return path if path.lower().endswith(ext) else path + ext


def _write(path: str, data: bytes, what: str) -> dict:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    try:
        with open(path, "wb") as f:
            f.write(data)
    except PermissionError:
        raise Refused(f"cannot write {path}: is it open in {what}?", 409) from None
    return {"path": os.path.abspath(path), "bytes": len(data)}
