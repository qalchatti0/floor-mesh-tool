"""
make_fixture_accdb.py  -  build canonical floor JSON from the ETABS Access export.

WHY THIS EXISTS ALONGSIDE make_fixture.py
------------------------------------------
There are TWO copies of the same data, and they are not interchangeable:

  1. The Access database exported straight out of ETABS
     (`..._P3D Modelling_{Podium_US L6 Only}_QA.accdb`) - the upstream source.
     Every story in the model, in one file, and it is the ONLY place the
     BEAM block actually has data.

  2. The `Inputs` worksheet inside each `Mesh_*_QA.xlsm` - a transcription of
     (1) for ONE story, laid out in the side-by-side block format the
     downstream VBA reads.

The capstone tool ingests (2). This script reads (1), purely to produce better
test data: 13 real floors instead of 7, and beams on every one of them.

Row counts were cross-checked story by story against the seven workbooks and
match exactly (L02 196 floors / 322 points / 54 walls / 97 columns, and so on),
which is what proves the two sources are the same data in two shapes.

THE COLUMN NAMES DIFFER BETWEEN THE TWO SOURCES - that is the whole reason
this is a separate file rather than a flag on the other one:

    Access                     Inputs worksheet
    ------                     ----------------
    UniqueName / Unique Name   Unique Name
    X, Y, Z                    X (in), Y (in), Z (in)
    Section Property           Section
    Slab Thickness             Thickness (in)
    Load                       Load (Ksi)
    (no Label column)          Label

INPUT
-----
The CSV files in `etabs_accdb_export/`, exported once from the .accdb with
mdbtools and committed to the repo. They are plain CSV on purpose: regenerating
the fixtures on Windows then needs nothing but Python, no Access driver.

USAGE
-----
    python3 make_fixture_accdb.py            # every story
    python3 make_fixture_accdb.py "L02"      # one story
"""

import csv
import hashlib
import json
import os
import sys

# Reuse every rule from the workbook generator so the two paths cannot drift:
# the same axis tolerance, the same plan reduction, the same validation checks.
from make_fixture import (
    AXIS_TOL, COORD_DP, COVER_TOL, AREA_REL_TOL, MIN_SHELL_AREA_IN2,
    shoelace_area, is_self_intersecting_quad, point_in_polygon,
    dist_point_to_polygon, slug,
)
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
SRC  = os.path.join(HERE, "etabs_accdb_export")


def load(name):
    with open(os.path.join(SRC, name), newline="") as fh:
        return list(csv.DictReader(fh))


def _r(v):
    return round(float(v), COORD_DP)


def build_story(story, tables):
    pts_all, shl_all, wall_all, col_all, beam_all, slab_all, load_all, sec_all = tables

    rejects, warnings = [], []

    def warn(kind, uid, msg, **extra):
        w = {"kind": kind, "uid": uid, "reason": msg}
        w.update(extra)
        warnings.append(w)

    pts_raw  = [r for r in pts_all  if r["Story"] == story]
    shl_raw  = [r for r in shl_all  if r["Story"] == story]
    wall_raw = [r for r in wall_all if r["Story"] == story]
    col_raw  = [r for r in col_all  if r["Story"] == story]
    beam_raw = [r for r in beam_all if r["Story"] == story]
    load_raw = [r for r in load_all if r["Story"] == story]
    sec_raw  = [r for r in sec_all  if r["Story"] == story]

    if not pts_raw or not shl_raw:
        return None

    # ---- points -----------------------------------------------------------
    P, points = {}, []
    for r in pts_raw:
        uid = str(r["UniqueName"])
        P[uid] = (_r(r["X"]), _r(r["Y"]), float(r["Z"]))
        points.append({"uid": uid, "label": uid,   # the Access export has no
                                                   # Label column; the UID is
                                                   # the only handle it gives
                       "x": P[uid][0], "y": P[uid][1], "z": P[uid][2]})

    zs = sorted({round(p["z"], 3) for p in points})
    if len(zs) != 1:
        warn("FLOOR", "-", f"story spans {len(zs)} elevations {zs[:5]} - plan reduction "
                           f"assumes exactly one")
    story_z = points[0]["z"]

    # ---- slab properties --------------------------------------------------
    slab_props = [{"section": r["Name"], "thickness_in": float(r["Slab Thickness"]),
                   "material": r["Material"]}
                  for r in slab_all if r.get("Slab Thickness")]
    for sec, n in Counter(p["section"] for p in slab_props).items():
        if n > 1:
            warn("SLAB_PROP", sec, f"section defined {n} times - property inheritance "
                                   f"would not be single-valued")
    prop_sections = {p["section"] for p in slab_props}

    # ---- shells -----------------------------------------------------------
    section_of = {str(r["UniqueName"]): r["Section Property"] for r in sec_raw}
    label_of   = {str(r["UniqueName"]): r.get("Label") for r in sec_raw}

    shells = []
    for r in shl_raw:
        uid = str(r["Unique Name"])
        corners = [str(r[f"UniquePt{i}"]) for i in (1, 2, 3, 4)]
        if any(c not in P for c in corners):
            rejects.append({"kind": "SHELL", "uid": uid,
                            "reason": f"corner point(s) {[c for c in corners if c not in P]} "
                                      f"not on this story"})
            continue
        xy = [(P[c][0], P[c][1]) for c in corners]
        computed = shoelace_area(xy)
        reported = float(r["Area"]) if r.get("Area") else None
        section  = section_of.get(uid)

        if not section:
            warn("SHELL", uid, "no section assignment - nothing to inherit thickness "
                               "or material from")
        elif section not in prop_sections:
            warn("SHELL", uid, f"section '{section}' has no Slab Property Definitions row")

        if is_self_intersecting_quad(xy):
            warn("SHELL", uid, "corners are not in perimeter order - the quad "
                               "self-intersects (bow-tie)")

        if reported:
            rel = abs(computed - reported) / reported
            if rel > AREA_REL_TOL:
                warn("SHELL", uid,
                     f"reported area {reported:.1f} in2 but its four corners enclose "
                     f"{computed:.1f} in2 - {rel * 100:.1f}% apart",
                     reported_area=round(reported, 3), computed_area=round(computed, 3))

        if computed < MIN_SHELL_AREA_IN2:
            rejects.append({"kind": "SHELL", "uid": uid,
                            "reason": f"degenerate - corners enclose only {computed:.4f} in2"})
            continue

        shells.append({"uid": uid, "label": label_of.get(uid) or uid, "corners": corners,
                       "section": section, "area": reported,
                       "computed_area": round(computed, 6),
                       "perimeter": float(r["Perimeter"]) if r.get("Perimeter") else None})

    # ---- loads ------------------------------------------------------------
    shell_loads = [{"shell_uid": str(r["UniqueName"]), "pattern": r["Load Pattern"],
                    "direction": r["Direction"], "load_ksi": float(r["Load"])}
                   for r in load_raw if r.get("Load")]
    for key, n in Counter((l["shell_uid"], l["pattern"], l["direction"])
                          for l in shell_loads).items():
        if n > 1:
            warn("SHELL_LOAD", key[0],
                 f"{n} rows for pattern '{key[1]}' direction '{key[2]}' - the schema "
                 f"forbids this, and summing them silently would change the loading")

    # ---- plan reduction ---------------------------------------------------
    plan_columns = []
    for r in col_raw:
        uid = str(r["Unique Name"])
        pt_i, pt_j = str(r["UniquePtI"]), str(r["UniquePtJ"])
        ends = [e for e in (pt_i, pt_j) if e in P]
        if not ends:
            rejects.append({"kind": "COLUMN", "uid": uid,
                            "reason": "neither endpoint lies on this story"})
            continue
        xy = {(P[e][0], P[e][1]) for e in ends}
        if len(xy) != 1:
            rejects.append({"kind": "COLUMN", "uid": uid,
                            "reason": "sloped column - endpoints do not collapse to a "
                                      "single plan point"})
            continue
        x, y = xy.pop()
        plan_columns.append({"uid": uid, "label": uid, "x": x, "y": y,
                             "pt_i_uid": pt_i, "pt_j_uid": pt_j})

    plan_segments = []

    def add_segment(kind, uid, label, pts, pt_uids):
        distinct = []
        for x, y in pts:
            if (x, y) not in distinct:
                distinct.append((x, y))
        if len(distinct) != 2:
            rejects.append({"kind": kind, "uid": uid,
                            "reason": f"reduced to {len(distinct)} plan point(s) on this "
                                      f"story, expected 2"})
            return
        (x1, y1), (x2, y2) = distinct
        dx, dy = abs(x1 - x2), abs(y1 - y2)
        if dx <= AXIS_TOL and dx <= dy:
            x2 = x1
        elif dy <= AXIS_TOL and dy < dx:
            y2 = y1
        else:
            rejects.append({"kind": kind, "uid": uid,
                            "reason": f"skewed - off axis by {min(dx, dy):.4f} in, "
                                      f"out of MVP scope"})
            return
        plan_segments.append({"uid": uid, "kind": kind, "label": label,
                              "x1": x1, "y1": y1, "x2": x2, "y2": y2,
                              "pt_uids": pt_uids})

    for r in wall_raw:
        uid = str(r["UniqueName"])
        pt_uids = [str(r[f"UniquePt{i}"]) for i in (1, 2, 3, 4)]
        pts = [(P[c][0], P[c][1]) for c in pt_uids if c in P]
        if not pts:
            rejects.append({"kind": "WALL", "uid": uid,
                            "reason": "no corner lies on this story"})
            continue
        add_segment("WALL", uid, uid, pts, pt_uids)

    # THE BEAM PATH, exercised for the first time on real data.
    # A beam differs from a column in exactly one way: its I and J endpoints
    # are BOTH on this story and must stay distinct. A beam that collapses to
    # one point is a data error, not a column.
    for r in beam_raw:
        uid = str(r["Unique Name"])
        pt_uids = [str(r["UniquePtI"]), str(r["UniquePtJ"])]
        pts = [(P[c][0], P[c][1]) for c in pt_uids if c in P]
        if not pts:
            rejects.append({"kind": "BEAM", "uid": uid,
                            "reason": "no endpoint lies on this story"})
            continue
        add_segment("BEAM", uid, uid, pts, pt_uids)

    # ---- coverage check ---------------------------------------------------
    shell_polys = [[(P[c][0], P[c][1]) for c in s["corners"]] for s in shells]

    def covered(x, y):
        for poly in shell_polys:
            if point_in_polygon(x, y, poly) or dist_point_to_polygon(x, y, poly) <= COVER_TOL:
                return True
        return False

    orphan_cols = [c["uid"] for c in plan_columns if not covered(c["x"], c["y"])]
    if orphan_cols:
        warn("COLUMN", f"{len(orphan_cols)} of {len(plan_columns)}",
             "forced node lies outside every coarse shell - no parent shell to inherit "
             "thickness, material or loads from", uids=orphan_cols[:25])

    orphan_segs = []
    for sg in plan_segments:
        probes = [(sg["x1"] + (sg["x2"] - sg["x1"]) * t,
                   sg["y1"] + (sg["y2"] - sg["y1"]) * t) for t in (0.25, 0.5, 0.75)]
        if not any(covered(px, py) for px, py in probes):
            orphan_segs.append(sg["uid"])
    if orphan_segs:
        warn("SEGMENT", f"{len(orphan_segs)} of {len(plan_segments)}",
             "no part of this segment lies on or near any coarse shell - the mesh has no "
             "edge to lay along here", uids=orphan_segs[:25])

    xs = [p["x"] for p in points]
    ys = [p["y"] for p in points]

    return {
        "schema_version":       "1.1",
        "source_filename":      "218243_20260615_Model_P3D Main_P3D Modelling_"
                                "{Podium_US L6 Only}_QA.accdb",
        "source_sha256":        hashlib.sha256(story.encode()).hexdigest(),
        "parse_engine_version": "fixture-accdb-0.1",
        "story_label":          story,
        "story_elev_z":         story_z,
        "st_col":               None,     # not applicable - this source has no
                                          # Inputs-sheet layout
        "bbox": {"x_min": min(xs), "x_max": max(xs),
                 "y_min": min(ys), "y_max": max(ys)},
        "points": points, "shells": shells, "shell_loads": shell_loads,
        "slab_props": slab_props, "plan_columns": plan_columns,
        "plan_segments": plan_segments, "p3d_groups": [],
        "rejections": rejects, "validation_warnings": warnings,
    }


if __name__ == "__main__":
    tables = (load("Point_Object_Connectivity.csv"),
              load("Floor_Object_Connectivity.csv"),
              load("Wall_Object_Connectivity.csv"),
              load("Column_Object_Connectivity.csv"),
              load("Beam_Object_Connectivity.csv"),
              load("Slab_Property_Definitions.csv"),
              load("Area_Load_Assignments_-_Uniform.csv"),
              load("Area_Assignments_-_Section_Properties.csv"))

    wanted = sys.argv[1:] or sorted({r["Story"] for r in tables[1]})
    out_dir = os.path.join(HERE, "accdb")
    os.makedirs(out_dir, exist_ok=True)

    for story in wanted:
        floor = build_story(story, tables)
        if floor is None:
            print(f"{story:14s} skipped - no points or no shells")
            continue
        path = os.path.join(out_dir, f"floor_{slug(story)}.json")
        with open(path, "w") as fh:
            json.dump(floor, fh, indent=1)
        beams = sum(1 for s in floor["plan_segments"] if s["kind"] == "BEAM")
        walls = sum(1 for s in floor["plan_segments"] if s["kind"] == "WALL")
        print(f"{story:14s} pts {len(floor['points']):4d}  shells {len(floor['shells']):4d}  "
              f"cols {len(floor['plan_columns']):4d}  walls {walls:3d}  beams {beams:3d}  "
              f"REJ {len(floor['rejections']):3d}  WARN {len(floor['validation_warnings']):2d}")
