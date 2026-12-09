"""
make_fixture.py  -  FIXTURE GENERATOR, not the Phase 1 production parser.

WHY THIS EXISTS
---------------
The React plan canvas (Phase 2) needs real floor geometry to draw. The
production parser (Phase 1) does not exist yet. This script reads a real
ETABS export workbook once and writes a frozen JSON file per floor, so the
canvas is built against real data instead of invented data.

It deliberately does NOT do the production parser's job: no database, no
HTTP, and it does not regenerate `Extracted Shell Data` or ` Elements For
Point`. Those are Phase 1.

TWO RULES IT SHARES WITH THE REAL PARSER
----------------------------------------
1. READING: blocks are located by their header label in row 2, never by a
   fixed column index. Proof this matters: in `Sample-Input Data.xlsx` the
   "Point Object Connectivity" block starts at column 24; in
   `218243_20260629_Mesh_L02_QA.xlsm` the same block starts at column 38,
   because the QA workbooks carry three extra blocks in front.

2. WRITING (Phase 4 export, not done here but recorded in BLOCK_OFFSETS
   below): the downstream VBA reads by FIXED OFFSET from StCol, where StCol
   is the "Floor Object Connectivity" column. So on export the layout is
   rigid - only StCol may move. Measured identical across all 7 real files
   and confirmed against the VBA handoff notes.

NOTHING IS ASSUMED SILENTLY
---------------------------
Every assumption this file makes about the data is CHECKED and reported.
Two separate output arrays:
  rejections          - geometry that cannot be used, with a named reason
  validation_warnings - data that was used but looks wrong
The engine never guesses and never silently drops anything.

USAGE
-----
    python3 make_fixture.py <workbook.xlsx|.xlsm> [out_dir]
    python3 make_fixture.py --all          # regenerate every fixture
"""

import json
import hashlib
import math
import os
import sys
from collections import Counter

import openpyxl

# ---------------------------------------------------------------------------
# Layout constants for the `Inputs` sheet
# ---------------------------------------------------------------------------
SHEET_NAME     = "Inputs"
HEADER_ROW     = 2   # row holding the BLOCK titles, e.g. "Wall Connectivity"
FIELD_ROW      = 3   # row holding the COLUMN names inside each block
FIRST_DATA_ROW = 4   # first row of actual data

# EXPORT LAYOUT CONTRACT - offsets from StCol (= the "Floor Object
# Connectivity" column). The downstream VBA reads by these offsets, NOT by
# header label, so a Phase 4 export MUST reproduce them exactly.
#
#   ExtractShell      writes StCol+33..+41
#   ElementsForPoint  writes StCol+43..+48
#   Walls    name StCol+55, Pt1..Pt4 StCol+56..+59
#   Columns  name StCol+63, PtI StCol+64, PtJ StCol+65
#   Beams    Story StCol+67, Label +68, UniqueName +69, PtI +70, PtJ +71
#
# Verified identical across all 7 real workbooks; cross-checked against the
# Mesh_Sorting and SectionCuts VBA handoff documents.
BLOCK_OFFSETS = {
    "Floor Object Connectivity":     0,
    "Shell Loads - Uniform":        10,
    "Shell Assignments - Sections": 17,
    "Point Object Connectivity":    22,
    "Slab Property Definitions":    29,
    "Extracted Shell Data":         33,
    " Elements For Point":          43,   # note the leading space - real label
    "P3D Group":                    50,
    "Wall Connectivity":            53,
    "Column Object Connectivity":   61,
    "Beam Object Connectivity":     67,   # reserved; absent from every export
                                          # seen so far, position fixed by the
                                          # SectionCuts VBA
}

# Labels the beam block might carry. The VBA reads it by offset and never
# looks at the title, so the title is not guaranteed. Try the likely ones.
BEAM_BLOCK_LABELS = [
    "Beam Object Connectivity",
    "Beam Connectivity",
    "Beam Object Connectivity ",
    " Beam Object Connectivity",
]

# Axis tolerance, in inches. NOT float equality.
#
# Measured on the real exports: wall endpoints deviate from perfect axis
# alignment by up to 0.0006 in - ETABS coordinate noise, not geometric skew.
# An exact `x1 == x2` test rejects 9 of the 26 walls on the sample floor.
# Genuine skew on P04 is 6.8 in, four orders of magnitude away.
#
# 0.01 in is ~1000x the observed noise and ~1000x smaller than the smallest
# real structural dimension, so it separates the two cleanly.
AXIS_TOL = 0.01

# Rounding used when deciding whether two plan points are "the same point".
COORD_DP = 4

# Reported-vs-computed area check. Measured across 1,019 real shells the
# median disagreement is 0.00001% and the 99th percentile is 0.0001%; the one
# genuine defect is 18.5% out. 0.1% sits far above the noise and far below the
# defect, so it flags real problems and nothing else.
AREA_REL_TOL = 0.001

# A shell this small in plan is degenerate. The downstream SortIJKL skips
# near-zero-area quads and increments MeshSortSkipCount(), which the Phase 4
# acceptance test requires to be zero - so catching it here is catching it
# before it reaches Excel.
MIN_SHELL_AREA_IN2 = 1.0

# How close a forced node has to be to a shell to count as sitting on it.
# Columns land on shell CORNERS and walls run along shell EDGES, so "covered"
# has to include the boundary, not just the interior. 0.5 in is well inside
# any real slab dimension and well outside coordinate noise.
COVER_TOL = 0.5


# ---------------------------------------------------------------------------
# Block location and reading
# ---------------------------------------------------------------------------
def load_blocks(ws):
    """
    Scan row 2 and return {block_label: (first_col, last_col)}.

    IN : an openpyxl worksheet
    OUT: dict mapping each block title to the inclusive column range it owns

    A block owns every column from its own title column up to one column
    before the next title (blocks are separated by one blank spacer column).
    """
    titles = []
    for c in range(1, ws.max_column + 1):
        v = ws.cell(row=HEADER_ROW, column=c).value
        if v is not None:
            titles.append((c, str(v)))

    blocks = {}
    for i, (col, name) in enumerate(titles):
        end = titles[i + 1][0] - 2 if i + 1 < len(titles) else ws.max_column
        blocks[name] = (col, end)
    return blocks


def read_block(ws, span):
    """
    Read one block into a list of dicts, keyed by the row-3 field names.

    IN : span = (first_col, last_col) from load_blocks()
    OUT: [{field_name: value, ...}, ...]

    Stops at the first fully blank row. Blocks in the same sheet have
    different lengths - the point block on the sample floor has 169 rows while
    the slab-property block has 12 - so a per-block stop is required. A single
    global row count would pad the short blocks with empty rows.
    """
    c0, c1 = span
    fields = [ws.cell(row=FIELD_ROW, column=c).value for c in range(c0, c1 + 1)]

    rows = []
    for r in range(FIRST_DATA_ROW, ws.max_row + 1):
        vals = [ws.cell(row=r, column=c).value for c in range(c0, c1 + 1)]
        if all(v is None for v in vals):
            break
        rows.append({f: v for f, v in zip(fields, vals) if f is not None})
    return rows


def _r(v):
    """Round a coordinate to the comparison precision."""
    return round(float(v), COORD_DP)


def shoelace_area(pts):
    """Signed-then-absolute polygon area from ordered (x, y) pairs."""
    a = 0.0
    for i in range(len(pts)):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % len(pts)]
        a += x1 * y2 - x2 * y1
    return abs(a / 2.0)


def is_self_intersecting_quad(p):
    """
    True if the four points, taken in the given order, make a bow-tie.

    For a simple (non-self-intersecting) quad in perimeter order the two
    diagonals must cross. If they do not, the corner order is wrong.

    This matters downstream: the VBA SortIJKL used to emit bow-tie I,J,K,L
    sequences on 5-7% of rotated elements and Perform3D rendered them as
    warped slabs. Catching a bad corner order at parse time is far cheaper.
    """
    def ccw(a, b, c):
        return (c[1] - a[1]) * (b[0] - a[0]) > (b[1] - a[1]) * (c[0] - a[0])
    a, b, c, d = p
    return not (ccw(a, b, d) != ccw(c, b, d) and ccw(a, c, b) != ccw(a, c, d))


def dist_point_to_segment(px, py, ax, ay, bx, by):
    """Shortest distance from a point to a line segment."""
    dx, dy = bx - ax, by - ay
    if dx == 0 and dy == 0:
        return math.hypot(px - ax, py - ay)
    t = ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)
    t = max(0.0, min(1.0, t))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def dist_point_to_polygon(x, y, poly):
    """Shortest distance from a point to a polygon's boundary."""
    n = len(poly)
    return min(dist_point_to_segment(x, y, poly[i][0], poly[i][1],
                                     poly[(i + 1) % n][0], poly[(i + 1) % n][1])
               for i in range(n))


def point_in_polygon(x, y, poly):
    """Ray-casting test. Same test the frontend and the Phase 3 parent lookup use."""
    inside = False
    n = len(poly)
    for i in range(n):
        j = (i - 1) % n
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y):
            xc = (xj - xi) * (y - yi) / (yj - yi) + xi
            if x < xc:
                inside = not inside
    return inside


# ---------------------------------------------------------------------------
# Main conversion
# ---------------------------------------------------------------------------
def build_floor(path):
    """Read one workbook and return the canonical floor dict."""
    wb = openpyxl.load_workbook(path, data_only=True)
    if SHEET_NAME not in wb.sheetnames:
        raise SystemExit(f"{path}: no '{SHEET_NAME}' sheet (found {wb.sheetnames})")
    ws = wb[SHEET_NAME]
    blocks = load_blocks(ws)

    rejects = []    # geometry that CANNOT be used, with a named reason
    warnings = []   # data that WAS used but looks wrong

    def warn(kind, uid, msg, **extra):
        w = {"kind": kind, "uid": uid, "reason": msg}
        w.update(extra)
        warnings.append(w)

    def block(name, required=True):
        if name not in blocks:
            if required:
                raise SystemExit(f"{path}: required block '{name}' not found. "
                                 f"Blocks present: {list(blocks)}")
            return []
        return read_block(ws, blocks[name])

    # ---- CHECK: export layout offsets -------------------------------------
    # StCol is the "Floor Object Connectivity" column. Every other block sits
    # at a fixed offset from it, and the downstream VBA depends on that. If a
    # source file ever breaks the layout, the Phase 4 export built from it
    # would be unreadable downstream - so it is checked on the way IN.
    if "Floor Object Connectivity" in blocks:
        st_col = blocks["Floor Object Connectivity"][0]
        for label, expected in BLOCK_OFFSETS.items():
            if label in blocks:
                actual = blocks[label][0] - st_col
                if actual != expected:
                    warn("LAYOUT", label,
                         f"block sits at StCol+{actual}, downstream VBA expects "
                         f"StCol+{expected} - a Phase 4 export from this file "
                         f"would be misread")
    else:
        st_col = None

    pts_raw  = block("Point Object Connectivity")
    shl_raw  = block("Floor Object Connectivity")
    sec_raw  = block("Shell Assignments - Sections")
    load_raw = block("Shell Loads - Uniform")
    slab_raw = block("Slab Property Definitions")
    grp_raw  = block("P3D Group",                  required=False)
    wall_raw = block("Wall Connectivity",          required=False)
    col_raw  = block("Column Object Connectivity", required=False)

    # The beam block is absent from every export seen so far. Its position is
    # already reserved at StCol+67 by the SectionCuts VBA, and its fields are
    # Story / Label / UniqueName / UniquePtI / UniquePtJ - the same shape as a
    # column, but the two endpoints stay distinct instead of collapsing.
    beam_raw = []
    for cand in BEAM_BLOCK_LABELS:
        if cand in blocks:
            beam_raw = read_block(ws, blocks[cand])
            break

    # ---- points -----------------------------------------------------------
    # P is the lookup every later reduction depends on: ETABS UID -> (x, y, z).
    # The block is already filtered to ONE story's elevation, and that filter
    # is what makes the plan reduction below work - so the filter is CHECKED.
    P = {}
    points = []
    seen_uid = set()
    for r in pts_raw:
        uid = str(r["Unique Name"])
        if uid in seen_uid:
            warn("POINT", uid, "duplicate Unique Name within this floor's point block")
        seen_uid.add(uid)
        P[uid] = (_r(r["X (in)"]), _r(r["Y (in)"]), float(r["Z (in)"]))
        points.append({"uid": uid, "label": str(r["Label"]),
                       "x": P[uid][0], "y": P[uid][1], "z": P[uid][2]})

    if not points:
        raise SystemExit(f"{path}: Point Object Connectivity block is empty")

    # CHECK: one story per point block.
    zs = sorted({round(p["z"], 3) for p in points})
    if len(zs) != 1:
        warn("FLOOR", "-", f"point block spans {len(zs)} elevations {zs[:5]} - plan "
                           f"reduction assumes exactly one, so column and wall "
                           f"endpoints can no longer be identified by survival")

    story   = str(pts_raw[0]["Story"])
    story_z = P[str(pts_raw[0]["Unique Name"])][2]

    # CHECK: every block agrees on the story name.
    for label, rows in (("Floor Object Connectivity", shl_raw),
                        ("Wall Connectivity", wall_raw),
                        ("Column Object Connectivity", col_raw),
                        ("Beam Object Connectivity", beam_raw),
                        ("Shell Loads - Uniform", load_raw)):
        names = {str(r["Story"]) for r in rows if r.get("Story") is not None}
        if names and names != {story}:
            warn("FLOOR", label, f"story name(s) {sorted(names)} differ from the point "
                                 f"block's '{story}' - this file may hold more than one story")

    # ---- slab properties (the property-inheritance source) ----------------
    slab_props = [{"section":      str(r["Section"]),
                   "thickness_in": float(r["Thickness (in)"]),
                   "material":     str(r["Material"])}
                  for r in slab_raw]

    # CHECK: schema has UNIQUE (floor_id, section_name). Uniqueness is what
    # makes the thickness/material lookup single-valued rather than "pick one".
    for sec, n in Counter(p["section"] for p in slab_props).items():
        if n > 1:
            warn("SLAB_PROP", sec, f"section defined {n} times - the property "
                                   f"inheritance lookup would not be single-valued")
    prop_sections = {p["section"] for p in slab_props}

    # ---- shells -----------------------------------------------------------
    section_of = {str(r["Unique Name"]): str(r["Section"]) for r in sec_raw}

    shells = []
    for r in shl_raw:
        uid = str(r["Unique Name"])
        corners = [str(r[f"UniquePt{i}"]) for i in (1, 2, 3, 4)]
        if any(c not in P for c in corners):
            missing = [c for c in corners if c not in P]
            rejects.append({"kind": "SHELL", "uid": uid,
                            "reason": f"corner point(s) {missing} missing from "
                                      f"Point Object Connectivity"})
            continue

        section = section_of.get(uid)
        reported_area = float(r["Area (in2)"]) if r.get("Area (in2)") is not None else None
        xy = [(P[c][0], P[c][1]) for c in corners]
        computed_area = shoelace_area(xy)

        # CHECK: schema has section_name NOT NULL, and the mesh engine needs it
        # to inherit thickness and material.
        if not section:
            warn("SHELL", uid, "no row in Shell Assignments - Sections, so this shell "
                               "has no thickness or material to inherit")
        elif section not in prop_sections:
            warn("SHELL", uid, f"section '{section}' has no row in Slab Property "
                               f"Definitions - property inheritance would return nothing")

        # CHECK: corner order. A bow-tie here becomes a warped slab in P3D.
        if is_self_intersecting_quad(xy):
            warn("SHELL", uid, "corners are not in perimeter order - the quad "
                               "self-intersects (bow-tie)")

        # CHECK: reported area against the area its own corners enclose.
        # This is the sharpest check in the file. Across 1,019 real shells the
        # median disagreement is 0.00001%; one shell is 18.5% out.
        if reported_area:
            rel = abs(computed_area - reported_area) / reported_area
            if rel > AREA_REL_TOL:
                warn("SHELL", uid,
                     f"reported area {reported_area:.1f} in2 but its four corners "
                     f"enclose {computed_area:.1f} in2 - {rel * 100:.1f}% apart",
                     reported_area=round(reported_area, 3),
                     computed_area=round(computed_area, 3))

        # CHECK: degenerate. SortIJKL skips these and increments
        # MeshSortSkipCount(), which the Phase 4 acceptance test needs at zero.
        if computed_area < MIN_SHELL_AREA_IN2:
            rejects.append({"kind": "SHELL", "uid": uid,
                            "reason": f"degenerate - corners enclose only "
                                      f"{computed_area:.4f} in2"})
            continue

        shells.append({
            "uid": uid,
            "label": str(r["Label"]),
            "corners": corners,
            "section": section,
            "area": reported_area,
            "computed_area": round(computed_area, 6),
            "perimeter": float(r["Perimeter (in)"]) if r.get("Perimeter (in)") is not None else None,
        })

    # ---- shell loads ------------------------------------------------------
    shell_loads = [{"shell_uid": str(r["Unique Name"]),
                    "pattern":   str(r["Load Pattern"]),
                    "direction": str(r["Direction"]),
                    "load_ksi":  float(r["Load (Ksi)"])}
                   for r in load_raw]

    # CHECK: schema has UNIQUE (shell_id, load_pattern, direction) - "a
    # duplicate is a parse error, not a second load to be silently summed".
    for key, n in Counter((l["shell_uid"], l["pattern"], l["direction"])
                          for l in shell_loads).items():
        if n > 1:
            warn("SHELL_LOAD", key[0],
                 f"{n} rows for pattern '{key[1]}' direction '{key[2]}' - the schema "
                 f"forbids this, and summing them silently would change the loading")

    p3d_groups = [{"label": str(r["Label"]), "group_index": int(r["Index"])}
                  for r in grp_raw if r.get("Label") is not None]

    # ---- plan reduction: column -> 1 plan point ---------------------------
    #
    # WORKING CASE: a column runs from the story below up to this story. Its I
    #   and J endpoints sit at two different elevations, so only ONE of them
    #   appears in this story's point block. That surviving endpoint is the
    #   column's plan point. This is what "I/J collapse" means in practice.
    #
    # FAILURE CASE: both endpoints appear AND they have different (x, y).
    #   That is a raked column - out of MVP scope, rejected by name.
    #
    # PASS-THROUGH: pt_i_uid and pt_j_uid are kept VERBATIM even though the
    #   reduction does not need them. Phase 4 has to rewrite the Column Object
    #   Connectivity block (StCol+61..+65) exactly as it came in, and the
    #   reduced (x, y) cannot reproduce those two UIDs. Without this the plan
    #   reduction is lossy in a way that only shows up at export, ~40 h in.
    plan_columns = []
    for r in col_raw:
        uid  = str(r["UniqueName"])
        pt_i, pt_j = str(r["UniquePtI"]), str(r["UniquePtJ"])
        ends = [e for e in (pt_i, pt_j) if e in P]
        if not ends:
            rejects.append({"kind": "COLUMN", "uid": uid,
                            "reason": "neither endpoint lies on this story"})
            continue
        xy = {(P[e][0], P[e][1]) for e in ends}
        if len(xy) != 1:
            rejects.append({"kind": "COLUMN", "uid": uid,
                            "reason": "sloped column - endpoints do not collapse "
                                      "to a single plan point"})
            continue
        x, y = xy.pop()
        plan_columns.append({"uid": uid, "label": str(r["Label"]),
                             "x": x, "y": y,
                             "pt_i_uid": pt_i, "pt_j_uid": pt_j})

    # ---- plan reduction: wall (4 corners) / beam (2 ends) -> 2 plan points -
    #
    # WORKING CASE (wall): two of the four corners are at this story's
    #   elevation. They are the wall's plan segment endpoints.
    # FAILURE CASE 1: they reduce to 1 point -> zero-length, a data error.
    # FAILURE CASE 2: off-axis by more than AXIS_TOL -> genuinely skewed,
    #   out of MVP scope, rejected by name.
    #
    # NOTE THE SNAP: the database CHECK is exact equality (x1 = x2 OR y1 = y2).
    #   A wall within tolerance of an axis must be SNAPPED here and stored
    #   exactly aligned. Passing the raw value through makes the constraint
    #   reject valid real-world data.
    #
    # PASS-THROUGH: pt_uids keeps the original corner UIDs verbatim, for the
    #   same export reason as the columns above.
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
            x2 = x1                       # vertical: snap x
        elif dy <= AXIS_TOL and dy < dx:
            y2 = y1                       # horizontal: snap y
        else:
            rejects.append({"kind": kind, "uid": uid,
                            "reason": f"skewed - off axis by {min(dx, dy):.4f} in, "
                                      f"out of MVP scope"})
            return
        plan_segments.append({"uid": uid, "kind": kind, "label": label,
                              "x1": x1, "y1": y1, "x2": x2, "y2": y2,
                              "pt_uids": pt_uids})

    for r in wall_raw:
        uid = str(r["Unique Name"])
        pt_uids = [str(r[f"UniquePt{i}"]) for i in (1, 2, 3, 4)]
        pts = [(P[c][0], P[c][1]) for c in pt_uids if c in P]
        if not pts:
            rejects.append({"kind": "WALL", "uid": uid,
                            "reason": "no corner lies on this story"})
            continue
        add_segment("WALL", uid, str(r["Label"]), pts, pt_uids)

    for r in beam_raw:
        # Field names confirmed from the SectionCuts VBA: StCol+67 Story,
        # +68 Label, +69 UniqueName, +70 UniquePtI, +71 UniquePtJ.
        uid = str(r.get("UniqueName") or r.get("Unique Name"))
        pt_uids = [str(r.get("UniquePtI")), str(r.get("UniquePtJ"))]
        pts = [(P[c][0], P[c][1]) for c in pt_uids if c in P]
        if not pts:
            rejects.append({"kind": "BEAM", "uid": uid,
                            "reason": "no endpoint lies on this story"})
            continue
        add_segment("BEAM", uid, str(r.get("Label")), pts, pt_uids)

    # ---- CHECK: forced nodes that lie outside every coarse shell ----------
    #
    # Real case this exists for: the L05/L06 tower exports filter the SHELL
    # block to one tower but not the column block, so columns appear with no
    # slab under them. The mesh engine would have no parent to inherit
    # thickness, material and loads from, and the forced coordinate would push
    # a full-span line across a floor that does not exist there.
    #
    # THE TRAP THIS CHECK HAD TO AVOID, and did not on the first attempt:
    # a plain point-in-polygon test is WRONG here. Columns sit on shell
    # CORNERS and walls run along shell EDGES - both are boundary points, and
    # ray casting on a boundary is arbitrary. The first version of this check
    # reported 43 of 119 P04 wall segments as orphaned when every one of them
    # was correctly sitting on a shell edge.
    #
    # So "covered" means inside any shell OR within COVER_TOL of one's
    # boundary. Boundary-tolerant, which is what "the wall runs along the
    # shared edge" actually requires.
    shell_polys = [[(P[c][0], P[c][1]) for c in s["corners"]] for s in shells]

    def covered(x, y):
        for poly in shell_polys:
            if point_in_polygon(x, y, poly):
                return True
            if dist_point_to_polygon(x, y, poly) <= COVER_TOL:
                return True
        return False

    orphan_cols = [c["uid"] for c in plan_columns if not covered(c["x"], c["y"])]
    if orphan_cols:
        warn("COLUMN", f"{len(orphan_cols)} of {len(plan_columns)}",
             "forced node lies outside every coarse shell - no parent shell to "
             "inherit thickness, material or loads from",
             uids=orphan_cols[:25])

    # A segment is checked at three points, not just the midpoint: a wall can
    # start on the slab and run off it.
    orphan_segs = []
    for sg in plan_segments:
        probes = [(sg["x1"] + (sg["x2"] - sg["x1"]) * t,
                   sg["y1"] + (sg["y2"] - sg["y1"]) * t) for t in (0.25, 0.5, 0.75)]
        if not any(covered(px, py) for px, py in probes):
            orphan_segs.append(sg["uid"])
    if orphan_segs:
        warn("SEGMENT", f"{len(orphan_segs)} of {len(plan_segments)}",
             "no part of this segment lies on or near any coarse shell - the mesh "
             "has no edge to lay along here",
             uids=orphan_segs[:25])

    # ---- assemble ---------------------------------------------------------
    xs = [p["x"] for p in points]
    ys = [p["y"] for p in points]

    with open(path, "rb") as fh:
        sha = hashlib.sha256(fh.read()).hexdigest()

    return {
        "schema_version":       "1.1",
        "source_filename":      os.path.basename(path),
        "source_sha256":        sha,
        "parse_engine_version": "fixture-0.3",
        "story_label":          story,
        "story_elev_z":         story_z,
        "st_col":               st_col,          # export layout anchor
        "bbox": {"x_min": min(xs), "x_max": max(xs),
                 "y_min": min(ys), "y_max": max(ys)},
        "points":              points,
        "shells":              shells,
        "shell_loads":         shell_loads,
        "slab_props":          slab_props,
        "plan_columns":        plan_columns,
        "plan_segments":       plan_segments,
        "p3d_groups":          p3d_groups,
        "rejections":          rejects,
        "validation_warnings": warnings,
    }


def slug(name):
    keep = "".join(ch if ch.isalnum() else "_" for ch in name)
    while "__" in keep:
        keep = keep.replace("__", "_")
    return keep.strip("_").lower()


def write_fixture(src, out_dir):
    floor = build_floor(src)
    out = os.path.join(out_dir, f"floor_{slug(floor['story_label'])}.json")
    with open(out, "w") as fh:
        json.dump(floor, fh, indent=1)
    print(f"{os.path.basename(src)[:40]:42s} -> {os.path.basename(out):24s} "
          f"pts {len(floor['points']):4d}  shells {len(floor['shells']):4d}  "
          f"cols {len(floor['plan_columns']):4d}  segs {len(floor['plan_segments']):4d}  "
          f"REJECTED {len(floor['rejections']):2d}  WARNINGS {len(floor['validation_warnings']):2d}")
    for w in floor["validation_warnings"]:
        print(f"      WARN  {w['kind']:11s} {str(w['uid'])[:14]:14s} {w['reason'][:100]}")
    for r in floor["rejections"]:
        print(f"      REJ   {r['kind']:11s} {str(r['uid'])[:14]:14s} {r['reason'][:100]}")
    return out, floor


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    args = [a for a in sys.argv[1:] if a != "--all"]
    if args:
        write_fixture(args[0], args[1] if len(args) > 1 else here)
    else:
        cap = os.path.abspath(os.path.join(here, "..", ".."))
        sources = [os.path.join(cap, "Sample-Input Data.xlsx")]
        p3d = os.path.join(cap, "P3D API Automation")
        if os.path.isdir(p3d):
            sources += sorted(os.path.join(p3d, f) for f in os.listdir(p3d)
                              if f.endswith(".xlsm"))
        for s in sources:
            try:
                write_fixture(s, here)
            except SystemExit as e:
                print(f"{os.path.basename(s)[:40]:42s} -> SKIPPED: {e}")
