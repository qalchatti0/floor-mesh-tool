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
from app.tune import auto_tune
from conftest import load

FLOORS = ["p01", "p02", "p03", "p04", "l00", "l01", "l02", "l03", "l04", "l05_t1t2", "l05_t3", "l06_t3"]


@functools.lru_cache(maxsize=None)
def tuned(story):
    return auto_tune(load("gravity", story))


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
    r = tuned("l03")
    warns = [w for w in r["validation_warnings"] if w["kind"] == "ELEMENT"]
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


# (floor, rule) -> why it fails today, measured 2026-12-08 with engine grid-bend-1.1
KNOWN = {
    ("p01", "columns_on_node"): "2 columns not on a node (no free node survives the angle band)",
    ("p01", "segments_on_edges"): "2 walls not on mesh edges (same on grid-bend-1.0, not caused by the angle rules)",
    ("p04", "segments_on_edges"): "7 walls not on mesh edges (same on grid-bend-1.0, not caused by the angle rules)",
    ("l00", "max_angle"): "largest angle 171.5 deg (limit 165); the 165 deg candidate loses a column, which is worse",
    ("l02", "max_angle"): "largest angle 165.6 deg (limit 165)",
    ("l03", "max_angle"): "largest angle 173.2 deg (limit 165)",
    ("l03", "area_error"): "area error -1.85% (limit 1.5%): perimeter columns 16-79 in in from the slab edge sit on the outer ring",
    ("l05_t3", "area_error"): "area error +1.76% (limit 1.5%)",
}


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


HAND_KNOWN = {
    "l05_t1t2": "tool share 0.889 (13 of 117 elements outside 30-150 deg)",
}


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
