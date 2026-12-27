"""
Guard tests for dev session 9: fewer mesh lines and better openings. Straight joints hold no line, a line that ends inside has a price, a refused move gets a
second try, all openings are cut in one go, the mesh is picked after the cut, and separate slabs are measured as one floor. Session 10: a mesh whose lines can be
joined in a straighter way is finished both ways. Lengths are inches.
"""
import copy
import json
import logging
import os
from dataclasses import replace

import numpy as np
import pytest
import shapely
from shapely.geometry import Point, Polygon, box

from app import cutin, lineturn, post, tune
from app import shape_metrics as sm
from app.engine import Params, measure_mesh, mesh_floor, over_openings, slab_parts
from app.openings import pieces, snap_out
from conftest import load
from test_openings import conforming, fewer, hole, net, two_slabs, with_holes
from test_openings import grid as floor_grid
from test_outline import grid
from test_outline import two_slabs as gapped_slabs


def wall(x0, y0, x1, y1, uid="W", kind="WALL"):
    return {"uid": uid, "kind": kind, "x1": x0, "y1": y0, "x2": x1, "y2": y1}


# ---- straight joints and walls drawn in pieces
TWO = [wall(0, 0, 5, 0, "1"), wall(5, 0, 10, 0, "2")]


def turned(deg):
    """A second piece that leaves (100, 0) this many degrees off the line of the first one."""
    a = np.radians(deg)
    return [wall(0, 0, 100, 0, "1"), wall(100, 0, float(100 + 100 * np.cos(a)), float(100 * np.sin(a)), "2")]


def test_a_straight_joint_holds_no_line():
    from app.lineturn import hard_ends
    assert hard_ends(TWO) == [(0, 0), (10, 0)]
    assert (5, 0) in hard_ends(TWO + [wall(5, 0, 5, 5, "3")])                          # a tee
    assert (5, 0) in hard_ends([TWO[0], wall(5, 0, 5, 5, "3")])                        # a corner
    assert hard_ends([TWO[0], wall(5, 0, 10, 0, "B", "BEAM")]) == [(0, 0), (10, 0)]    # goes on as a beam
    assert (100, 0) not in hard_ends(turned(1.0)) and (100, 0) in hard_ends(turned(10.0))
    back = [wall(s["x2"], s["y2"], s["x1"], s["y1"], s["uid"]) for s in TWO]
    for segs in (back, [TWO[0], back[1]], [back[0], TWO[1]], TWO[::-1]):
        assert hard_ends(segs) == [(0, 0), (10, 0)]


def test_one_wall_drawn_in_pieces_is_one_wall():
    from app.lineturn import on_lines, on_walls
    xy = {1: (0.0, 0.0), 2: (10.0, 0.0), 3: (5.0, 5.0)}
    segs = TWO + [wall(5, 0, 5, 5, "3")]
    on = on_walls(xy, segs)
    assert on[1] == on[2] and len(on[1]) == 1 and len(on[3]) == 1 and on[3] != on[1]
    assert on_lines(xy, segs) == {1: {0}, 2: {1}, 3: {2}}
    assert on_walls(xy, []) == {1: set(), 2: set(), 3: set()}


def test_the_joint_is_left_out_everywhere_points_are_held():
    cols = [{"uid": "C", "x": 2, "y": 3}]
    held, ends = cutin._fixed(cols, TWO), post.Geo(cols, TWO, box(-100, -100, 100, 100)).ends
    assert (5, 0) not in held and (5, 0) not in ends
    from app.lineturn import hard_ends
    assert held == [(2, 3)] + hard_ends(TWO)
    assert [q for q in ends if abs(q[0]) < 50 and abs(q[1]) < 50] == hard_ends(TWO)          # the rest are the slab corners


# ---- the price of a line that ends inside
def test_a_line_that_ends_inside_the_mesh_has_a_price():
    from app.lineturn import pays
    was, was_q, _ = grid([0, 300, 600], [0, 300, 600])
    # the line y = 300 stops in the right bay: three elements around X = 10, the line leaves through the top edge at M = 11
    xy = {1: (0, 0), 2: (300, 0), 3: (600, 0), 4: (0, 300), 5: (300, 300), 7: (0, 600), 8: (300, 600), 9: (600, 600), 10: (420, 300), 11: (450, 600)}
    quads = [[1, 2, 5, 4], [4, 5, 8, 7], [5, 2, 3, 10], [10, 3, 9, 11], [11, 8, 5, 10]]
    assert pays(1, was, was_q, was, was_q)                              # the same saving with nothing new is taken
    assert not pays(1, xy, quads, was, was_q) and pays(2, xy, quads, was, was_q)


def test_a_new_bend_costs_more_than_a_line_end():
    from app.lineturn import pays
    was, quads, n = grid([0, 300, 600], [0, 300, 600])
    xy = {**was, n[1, 1]: (300.0, 420.0)}                               # one line turns 44 deg
    assert not pays(2, xy, quads, was, quads) and pays(3, xy, quads, was, quads)


# ---- a second try for a refused move
@pytest.mark.parametrize("cur, new, answer", [
    ({}, {"kinks45": 1}, True), ({}, {"outline_gap": 1}, True), ({}, {"outline_over": 2}, True), ({"kinks45": 1}, {"kinks45": 2}, True),
    ({"walls": 1}, {"walls": 1, "outline_gap": 1}, True), ({}, {"kinks45": 1, "outline_gap": 1}, False), ({}, {"walls": 1}, False),
    ({}, {"columns": 1}, False), ({}, {"walls": 1, "kinks45": 1}, False), ({"kinks45": 1}, {"kinks45": 1}, False)])
def test_a_refused_move_is_tried_again_only_when_fewer_moving_nodes_can_help(cur, new, answer):
    from app.crossturn import again
    assert again({"profile": new}, {"profile": cur}) == answer


# ---- three rows into one at the price of a bend
def test_a_bend_is_paid_for_only_when_a_split_bay_becomes_one_element():
    from app.lanes import run
    xy, quads, outline, judge = net(4, 5, 300.0, 110.0)
    keep = [(300.0, 110.0), (300.0, 440.0), (900.0, 110.0), (900.0, 220.0)] + list(outline.corners)
    split = [{"uid": str(k), "x": x, "y": y} for k, (x, y) in enumerate(keep[:4])]          # the bay (300, 110)-(300, 440) has three sides
    whole = [{"uid": "A", "x": 300.0, "y": 110.0}, {"uid": "B", "x": 600.0, "y": 110.0}]    # a bay that is one element already
    bent = lambda a, b: judge(a, b, bend_below=len(quads))
    free = run(xy, quads, keep, [], Params(), judge, judge(xy, quads), fewer, outline)
    assert sm.split_bays(free[0], free[1], split)[0] < sm.split_bays(xy, quads, split)[0]
    assert sm.split_bays(xy, quads, whole) == (0, 1)
    got = run(xy, quads, keep, [], Params(), bent, bent(xy, quads), fewer, outline, cols=split)
    assert len(got[1]) == 10 and sm.split_bays(got[0], got[1], split)[0] < sm.split_bays(xy, quads, split)[0]
    assert len(run(xy, quads, keep, [], Params(), bent, bent(xy, quads), fewer, outline, cols=whole)[1]) == 20


# ---- straight lines before fewest elements: a mesh is finished both ways and the better one stays (session 10)
def cols_at(*pts):
    return [{"uid": str(k), "x": x, "y": y} for k, (x, y) in enumerate(pts)]


def test_the_node_where_a_line_ends_is_no_bend_of_a_line():
    from app.lineturn import new_bends
    was, was_q, n = grid([0, 300, 600], [0, 300, 600])
    # the line y = 300 stops in the right bay at 10: the sides meet there at an angle, but no line goes on through it
    xy = {1: (0, 0), 2: (300, 0), 3: (600, 0), 4: (0, 300), 5: (300, 300), 7: (0, 600), 8: (300, 600), 9: (600, 600), 10: (420, 300), 11: (450, 600)}
    quads = [[1, 2, 5, 4], [4, 5, 8, 7], [5, 2, 3, 10], [10, 3, 9, 11], [11, 8, 5, 10]]
    assert any(k["node"] == 10 and abs(k["turn"]) > 30 for k in sm.kink_passes(xy, quads, False)[0])
    assert new_bends(xy, quads, was, was_q) == 0
    assert new_bends({**was, n[1, 1]: (300.0, 480.0)}, was_q, was, was_q) == 1


def lanes_to_choose():
    """Three rows of six elements. One join leaves nine elements, others eleven and twelve. The bay between the two columns on the left is split."""
    pts = [(300.0, 0.0), (300.0, 330.0), (1800.0, 110.0), (1800.0, 220.0)]
    xy, quads, outline, judge = net(6, 3, 300.0, 110.0)
    return xy, quads, outline, lambda a, b: judge(a, b, bend_below=len(quads)), cols_at(*pts), pts + list(outline.corners)


def test_a_straighter_join_goes_first_when_it_is_the_better_one(monkeypatch):
    from app import lanes
    xy, quads, outline, bent, cols, keep = lanes_to_choose()
    monkeypatch.setattr(lanes, "MAX_LANES", 1)

    def first(passed):
        r = lanes.run(xy, quads, keep, [], Params(), bent, bent(xy, quads), fewer, outline, cols=cols, passed=passed)
        assert conforming(r[0], r[1], keep)
        return len(r[1])
    passed = []
    assert first(None) == first(passed) == 9 and passed == []          # as many new bends in the next one: the one that saves most
    monkeypatch.setattr(lanes, "new_bends", lambda a, els, b, was: int(len(els) == 9))
    assert first(None) == 9
    assert first(passed) == 11 and [q[:2] for q in passed] == [(9, 1)]
    monkeypatch.setattr(lanes, "new_bends", lambda a, els, b, was: 2 * int(len(els) <= 11))          # two bends are worth four elements, so the search goes on that far
    assert first(None) == 9 and first([]) == 12


def test_a_lane_that_was_passed_over_still_goes_later(monkeypatch):
    """The same three rows twice, apart from each other: the lane in the first part bends a line, the one in the second part does not and goes before it."""
    from app import lanes
    a, qa, outline, one = net(6, 3, 300.0, 110.0)
    n, up = max(a), 1000.0
    xy = {**a, **{u + n: (x, y + up) for u, (x, y) in a.items()}}
    quads = qa + [[u + n for u in q] for q in qa]
    pts = [(300.0, 0.0), (300.0, 330.0), (300.0, up), (300.0, up + 330.0)]
    keep = pts + [(x, y + z) for x, y in outline.corners for z in (0.0, up)]

    def judge(p, els):
        parts = [one({u: (x, y - z) for u, (x, y) in p.items()}, [q for q in els if (p[q[0]][1] >= 500.0) == bool(z)]) for z in (0.0, up)]
        return {"ok": all(s["ok"] for s in parts), "n": len(els), "profile": {}, "m": {"kinks_all_over_30": 100 - len(els), "element_count": len(els)}}

    def low(p, els):
        return sum(p[q[0]][1] < 500.0 for q in els)
    monkeypatch.setattr(lanes, "new_bends", lambda p, els, b, was: int(low(p, els) < low(b, was)))
    passed = []
    new, old = (lanes.run(xy, quads, keep, [], Params(), judge, judge(xy, quads), fewer, None, cols=cols_at(*pts), passed=w) for w in (passed, None))
    assert passed and len(new[1]) == len(old[1]) and new[3] == old[3] == 2


@pytest.mark.parametrize("new, old, answer", [
    ((7, 0, 5), (9, 1, 5), True), ((6, 0, 5), (9, 1, 5), False), ((7, 0, 6), (9, 1, 5), False), ((9, 1, 4), (9, 1, 5), False), ((5, 0, 4), (9, 2, 5), True)])
def test_what_a_straight_line_is_worth_when_joins_are_compared(new, old, answer):
    from app.lanes import _better
    assert _better(new, old) == answer


@pytest.mark.parametrize("spoiled", [True, False])
def test_a_mesh_that_can_go_two_ways_is_finished_both_ways_and_the_better_one_stays(monkeypatch, spoiled):
    """spoiled: the way with the straighter lanes first (True) or the other one (False) comes back with a node off its column."""
    real, ways = post._join_lines, []

    def one_way(*a):
        xy, *rest = real(*a)
        ways.append(a[-1] is not None)
        if ways[-1]:
            a[-1].append("a straighter lane went first")
        if ways[-1] == spoiled:
            xy = {u: (q[0] + 60.0, q[1]) if q == (300.0, 300.0) else q for u, q in xy.items()}
        return (xy, *rest)
    monkeypatch.setattr(post, "_join_lines", one_way)
    r = mesh_floor(floor_grid(), Params())
    assert ways == [True, False] and (300.0, 300.0) in {(n["x"], n["y"]) for n in r["nodes"]}


@pytest.mark.parametrize("split, bends, elements, way", [(0, 0, 0, "most"), (0, 1, -2, "straight"), (-1, 1, 1, "most")])
def test_at_the_same_score_bays_come_before_bends_and_bends_before_elements(monkeypatch, split, bends, elements, way):
    """split, bends, elements: what the way with the lane that saves most first has more than the straight way; the score is the same each time."""
    real, edge, most, taken = post._join_lines, post._lines_and_edge, [], []

    def one_way(*a):
        out = real(*a)
        if a[-1] is None:
            most.append(out[0])
        else:
            a[-1].append("a straighter lane went first")
        return (*out[:4], {**out[4], "way": "most" if a[-1] is None else "straight"})

    def with_measure(*a):
        def counted(xy, *b):
            m = dict(a[-1](xy, *b))
            if any(xy is x for x in most):
                m.update(split_bays=m["split_bays"] + split, kinks_all_over_30=m["kinks_all_over_30"] + bends, element_count=m["element_count"] + elements)
            return m
        taken.append(edge(*a[:-1], counted))
        return taken[-1]
    monkeypatch.setattr(post, "_join_lines", one_way)
    monkeypatch.setattr(post, "_lines_and_edge", with_measure)
    mesh_floor(floor_grid(), Params())
    assert [t[4]["way"] for t in taken] == [way]


@pytest.mark.parametrize("hs", [(), ((690, 690, 810, 810),)])
def test_both_ways_start_from_the_same_mesh_also_after_an_opening_is_cut(monkeypatch, hs):
    """A choice is reported although there is none: the second way has to end on the same mesh with the same counts."""
    from app import lanes
    floor, p = with_holes(*(hole(*h) for h in hs)), Params(target_size=300, snap_tol=100, wall_snap_tol=20)
    want = mesh_floor(floor, p)
    join, edge, run, pick, given, seen = post._join_lines, post._lines_and_edge, lanes.run, post.best_first, [], []

    def both(*a):
        info = dict(a[5])
        out = join(*a)
        assert a[5] == info
        if a[-1] is not None:
            a[-1].append("a lane")
        return out

    def after_the_cut(*a):
        if hs and not a[3].draft:                               # there the mesh is measured on the slab with its openings, whatever domain is asked for
            assert a[-1](a[0], a[1], None, a[11], True)["element_count"] == len(a[1])
        return edge(*a)
    monkeypatch.setenv("MESH_TUNE_WORKERS", "1")                # the spies do not reach a worker process
    monkeypatch.setattr(post, "_join_lines", both)
    monkeypatch.setattr(post, "_lines_and_edge", after_the_cut)
    monkeypatch.setattr(lanes, "run", lambda *a, **k: given.append(k.get("passed")) or run(*a, **k))
    monkeypatch.setattr(post, "best_first", lambda ms, q: seen.append(ms) or pick(ms, q))
    got = mesh_floor(floor, p)
    assert got["nodes"] == want["nodes"] and got["elements"] == want["elements"] and got.get("post") == want.get("post")
    assert any(type(w) is list for w in given) and None in given
    assert len(seen) == (5 if hs else 1) and all("split_bays" in m and "skewed_elements" in m for ms in seen for m in ms)          # the solid mesh, its three cuts and the one with Params.spokes


def test_a_mesh_with_no_lane_passed_over_is_finished_once(monkeypatch):
    real, ways = post._join_lines, []
    monkeypatch.setattr(post, "_join_lines", lambda *a: ways.append(1) or real(*a))
    assert mesh_floor(floor_grid(), Params())["status"] == "SUCCEEDED" and ways == [1]


# ---- openings
def test_all_openings_of_a_slab_are_cut_in_one_go(monkeypatch):
    real, seen = cutin.cut, []

    def spy(xy, quads, removed, *a, **k):
        seen.append(len(removed))
        return real(xy, quads, removed, *a, **k)
    monkeypatch.setenv("MESH_TUNE_WORKERS", "1")                # the spy does not reach a worker process
    monkeypatch.setattr(cutin, "cut", spy)
    f = with_holes(hole(350, 350, 450, 450, "A1"), hole(950, 950, 1050, 1050, "A2"), hole(1550, 350, 1650, 450, "A3"))
    r = mesh_floor(f, Params(target_size=300, snap_tol=100, wall_snap_tol=20))
    assert r["openings"]["cut"] == ["A1", "A2", "A3"] and seen and set(seen) == {3}


def column(uid, x, y):
    return {"uid": uid, "x": x, "y": y}


def test_a_side_does_not_move_out_to_a_column_with_another_close_behind_it():
    q = box(530, 200, 700, 400)
    assert snap_out(q, 60.0, [column("C", 720, 300), column("D", 740, 390)], [])[0].bounds[2] == 700
    assert snap_out(q, 60.0, [column("C", 720, 300), column("D", 790, 390)], [])[0].bounds[2] == 720          # more than the reach behind


def test_the_bottom_of_opening_a35_on_l00_stays():
    q = box(803.6, -1993.0, 1170.2, -1790.4)
    big, _ = snap_out(q, 60.0, [column("C", 1099.2, -2033.4), column("D", 811.0, -2081.4)], [])
    assert big.bounds[1] == pytest.approx(-1993.0)


@pytest.mark.parametrize("story", ["p01", "l00"])
def test_a_hole_between_slab_objects_is_not_pushed_into_its_surroundings(story):
    f, p = load("gravity", story), Params(opening_snap=60)
    at = {q["uid"]: (float(q["x"]), float(q["y"])) for q in f["points"]}
    polys = [Polygon([at[u] for u in (sh.get("vertices") or sh.get("corners"))]).buffer(0) for sh in f["shells"] if sh.get("section") not in p.exclude_sections]
    _, ops, _ = pieces(polys, f, p, f["plan_columns"], f["plan_segments"])
    near = [g for g in ops if all(abs(a - b) <= 62 for a, b in zip(g.bounds, (902, 737, 1265, 2472)))]
    assert len(near) == 1 and near[0].bounds[1] == pytest.approx(736.6, abs=0.1)


def test_evening_out_the_strips_never_takes_the_mesh_over_an_opening():
    """P01 at 10 % growth: an element crept 20 sq in into a drawn opening, because only an overlap over 144 sq in was refused."""
    pts = {1: (0, 0), 2: (150, 0), 3: (450, 0), 4: (0, 300), 5: (150, 300), 6: (450, 300), 7: (0, 600), 8: (150, 600)}
    quads = [(4, 5, 8, 7), (1, 2, 5, 4), (2, 3, 6, 5)]
    shaft = box(150, 570, 250, 600)          # beside the upper end of the side 5-8; node 5 slides along the wall
    geo = post.Geo([], [wall(0, 300, 450, 300)], box(0, 0, 450, 600).difference(shaft))
    assert post._widen(pts, quads, Params(), geo, [])[5][0] >= 156          # the narrow strip gets wider ...
    out = post._widen(pts, quads, Params(), geo, [shaft])
    assert over_openings(out, quads, [shaft])[0] < 1.0          # ... but not over the opening


# ---- slab without mesh beside an opening
def test_slab_without_mesh_beside_an_opening_is_seen():
    opening = box(300, 200, 600, 400)
    slab = box(0, 0, 900, 600).difference(opening)
    xy, quads, n = grid([0, 300, 600, 900], [0, 200, 400, 600])
    quads = [q for q in quads if q[0] != n[1, 1]]                       # the opening
    assert sm.outline_match(slab, xy, quads)["open_gap"] == 0.0

    def short(i, j, node, to):
        """Element (i, j) alone gets another corner: the triangle it leaves has no mesh."""
        new = {**xy, 99: to}
        return new, [[99 if u == node and q[0] == n[i, j] else u for u in q] for q in quads]
    beside = sm.outline_match(slab, *short(1, 0, n[1, 1], (300.0, 150.0)))
    edge = sm.outline_match(slab, *short(2, 0, n[3, 0], (900.0, 50.0)))
    assert beside["open_gap"] == pytest.approx(7500, rel=0.03) and beside["gap_area"] == pytest.approx(7500, rel=0.03)
    assert edge["gap_area"] == pytest.approx(7500, rel=0.03) and edge["open_gap"] == 0.0
    cxy, cq, _ = post.compact(*short(1, 0, n[1, 1], (300.0, 150.0)))
    m = measure_mesh(cxy, cq, slab, [], [], Params(), [], area_domain=slab)["metrics"]
    assert m["open_gap"] == pytest.approx(7500, rel=0.03)


def test_a_move_that_opens_slab_beside_an_opening_is_refused():
    st = lambda gap: {"count": 0, "profile": {}, "m": {"open_gap": gap}}
    assert post._no_worse(st(1500.0), st(1000.0))
    assert not post._no_worse(st(1501.0), st(1000.0))


# ---- the mesh is picked after the openings are cut
def test_the_mesh_is_picked_after_the_openings_are_cut(monkeypatch):
    from app.tune import CUT_BEST, best_first, cut_openings
    base = Params(target_size=300, snap_tol=100, wall_snap_tol=20)
    metrics = mesh_floor(floor_grid(), base)["metrics"]
    solids = [{"id": k, **({} if k == 2 else {"plain": ({}, [])})} for k in range(4)]          # solid 2 has no grid, solid 3 is one too many
    count = {(0, False, False, False): 90, (0, True, False, False): 80, (1, True, False, False): 50, (2, False, True, False): 70, (2, False, False, True): 60}
    jobs = []

    def fake(todo, *a, **k):
        jobs.extend(todo)
        out = []
        for _, _, q, s, from_grid, flip in todo:
            way = (s["id"], from_grid, flip, q.spokes)
            ok = way != (0, False, True, False)                 # one cut fails
            out.append({"status": "SUCCEEDED" if ok else "REJECTED", "way": way, "metrics": {**metrics, "element_count": count.get(way, 100) if ok else 1}})
        return out
    monkeypatch.setattr(tune, "_do_many", fake)
    floor = with_holes(hole(690, 690, 810, 810))
    got = cut_openings(floor, base, solids)
    ways = [(k, g, fl, False) for k in range(CUT_BEST) for g in ((False,) if k == 2 else (False, True)) for fl in ((False,) if g else (False, True))]          # into the grid in one order only (12-26)
    n = len(ways)
    ways += [(k, False, False, True) for k in range(CUT_BEST)]          # 12-24: every mesh once more with Params.spokes
    assert [(j[3]["id"], j[4], j[5], j[2].spokes) for j in jobs] == ways
    assert all(j[0] == "cut" and j[1] is floor for j in jobs) and all(j[2] is base for j in jobs[:n]) and all(j[2] == replace(base, spokes=True) for j in jobs[n:])
    good = [w for w in ways if w != (0, False, True, False)]
    order = best_first([{**metrics, "element_count": count.get(w, 100)} for w in good], base)
    assert [g[1:] for g in got] == [good[i] for i in order]
    assert got[0][1:] == (1, True, False, False) == got[0][0]["way"] and got[1][1:] == (2, False, False, True) == got[1][0]["way"]

    monkeypatch.setattr(tune, "_do_many", lambda todo, *a, **k: [{"status": "REJECTED", "n": i} for i in range(len(todo))])
    assert cut_openings(floor, base, solids) == [({"status": "REJECTED", "n": 0}, 0, False, False, False)]


def test_one_worker_or_several_give_the_same_mesh(monkeypatch, caplog):
    real, cuts = tune._do_many, []

    def spy(jobs, *a, **k):
        cuts.append(sum(j[0] == "cut" for j in jobs))
        return real(jobs, *a, **k)
    monkeypatch.setattr(tune, "_do_many", spy)
    f, p = {**floor_grid(3, 3), "openings": [hole(450, 450, 570, 570)]}, Params(target_size=300, snap_tol=100, wall_snap_tol=20)
    got = []
    with caplog.at_level(logging.WARNING, logger="app.tune"):
        for workers in ("1", "2"):
            monkeypatch.setenv("MESH_TUNE_WORKERS", workers)
            r = mesh_floor(copy.deepcopy(f), p)
            got.append((r["nodes"], [e["nodes"] for e in r["elements"]]))
    assert got[0] == got[1] and len(cuts) == 2 and min(cuts) >= 2          # the openings were cut as jobs, both times
    assert not [m for m in caplog.messages if "failed" in m]               # the workers did the work, not the fallback


# ---- separate slabs
def test_the_edge_of_one_slab_counts_as_a_share_of_the_whole_floor():
    from app.engine import of_floor
    f, p = gapped_slabs(30), Params()
    parts = slab_parts(f, p)
    both = 1200 * 600 + 1200 * 570
    assert len(parts) == len(of_floor(p, parts)) == 2
    for q in of_floor(p, parts):
        assert q.floor_area == pytest.approx(both) and q.keep_target and not q.split_slabs
    south = box(0, 0, 1200, 600)
    xy, quads, _ = grid([0, 300, 600, 900, 1200], [0, 250, 500])          # 100 in of the south slab has no mesh
    m = measure_mesh(xy, quads, south, [], [], q, [], area_domain=south)["metrics"]
    assert m["outline_gap_pct"] == pytest.approx(100.0 * 1200 * 100 / both, rel=0.01)


SNAP = Params(opening_snap=60)


def test_an_outline_marked_as_is_is_not_moved_again():
    slab, cols = [box(0, 0, 1800, 1500)], [column("C", 1120, 750)]
    drawn = hole(700, 690, 1100, 810)
    moved = pieces(slab, {"openings": [drawn]}, SNAP, cols, [])[1]
    still = pieces(slab, {"openings": [{**drawn, "as_is": True}]}, SNAP, cols, [])[1]
    assert moved[0].bounds == (700, 690, 1120, 810) and still[0].bounds == (700, 690, 1100, 810)


def test_an_opening_over_a_joint_keeps_one_outline():
    f = two_slabs(hole(700, 690, 1100, 810))
    f["plan_columns"] = [column("C", 1120, 750)]                        # on the east slab only, the side moves for both
    parts = slab_parts(f, SNAP)
    got = [[(o["uid"], Polygon(o["vertices"]).bounds, o.get("as_is")) for o in part["openings"]] for part in parts]
    assert got == [[("A1", (700, 690, 1120, 810), True)]] * 2
    assert f["openings"] == [hole(700, 690, 1100, 810)]


# ---- the faster union
@pytest.mark.parametrize("polys", [
    [box(0, 0, 100, 100), box(100, 0, 200, 100), box(0, 100, 100, 200)],                          # side by side
    [box(0, 0, 100, 100), box(50, 0, 150, 100), box(150, 0, 250, 100)],                           # on top of each other
    [box(0, 0, 100, 100), box(0, 0, 100, 100)],                                                   # the same cell twice
    [box(0, 0, 100, 100), Polygon([(100, 0), (200, 100), (200, 0), (100, 100)]).buffer(0)]])      # a twisted cell, mended as outline_match does (as drawn no union takes it)
def test_the_faster_union_gives_the_same_area(polys):
    from app.shape_metrics import _together
    cells = np.array(polys)
    got, want = _together(cells), shapely.union_all(cells)
    assert got.area == pytest.approx(want.area) and got.symmetric_difference(want).area == pytest.approx(0, abs=1e-6)


# ---- the upper core of floor L02
CORE = box(-174.8, 1362.1, 779.2, 1902.1)


@pytest.mark.parametrize("uids, limit", [(("A147", "A151"), 3), (("A147", "A151", "A169"), 6)])
def test_the_upper_core_of_l02_has_few_elements(uids, limit):
    with open(os.path.join(os.path.dirname(__file__), "l02_upper_core.json")) as fh:
        f = json.load(fh)
    f["openings"] = [o for o in f["openings"] if o["uid"] in uids]
    p = Params(target_size=500, snap_tol=150, opening_snap=60)
    r = mesh_floor(f, p)
    at = {n["local_uid"]: (n["x"], n["y"]) for n in r["nodes"]}
    inside = sum(CORE.contains(Point(Polygon([at[u] for u in e["nodes"]]).centroid)) for e in r["elements"])
    print("inside the core", inside, "of", len(r["elements"]), tune.hard_checks(r["metrics"], p))
    assert (inside == limit) if limit == 3 else (inside <= limit)
    m = r["metrics"]
    assert m["elements_over_openings"] == 0 and m["columns_on_node"] == m["columns_total"] and tune.hard_checks(m, p) == []


# ---- the joint between two separate slabs
def judged(domain, cols, p):
    cols = [{"uid": str(k), "x": x, "y": y} for k, (x, y) in enumerate(cols)]

    def judge(xy, quads):
        a, b, _ = post.compact(xy, quads)
        return post._score(lambda *_: measure_mesh(a, b, domain, cols, [], p, [], area_domain=domain, pairs=False)["metrics"], p, xy, quads, domain, None)
    return cols, judge


def test_every_slab_knows_the_slabs_beside_it():
    from app.engine import of_floor, slab_beside
    f, p = gapped_slabs(30), Params()
    parts = slab_parts(f, p)
    ps = of_floor(p, parts)
    south, north = box(0, 0, 1200, 600), box(0, 630, 1200, 1200)
    for part, q in zip(parts, ps):
        assert slab_beside(q).equals(north if part["shells"][0]["uid"] == "S" else south)
    assert slab_beside(p) is None
    q = ps[[part["shells"][0]["uid"] for part in parts].index("S")]
    xy, quads, n = grid([0, 400, 800, 1200], [0, 300, 600])
    for u in (n[1, 2], n[2, 2]):
        xy[u] = (xy[u][0], 700.0)                                          # one side of the mesh lies 70 in over the slab beside it
    m = measure_mesh(xy, quads, south, [], [], q, [], area_domain=south)["metrics"]
    assert m["overlapping_elements"] == 3 and m["neighbour_area"] == pytest.approx(400 * 70 + 2 * 0.5 * 280 * 70, rel=0.01)
    assert measure_mesh(xy, quads, south, [], [], p, [], area_domain=south)["metrics"]["overlapping_elements"] == 0


def test_pulling_back_from_the_slab_beside_leaves_a_small_gap():
    """L02: the edge of the slab steps down 120 in and the first edge node stands 270 in beyond the step, so its element cuts the corner of the slab beside. The node
    was pulled straight back until the side passed that corner, which left a strip 170 in wide without mesh; sliding along the slab edge leaves 65 in."""
    from app import outline
    from app.tune import profile_no_worse
    slab, beside = Polygon([(0, 0), (1300, 0), (1300, 400), (130, 400), (130, 520), (0, 520)]), box(142, 412, 1300, 900)
    xy, quads, n = grid([0, 300, 650, 1000, 1300], [0, 400])
    xy[n[0, 1]], xy[n[1, 1]], xy[n[2, 1]] = (0.0, 520.0), (400.0, 400.0), (700.0, 400.0)
    p = Params(beside=beside.wkb_hex, floor_area=1e7)
    _, judge = judged(slab, [], p)
    cur = judge(xy, quads)
    assert cur["m"]["neighbour_area"] > 5000
    new, st, moved = outline.clear_neighbour(xy, quads, [], [], outline._Outline(slab, beside), beside, p, judge, cur, profile_no_worse)
    assert moved and st["m"]["neighbour_area"] == 0 and {u for u in xy if new[u] != xy[u]} == {n[1, 1]}
    assert st["m"]["outline_gap_widest_in"] < 80 and "area" not in st["profile"]


def test_a_node_just_inside_the_other_slab_comes_out():
    """The node stands 0.3 in inside an element of the other slab: it moves off that element, not deeper into it."""
    from app.engine import _clear_joint, overlapping_pairs
    xy = {1: (0.0, 0.0), 2: (200.0, 0.0), 3: (200.0, 100.0), 4: (0.0, 100.0), 5: (-100.0, 100.0), 6: (100.0, 99.7), 7: (100.0, 200.0), 8: (-100.0, 200.0)}
    quads, slab = [[1, 2, 3, 4], [5, 6, 7, 8]], {u: int(u > 4) for u in range(1, 9)}
    _clear_joint(xy, quads, slab, [(0.0, 100.0), (-100.0, 100.0)], [])
    assert xy[6][0] == pytest.approx(100.0) and xy[6][1] > 100.5 and not overlapping_pairs(xy, quads)


def test_the_best_floor_is_picked_after_the_slabs_are_joined(monkeypatch):
    """Two slabs with six and two finished meshes (two of the six are the same): each other mesh of one slab is tried beside the best one of the other slab."""
    base = Params()
    metrics = mesh_floor(floor_grid(), Params(target_size=300, snap_tol=100, wall_snap_tol=20))["metrics"]

    def made(slab, k, at):
        return {"status": "SUCCEEDED", "id": (slab, k), "nodes": [{"x": at, "y": 0.0}], "elements": [{"nodes": [1, 2, 3, 4]}]}
    west, east = [made("W", k, at) for k, at in enumerate((0, 1, 1, 2, 3, 4, 5, 6))], [made("E", k, k) for k in range(2)]
    count = {(("W", 0), ("E", 0)): 60, (("W", 3), ("E", 0)): 50}
    jobs = []

    def fake(todo, *a, **k):
        jobs.extend(todo)
        pairs = [tuple(r["id"] for r in j[3]) for j in todo]
        return [None if q == (("W", 0), ("E", 1)) else {"pair": q, "metrics": {**metrics, "element_count": count.get(q, 70)}} for q in pairs]
    monkeypatch.setattr(tune, "_do_many", fake)
    r, used = tune.put_together({"f": 1}, base, [west, east])
    tried = [tuple(q["id"][1] for q in j[3]) for j in jobs]
    assert tried == [(0, 0), (1, 0), (3, 0), (4, 0), (5, 0), (0, 1)] and all(j[0] == "join" and j[1] == {"f": 1} and j[2] is base for j in jobs)
    assert r["pair"] == (("W", 3), ("E", 0)) and [u["id"] for u in used] == [("W", 3), ("E", 0)]
    monkeypatch.setattr(tune, "_do_many", lambda todo, *a, **k: [None] * len(todo))
    assert tune.put_together({}, base, [west, east]) == (None, [west[0], east[0]])


# ---- a bend over 45 deg beside a slab corner
def corner_bend():
    """Row A of columns 30 in inside the slab edge, row B on the lower edge. The node above the first column of row A stands on the slab corner, 40 in to the left (l06_t3)."""
    xs = [30.0] + [400.0 * k for k in range(1, 8)]
    slab = Polygon([(0, 0), (2800, 0), (2800, 300), (-10, 300)])
    xy, quads, n = grid(xs, [0, 270, 300])
    xy[n[0, 2]] = (-10.0, 300.0)
    a, b = len(xy) + 1, len(xy) + 2
    xy[a], xy[b] = (0.0, 0.0), (0.0, 270.0)
    return slab, xy, quads + [[a, n[0, 0], n[0, 1], b]], n


def test_a_node_leaves_the_slab_corner_where_the_line_bends_too_much():
    from app import outline
    slab, xy, quads, n = corner_bend()
    top = n[0, 2]
    held = [xy[n[i, j]] for i in range(8) for j in (0, 1)]
    for area, segs, freed in ((1e8, [], True), (1e4, [], False), (1e8, [wall(-10, 300, -10, 200)], False)):
        # on a large floor the open corner costs less than the bend, on a small one more; a node at a wall end stays
        p = Params(floor_area=area)
        cols, judge = judged(slab, held, p)
        cur = judge(xy, quads)
        assert cur["m"]["kinks_all_over_45"] == 1
        new, st, done = outline.unbend(xy, quads, cols, segs, outline._Outline(slab), p, judge, cur, post._no_worse)
        assert (done, st["m"]["kinks_all_over_45"]) == ((1, 0) if freed else (0, 1))
        assert {u for u in xy if new[u] != xy[u]} == ({top} if freed else set()) and new[top][1] == pytest.approx(300.0)
