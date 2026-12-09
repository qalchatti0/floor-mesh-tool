"""
Rule M0 (P3D_Floor_Mesh_Rules.md, above every other rule): walls and columns NEVER relocate.

Position and extent of every wall, beam and column are fixed; only mesh nodes move. If the drawn input
makes a rule impossible the engine emits an INPUT warning and the rule shows as broken - it never moves,
snaps, extends or joins a wall or column, and no check hides it with a tolerance.

These tests measure the OUTPUT independently of the engine's own metrics (exact input coordinates only).
"""
import copy
import math

import pytest
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

from app.engine import NODE_TOL, Params, mesh_floor
from conftest import load
from test_mesh_rules import FLOORS, tuned


# ---------------------------------------------------------------- helpers (independent of the engine)
def has_node(r, x, y, tol=0.01):
    return any(abs(n["x"] - x) <= tol and abs(n["y"] - y) <= tol for n in r["nodes"])


def nodes_at(r, x, y, tol=0.01):
    return [n for n in r["nodes"] if abs(n["x"] - x) <= tol and abs(n["y"] - y) <= tol]


def mesh_edges(r):
    pos = {n["local_uid"]: (n["x"], n["y"]) for n in r["nodes"]}
    seen = set()
    for e in r["elements"]:
        ids = e["nodes"]
        for k in range(4):
            seen.add(tuple(sorted((ids[k], ids[(k + 1) % 4]))))
    return [(pos[a], pos[b]) for a, b in sorted(seen)]


def slab_domain(floor):
    pts = {p["uid"]: (p["x"], p["y"]) for p in floor["points"]}
    return unary_union([Polygon([pts[u] for u in sh["vertices"]]) for sh in floor["shells"]])


def wall_is_on_edges(r, floor, sg):
    """True when mesh edges lie along the ORIGINAL segment for all of its length over the slab (1 in grace at a
    slab edge, as the engine's OPENING_BUF); no end tolerance. Independent re-measure."""
    vertical = abs(sg["x1"] - sg["x2"]) <= 0.01
    c = sg["x1"] if vertical else sg["y1"]
    lo, hi = sorted((sg["y1"], sg["y2"]) if vertical else (sg["x1"], sg["x2"]))
    k = 1 if vertical else 0
    line = LineString([(c, lo), (c, hi)] if vertical else [(lo, c), (hi, c)])
    need = line.intersection(slab_domain(floor).buffer(1.0))
    spans = []
    for (ax, ay), (bx, by) in mesh_edges(r):
        pa, pb = (ax, ay)[1 - k], (bx, by)[1 - k]
        if abs(pa - c) <= NODE_TOL and abs(pb - c) <= NODE_TOL:
            spans.append(LineString([(c, (ay, by)[0]), (c, (ay, by)[1])] if vertical else [((ax, bx)[0], c), ((ax, bx)[1], c)]))
    have = unary_union(spans) if spans else None
    if need.is_empty:
        return True
    missing = need if have is None else need.difference(have.buffer(NODE_TOL * 1.5))
    # a stretch that is only the slab-edge buffer or shorter than 2 in is not a wall stretch
    return missing.length <= 2.0 + 1e-6


# ---------------------------------------------------------------- every real floor
@pytest.mark.parametrize("story", FLOORS)
def test_columns_counted_have_a_node_at_their_exact_input_position(story):
    floor = load("gravity", story)
    r = tuned(story)
    skip = set(Params().exclude_column_sections)
    cols = [c for c in floor["plan_columns"] if c.get("section") not in skip]
    exact = sum(1 for c in cols if has_node(r, c["x"], c["y"]))
    assert r["metrics"]["columns_total"] == len(cols)
    assert r["metrics"]["columns_on_node"] == exact, f"{story}: engine counts {r['metrics']['columns_on_node']}, exact count {exact}"


@pytest.mark.parametrize("story", FLOORS)
def test_walls_counted_covered_have_edges_on_their_exact_input_coordinates(story):
    floor = load("gravity", story)
    r = tuned(story)
    exact = sum(1 for sg in floor["plan_segments"] if wall_is_on_edges(r, floor, sg))
    got = r["metrics"]["segments_fully_on_edges"]
    assert got <= exact, f"{story}: engine says {got} walls covered, independent check finds only {exact}"


@pytest.mark.parametrize("story", FLOORS)
def test_the_input_floor_is_never_changed(story):
    floor = load("gravity", story)
    before = copy.deepcopy(floor)
    mesh_floor(floor, Params(target_size=300.0, snap_tol=110.0))
    assert floor == before


@pytest.mark.parametrize("story", ["p01", "l05_t3"])
def test_the_input_floor_is_never_changed_by_auto_tune(story):
    from app.tune import auto_tune
    floor = load("gravity", story)
    before = copy.deepcopy(floor)
    auto_tune(floor)
    assert floor == before


# ---------------------------------------------------------------- unit cases
def rect(cols=(), segs=(), w=1200.0, h=800.0):
    return {
        "story_label": "TEST",
        "points": [{"uid": "1", "x": 0, "y": 0}, {"uid": "2", "x": w, "y": 0},
                   {"uid": "3", "x": w, "y": h}, {"uid": "4", "x": 0, "y": h}],
        "shells": [{"uid": "S1", "vertices": ["1", "2", "3", "4"], "section": "SLAB_A"}],
        "plan_columns": [{"uid": f"C{k}", "x": x, "y": y, "section": "COL"} for k, (x, y) in enumerate(cols)],
        "plan_segments": [{"uid": f"W{k}", "kind": "WALL", "x1": a, "y1": b, "x2": c, "y2": d}
                          for k, (a, b, c, d) in enumerate(segs)],
    }


PARAMS = Params(target_size=300.0, snap_tol=100.0, wall_snap_tol=20.0)


def test_a_column_three_inches_off_a_wall_line_gets_its_own_node_and_an_input_warning():
    floor = rect(cols=[(603.0, 500.0)], segs=[(600.0, 100.0, 600.0, 700.0)])
    before = copy.deepcopy(floor)
    r = mesh_floor(floor, PARAMS)
    assert floor == before
    assert has_node(r, 603.0, 500.0)                                   # a node AT the column, not at its projection
    assert len(nodes_at(r, 603.0, 500.0)) == 1
    assert not any(abs(n["x"] - 600.0) <= NODE_TOL and abs(n["y"] - 500.0) <= NODE_TOL
                   and math.hypot(n["x"] - 603.0, n["y"] - 500.0) <= NODE_TOL for n in r["nodes"])   # not one shared node
    assert any(w["kind"] == "INPUT" and w["uid"] == "COLUMN C0" for w in r["validation_warnings"])
    # the wall stays on its drawn line (exact edges) or the miss is reported - never hidden
    assert wall_is_on_edges(r, floor, floor["plan_segments"][0]) or any(
        w["uid"] == "W0" and "of its length lies on mesh edges" in w["reason"] for w in r["validation_warnings"])


def test_a_column_eighteen_inches_past_a_wall_end_is_never_joined_to_the_wall():
    floor = rect(cols=[(600.0, 282.0)], segs=[(600.0, 300.0, 600.0, 900.0 - 200.0)])
    r = mesh_floor(floor, PARAMS)
    col_nodes = nodes_at(r, 600.0, 282.0)
    end_nodes = nodes_at(r, 600.0, 300.0)
    m = r["metrics"]
    # either two separate nodes (column and wall end), or the column is reported lost - never one shared node
    if m["columns_on_node"] == 1:
        assert len(col_nodes) == 1 and len(end_nodes) == 1
        assert col_nodes[0]["local_uid"] != end_nodes[0]["local_uid"]
        assert math.hypot(col_nodes[0]["x"] - end_nodes[0]["x"], col_nodes[0]["y"] - end_nodes[0]["y"]) > 17.0
    else:
        assert m["columns_on_node"] == 0 and not col_nodes
    assert any(w["kind"] == "INPUT" and w["uid"] == "COLUMN C0" for w in r["validation_warnings"])


def test_two_walls_that_miss_each_other_by_three_inches_do_not_move():
    segs = [(0.0, 400.0, 597.0, 400.0), (600.0, 100.0, 600.0, 700.0)]
    floor = rect(segs=segs)
    before = copy.deepcopy(floor)
    r = mesh_floor(floor, Params(target_size=400.0, snap_tol=120.0))
    assert floor == before
    assert floor["plan_segments"][0]["x2"] == 597.0 and floor["plan_segments"][1]["x1"] == 600.0
    assert any(w["kind"] == "INPUT" for w in r["validation_warnings"])
    # 3 in is under the 6 in minimum node spacing, so one of the two cannot have its node: that is an honest
    # failure, reported (INPUT warning + "only n% ... on mesh edges" or a lost end) - the engine's count agrees with
    # an independent measure on the exact drawn coordinates, and nothing was moved to make it pass.
    covered = sum(1 for sg in floor["plan_segments"] if wall_is_on_edges(r, floor, sg))
    assert r["metrics"]["segments_fully_on_edges"] == covered
    if covered < 2:
        assert any("lies on mesh edges" in w["reason"] for w in r["validation_warnings"])


def test_chain_members_are_grouped_to_node_tolerance_not_to_a_tenth_of_an_inch():
    """A wall 0.05 in off a chain's line is its own chain: it is never meshed on the other's line."""
    from app.engine import build_chains
    segs = [{"kind": "WALL", "uid": "A", "x1": 100.0, "y1": 0.0, "x2": 100.0, "y2": 200.0},
            {"kind": "WALL", "uid": "C", "x1": 100.005, "y1": 200.0, "x2": 100.005, "y2": 400.0},   # 0.005 in off: same line
            {"kind": "WALL", "uid": "B", "x1": 100.05, "y1": 400.0, "x2": 100.05, "y2": 600.0}]     # 0.05 in off: its own line
    ch = build_chains(segs)
    assert sorted(sorted(m["uid"] for m in c["members"]) for c in ch) == [["A", "C"], ["B"]]
    assert all(abs(m["x1"] - c["c"]) <= NODE_TOL for c in ch for m in c["members"])
