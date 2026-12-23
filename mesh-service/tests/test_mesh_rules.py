"""
Meshing-rule tests (P3D_Floor_Mesh_Rules.md, rules M2, M3, M4, M5, M6, M7, M12).

Each test names the rule it protects. The fixture loop runs auto_tune on the 12
gravity floors that have a hand-made P3D mesh. A floor that cannot meet a rule
yet is listed in KNOWN with the measured value - one xfail per (floor, rule),
strict, so the day it is fixed the test says so. The global limits are never
loosened.
"""
import functools
import math

import pytest

from app.engine import (MAX_ANGLE_HARD, MIN_ANGLE_HARD, Grid, Params, mesh_floor, quad_quality,
                        suggest_column_exclusions)
from app.meshcache import tuned as cached_tune
from app.tune import auto_tune
from conftest import load

FLOORS = ["p01", "p02", "p03", "p04", "l00", "l01", "l02", "l03", "l04", "l05_t1t2", "l05_t3", "l06_t3"]


@functools.lru_cache(maxsize=None)
def tuned(story):
    return cached_tune(load("gravity", story))


# ---------------------------------------------------------------- unit: angles (M2, M12)
def test_quad_quality_reports_max_angle_and_flags_a_straight_corner():
    """M2: a 175 deg corner is out of the hard band; a 180 deg corner is NOT convex (H2)."""
    tilt = math.tan(math.radians(5))
    q175 = [(0, 0), (100, 0), (200, 100 * tilt), (100, 100)]
    mn, ratio, convex, mx = quad_quality(q175)
    assert mx == pytest.approx(175.0, abs=0.01)
    assert mx > MAX_ANGLE_HARD
    q180 = [(0, 0), (100, 0), (200, 0), (100, 100)]
    assert quad_quality(q180)[2] is False
    assert quad_quality([(0, 0), (100, 0), (100, 100), (0, 100)])[2] is True


def make_grid(xs, ys, spacing=6.0):
    g = Grid(xs, ys)
    g.min_spacing = spacing
    return g


def test_move_ok_refuses_a_move_that_makes_a_flat_corner():
    """M12: bending is refused while it happens, not only judged after. (52,52) gives 175 deg in cell (0,0)."""
    g = make_grid([0, 100, 200], [0, 100, 200])
    assert g._move_ok((1, 1), 70, 70) is True            # 143 deg - inside the hard band
    assert g._move_ok((1, 1), 52, 52) is False          # 175 deg - refused


def test_move_ok_refuses_a_sharp_corner():
    """M2: below 20 deg is refused. Pulling (1,1) to (20,100) squeezes the corner of cell (0,0) to 11 deg."""
    g = make_grid([0, 300, 600], [0, 300, 600])
    assert g._move_ok((1, 1), 300, 300) is True
    assert g._move_ok((1, 1), 100, 80) is False


def test_move_ok_does_not_freeze_a_node_beside_an_already_bad_cell():
    """A cell that is already out of band only refuses a move that makes it worse."""
    g = make_grid([0, 100, 200], [0, 100, 200])
    g.node[(1, 1)] = [52, 52]                       # cell (0,0) is already at 175 deg
    assert g._move_ok((1, 1), 70, 70) is True       # better: allowed
    assert g._move_ok((1, 1), 51, 51) is False      # worse: refused


def test_move_ok_refuses_a_node_closer_than_the_minimum_spacing():
    """M3: 3 in from another node is refused; with the rule off the same move is fine (angles are not the reason)."""
    close = (597, 300)
    assert make_grid([0, 300, 600], [0, 300, 600], spacing=6.0)._move_ok((1, 1), *close) is False
    assert make_grid([0, 300, 600], [0, 300, 600], spacing=0.0)._move_ok((1, 1), *close) is True
    assert make_grid([0, 300, 600], [0, 300, 600], spacing=6.0)._move_ok((1, 1), 590, 300) is True


def test_move_ok_never_makes_two_grid_nodes_coincide():
    """H4: a zero-length edge is refused even when the spacing rule is off."""
    g = make_grid([0, 300, 600], [0, 300, 600], spacing=0.0)
    assert g._move_ok((1, 1), 600, 300) is False


def test_engine_reports_close_pairs_and_zero_length_edges(rect_floor):
    r = mesh_floor(rect_floor, Params(target_size=300, snap_tol=100, wall_snap_tol=20))
    m = r["metrics"]
    assert m["close_node_pairs"] == 0 and m["zero_length_edges"] == 0
    assert m["max_angle_deg"] <= 90.0 + 1e-6 and m["elements_outside_angle_band"] == 0
    assert r["params"]["min_node_spacing"] == 6.0


def test_close_nodes_are_reported_with_a_position(rect_floor):
    """M3 on the output: two columns 3 in apart land on two nodes 3 in apart (or one is lost) - never silent."""
    rect_floor["plan_columns"].append({"uid": "C2", "x": 612, "y": 395, "section": "COL"})
    rect_floor["plan_columns"].append({"uid": "C3", "x": 614, "y": 395, "section": "COL"})
    r = mesh_floor(rect_floor, Params(target_size=300, snap_tol=100, wall_snap_tol=20))
    m = r["metrics"]
    if m["close_node_pairs"]:
        warns = [w for w in r["validation_warnings"] if w["kind"] == "NODE"]
        assert len(warns) == m["close_node_pairs"]
        assert all("x" in w and "y" in w for w in warns)
    else:
        assert m["columns_on_node"] < m["columns_total"]   # the move was refused instead


def test_every_element_warning_carries_a_position():
    # l03 has no element warning left since its slabs are meshed one by one: look over the floors until some have one
    warns = [w for s in ("l03", "l02", "l01", "l00", "p01") for w in tuned(s)["validation_warnings"] if w["kind"] == "ELEMENT"]
    assert warns and all("x" in w and "y" in w for w in warns)


# ---------------------------------------------------------------- the real floors
CHECKS = ["max_angle", "min_angle", "close_pairs", "zero_edges", "bad_elements", "columns_on_node",
          "segments_on_edges", "area_error"]


def measure(r, check):
    m = r["metrics"]
    return {
        "max_angle": (m["max_angle_deg"] <= MAX_ANGLE_HARD, m["max_angle_deg"]),
        "min_angle": (m["min_angle_deg"] >= MIN_ANGLE_HARD, m["min_angle_deg"]),
        "close_pairs": (m["close_node_pairs"] == 0, m["close_node_pairs"]),
        "zero_edges": (m["zero_length_edges"] == 0, m["zero_length_edges"]),
        "bad_elements": (m["bad_elements"] == 0, m["bad_elements"]),
        "columns_on_node": (m["columns_on_node"] == m["columns_total"], m["columns_total"] - m["columns_on_node"]),
        "segments_on_edges": (m["segments_fully_on_edges"] == m["segments_total"],
                              m["segments_total"] - m["segments_fully_on_edges"]),
        "area_error": (abs(m["area_error"]) <= 0.015, m["area_error"]),
    }[check]


# (floor, rule) -> why it fails today. Empty since grid-bend-1.4: the last two (p01 and p04 segments_on_edges) are fixed -
# see test_wall_beside_a_column_..., test_wall_along_an_opening_edge_... below; 1.5 (rule M0) removed the joins, see test_fixed_geometry.py.
KNOWN = {}


def _cases():
    out = []
    for story in FLOORS:
        for check in CHECKS:
            marks = []
            if (story, check) in KNOWN:
                marks.append(pytest.mark.xfail(reason=KNOWN[(story, check)], strict=True))
            out.append(pytest.param(story, check, marks=marks, id=f"{story}-{check}"))
    return out


@pytest.mark.parametrize("story,check", _cases())
def test_floor_meets_rule(story, check):
    """M2 / M3 / M4 / M6 / M7 / H2 / H4 on the auto-tuned mesh of a real floor."""
    ok, value = measure(tuned(story), check)
    assert ok, f"{story}: {check} = {value}"


# ---------------------------------------------------------------- hand-made mesh comparison
def band_share(nodes, elements):
    """Share of elements whose corners are all inside the 30-150 deg band."""
    pos = {n["local_uid"]: (n["x"], n["y"]) for n in nodes}
    inside = 0
    for e in elements:
        mn, _, _, mx = quad_quality([pos[k] for k in e["nodes"]])
        if 30.0 <= mn and mx <= 150.0:
            inside += 1
    return inside / len(elements)


def hand_share(story):
    t = load("target", story)
    pts = {p["uid"]: (p["x"], p["y"]) for p in t["points"]}
    inside = n = 0
    for sh in t["shells"]:
        q = [pts[u] for u in (sh.get("vertices") or sh.get("corners"))]
        if len(q) != 4:
            continue
        mn, _, _, mx = quad_quality(q)
        n += 1
        inside += 1 if (mn >= 30.0 and mx <= 150.0) else 0
    return inside / n


HAND_KNOWN = {}


@pytest.mark.parametrize("story", [
    pytest.param(s, marks=[pytest.mark.xfail(reason=HAND_KNOWN[s], strict=True)] if s in HAND_KNOWN else [])
    for s in FLOORS])
def test_tool_angle_band_share_is_close_to_the_hand_mesh(story, capsys):
    """The hand mesh is (almost) all inside 30-150 deg; the tool must have at least 90% of its elements there."""
    r = tuned(story)
    tool = band_share(r["nodes"], r["elements"])
    hand = hand_share(story)
    with capsys.disabled():
        print(f"\n[band share] {story}: tool {tool:.3f} ({len(r['elements'])} elements), hand {hand:.3f}")
    assert tool >= 0.9, f"{story}: tool {tool:.3f}, hand {hand:.3f}"


# ---------------------------------------------------------------- M5 suggestion
def test_suggestions_for_perimeter_columns_on_p03():
    f = load("gravity", "p03")
    sg = suggest_column_exclusions(f)
    real = [s for s in sg if s["section"] != "DriftRecorder"]
    assert len(real) >= 25
    assert all(60.0 <= s["distance"] <= 200.0 for s in real)
    assert any(s["section"] == "DriftRecorder" for s in sg)
    assert all({"uid", "label", "section", "reason", "distance"} <= set(s) for s in sg)


def test_suggestions_are_returned_but_never_applied():
    """M5: suggested columns are still meshed; the user decides."""
    f = load("gravity", "p03")
    r = mesh_floor(f, Params(target_size=300, snap_tol=135))
    assert len(r["suggested_column_exclusions"]) >= 25
    perimeter = {s["uid"] for s in r["suggested_column_exclusions"] if s["section"] != "DriftRecorder"}
    meshed = {c["uid"] for c in f["plan_columns"] if c["section"] != "DriftRecorder"}
    assert perimeter <= meshed
    assert r["metrics"]["columns_total"] == len(meshed)


# ---------------------------------------------------------------- quality smoothing (grid-bend-1.2)
def _smooth_setup(xs=(0, 100, 200, 300), ys=(0, 100, 200), free=((1, 1),)):
    """A 3 x 2 block of kept cells; every node is owned (fixed) except the ones in `free`."""
    from shapely.geometry import Polygon
    g = make_grid(list(xs), list(ys))
    for nd in g.node:
        if nd not in free:
            g.owner[nd] = "fixed"
    keep = {(i, j) for i in range(len(xs) - 1) for j in range(len(ys) - 1)}
    boundary = Polygon([(xs[0], ys[0]), (xs[-1], ys[0]), (xs[-1], ys[-1]), (xs[0], ys[-1])]).boundary
    return g, keep, boundary


def _worst(g, keep, nd):
    """Worst corner (deviation from 90 deg) in the kept cells around nd."""
    i, j = nd
    w = 0.0
    for c in ((i - 1, j - 1), (i, j - 1), (i - 1, j), (i, j)):
        if c in keep:
            _, _, mn, mx = g._cell_state(*c)
            w = max(w, mx - 90.0, 90.0 - mn)
    return w


def test_smoothing_lowers_the_worst_corner_of_a_skewed_free_node():
    g, keep, bd = _smooth_setup()
    g.node[(1, 1)] = [60, 60]                      # cell (0,0) has a 157 deg corner here
    before = _worst(g, keep, (1, 1))
    assert before > 60
    assert g.smooth(keep, bd) >= 1
    after = _worst(g, keep, (1, 1))
    assert after < before - 5
    assert g._move_ok((1, 1), *g.node[(1, 1)])      # the result is still inside the hard band


def test_smoothing_never_moves_an_owned_node():
    g, keep, bd = _smooth_setup(free=((1, 1), (2, 1)))
    g.node[(1, 1)] = [60, 60]
    g.node[(2, 1)] = [240, 150]
    g.owner[(1, 1)] = "COLUMN 1"                   # a column sits on the skewed node
    before = {nd: list(v) for nd, v in g.node.items()}
    g.smooth(keep, bd)
    for nd in g.owner:
        assert g.node[nd] == before[nd], nd
    assert g.node[(2, 1)] != before[(2, 1)]         # the free one did move


def test_smoothing_keeps_a_boundary_node_on_the_slab_edge():
    g, keep, bd = _smooth_setup(ys=(0, 40, 80), free=((1, 0),))
    g.node[(1, 0)] = [20, 0]
    g.node[(1, 1)] = [130, 40]                     # the corner at the edge node is 160 deg in one cell, 17 deg in the other
    from shapely.geometry import Point
    before = _worst(g, keep, (1, 0))
    assert before > 60
    g.smooth(keep, bd)
    x, y = g.node[(1, 0)]
    assert bd.distance(Point(x, y)) < 0.01
    assert x > 100                                  # it did slide along the bottom edge
    assert _worst(g, keep, (1, 0)) < before - 5


def test_smoothing_keeps_the_x_of_an_x_locked_node():
    g, keep, bd = _smooth_setup()
    g.node[(1, 1)] = [60, 60]
    g.x_locked[(1, 1)] = 1                         # on a vertical wall line
    before = _worst(g, keep, (1, 1))
    g.smooth(keep, bd)
    assert g.node[(1, 1)][0] == 60
    assert g.node[(1, 1)][1] != 60                  # it slid along the line
    assert _worst(g, keep, (1, 1)) < before


def test_smoothing_leaves_a_fully_locked_node_alone():
    g, keep, bd = _smooth_setup()
    g.node[(1, 1)] = [60, 60]
    g.x_locked[(1, 1)] = 1
    g.y_locked[(1, 1)] = 1
    assert g.smooth(keep, bd) == 0
    assert g.node[(1, 1)] == [60, 60]


def test_smooth_can_be_switched_off(rect_floor):
    r = mesh_floor(rect_floor, Params(target_size=300, snap_tol=100, wall_snap_tol=20, smooth=False))
    assert r["status"] == "SUCCEEDED" and r["engine_version"] == "grid-bend-1.8"


# ---------------------------------------------------------------- walls on mesh edges (grid-bend-1.4)
def _rect(w=1200.0, h=800.0, cols=(), segs=()):
    return {
        "story_label": "TEST",
        "points": [{"uid": "1", "x": 0, "y": 0}, {"uid": "2", "x": w, "y": 0},
                   {"uid": "3", "x": w, "y": h}, {"uid": "4", "x": 0, "y": h}],
        "shells": [{"uid": "S1", "vertices": ["1", "2", "3", "4"], "section": "SLAB_A"}],
        "plan_columns": [{"uid": f"C{k}", "x": x, "y": y, "section": "COL"} for k, (x, y) in enumerate(cols)],
        "plan_segments": [{"uid": f"W{k}", "kind": "WALL", "x1": a, "y1": b, "x2": c, "y2": d}
                          for k, (a, b, c, d) in enumerate(segs)],
    }


def _has_node(r, x, y, tol=0.01):
    return any(abs(n["x"] - x) <= tol and abs(n["y"] - y) <= tol for n in r["nodes"])


def test_wall_beside_a_column_stays_on_its_line_and_the_column_gets_its_own_node():
    """M6 + M1: a column 30 in beside a straight wall must not drag the wall's nodes off the wall line."""
    floor = _rect(cols=[(230.0, 395.0), (900.0, 395.0)], segs=[(200.0, 100.0, 200.0, 700.0)])
    r = mesh_floor(floor, Params(target_size=400.0, snap_tol=120.0))
    m = r["metrics"]
    assert m["segments_fully_on_edges"] == m["segments_total"] == 1, r["validation_warnings"]
    assert m["columns_on_node"] == m["columns_total"] == 2
    assert _has_node(r, 230.0, 395.0)                                  # the column is on its own node ...
    wall_nodes = [n for n in r["nodes"] if abs(n["x"] - 200.0) <= 0.01]
    assert len(wall_nodes) >= 3                                        # ... and the wall's line keeps its nodes
    # the 1.3 order is still available (Params.chains_first=False) and still gives a valid mesh
    old = mesh_floor(floor, Params(target_size=400.0, snap_tol=120.0, chains_first=False))
    assert old["status"] == "SUCCEEDED" and old["metrics"]["bad_elements"] == 0


def test_wall_along_an_opening_edge_is_on_mesh_edges():
    """A wall on the edge of a rectangular slab opening: the stretch over the slab is on edges, the rest has no slab."""
    pts = [("1", 0, 0), ("2", 1200, 0), ("3", 1200, 300), ("4", 0, 300), ("5", 0, 500), ("6", 400, 500), ("7", 400, 300),
           ("8", 800, 300), ("9", 800, 500), ("10", 1200, 500), ("11", 1200, 800), ("12", 0, 800)]
    floor = {
        "story_label": "TEST",
        "points": [{"uid": u, "x": x, "y": y} for u, x, y in pts],
        "shells": [
            {"uid": "S1", "vertices": ["1", "2", "3", "4"], "section": "SLAB_A"},        # below the opening
            {"uid": "S2", "vertices": ["4", "7", "6", "5"], "section": "SLAB_A"},        # left of it
            {"uid": "S3", "vertices": ["8", "3", "10", "9"], "section": "SLAB_A"},       # right of it
            {"uid": "S4", "vertices": ["5", "10", "11", "12"], "section": "SLAB_A"},     # above it
        ],
        "plan_columns": [],
        # the wall runs along the opening's left edge and 100 in down into the slab below it
        "plan_segments": [{"uid": "W1", "kind": "WALL", "x1": 400, "y1": 200, "x2": 400, "y2": 500}],
    }
    for aware in (True, False):
        r = mesh_floor(floor, Params(target_size=300.0, snap_tol=90.0, conflict_aware=aware))
        m = r["metrics"]
        assert m["segments_fully_on_edges"] == m["segments_total"] == 1, r["validation_warnings"]
    # a wall that lies wholly over the opening has no slab to carry an edge: not a failure, and said so
    inside = dict(floor, plan_segments=[{"uid": "W2", "kind": "WALL", "x1": 600, "y1": 320, "x2": 600, "y2": 480}])
    r = mesh_floor(inside, Params(target_size=300.0, snap_tol=90.0))
    assert r["metrics"]["segments_fully_on_edges"] == 1
    assert any("slab opening" in w["reason"] for w in r["validation_warnings"])


# ---------------------------------------------------------------- separate slabs (gate C, 12-18)
@pytest.mark.parametrize("story", FLOORS)
def test_no_element_lies_on_top_of_another(story):
    """Measured here from the nodes and elements alone, not from the engine's own metric."""
    from shapely.geometry import Polygon
    from shapely.strtree import STRtree
    r = tuned(story)
    xy = {n["local_uid"]: (n["x"], n["y"]) for n in r["nodes"]}
    polys = [Polygon([xy[u] for u in e["nodes"]]) for e in r["elements"]]
    tree = STRtree(polys)
    bad = [(i + 1, int(j) + 1) for i, g in enumerate(polys) for j in tree.query(g) if j > i and g.intersection(polys[j]).area > 1.0]
    assert bad == [] and r["metrics"]["overlapping_elements"] == 0
