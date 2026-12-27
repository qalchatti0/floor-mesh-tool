"""Openings given with the floor (app/openings.py), cut into the finished mesh (app/cutin.py)."""
import copy

import pytest
from shapely.geometry import Point, Polygon

from app.engine import Params, mesh_floor
from app.mapping import layout_compare, map_mesh
from app.models import Floor
from app.openings import opening_polys, pieces, slab_domain, snap_out

P = Params(target_size=300, snap_tol=100, wall_snap_tol=20)


def grid(cols=5, rows=4, bay=300.0):
    """A plain slab with a column at every crossing, one bay in from the edges."""
    w, h = bay * (cols + 1), bay * (rows + 1)
    pts = [("1", 0, 0), ("2", w, 0), ("3", w, h), ("4", 0, h)]
    return {"story_label": "T", "points": [{"uid": u, "x": x, "y": y} for u, x, y in pts], "shells": [{"uid": "S1", "vertices": ["1", "2", "3", "4"], "section": "SLAB"}],
            "plan_columns": [{"uid": f"C{i}{j}", "x": bay * i, "y": bay * j, "section": "COL"} for i in range(1, cols + 1) for j in range(1, rows + 1)], "plan_segments": []}


def hole(x0, y0, x1, y1, uid="A1"):
    return {"uid": uid, "vertices": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]}


def with_holes(*hs):
    return {**grid(), "openings": list(hs)}


def cells(r):
    at = {n["local_uid"]: (n["x"], n["y"]) for n in r["nodes"]}
    return [Polygon([at[u] for u in e["nodes"]]) for e in r["elements"]]


@pytest.fixture(scope="module")
def solid():
    return mesh_floor(grid(), P)


@pytest.fixture(scope="module")
def one_hole():
    return mesh_floor(with_holes(hole(690, 690, 810, 810)), P)


def test_no_openings_is_the_same_mesh(solid):
    r = mesh_floor({**grid(), "openings": []}, P)
    assert r["nodes"] == solid["nodes"] and [e["nodes"] for e in r["elements"]] == [e["nodes"] for e in solid["elements"]]


def test_the_opening_is_open_and_the_rest_is_covered(one_hole):
    h = Polygon([(690, 690), (810, 690), (810, 810), (690, 810)])
    m = one_hole["metrics"]
    assert m["elements_over_openings"] == 0 and m["overlapping_elements"] == 0
    assert sum(q.intersection(h).area for q in cells(one_hole)) < 1.0
    assert abs(sum(q.area for q in cells(one_hole)) - (1800 * 1500 - h.area)) < 1.0


def test_an_opening_costs_its_own_two_lines_each_way_and_nothing_else(solid, one_hole):
    """Until 12-26 the lines ended around the bay (33 elements), with five elements at the columns beside it. At most four may share a node (owner 12-26), so a line through a
    side of the opening goes on to the slab edge: one more line for each of its four sides."""
    assert len(solid["elements"]) == 6 * 5 and len(one_hole["elements"]) == 8 * 7 - 1 and one_hole["metrics"]["crowded_nodes"] == 0
    assert all(abs(q.area - q.envelope.area) < 1.0 for q in cells(one_hole))


def test_every_column_keeps_its_node(one_hole):
    nodes = {(round(n["x"], 2), round(n["y"], 2)) for n in one_hole["nodes"]}
    assert all((c["x"], c["y"]) in nodes for c in grid()["plan_columns"])


def test_the_same_floor_gives_the_same_mesh_and_the_input_is_not_changed(one_hole):
    f = with_holes(hole(690, 690, 810, 810))
    before = copy.deepcopy(f)
    r = mesh_floor(f, P)
    assert f == before and r["nodes"] == one_hole["nodes"]


def test_two_openings_in_any_order():
    a, b = hole(690, 690, 810, 810, "A1"), hole(1000, 350, 1100, 500, "A2")
    r, q = mesh_floor(with_holes(a, b), P), mesh_floor(with_holes(b, a), P)
    assert r["nodes"] == q["nodes"] and [e["nodes"] for e in r["elements"]] == [e["nodes"] for e in q["elements"]] and r["openings"]["cut"] == ["A1", "A2"] and r["metrics"]["elements_over_openings"] == 0


def test_snap_goes_outward_to_a_wall_or_column_only_within_reach():
    wall = [{"uid": "W", "kind": "WALL", "x1": 500, "y1": 0, "x2": 500, "y2": 900}]
    q = Polygon([(530, 200), (700, 200), (700, 400), (530, 400)])
    big, moved = snap_out(q, 45.0, [{"uid": "C", "x": 740, "y": 300}], wall)
    assert big.bounds == (500, 200, 740, 400) and sorted(moved) == [30, 40]
    assert snap_out(q, 20.0, [], wall)[0].bounds == q.bounds


def test_snap_never_covers_a_column():
    """A column close behind the first one: its mesh line would leave a wedge without an element, so the side stays as drawn."""
    q = Polygon([(530, 200), (700, 200), (700, 400), (530, 400)])
    for behind, side in ((740, 700), (790, 720)):          # 20 in behind the first column, then out of reach: the side stops at the first one
        cols = [{"uid": "C", "x": 720, "y": 300}, {"uid": "D", "x": behind, "y": 390}]
        big, _ = snap_out(q, 60.0, cols, [])
        assert big.contains(q) and big.bounds[2] == side and not any(big.contains(Point(c["x"], c["y"])) for c in cols)


def test_snap_off_leaves_the_opening_as_drawn():
    f = with_holes(hole(690, 690, 810, 810))
    slab, report = slab_domain([Polygon([(0, 0), (1800, 0), (1800, 1500), (0, 1500)])], f, Params(), f["plan_columns"], [])
    assert report == [] and abs(slab.area - (1800 * 1500 - 120 * 120)) < 1e-6


def test_a_side_drawn_a_little_off_square_is_put_straight_and_not_smaller():
    f = {"openings": [{"uid": "A", "vertices": [[100, 100], [300.4, 100], [299.6, 400], [100, 400.7]]}]}
    q, = opening_polys(f)
    assert q.bounds == (100, 100, 300.4, 400.7) and q.area == pytest.approx(200.4 * 300.7)


def test_drawn_holes_come_behind_the_given_ones():
    f = with_holes(hole(690, 690, 810, 810))
    ring = Polygon([(0, 0), (1800, 0), (1800, 1500), (0, 1500)], [[(100, 100), (200, 100), (200, 200), (100, 200)]])
    _, ops, _ = pieces([ring], f, Params(opening_snap=10), f["plan_columns"], [])
    assert len(ops) == 2 and ops[0].bounds == (690, 690, 810, 810)


def test_copy_to_another_level_needs_the_same_openings(one_hole):
    a = with_holes(hole(690, 690, 810, 810))
    assert layout_compare(a, copy.deepcopy(a))["same"]
    assert not layout_compare(a, grid())["same"]
    assert map_mesh(one_hole, a, grid(), P)["status"] == "REJECTED"
    got = map_mesh(one_hole, a, copy.deepcopy(a), P)
    assert got["status"] == "SUCCEEDED" and got["metrics"]["elements_over_openings"] == 0


def test_the_api_takes_openings():
    assert Floor(**with_holes(hole(1, 1, 2, 2))).openings[0].uid == "A1" and Floor(**grid()).openings == []


def test_a_line_that_holds_nothing_goes_and_one_through_a_column_stays():
    from app.cutin import _drop_lines
    xy = {3 * i + j: (200.0 * i, 200.0 * j) for i in range(3) for j in range(3)}
    quads = [[3 * i + j, 3 * i + j + 3, 3 * i + j + 4, 3 * i + j + 1] for i in range(2) for j in range(2)]
    corners = [(0, 0), (400, 0), (400, 400), (0, 400)]
    judge = lambda a, b: {"n": len(b)}
    ok = lambda new, old: new["n"] <= old["n"]
    assert len(_drop_lines(xy, quads, corners, [], judge, {"n": 4}, ok)[1]) == 1
    assert len(_drop_lines(xy, quads, corners + [(200, 200)], [], judge, {"n": 4}, ok)[1]) == 4
    wall = [{"x1": 200, "y1": 0, "x2": 200, "y2": 400}]
    left = _drop_lines(xy, quads, corners, wall, judge, {"n": 4}, ok)
    assert len(left[1]) == 2 and sum(Polygon([left[0][u] for u in q]).area for q in left[1]) == 160000


def test_a_strip_beside_the_opening_is_closed():
    """The slab below the opening is a 60 in strip that lost its elements: one element comes back there."""
    from app import outline
    from app.cutin import _close_sides
    slab = Polygon([(0, 0), (900, 0), (900, 600), (0, 600)]).difference(Polygon([(300, 60), (600, 60), (600, 600), (300, 600)]))
    xy = {1: (0, 0), 2: (300, 0), 3: (300, 60), 4: (0, 60), 5: (300, 600), 6: (0, 600), 7: (600, 0), 8: (900, 0), 9: (900, 60), 10: (600, 60), 11: (900, 600), 12: (600, 600)}
    quads = [[1, 2, 3, 4], [4, 3, 5, 6], [7, 8, 9, 10], [10, 9, 11, 12]]

    def judge(a, b):
        gap = round((slab.area - sum(Polygon([a[u] for u in q]).intersection(slab).area for q in b)) / 1000)
        return {"profile": {"outline_gap": gap} if gap else {}, "m": {"element_count": len(b)}}
    a, b, _ = _close_sides(xy, quads, Polygon([(300, 60), (600, 60), (600, 600), (300, 600)]), slab, judge, judge(xy, quads), outline._Outline(slab))
    assert len(b) == 5 and set(b[-1]) == {2, 3, 7, 10}


@pytest.mark.parametrize("turned", [False, True])
def test_an_element_that_reaches_across_a_corner_of_the_opening_ends_at_the_corner(turned):
    from app.cutin import _corner_back
    opening = Polygon([(106, 0), (313, 0), (313, 307), (106, 307)])
    xy = {1: (0, 0), 2: (129, -22), 3: (165, 0), 4: (0, 261), 5: (106, 263), 6: (20, -370), 7: (150, -370), 8: (270, -370), 9: (0, 307), 10: (106, 307)}
    quads = [[1, 2, 3, 4], [6, 7, 2, 1], [7, 8, 3, 2], [4, 5, 10, 9]]
    if turned:
        quads = [q[::-1] for q in quads]

    def judge(pts, els):
        over = sum(Polygon([pts[u] for u in q]).intersection(opening).area > 1 for q in els)
        return {"profile": {"over": over} if over else {}, "m": {"element_count": len(els)}}
    a, b, st = _corner_back(xy, quads, opening, [], [], judge, judge(xy, quads))
    assert a[2] == (106, 0) and sorted(b[0]) == [1, 2, 4, 5] and not st["profile"] and [sorted(q) for q in b[1:]] == [sorted(q) for q in quads[1:]]


@pytest.mark.parametrize("at, column, wall, moves", [((285, 285), False, None, True), ((285, 285), True, None, False), ((265, 300), True, None, False),
                                                     ((265, 300), False, (265, 0, 265, 300), False), ((285, 285), False, (285, 0, 285, 600), False)])
def test_a_column_or_wall_beside_the_corner_never_moves_whatever_it_would_repair(at, column, wall, moves):
    """With the real judge, that weighs the rules against each other: a lost column would be paid for by the repaired opening."""
    from app import post
    from app.cutin import _corner_back, _fixed
    from app.engine import measure_mesh
    from shapely.geometry import box
    (tx, ty), opening = at, box(300, 300, 900, 900)
    slab = box(0, 0, 1200, 1200).difference(opening)
    xy = dict(enumerate([(0, 0), (tx, 0), (600, 0), (900, 0), (1200, 0), (0, 300), (tx, ty), (600, 300), (900, 300), (1200, 300), (0, 600), (300, 600), (900, 600), (1200, 600),
                         (0, 900), (300, 900), (900, 900), (1200, 900), (0, 1200), (300, 1200), (600, 1200), (900, 1200), (1200, 1200), (600, 900)], 1))
    quads = [[1, 2, 7, 6], [2, 3, 8, 7], [3, 4, 9, 8], [4, 5, 10, 9], [6, 7, 8, 11], [11, 12, 16, 15], [9, 10, 14, 13], [13, 14, 18, 17], [15, 16, 20, 19], [16, 24, 21, 20],
             [24, 17, 22, 21], [17, 18, 23, 22]]
    cols = [{"uid": "C1", "x": tx, "y": ty}] if column else []
    segs = [{"uid": "W", "kind": "WALL", **dict(zip(("x1", "y1", "x2", "y2"), wall))}] if wall else []

    def measure(a, b, target, rim, stop=None):
        x, q, _ = post.compact(a, b)
        return measure_mesh(x, q, slab, cols, segs, Params(), [], area_domain=target, rim_cores=rim, stop=stop)["metrics"]
    judge = post.judge_of(measure, Params(), slab, None)
    a, b, _ = _corner_back(xy, quads, opening, _fixed(cols, segs), segs, judge, judge(xy, quads))
    assert (a[7] == (300, 300)) == moves and (moves or (a, b) == (xy, quads))


def test_a_slab_corner_beside_the_corner_never_moves():
    """The slab has a notch whose inner corner is 21 in from the corner of the opening. The mesh edge alone keeps it, and so do the points to hold."""
    from app import outline, post
    from app.cutin import _corner_back
    from app.engine import measure_mesh
    from shapely.geometry import box
    opening = box(300, 300, 900, 900)
    slab = box(0, 0, 1200, 1200).difference(opening).difference(box(0, 0, 285, 285))
    xy = dict(enumerate([(285, 0), (600, 0), (900, 0), (1200, 0), (0, 285), (285, 285), (600, 300), (900, 300), (1200, 300), (0, 600), (300, 600), (900, 600), (1200, 600),
                         (0, 900), (300, 900), (900, 900), (1200, 900), (0, 1200), (300, 1200), (600, 1200), (900, 1200), (1200, 1200), (600, 900)], 2))
    quads = [[2, 3, 8, 7], [3, 4, 9, 8], [4, 5, 10, 9], [6, 7, 8, 11], [11, 12, 16, 15], [9, 10, 14, 13], [13, 14, 18, 17], [15, 16, 20, 19], [16, 24, 21, 20], [24, 17, 22, 21],
             [17, 18, 23, 22]]

    def measure(a, b, target, rim, stop=None):
        x, q, _ = post.compact(a, b)
        return measure_mesh(x, q, slab, [], [], Params(), [], area_domain=target, rim_cores=rim, stop=stop)["metrics"]
    judge = post.judge_of(measure, Params(), slab, None)
    for hold in ([], list(outline._Outline(slab).corners)):
        assert _corner_back(xy, quads, opening, hold, [], judge, judge(xy, quads))[:2] == (xy, quads)


def test_finished_meshes_are_kept_only_when_a_folder_is_given(tmp_path, monkeypatch):
    from app import meshcache, tune
    calls = []
    monkeypatch.setattr(tune, "auto_tune", lambda f, p: calls.append(1) or {"status": "SUCCEEDED", "n": len(calls)})
    monkeypatch.delenv("MESH_CACHE_DIR", raising=False)
    meshcache.tuned(grid(), P), meshcache.tuned(grid(), P)
    assert len(calls) == 2
    monkeypatch.setenv("MESH_CACHE_DIR", str(tmp_path))
    a, b = meshcache.tuned(grid(), P), meshcache.tuned(grid(), P)
    assert len(calls) == 3 and a == b
    meshcache.tuned(grid(cols=4), P), meshcache.tuned(grid(), Params(target_size=301, snap_tol=100))
    assert len(calls) == 5


def shape(xy, uid="A1"):
    return {"uid": uid, "vertices": [list(q) for q in xy]}


def open_share(r, poly):
    return 1 - sum(q.intersection(poly).area for q in cells(r)) / poly.area


@pytest.mark.parametrize("xy", [[(650, 650), (850, 650), (750, 850)], [(700, 650), (850, 700), (800, 850), (650, 800)]])
def test_an_opening_that_could_not_be_cut_is_never_called_cut(xy):
    r = mesh_floor(with_holes(shape(xy)), P)
    o, share = r["openings"], open_share(r, Polygon(xy))
    assert (o["cut"] == ["A1"]) == (share >= 0.95)
    assert o["cut"] == ["A1"] or any(w["kind"] == "OPENING" and w["uid"] == "A1" for w in r["validation_warnings"])


def test_a_small_opening_and_one_off_the_slab_stay_solid_and_say_so():
    r = mesh_floor(with_holes(hole(700, 700, 710, 710, "small"), hole(5000, 5000, 5200, 5200, "off")), P)
    assert r["openings"]["not_cut"] == ["off", "small"] and r["openings"]["cut"] == []
    assert {w["uid"] for w in r["validation_warnings"] if w["kind"] == "OPENING"} == {"off", "small"}


def two_slabs(*hs):
    pts = [("1", 0, 0), ("2", 890, 0), ("3", 890, 1500), ("4", 0, 1500), ("5", 905, 0), ("6", 1800, 0), ("7", 1800, 1500), ("8", 905, 1500)]
    return {**grid(), "points": [{"uid": u, "x": x, "y": y} for u, x, y in pts], "openings": list(hs),
            "shells": [{"uid": "S1", "vertices": ["1", "2", "3", "4"], "section": "SLAB"}, {"uid": "S2", "vertices": ["5", "6", "7", "8"], "section": "SLAB"}]}


def test_an_opening_across_a_slab_joint_is_open_on_both_sides():
    f = two_slabs(hole(700, 690, 1100, 810))
    f["plan_columns"] = [c for c in f["plan_columns"] if c["x"] != 900]
    r = mesh_floor(f, P)
    assert r["status"] == "SUCCEEDED" and r["openings"]["cut"] == ["A1"]
    assert open_share(r, Polygon([(700, 690), (890, 690), (890, 810), (700, 810)])) > 0.95
    assert open_share(r, Polygon([(905, 690), (1100, 690), (1100, 810), (905, 810)])) > 0.95
    assert sum(s["elements"] for s in r["slabs"]) == len(r["elements"])


def test_an_opening_over_the_whole_slab_is_refused_with_the_reason():
    r = mesh_floor(with_holes(hole(-10, -10, 1810, 1510)), P)
    assert r["status"] == "REJECTED" and "whole slab" in r["rejection_reason"]


def test_an_opening_with_a_narrow_neck_does_not_stop_the_run():
    neck = [(650, 650), (750, 650), (750, 749.5), (850, 749.5), (850, 850), (749, 850), (749, 750.5), (650, 750.5)]
    r = mesh_floor(with_holes(shape(neck)), P)
    assert r["status"] == "SUCCEEDED" and r["metrics"]["overlapping_elements"] == 0


def test_straightening_never_makes_an_opening_smaller_and_is_reported():
    for xy in ([(690, 690), (811.8, 690), (810, 810), (690, 810)], [(100, 100), (500, 100), (500, 300), (250, 300), (251.8, 600), (100, 600)]):
        q, = opening_polys({"openings": [shape(xy)]})
        assert q.buffer(0.02).contains(Polygon(xy))
    r = mesh_floor(with_holes(shape([(690, 690), (811.8, 690), (810, 810), (690, 810)])), P)
    assert any(w["kind"] == "OPENING" and "off square" in w["reason"] for w in r["validation_warnings"])


def test_a_copy_repeats_that_an_opening_is_larger_than_drawn():
    p = Params(target_size=300, snap_tol=100, wall_snap_tol=20, opening_snap=30.0)
    a = with_holes(hole(620, 620, 810, 810))
    said = lambda r: [w["reason"] for w in r["validation_warnings"] if w["kind"] == "OPENING" and "larger than drawn" in w["reason"]]
    r = mesh_floor(a, p)
    got = map_mesh(r, a, copy.deepcopy(a), p)
    assert got["status"] == "SUCCEEDED" and said(r) and said(got) == said(r)


@pytest.mark.parametrize("xy", [[(650, 650), (850, 650), (750, 850)], [(700, 700), (710, 700), (710, 710), (700, 710)], [(320, 320), (1180, 320), (320, 1180)]])
def test_a_copy_says_which_openings_are_not_open(xy):
    a = with_holes(shape(xy))
    r = mesh_floor(a, P)
    got = map_mesh(r, a, copy.deepcopy(a), P)
    said = lambda q: sorted(w["reason"] for w in q["validation_warnings"] if w["kind"] == "OPENING")
    assert got["status"] == "SUCCEEDED" and r["openings"]["cut"] == [] and said(r)
    assert {k: got["openings"][k] for k in ("cut", "partly", "not_cut")} == {k: r["openings"][k] for k in ("cut", "partly", "not_cut")} and said(got) == said(r)


def test_a_column_in_an_opening_is_named():
    f = with_holes(hole(820, 820, 980, 980))
    r = mesh_floor(f, P)
    lost = [w for w in r["validation_warnings"] if w["kind"] == "OPENING" and "column C33" in w["reason"]]
    assert r["metrics"]["columns_on_node"] == r["metrics"]["columns_total"] - 1 and len(lost) == 1 and lost[0]["uid"] == "A1"


def test_the_tuned_result_speaks_about_the_mesh_with_the_openings():
    from app.tune import auto_tune, broken_count
    r = auto_tune(with_holes(shape([(650, 650), (850, 650), (750, 850)])), Params())
    assert r["tuning"]["passed_all_rules"] == (broken_count(r["metrics"], Params()) == 0) and "post" not in r and "post" in r["solid"]


def net(nx, ny, dx, dy):
    """nx x ny elements, their slab and a judge that wants sound elements over the whole slab and as few as possible."""
    from app.outline import _Outline
    from shapely.geometry import box
    n = lambda i, j: i * (ny + 1) + j + 1
    xy = {n(i, j): (dx * i, dy * j) for i in range(nx + 1) for j in range(ny + 1)}
    quads = [[n(i, j), n(i + 1, j), n(i + 1, j + 1), n(i, j + 1)] for i in range(nx) for j in range(ny)]
    slab = box(0, 0, nx * dx, ny * dy)

    def judge(pts, els, bend_below=0):
        sound = [Polygon([pts[u] for u in q]) for q in els]
        return {"ok": all(g.is_valid and g.area > 1 for g in sound) and abs(sum(g.area for g in sound) - slab.area) < 1, "n": len(els), "profile": {},
                "m": {"kinks_all_over_30": int(len(els) < bend_below), "element_count": len(els)}}
    return xy, quads, _Outline(slab), judge


def fewer(new, old):
    return new["ok"] and new["n"] < old["n"]


def conforming(xy, quads, keep):
    sides = [tuple(sorted((q[k - 1], q[k]))) for q in quads for k in range(4)]
    return max(sides.count(e) for e in sides) == 2 and all(len(set(q)) == 4 for q in quads) and all(any(abs(q[0] - x) + abs(q[1] - y) < 0.01 for q in xy.values()) for x, y in keep)


# four columns whose lines step one row over: only a join one over saves a line here
STEP = [(300.0, 130.0), (300.0, 260.0), (600.0, 260.0), (600.0, 390.0)]


@pytest.mark.parametrize("turned", [False, True])
def test_a_line_that_shifts_one_over_at_a_column_line_is_joined(turned):
    from app.crossturn import merge_rows
    xy, quads, outline, judge = net(3, 4, 300.0, 130.0)
    if turned:                                            # the same elements, listed the other way round
        quads = [q[::-1] for q in quads]
    keep = STEP + list(outline.corners)
    whole = merge_rows(xy, quads, keep, [], Params(row_shift=False), judge, judge(xy, quads), fewer, outline)
    a, b, _, rows, _ = merge_rows(xy, quads, keep, [], Params(), judge, judge(xy, quads), fewer, outline)
    assert len(whole[1]) == 12 and len(b) == 9 and rows == 1 and conforming(a, b, keep)


def test_rows_joined_one_over_never_add_a_visible_bend():
    from app.crossturn import merge_rows
    xy, quads, outline, judge = net(3, 4, 300.0, 130.0)
    bent = lambda a, b: judge(a, b, bend_below=len(quads))
    assert len(merge_rows(xy, quads, STEP + list(outline.corners), [], Params(), bent, bent(xy, quads), fewer, outline)[1]) == 12


def test_three_rows_become_one_between_columns_but_not_at_the_price_of_a_bend():
    from app.lanes import run
    xy, quads, outline, judge = net(4, 5, 300.0, 110.0)
    keep = [(300.0, 110.0), (300.0, 440.0), (900.0, 110.0), (900.0, 220.0)] + list(outline.corners)
    a, b, _, lanes, _, _ = run(xy, quads, keep, [], Params(), judge, judge(xy, quads), fewer, outline)
    assert len(b) == 10 and lanes == 2 and conforming(a, b, keep)
    bent = lambda a, b: judge(a, b, bend_below=len(quads))
    assert len(run(xy, quads, keep, [], Params(), bent, bent(xy, quads), fewer, outline)[1]) == 20


def test_the_sharp_corner_check_does_not_depend_on_the_way_an_element_is_listed():
    from app.crossturn import _too_sharp
    xy = {1: (0, 0), 2: (300, 0), 3: (300, 300), 4: (290, 20)}          # sharp at 1 (free or fixed), square at 2
    for fixed, answer in (({2, 3}, False), ({1, 2, 3}, False), ({1, 2, 4}, True)):
        assert {_too_sharp([q], fixed, xy) for q in ([1, 2, 3, 4], [4, 3, 2, 1], [2, 3, 4, 1], [1, 4, 3, 2])} == {answer}
