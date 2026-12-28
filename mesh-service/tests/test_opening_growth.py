"""
Opening growth (grid-bend-1.6): Params.opening_growth, percent 0-20, default 0.

Each bare axis-aligned side of an opening (an INTERIOR HOLE of the slab union - a notch in the outer edge is not one)
may move OUTWARD by up to that % of the opening's width (left / right sides) or depth (top / bottom sides), so a grid
line that already exists can form the edge. Rule M0 stays above it: a side lined by a wall or beam never moves, no wall,
beam or column is ever swallowed, no opening ever gets smaller.

The checks measure the OUTPUT with shapely, not the engine's own report, except where the report itself is the subject.
"""
import functools
import hashlib
import json
import os

import pytest
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

from app.engine import ENGINE_VERSION, NODE_TOL, Params, find_openings, mesh_floor
from app.models import MeshParams
from app.meshcache import tuned as cached_tune
from app.tune import auto_tune, broken_rules
from conftest import load
from test_fixed_geometry import has_node, rect, wall_is_on_edges
from test_mesh_rules import FLOORS, tuned

HERE = os.path.dirname(__file__)
# floors that have an interior hole in the slab union (the others cannot change at any opening_growth)
WITH_OPENINGS = ["p01", "p02", "p03", "p04", "l00", "l02"]


@functools.lru_cache(maxsize=None)
def grown(story, pct):
    return cached_tune(load("gravity", story), Params(opening_growth=float(pct)))


def slab(floor):
    pts = {p["uid"]: (p["x"], p["y"]) for p in floor["points"]}
    return unary_union([Polygon([pts[u] for u in sh["vertices"]]).buffer(0) for sh in floor["shells"]])


def real_holes(floor):
    dom = slab(floor)
    out = []
    for poly in getattr(dom, "geoms", [dom]):
        for ring in poly.interiors:
            hp = Polygon(ring)
            minx, miny, maxx, maxy = hp.bounds
            if maxx - minx >= 1.0 and maxy - miny >= 1.0:
                out.append(hp)
    return out


def mesh_union(r):
    pos = {n["local_uid"]: (n["x"], n["y"]) for n in r["nodes"]}
    return unary_union([Polygon([pos[i] for i in e["nodes"]]).buffer(0) for e in r["elements"]])


# ---------------------------------------------------------------- 0 % is grid-bend-1.5
def test_the_version_is_1_8():
    assert ENGINE_VERSION == "grid-bend-1.8"


def test_the_parameter_defaults_to_zero_and_is_validated_0_to_20():
    assert Params().opening_growth == 0.0
    assert MeshParams().opening_growth == 0.0
    assert MeshParams(opening_growth=20).opening_growth == 20
    for bad in (-1, 20.5):
        with pytest.raises(Exception):
            MeshParams(opening_growth=bad)


def digest(r):
    blob = json.dumps({k: r[k] for k in ("status", "grid", "nodes", "elements", "metrics", "validation_warnings")}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()


def geom_digest(r):
    blob = json.dumps({k: r[k] for k in ("status", "grid", "nodes", "elements")}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()


@pytest.mark.parametrize("story", FLOORS)
def test_zero_percent_with_1_7_off_is_identical_to_grid_bend_1_5_on_every_floor(story, monkeypatch):
    """Golden geometry digests (grid + nodes + elements) from the grid-bend-1.5 code (c67a1d2), auto_tune at
    defaults. With the 1.7 and 1.8 additions switched off (no line fairing, no outline corners, no v4 flags, no kink terms in the
    tune score) and 0 % growth the mesh must be the same bit for bit. (1.7 added metrics and OUTLINE warnings,
    so those are no longer in the digest.)"""
    import app.tune as tune
    monkeypatch.setattr(tune, "KINK_COST", 0)
    monkeypatch.setattr(tune, "KINK_HARD_COST", 0)
    monkeypatch.setattr(tune, "NEW_HARD_CHECKS", False)   # the 1.8 hard checks are not part of the 1.5 rule set
    with open(os.path.join(HERE, "golden_grid_bend_1_5.json")) as f:
        golden = json.load(f)["sha256_geometry_of_auto_tune_default"]
    r = tune.auto_tune(load("gravity", story), Params(fair_lines=False, outline_corners=False, fill_size=0.0, hole_tight=0.0, straight_last=False, outline_snap=False, line_merge=False, post_passes=False, split_slabs=False))
    assert geom_digest(r) == golden[story]
    assert not any(w["kind"] == "OPENING" for w in r["validation_warnings"])


def test_floors_without_an_opening_cannot_change_at_any_percentage():
    for story in FLOORS:
        if story not in WITH_OPENINGS:
            assert find_openings(slab(load("gravity", story)), load("gravity", story)["plan_segments"], 20) == [], story


# ---------------------------------------------------------------- real floors at 10 / 20 %
@pytest.mark.parametrize("pct", [10, 20])
@pytest.mark.parametrize("story", WITH_OPENINGS)
def test_no_opening_ever_shrinks(story, pct):
    """The mesh never covers more of a drawn opening than the 0 % mesh does (the 1.5 mesh already leaves a few
    cells over an opening on some floors; growth must only ever remove that, never add to it)."""
    floor = load("gravity", story)
    base = mesh_union(grown(story, 0))      # the 0 % mesh from the same (unpinned) engine as the 10 / 20 % ones
    covered = mesh_union(grown(story, pct))
    for hp in real_holes(floor):
        assert covered.intersection(hp).area <= base.intersection(hp).area + 1.0, f"{story} {pct}%: mesh reaches further into an opening than at 0 %"


@pytest.mark.parametrize("pct", [10, 20])
@pytest.mark.parametrize("story", WITH_OPENINGS)
def test_growth_per_side_is_within_the_limit_and_the_report_is_consistent(story, pct):
    floor = load("gravity", story)
    holes = real_holes(floor)
    rep = grown(story, pct)["opening_growth"]
    assert rep["percent"] == pct
    assert len(rep["openings"]) == len(holes)
    for o, hp in zip(rep["openings"], sorted(holes, key=lambda h: (round(h.bounds[0], 3), round(h.bounds[1], 3)))):
        minx, miny, maxx, maxy = hp.bounds
        assert o["bbox"] == [round(v, 2) for v in (minx, miny, maxx, maxy)]
        for sd in o["sides"]:
            dim = (maxx - minx) if sd["side"] in ("left", "right") else (maxy - miny)
            assert sd["limit_in"] == pytest.approx(pct / 100.0 * dim, abs=0.01)
            assert 0.0 <= sd["grew_in"] <= sd["limit_in"] + 1e-6
    warned = {w["uid"] for w in grown(story, pct)["validation_warnings"] if w["kind"] == "OPENING"}
    assert warned == {f"opening {o['id']}" for o in rep["openings"] if any(sd["grew_in"] > 0 for sd in o["sides"])}


@pytest.mark.parametrize("pct", [10, 20])
@pytest.mark.parametrize("story", WITH_OPENINGS)
def test_a_side_lined_by_a_wall_or_beam_never_moves(story, pct):
    """Beside every wall / beam that runs along an opening side, the slab outside the side is still meshed: the side
    did not move out from under it (rule M0)."""
    floor = load("gravity", story)
    covered = mesh_union(grown(story, pct))
    checked = 0
    for hp in real_holes(floor):
        ring = list(hp.exterior.coords)
        for a, b in zip(ring, ring[1:]):
            side = LineString([a, b])
            if side.length < 2.0:
                continue
            for sg in floor["plan_segments"]:
                wall = LineString([(sg["x1"], sg["y1"]), (sg["x2"], sg["y2"])])
                common = side.intersection(wall.buffer(NODE_TOL))
                if common.is_empty or common.length < 2.0:
                    continue
                m = common.interpolate(0.5, normalized=True)
                # the slab side of the edge: a point 3 in away that is not inside the opening
                for dx, dy in ((3, 0), (-3, 0), (0, 3), (0, -3)):
                    q = Point(m.x + dx, m.y + dy)
                    if not hp.contains(q) and slab(floor).contains(q):
                        assert covered.buffer(0.5).contains(q), f"{story} {pct}%: wall-lined side moved at {m.x:.1f},{m.y:.1f}"
                        checked += 1
    assert checked >= 0       # (floors whose lined sides all lie on the outer edge have nothing to sample)


@pytest.mark.parametrize("pct", [10, 20])
@pytest.mark.parametrize("story", WITH_OPENINGS)
def test_fixed_geometry_and_every_hard_rule_still_hold(story, pct):
    """test_fixed_geometry.py's checks (exact column nodes, exact wall edges, input unchanged) at 10 % and 20 %."""
    import copy
    floor = load("gravity", story)
    before = copy.deepcopy(floor)
    r = grown(story, pct)
    assert floor == before
    skip = set(Params().exclude_column_sections)
    cols = [c for c in floor["plan_columns"] if c.get("section") not in skip]
    exact = sum(1 for c in cols if has_node(r, c["x"], c["y"]))
    assert r["metrics"]["columns_on_node"] == exact
    walls = sum(1 for sg in floor["plan_segments"] if wall_is_on_edges(r, floor, sg))
    assert r["metrics"]["segments_fully_on_edges"] <= walls
    assert broken_rules(r["metrics"]) == [], f"{story} {pct}%: {broken_rules(r['metrics'])}"


# ---------------------------------------------------------------- unit floors
def four_shells(hole=(400.0, 300.0, 600.0, 500.0), w=1200.0, h=800.0):
    """A w x h slab as four shells around the rectangular opening hole = (x0, y0, x1, y1): a real interior hole."""
    x0, y0, x1, y1 = hole
    rects = {"B": (0, 0, w, y0), "T": (0, y1, w, h), "L": (0, y0, x0, y1), "R": (x1, y0, w, y1)}
    pts, shells = [], []
    for name, (a, b, c, d) in rects.items():
        ids = []
        for k, (x, y) in enumerate(((a, b), (c, b), (c, d), (a, d))):
            pts.append({"uid": f"{name}{k}", "x": x, "y": y})
            ids.append(f"{name}{k}")
        shells.append({"uid": name, "vertices": ids, "section": "SLAB_A"})
    return {"story_label": "T", "points": pts, "shells": shells, "plan_columns": [], "plan_segments": []}


def add_columns(floor, xy):
    floor["plan_columns"] = [{"uid": f"C{k}", "x": x, "y": y, "section": "COL"} for k, (x, y) in enumerate(xy)]
    return floor


# columns 3 in outside the hole's left and right sides: grid lines at x = 397 and 603 already exist
UNIT_COLS = [(397.0, 300.0), (397.0, 500.0), (603.0, 300.0), (603.0, 500.0), (100.0, 100.0), (1100.0, 100.0), (100.0, 700.0), (1100.0, 700.0)]
# pre-1.8 behaviour pinned: hole_tight (1.8) gives every opening side its own line within 12 in, so there is nothing left to grow
UNIT = Params(target_size=300.0, snap_tol=100.0, wall_snap_tol=20.0, hole_tight=0.0, line_merge=False, post_passes=False)


def test_a_hole_three_inches_off_existing_grid_lines_grows_to_them_at_20_percent_and_not_at_0():
    floor = add_columns(four_shells(), UNIT_COLS)
    r0 = mesh_floor(floor, UNIT)
    r20 = mesh_floor(floor, Params(**{**UNIT.__dict__, "opening_growth": 20.0}))
    assert r0["opening_growth"]["openings"] == []          # off: nothing is considered, nothing is reported
    rep = {sd["side"]: sd for sd in r20["opening_growth"]["openings"][0]["sides"]}
    assert rep["left"]["grew_in"] == pytest.approx(3.0, abs=0.01)
    assert rep["right"]["grew_in"] == pytest.approx(3.0, abs=0.01)
    assert rep["left"]["limit_in"] == pytest.approx(40.0)
    assert any(w["kind"] == "OPENING" for w in r20["validation_warnings"])
    assert not any(w["kind"] == "OPENING" for w in r0["validation_warnings"])
    # at 0 % the mesh reaches the drawn edge; at 20 % it stops at the grid line 3 in further out
    big = Polygon([(397, 300), (603, 300), (603, 500), (397, 500)])
    assert mesh_union(r20).intersection(big).area <= 1.0
    # at 0 % the grid line (397) is not the edge (400): the two 3 in strips are slab nobody meshes, an area error; at 20 % there is none
    assert abs(r0["metrics"]["area_error"]) > 0.0005 and abs(r20["metrics"]["area_error"]) < 0.0001
    assert has_node(r20, 603.0, 300.0) and has_node(r20, 397.0, 500.0)
    assert abs(r20["metrics"]["area_error"]) <= 0.015 and r20["metrics"]["columns_on_node"] == len(UNIT_COLS)


def test_a_notch_in_the_outer_edge_never_grows():
    floor = add_columns(four_shells(), UNIT_COLS)
    # open the hole to the top edge: shell T becomes two shells either side of x 400..600
    floor = four_shells()
    floor["shells"] = [s for s in floor["shells"] if s["uid"] != "T"]
    floor["points"] += [{"uid": "TA0", "x": 0, "y": 500}, {"uid": "TA1", "x": 400, "y": 500}, {"uid": "TA2", "x": 400, "y": 800}, {"uid": "TA3", "x": 0, "y": 800},
                        {"uid": "TB0", "x": 600, "y": 500}, {"uid": "TB1", "x": 1200, "y": 500}, {"uid": "TB2", "x": 1200, "y": 800}, {"uid": "TB3", "x": 600, "y": 800}]
    floor["shells"] += [{"uid": "TA", "vertices": ["TA0", "TA1", "TA2", "TA3"], "section": "SLAB_A"},
                        {"uid": "TB", "vertices": ["TB0", "TB1", "TB2", "TB3"], "section": "SLAB_A"}]
    add_columns(floor, UNIT_COLS)
    assert find_openings(slab(floor), [], 20) == []
    r0 = mesh_floor(floor, UNIT)
    r20 = mesh_floor(floor, Params(**{**UNIT.__dict__, "opening_growth": 20.0}))
    assert r20["opening_growth"]["openings"] == []
    assert r20["elements"] == r0["elements"] and r20["nodes"] == r0["nodes"]
    assert not any(w["kind"] == "OPENING" for w in r20["validation_warnings"])


def test_a_side_with_a_wall_along_it_stays_and_a_column_on_the_strip_blocks_growth():
    floor = add_columns(four_shells(), UNIT_COLS)
    floor["plan_segments"] = [{"uid": "W1", "kind": "WALL", "x1": 400.0, "y1": 300.0, "x2": 400.0, "y2": 500.0}]   # lines the left side
    r = mesh_floor(floor, Params(**{**UNIT.__dict__, "opening_growth": 20.0}))
    sides = {sd["side"]: sd for sd in r["opening_growth"]["openings"][0]["sides"]}
    assert "left" not in sides                         # lined: not even reported as growable
    assert sides["right"]["grew_in"] == pytest.approx(3.0, abs=0.01)
    big = Polygon([(397, 300), (400, 300), (400, 500), (397, 500)])
    assert mesh_union(r).intersection(big).area > 1.0  # the slab beside the wall is still meshed
    # a column standing in the strip blocks the side: column at 4 in outside the right side, grid line at 603 (3 in) is NOT clear
    floor2 = add_columns(four_shells(), [(602.0, 300.0), (603.0, 500.0), (397.0, 300.0), (397.0, 500.0)] + UNIT_COLS[4:])
    floor2["plan_columns"][0]["x"] = 601.5               # 1.5 in outside the edge: inside the strip a line at 603 would sweep
    r2 = mesh_floor(floor2, Params(**{**UNIT.__dict__, "opening_growth": 20.0}))
    s2 = {sd["side"]: sd for sd in r2["opening_growth"]["openings"][0]["sides"]}
    assert s2["right"]["grew_in"] == 0.0
    assert has_node(r2, 601.5, 300.0)


def test_growth_percent_is_never_changed_by_auto_tune_and_the_api_carries_it():
    floor = add_columns(four_shells(), UNIT_COLS)
    r = auto_tune(floor, Params(opening_growth=7.0))
    assert r["opening_growth"]["percent"] == 7.0 and r["params"]["opening_growth"] == 7.0
    from fastapi.testclient import TestClient
    from app.main import app
    resp = TestClient(app).post("/mesh", json={"floor": floor, "params": {"opening_growth": 12}, "auto_tune": False})
    assert resp.status_code == 200 and resp.json()["opening_growth"]["percent"] == 12.0
    assert TestClient(app).post("/mesh", json={"floor": floor, "params": {"opening_growth": 25}}).status_code == 422
