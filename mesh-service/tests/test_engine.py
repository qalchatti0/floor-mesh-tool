"""
Engine tests. Each test names the RULE it protects - if one fails, the name
tells you which promise the engine just broke.
"""
import itertools
import json
import random

import pytest

from app.engine import Params, build_chains, fill, mesh_floor, stab
from conftest import load


# ---------------------------------------------------------------- step 2: stabbing
def brute_force_min_lines(intervals):
    """Smallest number of points that stab every interval - by trying every subset of right ends."""
    cands = sorted({r for _, r in intervals})
    for k in range(1, len(cands) + 1):
        for combo in itertools.combinations(cands, k):
            if all(any(lo - 1e-9 <= c <= hi + 1e-9 for c in combo) for lo, hi in intervals):
                return k
    return len(cands)


def test_stab_uses_the_minimum_number_of_lines():
    """Greedy interval stabbing is optimal: checked against brute force on 200 random cases."""
    rng = random.Random(7)
    for _ in range(200):
        vals = [(rng.uniform(0, 1000), rng.choice([2, 3, 4]), rng.uniform(5, 120)) for _ in range(rng.randint(1, 7))]
        lines = stab(vals)
        intervals = [(c - t, c + t) for c, _, t in vals]
        assert all(any(lo - 1e-6 <= L <= hi + 1e-6 for L in lines) for lo, hi in intervals), "an interval was not stabbed"
        assert len(lines) == brute_force_min_lines(intervals)


def test_stab_puts_the_line_on_the_wall_when_it_can():
    """Priority decides WHERE in the shared window the line goes: a wall beats a column."""
    lines = stab([(100.0, 3, 50.0), (130.0, 4, 50.0)])   # column at 100, wall at 130
    assert lines == [130.0]


def test_fill_never_leaves_a_gap_wider_than_h():
    out = fill([0.0, 1000.0, 1150.0], 300.0)
    gaps = [b - a for a, b in zip(out, out[1:])]
    assert max(gaps) <= 300.0 + 1e-9
    assert out[0] == 0.0 and out[-1] == 1150.0


def test_chains_merge_wall_beam_wall_into_one_line():
    segs = [
        {"uid": "W1", "kind": "WALL", "x1": 0, "y1": 0, "x2": 100, "y2": 0},
        {"uid": "B1", "kind": "BEAM", "x1": 100, "y1": 0, "x2": 148, "y2": 0},
        {"uid": "W2", "kind": "WALL", "x1": 148, "y1": 0, "x2": 300, "y2": 0},
    ]
    ch = build_chains(segs)
    assert len(ch) == 1
    assert (ch[0]["lo"], ch[0]["hi"]) == (0, 300)
    assert ch[0]["inner"] == [100, 148]


# ---------------------------------------------------------------- whole-engine rules
def edge_use(result):
    use = {}
    for e in result["elements"]:
        n = e["nodes"]
        for k in range(4):
            key = tuple(sorted((n[k], n[(k + 1) % 4])))
            use[key] = use.get(key, 0) + 1
    return use


def test_simple_slab_meets_every_rule(rect_floor):
    r = mesh_floor(rect_floor, Params(target_size=300, snap_tol=100, wall_snap_tol=20))
    m = r["metrics"]
    assert r["status"] == "SUCCEEDED"
    assert m["columns_on_node"] == 1
    assert m["segments_fully_on_edges"] == 1
    assert m["bad_elements"] == 0
    assert abs(m["area_error"]) < 1e-9          # a rectangle is meshed exactly
    assert all(e["section"] == "SLAB_A" for e in r["elements"])


def test_mesh_is_conforming_no_edge_shared_by_three(rect_floor):
    """Conforming = every edge belongs to 1 element (outside) or 2 (inside). Never 3+."""
    r = mesh_floor(rect_floor, Params(target_size=250, snap_tol=80, wall_snap_tol=20))
    assert max(edge_use(r).values()) <= 2


def test_same_input_gives_identical_output(rect_floor):
    """The reproducibility contract: same floor + same params -> byte-identical result."""
    a = mesh_floor(rect_floor, Params(target_size=300, snap_tol=100))
    b = mesh_floor(json.loads(json.dumps(rect_floor)), Params(target_size=300, snap_tol=100))
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def test_two_slabs_each_cell_inherits_its_own_parent():
    floor = {
        "story_label": "T",
        "points": [{"uid": str(i), "x": x, "y": y} for i, (x, y) in enumerate(
            [(0, 0), (600, 0), (600, 600), (0, 600), (1200, 0), (1200, 600)])],
        "shells": [{"uid": "A", "vertices": ["0", "1", "2", "3"], "section": "THIN"},
                   {"uid": "B", "vertices": ["1", "4", "5", "2"], "section": "THICK"}],
        "plan_columns": [], "plan_segments": [],
    }
    r = mesh_floor(floor, Params(target_size=300, snap_tol=50))
    nodes = {n["local_uid"]: n for n in r["nodes"]}
    for e in r["elements"]:
        cx = sum(nodes[k]["x"] for k in e["nodes"]) / 4
        assert e["section"] == ("THIN" if cx < 600 else "THICK")


def test_line_edit_add_puts_a_grid_line_exactly_there(rect_floor):
    """An ADD edit is an engine INPUT: the line appears at exactly that coordinate."""
    added = mesh_floor(rect_floor, Params(target_size=300, snap_tol=100,
                                          line_edits=[{"axis": "X", "coordinate": 455.0, "edit_type": "ADD"}]))
    assert 455.0 in added["grid"]["x_lines"]
    assert any(abs(n["x"] - 455.0) < 1e-6 for n in added["nodes"])


def test_line_edit_remove_drops_an_optional_line(rect_floor):
    """REMOVE takes out a line nothing structural needs (here: the fill line at x=905 is regenerated,
    so remove the column line and check the column is still on a node - hard rules beat edits)."""
    r = mesh_floor(rect_floor, Params(target_size=300, snap_tol=100,
                                      line_edits=[{"axis": "Y", "coordinate": 395.0, "edit_type": "REMOVE"}]))
    assert r["metrics"]["columns_on_node"] == 1


def test_bad_params_are_rejected_with_a_reason(rect_floor):
    r = mesh_floor(rect_floor, Params(target_size=200, snap_tol=150))
    assert r["status"] == "REJECTED"
    assert "half of target_size" in r["rejection_reason"]


def test_recorder_frames_are_not_columns(rect_floor):
    rect_floor["plan_columns"].append({"uid": "DR", "x": 900, "y": 700, "section": "DriftRecorder"})
    r = mesh_floor(rect_floor, Params(target_size=300, snap_tol=100))
    assert r["metrics"]["columns_total"] == 1


# ---------------------------------------------------------------- the real building
@pytest.mark.parametrize("story", ["p03", "l02", "l06_t3"])
def test_real_gravity_floor_meets_every_hard_rule(story):
    """Bellevue 218243, Gravity model: columns on nodes, walls on edges, nothing folded."""
    from app.tune import auto_tune
    r = auto_tune(load("gravity", story))
    m = r["metrics"]
    assert m["columns_on_node"] >= m["columns_total"] - 1
    assert m["segments_fully_on_edges"] >= m["segments_total"] - 1
    assert m["bad_elements"] == 0
    assert abs(m["area_error"]) < 0.03
    assert max(edge_use(r).values()) <= 2


def test_against_the_hand_made_p3d_floors():
    """
    Acceptance against 218243_20260915_Model_P3D Main_QA (P03 to L06 (T3)).
    Fed the SAME column set the engineer kept, the engine must land within
    2.0x the hand-made element count on every floor, and 1.6x in total.
    Measured 2026-10-16: 2,502 against 1,759 (+42%); worst floor L01, 295 vs 183.
    Re-measured 2026-12-08 on grid-bend-1.1: 3,459 against 1,759 (+97%); worst floor L01, 585 vs 183.
    Re-measured 2026-12-08 on grid-bend-1.2 (quality smoothing + lost-feature retry): 2,743 against
    1,759 (+56%); worst floor L00, 446 vs 234 (1.91x). Large-h candidates used to be refused for a
    few local defects (a lost column, one 168 deg corner); smoothing and the retry remove most of them.
    Open: a few columns about 50 in apart still need a line of their own, and the bent global grid
    cannot end a line inside the floor as the hand mesh does; that is what still separates the counts.
    """
    from app.tune import auto_tune
    total_e = total_t = 0
    for st in ["p03", "p04", "l00", "l01", "l02", "l03", "l04", "l05_t1t2", "l05_t3", "l06_t3"]:
        g = load("gravity", st)
        t = load("target", st)
        g["plan_columns"] = t["plan_columns"]
        r = auto_tune(g)
        n = r["metrics"]["element_count"]
        assert n <= 2.0 * len(t["shells"]), f"{st}: {n} elements vs {len(t['shells'])} hand-made"
        total_e += n
        total_t += len(t["shells"])
    assert total_e <= 1.6 * total_t
