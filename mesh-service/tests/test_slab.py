"""
app/slab.py: slab that is left out (by type or by part) and the slab edge tolerance.
Owner 2026-12-24: "DummySlab: leave out, tick to add"; "one distance, both ways": the mesh edge may stop short of the slab edge or go past it by up to this distance.
"""
import copy

import pytest
from shapely.geometry import Point, Polygon
from shapely.ops import unary_union

from conftest import load
from app.engine import Params, mesh_floor, over_openings
from app.mapping import map_mesh
from app.models import MeshParams
from app.slab import _not_reached, prepare


def floor_of(rects, cols=(), segs=(), openings=()):
    """rects = [(x0, y0, x1, y1, section)]; every slab has its own points"""
    pts, shells = [], []
    for k, (x0, y0, x1, y1, sec) in enumerate(rects):
        ids = []
        for j, (x, y) in enumerate(((x0, y0), (x1, y0), (x1, y1), (x0, y1))):
            ids.append(f"p{k}{j}")
            pts.append({"uid": ids[-1], "x": x, "y": y})
        shells.append({"uid": f"S{k}", "vertices": ids, "section": sec})
    return {"story_label": "T", "points": pts, "shells": shells, "openings": list(openings),
            "plan_columns": [{"uid": f"C{i}", "x": x, "y": y, "section": "COL"} for i, (x, y) in enumerate(cols)],
            "plan_segments": [{"uid": f"W{i}", "kind": "WALL", "x1": a, "y1": b, "x2": c, "y2": d} for i, (a, b, c, d) in enumerate(segs)]}


def slab(f):
    P = {q["uid"]: (q["x"], q["y"]) for q in f["points"]}
    return unary_union([Polygon([P[u] for u in s["vertices"]]) for s in f["shells"]])


GRID = [(x, y) for x in (10, 400, 790) for y in (10, 400, 790)]


def test_nothing_asked_for_gives_the_same_floor():
    f = floor_of([(0, 0, 800, 800, "A")], GRID)
    g, notes = prepare(f, Params())
    assert g is f and notes == []


def test_a_slab_type_is_left_out_with_the_columns_that_stand_on_it_alone_and_they_are_reported():
    f = floor_of([(0, 0, 800, 800, "A"), (800, 0, 1600, 800, "DummySlab")], GRID + [(800, 400), (1200, 400)])
    was = copy.deepcopy(f)
    g, notes = prepare(f, Params(exclude_sections=["DummySlab"]))
    assert f == was
    assert [s["uid"] for s in g["shells"]] == ["S0"]
    assert {c["uid"] for c in g["plan_columns"]} == {f"C{i}" for i in range(10)}          # (800, 400) is on the edge of the slab that stays
    assert [n["uid"] for n in notes if n["kind"] == "COLUMN"] == ["C10"]
    assert any(n["kind"] == "SHELL" and "DummySlab" in n["reason"] for n in notes)


def test_one_slab_part_is_left_out_by_its_name_and_the_mesh_succeeds():
    f = floor_of([(0, 0, 800, 800, "A"), (800, 0, 1600, 800, "A")], GRID + [(1200, 400)], [(1300, 100, 1300, 500)])
    r = mesh_floor(f, Params(exclude_slab_uids=["S1"]))
    assert r["status"] == "SUCCEEDED"
    assert 790 <= max(n["x"] for n in r["nodes"]) <= 800          # the outer line may stand on the columns 10 in inside the edge
    assert r["metrics"]["columns_on_node"] == r["metrics"]["columns_total"] == 9
    assert r["params"]["exclude_slab_uids"] == ["S1"]
    assert {w["uid"] for w in r["validation_warnings"]} >= {"C9", "W0"}


def test_all_slab_left_out_is_a_clear_refusal():
    r = mesh_floor(floor_of([(0, 0, 800, 800, "A")], GRID), Params(exclude_sections=["A"]))
    assert r["status"] == "REJECTED" and "left out" in r["rejection_reason"]


def test_the_slab_edge_goes_in_to_the_column_line_within_the_tolerance_and_not_beyond_it():
    f = floor_of([(0, 0, 800, 800, "A")], GRID)
    g, notes = prepare(f, Params(edge_tol=12.0))
    assert slab(g).bounds == pytest.approx((10, 10, 790, 790))
    assert sum(n["kind"] == "SLAB" for n in notes) == 4
    g, notes = prepare(f, Params(edge_tol=9.0))
    assert slab(g).bounds == (0, 0, 800, 800) and notes == []


def test_the_slab_edge_goes_out_to_columns_that_stand_outside_it():
    f = floor_of([(0, 0, 800, 800, "A")], [(-8, 200), (-8, 600), (400, 400)])
    g, _ = prepare(f, Params(edge_tol=12.0))
    assert slab(g).bounds == pytest.approx((-8, 0, 800, 800))


def test_no_column_and_no_wall_end_is_left_outside_when_the_edge_goes_in():
    f = floor_of([(0, 0, 800, 800, "A")], [(4, 200), (11, 600), (400, 400)], [(400, 6, 400, 300)])
    g, _ = prepare(f, Params(edge_tol=12.0))
    s = slab(g)
    assert s.bounds == pytest.approx((4, 6, 800, 800))
    assert all(s.buffer(0.01).covers(Point(q)) for q in ((4, 200), (11, 600), (400, 6)))


def test_an_edge_with_a_wall_on_it_stays():
    f = floor_of([(0, 0, 800, 800, "A")], [(10, 400), (400, 400)], [(0, 100, 0, 700)])
    assert slab(prepare(f, Params(edge_tol=12.0))[0]).bounds[0] == 0


def test_a_small_step_in_the_edge_goes_and_a_large_one_stays():
    f = floor_of([(0, 0, 800, 400, "A"), (0, 400, 790, 1200, "A")], [(400, 400)])
    assert slab(prepare(f, Params(edge_tol=12.0))[0]).bounds[2] == pytest.approx(790) or len(slab(prepare(f, Params(edge_tol=12.0))[0]).simplify(0.01).exterior.coords) == 5
    f = floor_of([(0, 0, 800, 400, "A"), (0, 400, 760, 1200, "A")], [(400, 400)])
    assert prepare(f, Params(edge_tol=12.0))[1] == []


def test_two_slabs_beside_each_other_stay_together_and_nothing_moves_further_than_the_tolerance():
    f = floor_of([(0, 0, 400, 800, "A"), (400, 0, 800, 500, "B"), (400, 500, 800, 800, "C")], GRID)
    g, _ = prepare(f, Params(edge_tol=30.0))
    s = slab(g)
    assert s.geom_type == "Polygon" and not s.interiors and s.bounds == pytest.approx((10, 10, 790, 790))
    was = {q["uid"]: (q["x"], q["y"]) for q in f["points"]}
    assert all(abs(q["x"] - was[q["uid"]][0]) <= 30 and abs(q["y"] - was[q["uid"]][1]) <= 30 for q in g["points"])


def test_the_names_and_the_order_of_the_input_do_not_matter():
    f = floor_of([(0, 0, 400, 800, "A"), (400, 0, 800, 790, "B")], GRID)
    h = copy.deepcopy(f)
    for k in ("shells", "plan_columns", "points"):
        h[k].reverse()
    for c in h["plan_columns"]:
        c["uid"] = "z" + c["uid"]
    a, b = (slab(prepare(q, Params(edge_tol=12.0))[0]) for q in (f, h))
    assert a.symmetric_difference(b).area < 1e-6


def test_the_mesh_follows_the_moved_edge_and_says_so():
    f = floor_of([(0, 0, 800, 800, "A")], GRID)
    r = mesh_floor(f, Params(edge_tol=12.0))
    assert r["metrics"]["element_count"] == 4 and min(n["x"] for n in r["nodes"]) == pytest.approx(10)
    assert any(w["kind"] == "SLAB" for w in r["validation_warnings"]) and r["params"]["edge_tol"] == 12.0


def test_the_api_has_the_two_settings_with_12_in_as_default():
    assert MeshParams().edge_tol == 12.0 and MeshParams().exclude_slab_uids == []
    assert Params().edge_tol is None          # the engine by itself: the slab as modelled
    for bad in (-1, 121):
        with pytest.raises(Exception):
            MeshParams(edge_tol=bad)


def test_a_mesh_is_copied_to_another_level_with_the_same_slab_left_out_and_the_same_edge():
    f = floor_of([(0, 0, 800, 800, "A"), (800, 0, 1600, 800, "DummySlab")], GRID + [(1200, 400)])
    p = Params(exclude_sections=["DummySlab"], edge_tol=12.0)
    r = mesh_floor(f, p)
    g = copy.deepcopy(f)
    g["story_label"] = "U"
    m = map_mesh({"nodes": r["nodes"], "elements": r["elements"]}, f, g, p)
    assert m["status"] == "SUCCEEDED", m["rejection_reason"]
    assert [(n["x"], n["y"]) for n in m["nodes"]] == [(n["x"], n["y"]) for n in r["nodes"]]
    assert m["params"]["edge_tol"] == 12.0 and any(w["uid"] == "C9" for w in m["validation_warnings"])


# ---- pockets in the slab edge and pieces that stand out
def ring_floor(ring, cols=(), segs=()):
    f = floor_of([], cols, segs)
    f["points"] = [{"uid": f"q{i}", "x": float(x), "y": float(y)} for i, (x, y) in enumerate(ring)]
    f["shells"] = [{"uid": "S", "vertices": [f"q{i}" for i in range(len(ring))], "section": "A"}]
    return f


POCKET = [(0, 0), (1200, 0), (1200, 900), (0, 900), (0, 500), (55, 500), (55, 410), (0, 410)]          # 90 in long, 55 in deep, as on l04
TAB = [(0, 0), (1200, 0), (1200, 900), (0, 900), (0, 500), (-55, 500), (-55, 410), (0, 410)]
INNER = [(300, 300), (300, 600), (700, 300), (700, 600), (1000, 300), (1000, 600)]


@pytest.mark.parametrize("ring", [POCKET, TAB], ids=["pocket", "piece that stands out"])
def test_the_edge_goes_straight_on_past_a_pocket_no_deeper_than_the_tolerance(ring):
    f = ring_floor(ring, INNER)
    g, notes = prepare(f, Params(edge_tol=60.0))
    assert slab(g).equals(Polygon([(0, 0), (1200, 0), (1200, 900), (0, 900)])) and len(notes) == 1 and "55 in" in notes[0]["reason"]
    g, notes = prepare(f, Params(edge_tol=50.0))
    assert slab(g).area == slab(f).area and notes == []


def test_a_pocket_in_a_leaning_edge_is_passed_too():
    from shapely import affinity
    turned = [tuple(q) for q in affinity.rotate(Polygon(POCKET), 8, origin=(0, 0)).exterior.coords[:-1]]
    g, notes = prepare(ring_floor(turned), Params(edge_tol=60.0))
    assert len(notes) == 1 and slab(g).area == pytest.approx(1200 * 900, abs=1.0)


@pytest.mark.parametrize("feature", ["column", "wall"])
def test_a_piece_with_a_column_or_a_wall_on_it_stays(feature):
    cols, segs = INNER + ([(-40, 455)] if feature == "column" else []), [(-40, 420, -40, 490)] if feature == "wall" else []
    f = ring_floor(TAB, cols, segs)
    g, _ = prepare(f, Params(edge_tol=60.0))
    x = -40
    assert slab(g).buffer(1.0).covers(Point(x, 455))


def test_a_rounded_edge_and_a_corner_of_the_slab_stay_as_drawn():
    import math
    arc = [(600 + 600 * math.cos(math.radians(a)), 600 * math.sin(math.radians(a))) for a in range(0, 181, 15)]
    f = ring_floor([(0, -500), (1200, -500), *arc])
    g, notes = prepare(f, Params(edge_tol=60.0))
    assert slab(g).equals(slab(f)) and notes == []


def test_the_side_of_a_pocket_sets_no_mesh_node_once_it_is_within_the_tolerance():
    """With 12 in the mesh turns to the side of the pocket (y = 410); with 60 in nothing of the mesh stands there."""
    f = ring_floor(POCKET, INNER)
    near, far = (mesh_floor(f, Params(edge_tol=t)) for t in (12.0, 60.0))
    at_side = lambda r: sum(min(abs(n["y"] - 410), abs(n["y"] - 500)) < 1 for n in r["nodes"])
    assert at_side(near) >= 1 and at_side(far) == 0
    assert far["metrics"]["columns_on_node"] == far["metrics"]["columns_total"] == 6


def test_a_column_beside_the_slab_that_stays_keeps_its_node_within_the_tolerance():
    """It stands on the slab that is left out, 10 in from the slab that stays: the hand meshes have a node there. One 60 in away goes."""
    f = floor_of([(0, 0, 800, 800, "A"), (800, 0, 1600, 800, "DummySlab")], [*GRID, (810, 400), (860, 200)])
    p = Params(exclude_sections=["DummySlab"], edge_tol=12.0)
    g, notes = prepare(f, p)
    at = {(c["x"], c["y"]) for c in g["plan_columns"]}
    assert (810, 400) in at and (860, 200) not in at and [n["x"] for n in notes if n["kind"] == "COLUMN"] == [860]
    assert {(c["x"], c["y"]) for c in prepare(f, Params(exclude_sections=["DummySlab"], edge_tol=0.0))[0]["plan_columns"]} == set(GRID)
    r = mesh_floor(f, p)
    assert r["metrics"]["columns_on_node"] == r["metrics"]["columns_total"] == 10


@pytest.mark.parametrize("tol", [12.0, 24.0, 60.0])
def test_the_joint_between_two_slabs_stays_open_at_every_tolerance(tol):
    """Two slabs 3 in apart. Beside the joint the edge of the first one steps back 21 in, and two columns stand on the line of the second one: the step went out to
    them and touched the corner of the second slab (as on l01), and the mesh ran on over the joint."""
    f = ring_floor([(0, 0), (1200, 0), (1200, 380), (700, 380), (700, 401), (0, 401)], [(300, 200), (800, 404), (1100, 404), (300, 600)])
    more = [(0, 404), (700, 404), (700, 900), (0, 900)]
    f["points"] += [{"uid": f"r{i}", "x": float(x), "y": float(y)} for i, (x, y) in enumerate(more)]
    f["shells"].append({"uid": "R", "vertices": [f"r{i}" for i in range(4)], "section": "A"})
    g, _ = prepare(f, Params(edge_tol=tol))
    parts = sorted(slab(g).geoms, key=lambda q: q.bounds[1])
    assert len(parts) == 2 and parts[0].distance(parts[1]) >= 3.0 - 0.05
    r = mesh_floor(f, Params(edge_tol=tol))
    assert r["status"] == "SUCCEEDED" and len(r["slabs"]) == 2


# ------------------------------------------------------------------ found by the review of 2026-12-24
INSIDE = [(x, y) for x in (300, 700, 1100) for y in (150, 450, 750)]


def box_at(x0, y0, x1, y1, uid="O1"):
    return {"uid": uid, "vertices": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]}


@pytest.mark.parametrize("at, tol", [((840, 840), 12.0), ((840, 840), 60.0)])
def test_a_column_no_edge_can_go_out_to_is_named(at, tol):
    """It stands on left-out slab beside the CORNER of the slab that stays, further off than REACH: no stretch of edge reaches it."""
    f = floor_of([(0, 0, 800, 800, "A"), (800, 0, 1600, 1600, "Dummy")], GRID + [at])
    p = Params(exclude_sections=["Dummy"], edge_tol=tol)
    _, notes = prepare(f, p)
    assert [n["uid"] for n in notes if n["kind"] == "COLUMN"] == ["C9"]
    r = mesh_floor(f, p)
    assert r["status"] == "SUCCEEDED" and r["metrics"]["columns_on_node"] == r["metrics"]["columns_total"] == 9


# ------------------------------------------------------------------ the slab goes out to a column on left-out slab (owner 2026-12-24: "reach them")
def dummy_beside(at):
    """A slab that stays, 800 x 800, with DummySlab to its right and above it, and one more column on the DummySlab."""
    cols = [c for c in GRID if c != (790, 790)]          # none at the corner: two columns 25 in apart cannot both be nodes
    return floor_of([(0, 0, 800, 800, "A"), (800, 0, 1600, 800, "Dummy"), (0, 800, 1600, 1600, "Dummy")], cols + [at])


@pytest.mark.parametrize("at, points", [((808, 808), 4), ((821, 600), 5), ((600, 824), 5), ((815, 795), 4)])
def test_the_slab_goes_out_to_a_column_on_left_out_slab(at, points):
    """A slab corner that near goes to the column, else the edge beside it bends out to it. The drawn edge stays everywhere else."""
    f = dummy_beside(at)
    before = copy.deepcopy(f)
    p = Params(exclude_sections=["Dummy"], edge_tol=12.0)
    g, notes = prepare(f, p)
    assert f == before
    assert at in {(c["x"], c["y"]) for c in g["plan_columns"]} and not [n for n in notes if n["kind"] == "COLUMN"]
    assert [n["reason"] for n in notes if n["kind"] == "SLAB" and "C8" in n["reason"]] or slab(g).distance(Point(at)) == 0
    assert len(slab(g).exterior.coords) - 1 <= points and slab(g).distance(Point(at)) <= 1.0
    assert slab(g).symmetric_difference(slab(prepare(dummy_beside((1500, 1500)), p)[0])).area <= 0.5 * 24.0 * 1700
    r = mesh_floor(f, p)
    m = r["metrics"]
    assert r["status"] == "SUCCEEDED" and m["columns_on_node"] == m["columns_total"] == 9
    assert any(abs(n["x"] - at[0]) < 0.01 and abs(n["y"] - at[1]) < 0.01 for n in r["nodes"])


@pytest.mark.parametrize("at, more", [((825.5, 600), {}), ((821, 600), {"edge_tol": 0.0}), ((821, 600), {"exclude_column_uids": ["C8"]})])
def test_the_slab_stays_as_drawn_for_a_column_further_off_or_not_wanted_or_with_no_tolerance(at, more):
    p = Params(**{"exclude_sections": ["Dummy"], "edge_tol": 12.0, **more})
    g, notes = prepare(dummy_beside(at), p)
    assert at not in {(c["x"], c["y"]) for c in g["plan_columns"]} and [n["uid"] for n in notes if n["kind"] == "COLUMN"] == ["C8"]
    assert len(slab(g).exterior.coords) - 1 == 4


def test_a_column_off_the_joint_of_two_slab_objects_opens_no_wedge_between_them():
    """The corner of S0 lies on the side of the slab object below it. It may go to the column only when the joint of the two stays closed."""
    f = floor_of([(0, 400, 800, 800, "A"), (0, 0, 1200, 400, "A"), (800, 400, 1200, 800, "Dummy")], [*[c for c in GRID if c != (790, 790)], (815, 415)])
    g, notes = prepare(f, Params(exclude_sections=["Dummy"], edge_tol=12.0))
    whole = slab(g)
    assert whole.geom_type == "Polygon" and len(whole.interiors) == 0
    P = {q["uid"]: (q["x"], q["y"]) for q in g["points"]}
    parts = [Polygon([P[u] for u in s["vertices"]]) for s in g["shells"]]
    assert sum(q.area for q in parts) == pytest.approx(whole.area, abs=1.0)          # none over the other
    assert (sum(q.length for q in parts) - whole.length) / 2 >= 800 - 48


# ---- the reach step, from the review of 2026-12-24
EDGE = [(x, y) for x in (0, 400, 800) for y in (0, 400, 800)]          # columns on the drawn edge: no edge moves by itself
BESIDE = [(800, 0, 1600, 800, "Dummy"), (0, 800, 1600, 1600, "Dummy")]
DUMMY = Params(exclude_sections=["Dummy"], edge_tol=12.0)


def shaped(rings, cols, openings=()):
    """rings = [(points, section)]"""
    f = floor_of([], cols, openings=openings)
    for k, (ring, sec) in enumerate(rings):
        f["points"] += [{"uid": f"p{k}_{i}", "x": float(x), "y": float(y)} for i, (x, y) in enumerate(ring)]
        f["shells"].append({"uid": f"S{k}", "vertices": [f"p{k}_{i}" for i in range(len(ring))], "section": sec})
    return f


def drawn(f):
    return slab({**f, "shells": [s for s in f["shells"] if s["section"] == "A"]})


def lost(f, g):
    return drawn(f).difference(slab(g)).area


def kept(g, at):
    """The column at this place keeps its node: it stands on the slab, and no note says otherwise."""
    return at in {(c["x"], c["y"]) for c in g["plan_columns"]} and slab(g).distance(Point(at)) <= 1.0


@pytest.mark.parametrize("points", [["z", "p00"], ["n1", "n2", "p00"], ["p00", "p01", "p02", "p03", "p00", "z", "z"]])
def test_a_slab_object_with_a_poor_outline_elsewhere_stops_no_reach(points):
    f = floor_of([(0, 0, 800, 800, "A"), *BESIDE, (-900, 0, 0, 800, "A")], [*EDGE, (815, 600)])
    f["points"].append({"uid": "z", "x": 5.0, "y": 5.0})
    f["shells"].append({"uid": "Z", "vertices": points, "section": "A"})
    g, _ = prepare(f, DUMMY)
    assert kept({**g, "shells": [s for s in g["shells"] if s["uid"] != "Z"]}, (815, 600))


def mirrored(f):
    g = copy.deepcopy(f)
    for q in g["points"] + g["plan_columns"]:
        q["x"] = -q["x"]
    return g


def test_a_column_in_a_corner_between_two_slab_objects_is_reached_however_the_slab_was_drawn():
    """Both sides are as near; only one of them can bend out."""
    f = floor_of([(0, 0, 800, 600, "A"), (800, 0, 1000, 200, "A"), (800, 200, 1000, 600, "Dummy")], [(820, 220), (0, 0), (400, 0), (800, 0), (1000, 0), (0, 600), (800, 600)])
    turned = {**f, "shells": [{**s, "vertices": s["vertices"][::-1]} for s in f["shells"]]}
    a, b, c = (prepare(x, DUMMY)[0] for x in (f, turned, mirrored(f)))
    assert kept(a, (820, 220)) and kept(b, (820, 220)) and kept(c, (-820, 220))
    assert slab(a).symmetric_difference(slab(b)).area < 1.0 and slab(a).area == pytest.approx(slab(c).area, abs=1.0)


def test_a_slab_corner_goes_to_a_column_only_when_no_more_slab_is_lost_than_the_tolerance_allows():
    """The column stands 24 in from the corner but 20 in further down: 55 sq ft were cut off. The side bends out instead."""
    f = floor_of([(0, 0, 800, 800, "A"), *BESIDE], [(0, 0), (400, 0), (800, 0), (0, 400), (400, 400), (0, 800), (813, 780)])
    g, _ = prepare(f, DUMMY)
    assert kept(g, (813, 780)) and lost(f, g) < 1.0


def test_a_column_off_a_corner_is_reached_when_both_edges_went_in():
    f = floor_of([(0, 0, 800, 800, "A"), *BESIDE], [*[c for c in GRID if c != (790, 790)], (816.5, 816.5)])
    assert kept(prepare(f, DUMMY)[0], (816.5, 816.5))


def test_a_reached_column_keeps_its_node_when_the_next_one_is_reached():
    f = floor_of([(0, 0, 800, 800, "A"), *BESIDE], [*EDGE, (40, 818), (74, 819)])
    g, notes = prepare(f, DUMMY)
    assert kept(g, (40, 818)) and kept(g, (74, 819)) and not [n for n in notes if n["kind"] == "COLUMN"]


def test_the_reach_opens_no_wedge_over_a_side_that_is_no_corner_of_the_other_slab_object():
    """S0 has a point 40 in before its corner: only 40 in of joint were lost, which passed, and 218 sq in of slab with them."""
    f = shaped([([(0, 400), (760, 400), (800, 400), (800, 800), (0, 800)], "A"), ([(0, 0), (1200, 0), (1200, 400), (0, 400)], "A"), ([(800, 400), (1200, 400), (1200, 800), (800, 800)], "Dummy")],
               [(0, 0), (400, 0), (1200, 0), (0, 400), (0, 800), (400, 800), (800, 800), (1200, 400), (815, 415)])
    g, _ = prepare(f, DUMMY)
    assert kept(g, (815, 415)) and lost(f, g) < 1.0


def test_a_side_that_another_slab_object_lies_along_further_on_bends_out_only_where_it_is_free():
    f = floor_of([(0, 0, 800, 400, "A"), (0, 400, 600, 800, "A"), (600, 400, 800, 800, "Dummy")],
                 [(0, 0), (400, 0), (800, 0), (0, 400), (400, 400), (800, 400), (0, 800), (400, 800), (600, 800), (700, 421)])
    g, _ = prepare(f, DUMMY)
    assert kept(g, (700, 421)) and lost(f, g) < 1.0 and len(slab(g).interiors) == 0


@pytest.mark.parametrize("at", [(816, 816), (820, 400)])
def test_a_column_beside_one_that_has_its_node_is_named_and_not_reached(at):
    """Closer than REACH to a column on the slab: two nodes that near left 46 sq ft without mesh at the corner and one of them without its node."""
    f = floor_of([(0, 0, 800, 800, "A"), *BESIDE], [*EDGE, at])
    g, notes = prepare(f, DUMMY)
    assert not kept(g, at) and [n["uid"] for n in notes if n["kind"] == "COLUMN"] == ["C9"] and slab(g).equals(drawn(f))


def test_the_reach_covers_no_opening_on_the_left_out_slab():
    at = (821, 600)
    opening = {"uid": "O1", "vertices": [[802, 560], [815, 560], [815, 640], [802, 640]]}
    cols = [c for c in GRID if c != (790, 790)]
    g, _ = prepare(floor_of([(0, 0, 800, 800, "A"), *BESIDE], [*cols, at], openings=[opening]), DUMMY)
    assert slab(g).intersection(Polygon(opening["vertices"])).area <= 1.0


def test_a_column_is_reached_beside_a_corner_that_both_edges_took_in():
    """The side bends out and no slab is lost, yet it was refused: the corner had gone in by the tolerance both ways before."""
    f = floor_of([(0, 0, 800, 800, "A"), *BESIDE], [*[c for c in GRID if c != (790, 790)], (815, 770)])
    assert kept(prepare(f, DUMMY)[0], (815, 770))


def test_a_column_an_edge_went_out_to_is_not_lost_to_the_next_reach():
    f = floor_of([(0, 0, 800, 800, "A"), *BESIDE], [*[c for c in EDGE if c != (800, 800)], (700, 810), (818, 790)])
    g, _ = prepare(f, DUMMY)
    assert kept(g, (700, 810)) and kept(g, (818, 790))


@pytest.mark.parametrize("gap, reached", [(400, True), (90, True), (70, False)])
def test_left_out_slab_between_two_slabs_is_a_joint_only_when_it_is_narrow(gap, reached):
    f = floor_of([(0, 0, 800, 800, "A"), (800, 0, 800 + gap, 800, "Dummy"), (800 + gap, 0, 2000, 800, "A")], [(0, 0), (400, 0), (800, 0), (0, 400), (400, 400), (0, 800), (400, 800), (800, 800), (820, 400)])
    g, _ = prepare(f, DUMMY)
    parts = list(slab(g).geoms)
    assert kept(g, (820, 400)) == reached and len(parts) == 2 and parts[0].distance(parts[1]) >= 60.0


def test_the_reach_does_not_depend_on_names_and_order():
    f = dummy_beside((821, 600))
    f["plan_columns"].append({"uid": "Z", "x": 819, "y": 300, "section": "COL"})
    back = {**f, **{k: f[k][::-1] for k in ("points", "shells", "plan_columns")}}
    p = Params(exclude_sections=["Dummy"], edge_tol=12.0)
    a, b = (slab(prepare(x, p)[0]) for x in (f, back))
    assert a.equals(b) and all(a.distance(Point(q)) <= 1.0 for q in ((821, 600), (819, 300)))


@pytest.mark.parametrize("story, at", [("p01", (-2025.8, -1356.4)), ("l03", (1310.2, 2187.8))])
def test_the_two_columns_the_hand_meshes_reach_keep_their_node(story, at):
    f = load("gravity", story)
    f["plan_columns"] = load("target", story)["plan_columns"]
    g, notes = prepare(f, Params(exclude_sections=["DummySlab"], edge_tol=12.0))
    assert any(abs(c["x"] - at[0]) < 0.1 and abs(c["y"] - at[1]) < 0.1 for c in g["plan_columns"])
    assert sum("which stands on slab that is left out" in n["reason"] for n in notes) == 1 and slab(g).distance(Point(at)) <= 1.0


def test_no_wedge_opens_between_two_slab_objects():
    """A step 40 in long between two slab objects moved 10 in out to a column, and the long side of the object beside it leaned."""
    cols = [(420, 0), (720, 0), (420, 540), (720, 290), (60, 0), (60, 290), (60, 540), (420, 290)]
    f = floor_of([(0, -40, 420, 300, "A"), (0, 300, 420, 540, "A"), (420, -40, 720, 300, "A"), (420, 300, 760, 540, "A")], cols)
    g, _ = prepare(f, Params(edge_tol=12.0))
    ring = list(slab(g).exterior.coords)
    assert len(slab(g).interiors) == 0
    assert all(min(abs(a[0] - b[0]), abs(a[1] - b[1])) < 0.5 for a, b in zip(ring, ring[1:]))          # every edge still runs along x or y


@pytest.mark.parametrize("story", ["l03", "l04", "l05_t1t2"])
def test_no_hole_opens_or_closes_on_a_floor_with_separate_slabs(story):
    """L04 at 60 in: the check for new holes only looked at a floor of one slab, and a slit of 540 sq in between two slab objects became an opening."""
    f = load("gravity", story)
    for s in f["shells"]:
        s.setdefault("vertices", s.get("corners"))
    holes = [sum(len(k.interiors) for k in slab(prepare(f, Params(edge_tol=tol))[0]).geoms) for tol in (None, 12.0, 24.0, 60.0)]
    assert len(set(holes)) == 1, holes


@pytest.mark.parametrize("ring, cols, opening", [
    ([(0, 0), (1200, 0), (1200, 900), (0, 900), (0, 600), (-100, 600), (-100, 300), (0, 300)], INSIDE, box_at(-90, 350, -10, 550)),          # on a tab
    ([(0, 0), (1200, 0), (1200, 900), (0, 900)], [(100, y) for y in (100, 450, 800)] + INSIDE, box_at(20, 200, 80, 400)),                    # between the edge and the column line
])
def test_the_edge_tolerance_never_takes_the_slab_around_an_opening(ring, cols, opening):
    f = ring_floor(ring, cols)
    f["openings"] = [opening]
    g, _ = prepare(f, Params(edge_tol=120.0))
    q = Polygon(opening["vertices"])
    assert slab(g).intersection(q).area == pytest.approx(q.area, rel=1e-6)


def test_no_thin_strip_is_left_between_an_opening_and_an_edge_that_goes_out():
    f = floor_of([(0, 0, 1200, 900, "A")], [(-10, y) for y in (100, 450, 800)] + INSIDE, openings=[box_at(0, 200, 200, 400)])
    was, now = (mesh_floor(f, Params(edge_tol=t))["metrics"] for t in (None, 12.0))
    assert now["thin_strips"] <= was["thin_strips"] and now["element_count"] <= was["element_count"]


def test_a_mirrored_floor_gets_the_mirrored_edges():
    """Two moves that rule each other out: the smaller one goes first, whichever side it is on (they went from west to east)."""
    f = floor_of([(-8, -8, 240, 240, "A"), (-4, 240, 240, 600, "A")], [(-10, 250)])
    m = {**f, "points": [{**q, "x": -q["x"]} for q in f["points"]], "plan_columns": [{**c, "x": -c["x"]} for c in f["plan_columns"]]}
    a, b = (slab(prepare(q, Params(edge_tol=12.0))[0]) for q in (f, m))
    assert a.symmetric_difference(Polygon([(-x, y) for x, y in b.exterior.coords])).area < 1.0


def test_a_mesh_with_single_parts_left_out_is_copied_to_a_level_with_other_names():
    f = floor_of([(0, 0, 800, 800, "A"), (800, 0, 1600, 800, "A")], GRID + [(1200, 400)])
    g = copy.deepcopy(f)
    g["story_label"] = "U"
    for s in g["shells"]:
        s["uid"] = "U" + s["uid"]
    p = Params(exclude_slab_uids=["S1"], edge_tol=12.0)
    r = mesh_floor(f, p)
    m = map_mesh({"nodes": r["nodes"], "elements": r["elements"]}, f, g, p)
    assert m["status"] == "SUCCEEDED", m["rejection_reason"]
    assert len(m["elements"]) == len(r["elements"]) and m["params"]["exclude_slab_uids"] == ["US1"]


@pytest.mark.parametrize("ring, cols, tol", [
    ([(0, 0), (1200, 0), (1200, 900), (0, 900), (0, 500), (-11, 500), (-11, 410), (0, 410)], [(11, 100), (11, 800)], 12.0),
    ([(0, 0), (1200, 0), (1200, 900), (0, 900), (0, 500), (-55, 500), (-55, 410), (0, 410)], [(50, 100), (50, 455), (50, 800)], 60.0),
])
def test_both_edge_steps_together_stay_within_the_tolerance(ring, cols, tol):
    """A tab was cut off and then the edge went in to the column line: 22 in from the drawn edge with a tolerance of 12."""
    f = ring_floor(ring, cols + INSIDE)
    now = slab(prepare(f, Params(edge_tol=tol))[0])
    assert max(now.distance(Point(q)) for q in slab(f).exterior.coords) <= tol * 2 ** 0.5 + 0.2          # at a corner the two directions add up


def test_a_side_that_leans_a_hair_still_lets_the_edge_move():
    """l04: the slab sides beside a stretch lean a little, so a sliver of a few sq in changed outside the strip and all its moves were refused."""
    f = floor_of([(0, 0, 400, 600, "A"), (400, 0, 800, 600, "A")], [(200, 610), (600, 610), (200, 10), (600, 10)])
    for q in f["points"]:
        q["y"] += {"p02": 0.0, "p03": 0.0}.get(q["uid"], 0.0)
        q["x"] += {"p03": -0.8, "p12": 0.8}.get(q["uid"], 0.0)
    was = slab(f).bounds[3]
    assert slab(prepare(f, Params(edge_tol=12.0))[0]).bounds[3] == pytest.approx(was + 10, abs=0.1)


def test_no_thin_strip_beside_a_hole_between_the_slab_objects():
    """The hole is 30 in inside the edge and a column line 20 in: the edge went in and left 10 in."""
    cols = [(20, y) for y in (100, 450, 800)] + [(x, y) for x in (400, 800, 1190) for y in (100, 450, 800)]
    f = floor_of([(0, 0, 1200, 300, "A"), (0, 300, 30, 600, "A"), (230, 300, 1200, 600, "A"), (0, 600, 1200, 900, "A")], cols)
    now = slab(prepare(f, Params(edge_tol=24.0))[0])
    assert Polygon(now.interiors[0]).distance(now.exterior) >= 24.0 - 0.1


def test_a_column_the_edge_did_not_reach_has_a_reason_of_its_own():
    """Both columns stand on left-out slab. One is far from the slab that stays; the edge may go out to the other one, and here it cannot."""
    far = floor_of([(0, 0, 800, 800, "A"), (800, 0, 1600, 800, "DummySlab")], [*GRID, (860, 200)])
    _, notes = prepare(far, Params(exclude_sections=["DummySlab"], edge_tol=12.0))
    assert [n["reason"] for n in notes if n["kind"] == "COLUMN"] == ["stands on slab that is left out: no node for it"]
    near = floor_of([(0, 0, 800, 800, "A")], [(400, 400), (820, 400)], [(815, 100, 815, 300)])
    notes = []
    kept = _not_reached(near, {("COLUMN", "C1"), ("WALL", "W0")}, notes)
    assert [c["uid"] for c in kept["plan_columns"]] == ["C0"] and kept["plan_segments"] == []
    assert [n["uid"] for n in notes] == ["C1", "W0"] and all("the mesh edge did not reach it" in n["reason"] for n in notes)


def test_an_empty_trial_covers_no_opening():
    """A target floor stopped the engine when a trial had no element left."""
    holes = [Point(0, 0).buffer(5), Point(50, 0).buffer(5)]
    assert over_openings({}, [], holes) == [0.0, 0.0] and over_openings({}, [], holes, each=True) == [[], []]
