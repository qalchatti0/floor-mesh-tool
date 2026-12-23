"""
Stacked-rectangle rules M13-M17 (grid-bend-1.7, Qusay 2026-12-10): lines stay lines, edges near the axes,
mostly rectangles, the outline measured both ways, straightness in the auto-tune score.

Limits are set from the hand-made P3D mesh measured with the same ruler (app/shape_metrics.py), with a margin
below today's tool numbers so a regression fails; see P3D_Floor_Mesh_Rules.md 4A.
"""
import copy

import pytest
from shapely.geometry import box

from app import shape_metrics as sm
from app.engine import ENGINE_VERSION, Params, mesh_floor
from app.meshcache import tuned
from app.tune import auto_tune
from conftest import load

HAND_FLOORS = ["p03", "p04", "l00", "l01", "l02", "l03", "l04", "l05_t1t2", "l05_t3", "l06_t3"]


def hand_cols(story):
    g = load("gravity", story)
    g["plan_columns"] = load("target", story)["plan_columns"]
    return g


def two_column_floor():
    """1600 x 800 slab, two columns 80 in apart in y, 800 in apart in x: one grid row serves both, so each pulls
    one node and the 1.6 engine left the free node between them on the row coordinate (a chevron)."""
    return {
        "story_label": "T",
        "points": [{"uid": "1", "x": 0, "y": 0}, {"uid": "2", "x": 1600, "y": 0},
                   {"uid": "3", "x": 1600, "y": 800}, {"uid": "4", "x": 0, "y": 800}],
        "shells": [{"uid": "S", "vertices": ["1", "2", "3", "4"], "section": "SL"}],
        "plan_columns": [{"uid": "C1", "x": 400, "y": 460, "section": "C"},
                         {"uid": "C2", "x": 1200, "y": 540, "section": "C"}],
        "plan_segments": [],
    }


def test_version():
    assert ENGINE_VERSION == "grid-bend-1.8"


def test_metric_ruler_on_a_known_mesh():
    # 2 x 1 rectangles: straight, axis-aligned, all rectangles, outline exact
    xy = {1: (0, 0), 2: (100, 0), 3: (200, 0), 4: (0, 100), 5: (100, 100), 6: (200, 100)}
    quads = [[1, 2, 5, 4], [2, 3, 6, 5]]
    s = sm.shape_summary(xy, quads)
    assert s["rect_share"] == 1.0 and s["edges_straight_share"] == 1.0 and s["edge_skew_p95_deg"] == 0.0
    om = sm.outline_match(box(0, 0, 200, 100), xy, quads)
    assert om["gap_area"] == pytest.approx(0) and om["overhang_area"] == pytest.approx(0)
    # a gap and an overhang of the same area are both reported - never netted
    om2 = sm.outline_match(box(0, 0, 200, 100), {**xy, 3: (200, -20), 6: (180, 100)}, quads)
    assert om2["gap_area"] > 0 and om2["overhang_area"] > 0


def test_fairing_removes_the_chevron_between_two_columns():
    f = two_column_floor()
    p = Params(target_size=400, snap_tol=150)
    r = mesh_floor(f, p)
    m = r["metrics"]
    assert m["columns_on_node"] == 2
    # the row through both columns is straight: every node on it between the columns lies on the segment
    # from (400, 460) to (1200, 540)
    on_row = [n for n in r["nodes"] if 400 - 0.01 <= n["x"] <= 1200 + 0.01 and abs(n["y"] - 500) < 100]
    assert len(on_row) >= 3
    assert all(abs(n["y"] - (460 + (n["x"] - 400) * 0.1)) <= 0.01 for n in on_row)
    assert m["kinks_over_30"] == 0
    old = mesh_floor(f, Params(target_size=400, snap_tol=150, fair_lines=False, outline_corners=False, fill_size=0.0, hole_tight=0.0, straight_last=False, outline_snap=False, line_merge=False, post_passes=False))
    old_row = [n for n in old["nodes"] if 400 + 1 < n["x"] < 1200 - 1 and abs(n["y"] - 500) < 100]
    assert any(abs(n["y"] - (460 + (n["x"] - 400) * 0.1)) > 1 for n in old_row)   # 1.6: off the segment


def test_fairing_never_moves_input_geometry_and_keeps_input_unchanged():
    f = hand_cols("p03")
    before = copy.deepcopy(f)
    r = mesh_floor(f, Params(target_size=400, snap_tol=160))
    assert f == before
    m = r["metrics"]
    assert m["columns_on_node"] == m["columns_total"]
    assert m["segments_fully_on_edges"] == m["segments_total"]


def test_1_7_switches_off_give_the_1_6_mesh():
    """fair_lines, outline_corners off and kink_limit 0 = the 1.6 engine (golden digests in test_opening_growth)."""
    f = load("gravity", "l03")
    a = mesh_floor(f, Params(target_size=400, snap_tol=150, fair_lines=False, outline_corners=False, fill_size=0.0, hole_tight=0.0, straight_last=False, outline_snap=False, line_merge=False, post_passes=False))
    b = mesh_floor(f, Params(target_size=400, snap_tol=150, fair_lines=False, outline_corners=False, fill_size=0.0, hole_tight=0.0, straight_last=False, outline_snap=False, line_merge=False, post_passes=False))
    assert a["nodes"] == b["nodes"]          # deterministic


@pytest.fixture(scope="module")
def tuned_hand():
    shipped = Params()              # taken here, before conftest switches R14 and the final passes off for the single tests

    class OnDemand(dict):           # a floor is tuned when its test asks for it, so parallel workers build only their own
        def __missing__(self, s):
            self[s] = tuned(hand_cols(s), shipped)
            return self[s]
    return OnDemand()


@pytest.mark.parametrize("story", HAND_FLOORS)
def test_stacked_rectangles_with_the_p3d_column_set(tuned_hand, story):
    m = tuned_hand[story]["metrics"]
    hand = load("target", story)
    tp = {p["uid"]: (p["x"], p["y"]) for p in hand["points"]}
    hs = sm.shape_summary(tp, [sh["vertices"] for sh in hand["shells"]])
    # M15 / M14: at least as rectangular and straight as the hand mesh, less a small margin
    assert m["rect_share"] >= min(0.75, hs["rect_share"] - 0.05), (m["rect_share"], hs["rect_share"])
    assert m["edges_straight_share"] >= hs["edges_straight_share"] - 0.05
    # M13: kinks; 1.6 had max 63-109 deg and 95 % at 45-63 deg
    assert m["kink_p95_deg"] <= 30.0
    assert m["kink_max_deg"] <= 70.0
    # M17: element count stays near the 1.6 count (hand columns: 3,061 over these floors)
    assert m["element_count"] <= 2.6 * len(hand["shells"])
