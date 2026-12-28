"""export_etabs.py - a stored mesh run -> ETABS import tables (.xlsx). Port of backend/src/export/etabsTables.js.

Same table and column names as the Access export. A mesh node on an existing joint REUSES its ETABS unique name; new
joints and elements are named FM<run>-P<n> / FM<run>-F<n>. Elements have any number of corners (local/README.md, "ETABS tables").
STATUS: written to that format, not yet imported into ETABS.
"""
from __future__ import annotations

import io
import math

from etabs_model import MATCH_TOL, joint_finder, shape


def _area(pts):
    a = 0.0
    for i in range(len(pts)):
        p, q = pts[i], pts[(i + 1) % len(pts)]
        a += p["x"] * q["y"] - q["x"] * p["y"]
    return abs(a) / 2


def _perimeter(pts):
    return sum(math.hypot(pts[(i + 1) % len(pts)]["x"] - p["x"], pts[(i + 1) % len(pts)]["y"] - p["y"]) for i, p in enumerate(pts))


def build_etabs_tables(floor, run) -> dict:
    """-> {"tables": {name: {fields, units, rows}}, "reusedJoints", "newJoints"}"""
    story, z = floor["story_label"], floor["story_elev_z"]
    prefix = f"FM{run['id']}-"
    find = joint_finder(floor)

    names, point_rows, reused = {}, [], 0
    for n in run["nodes"]:
        j = find(n["x"], n["y"])
        if j:
            names[n["local_uid"]] = j["uid"]
            reused += 1
            continue
        name = f"{prefix}P{n['local_uid']}"
        names[n["local_uid"]] = name
        point_rows.append([name, "No", story, f"MP{n['local_uid']}", "No", n["x"], n["y"], z])

    xy = {n["local_uid"]: n for n in run["nodes"]}
    loads = {}
    for l in floor["shell_loads"]:
        loads.setdefault(l["shell_uid"], []).append(l)
    diaphragm = {s["uid"]: s.get("diaphragm") for s in floor["shells"]}
    floor_rows, section_rows, summary_rows, load_rows = [], [], [], []
    by_uid = {u: (n, None, None) for u, n in xy.items()}
    for e in run["elements"]:
        name, label = f"{prefix}F{e['local_uid']}", f"MF{e['local_uid']}"
        el = shape({"element": e}, by_uid)
        if not el["written"]:                    # no area: a line of the check says so
            continue
        all_ = e.get("ring") or e["nodes"]       # the stored order: a finished mesh is written as it always was
        ids = [k for i, k in enumerate(all_) if k != all_[(i + 1) % len(all_)]]
        pts = [xy[k] for k in ids]
        for at in range(0, len(ids), 4):         # 4 corners a row; the rows after the first repeat only the name (Order 2, 3 ...)
            row = [names[k] for k in ids[at:at + 4]]
            row += [None] * (4 - len(row))
            floor_rows.append([name, story, label, *row, _perimeter(pts), _area(pts), 1] if not at
                              else [name, None, None, *row, None, None, at // 4 + 1])
        section_rows.append([story, label, name, e["section"], "Slab"])
        summary_rows.append([story, label, name, e["section"], "Slab", diaphragm.get(e.get("parent_uid")) or None, None])
        for l in loads.get(e.get("parent_uid"), []):
            load_rows.append([story, label, name, l["pattern"], l["direction"], l["load_ksi"]])

    def table(fields, units, rows):
        return {"fields": fields, "units": units, "rows": rows}
    return {"reusedJoints": reused, "newJoints": len(point_rows), "tables": {
        "Point Object Connectivity": table(["UniqueName", "Is Auto Point", "Story", "PointBay", "IsSpecial", "X", "Y", "Z"],
                                           ["", "", "", "", "", "in", "in", "in"], point_rows),
        "Floor Object Connectivity": table(["Unique Name", "Story", "FloorBay", "UniquePt1", "UniquePt2", "UniquePt3", "UniquePt4", "Perimeter", "Area", "Order"],
                                           ["", "", "", "", "", "", "", "in", "in²", ""], floor_rows),
        "Area Assignments - Section Properties": table(["Story", "Label", "UniqueName", "Section Property", "Property Type"], [""] * 5, section_rows),
        "Area Assignments - Summary": table(["Story", "Label", "UniqueName", "Section Property", "Property Type", "Diaphragm", "Pier"], [""] * 7, summary_rows),
        "Area Load Assignments - Uniform": table(["Story", "Label", "UniqueName", "Load Pattern", "Direction", "Load"],
                                                 ["", "", "", "", "", "kip/in²"], load_rows),
    }}


def build_workbook(floor, run, lines=None) -> bytes:
    """lines = the check (check_export.py); with them the workbook has the sheet "Check"."""
    from openpyxl import Workbook
    from openpyxl.styles import Font

    built = build_etabs_tables(floor, run)
    wb = Workbook()
    wb.properties.creator = "Floor Mesh Tool"
    wb.remove(wb.active)
    for name, t in built["tables"].items():
        ws = wb.create_sheet(name[:31])
        ws.append([f"TABLE:  {name}"])
        ws.append(t["fields"])
        ws.append(t["units"])
        for r in t["rows"]:
            ws.append(r)
        for c in ws[2]:
            c.font = Font(bold=True)
    if lines is not None:
        ws = wb.create_sheet("Check")
        ws.append(["kind", "what", "x", "y"])
        for c in ws[1]:
            c.font = Font(bold=True)
        for l in lines:
            ws.append([l["kind"], l["text"], *(l["at"] or [None, None])])
        if not lines:
            ws.append([None, "nothing found"])
    info = wb.create_sheet("README")
    p = run.get("params") or {}
    info.append(["Floor Mesh Tool export"])
    info.append(["Story", floor["story_label"]])
    info.append(["Mesh run", run["id"]])
    info.append(["Engine", run.get("engine_version")])
    info.append(["Elements", len(run["elements"])])
    info.append(["Existing joints reused", built["reusedJoints"]])
    info.append(["New joints", built["newJoints"]])
    c = p.get("columns")
    info.append(["Import into", f"the Gravity model this level came from: {floor.get('source_filename') or 'the ETABS export'}. Not into the P3D model, whose joint names differ."])
    info.append(["Columns", f"{c['count']} columns of the P3D model {c['source_filename']}" if c and c.get("source") == "P3D" else "the columns of the Gravity model"])
    o = p.get("openings") or {}
    cut = [u for u in o.get("uids") or [] if u not in (o.get("not_cut") or [])]
    info.append(["Openings cut out", f"{', '.join(cut)} ({len(cut)} from {o.get('source_filename')})" if cut else "none"])
    if o.get("partly"):
        info.append(["CHECK", f"Openings only partly open in this mesh: {', '.join(o['partly'])}"])
    if o.get("not_cut"):
        info.append(["CHECK", f"Openings that stayed solid: {', '.join(o['not_cut'])}. The reasons are in the run's warnings."])
    if c and c.get("source") == "P3D":
        off = sum(1 for q in floor["plan_columns"] if not any(math.hypot(a["x"] - q["x"], a["y"] - q["y"]) <= MATCH_TOL for a in floor["points"]))
        info.append(["CHECK", f"{off} of these columns do not stand on a joint of the Gravity model: the slab gets a new joint there and is not connected to a Gravity column."])
    if run.get("edits"):
        info.append(["Mesh edits", f"{len(run['edits'])} edit(s) on run #{run.get('source_run_id')}: " + "; ".join(e.get("summary", e.get("op", "")) for e in run["edits"])])
    info.append(["Before importing", "delete the coarse floor objects of this story from the ETABS model; the refined quads replace them."])
    if lines is not None:
        info.append(["Check lines", len(lines)])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
