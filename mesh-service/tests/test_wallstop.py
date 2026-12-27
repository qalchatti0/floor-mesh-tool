"""
Guard tests for dev session 12: a mesh line may stop at a wall (owner 12-24, as in the hand meshes). shape_metrics.conform says which nodes on the side of an
element are such a stop, app/wallstop.py makes them. Lengths are inches.
"""
import math

import pytest
from shapely.geometry import Polygon, box

from app import outline, post, tune, wallstop
from app import shape_metrics as sm
from app.engine import Params, measure_mesh, mesh_floor
from test_outline import grid

P = Params()


def wall(x1, y1, x2, y2, kind="WALL", uid="W"):
    return {"uid": f"{uid}{x1}{y1}{x2}{y2}", "kind": kind, "x1": float(x1), "y1": float(y1), "x2": float(x2), "y2": float(y2)}


def col(x, y):
    return {"uid": f"C{x}-{y}", "x": float(x), "y": float(y)}


def measured(xy, quads, domain, cols=(), segs=(), p=P, pairs=True):
    a, b, _ = post.compact(xy, quads)
    return measure_mesh(a, b, domain, list(cols), list(segs), p, [], area_domain=domain, pairs=pairs)["metrics"]


def ran(xy, quads, domain, cols=(), segs=(), p=P, log=None):
    def measure(a, b, *_, **__):
        return measured(a, b, domain, cols, segs, p, False)
    judge = post.judge_of(measure, p, domain, None)
    from app.lineturn import hard_ends
    ol = outline._Outline(domain)
    keep = [(c["x"], c["y"]) for c in cols] + hard_ends(list(segs)) + list(ol.corners)
    return wallstop.run(xy, quads, keep, list(segs), p, judge, judge(xy, quads), post._no_worse, ol, list(cols), log)


# ---- which node on a side is a stop
#   0---200---400     above y = 200: two elements; below: one element 0-400. The node (200, 200) stands on the side of the lower one
def half():
    xy, quads, n = grid([0, 200, 400], [0, 200, 400])
    return xy, [[n[0, 0], n[2, 0], n[2, 1], n[0, 1]], quads[2], quads[3]], n[1, 1]


SLAB = box(0, 0, 400, 400)


@pytest.mark.parametrize("segs, stop", [
    ([wall(0, 200, 200, 200)], True),                                    # the end of a wall, the side goes on in the line of the wall
    ([wall(0, 200, 400, 200)], True),                                    # a node within a wall
    ([wall(0, 200, 120, 200), wall(120, 200, 200, 200)], True),          # a wall drawn in two pieces
    ([wall(200, 200, 200, 400)], False),                                 # the wall meets the side square: nothing joins the two elements
    ([wall(0, 200, 190, 200)], False),                                   # the wall ends before the node
    ([wall(0, 200, 200, 200, "BEAM")], False),                           # at walls only
    ([], False),
], ids=["wall end", "within a wall", "two pieces", "square to the side", "wall too short", "beam", "no wall"])
def test_only_a_node_on_a_wall_along_the_side_is_a_stop(segs, stop):
    xy, quads, u = half()
    m = measured(xy, quads, SLAB, segs=segs)
    assert (m["wall_stops"], m["hanging_nodes"]) == ((1, 0) if stop else (0, 1))
    assert ("hanging" in tune.broken_profile(m, P, True)) is not stop


@pytest.mark.parametrize("off", [{"wall_stops": False}, {"line_turns": False}])
def test_with_the_option_off_it_is_a_hanging_node_as_before(off):
    xy, quads, _ = half()
    m = measured(xy, quads, SLAB, segs=[wall(0, 200, 400, 200)], p=Params(**off))
    assert (m["wall_stops"], m["hanging_nodes"]) == (0, 1)


def test_the_elements_beside_a_stop_are_inside_the_mesh_and_the_line_through_it_is_straight():
    xy, quads, u = half()
    segs = [wall(0, 200, 400, 200)]
    ring, stops = sm.conform(xy, quads, [(u, tuple(sorted((quads[0][2], quads[0][3]))))], segs)
    assert len(stops) == 1 and len(ring[0]) == 5 and ring[1:] == quads[1:] and quads[0] == [1, 3, 6, 4]
    k = ring[0].index(u)
    assert {ring[0][k - 1], ring[0][(k + 1) % 5]} == {quads[0][2], quads[0][3]}
    m = measured(xy, quads, SLAB, segs=segs)
    assert m["kinks_all_over_30"] == 0 and m["edges_shared_by_3plus"] == 0 and m["boundary_edges"] == 7


# ---- the three moves
def rows(xs, ys, gone=()):
    xy, quads, n = grid(xs, ys)
    w = len(xs) - 1
    return xy, [q for k, q in enumerate(quads) if (k % w, k // w) not in gone], n


def test_the_line_of_a_wall_end_is_taken_out_across_the_slab():
    """A wall ends at (240, 300). Below it one line is enough; above, the line stays. The hand mesh does this at 38 wall ends."""
    segs = [wall(0, 300, 240, 300), wall(240, 300, 240, 600)]
    cols = [col(300, 0), col(300, 600), col(600, 300), col(0, 0), col(600, 600), col(600, 0)]
    xy, quads, n = rows([0, 240, 300, 600], [0, 300, 600])
    got, els, st, moves = ran(xy, quads, box(0, 0, 600, 600), cols, segs)
    m = measured(got, els, box(0, 0, 600, 600), cols, segs)
    assert moves >= 1 and len(els) < len(quads) and m["wall_stops"] >= 1 and m["hanging_nodes"] == 0
    assert m["columns_on_node"] == len(cols) and m["segments_fully_on_edges"] == 2 and m["wall_ends_ok"] == m["wall_ends_total"]


def test_a_bent_line_goes_straight_to_another_place_on_the_wall():
    """The line of the column at (330, 0) is bent to the end of the inner wall at (180, 180). It goes straight up to the long wall instead and stops there."""
    segs = [wall(0, 180, 600, 180), wall(180, 180, 180, 480)]
    cols = [col(330, 0), col(0, 0), col(600, 0)]
    xy, quads, n = grid([0, 180, 600], [0, 180, 480])
    xy[n[1, 0]] = (330.0, 0.0)
    slab, log = box(0, 0, 600, 480), []
    got, els, st, moves = ran(xy, quads, slab, cols, segs, log=log)
    m = measured(got, els, slab, cols, segs)
    assert moves == 1 and log[0][0] == "move" and len(els) == len(quads) and m["skewed_elements"] == 0
    assert m["wall_stops"] == 2          # the end of the inner wall stands on a side below, the new node on a side above
    on_wall = {round(x) for x, y in got.values() if abs(y - 180) < 0.01}
    assert {0, 180, 600} <= on_wall and any(abs(x - 330) < 60 for x in on_wall)


def squeezed():
    """Two walls end on a long wall (x = 0) between the lines of two columns: three elements are squeezed in there."""
    xy = {1: (0.0, 0.0), 2: (0.0, 100.0), 3: (0.0, 200.0), 4: (0.0, 300.0), 5: (300.0, 0.0), 6: (300.0, 300.0), 7: (200.0, 120.0), 8: (200.0, 180.0),
          9: (-200.0, 0.0), 10: (-200.0, 100.0), 11: (-200.0, 200.0), 12: (-200.0, 300.0)}
    quads = [[1, 5, 7, 2], [2, 7, 8, 3], [3, 8, 6, 4], [7, 5, 6, 8], [9, 1, 2, 10], [10, 2, 3, 11], [11, 3, 4, 12]]
    return xy, quads


def test_the_elements_squeezed_in_along_a_wall_become_one():
    segs = [wall(0, 0, 0, 300), wall(-200, 100, 0, 100), wall(-200, 200, 0, 200)]
    cols = [col(300, 0), col(300, 300)]
    xy, quads = squeezed()
    log = []
    got, els, st, moves = ran(xy, quads, box(-200, 0, 300, 300), cols, segs, log=log)
    m = measured(got, els, box(-200, 0, 300, 300), cols, segs)
    assert [x[0] for x in log if not x[0].startswith("refused")] == ["one"] and len(els) == 4 and m["wall_stops"] == 2 and not tune.hard_checks(m, P, True)
    assert sorted(els[-1]) == [1, 4, 5, 6]


def test_a_column_on_the_wall_keeps_its_line():
    segs = [wall(0, 0, 0, 300), wall(-200, 100, 0, 100), wall(-200, 200, 0, 200)]
    cols = [col(300, 0), col(300, 300), col(0, 100)]
    xy, quads = squeezed()
    got, els, st, moves = ran(xy, quads, box(-200, 0, 300, 300), cols, segs)
    assert any({2, v} <= set(q) for q in els for v in set(got) - {1, 2, 3, 4} if got[v][0] > 0)
    assert measured(got, els, box(-200, 0, 300, 300), cols, segs)["columns_lines_both"] == 3


def test_nothing_happens_without_walls_or_with_the_option_off():
    xy, quads = squeezed()
    segs = [wall(0, 0, 0, 300), wall(-200, 100, 0, 100), wall(-200, 200, 0, 200)]
    slab = box(-200, 0, 300, 300)
    for s, p in ((segs, Params(wall_stops=False)), ([{**g, "kind": "BEAM"} for g in segs], P), ([], P)):
        got, els, st, moves = ran(xy, quads, slab, (), s, p)
        assert (got, els, moves) == (xy, quads, 0)


def test_no_wall_end_goes_without_a_node():
    """No element on the other side of the long wall holds its corners: there the end of the wall that meets it needs its line."""
    xy, quads = squeezed()
    segs = [wall(0, 0, 0, 300), wall(0, 100, 0, 101), wall(-200, 100, 0, 100)]
    got, els, st, moves = ran(xy, quads[:4], box(0, 0, 300, 300), [col(300, 0), col(300, 300)], segs)
    assert any(math.dist(got[u], (0, 100)) < 0.01 for q in els for u in q)


# ---- the whole engine
def core_floor(shuffle=False):
    """A slab with columns 300 in apart around a core whose inner walls end on its long side."""
    pts = [("1", 0, 0), ("2", 1800, 0), ("3", 1800, 1500), ("4", 0, 1500)]
    cs = [{"uid": f"C{i}{j}", "x": 300.0 * i, "y": 300.0 * j, "section": "COL"} for i in range(0, 7) for j in range(0, 6) if not (i in (3,) and j in (2, 3))]
    w = [wall(750, 480, 1050, 480), wall(1050, 480, 1050, 1000), wall(750, 1000, 1050, 1000), wall(750, 480, 750, 1000), wall(750, 700, 1050, 700), wall(750, 810, 1050, 810)]
    if shuffle:
        cs, w, pts = cs[::-1], w[2:] + w[:2], pts[::-1]
    return {"story_label": "T", "points": [{"uid": u, "x": float(x), "y": float(y)} for u, x, y in pts], "shells": [{"uid": "S1", "vertices": ["1", "2", "3", "4"], "section": "SLAB"}],
            "plan_columns": cs, "plan_segments": w}


def test_the_engine_stops_lines_at_the_core_with_no_rule_broken_more_and_the_same_in_any_order():
    on, off = (mesh_floor(core_floor(), Params(wall_stops=k)) for k in (True, False))
    a, b = on["metrics"], off["metrics"]
    assert a["hanging_nodes"] == b["hanging_nodes"] == b["wall_stops"] == 0 and a["wall_stops"] >= 1
    assert tune.finalist_rank(a, P) < tune.finalist_rank(b, P) and a["columns_on_node"] == a["columns_total"] and a["segments_fully_on_edges"] == a["segments_total"]
    again = mesh_floor(core_floor(True), Params())
    assert [(n["x"], n["y"]) for n in again["nodes"]] == [(n["x"], n["y"]) for n in on["nodes"]] and [e["nodes"] for e in again["elements"]] == [e["nodes"] for e in on["elements"]]


# ---- the last step: more near rectangles, no element more or less
def pushed():
    """A 3 x 3 grid with a column at each corner of the floor; the four inner nodes are pushed aside so the elements stand 16 to 25 deg off square."""
    from app import reshape
    xy, quads, n = grid([0, 300, 600, 900], [0, 300, 600, 900])
    for (i, j), (dx, dy) in {(1, 1): (90, 40), (2, 1): (80, -60), (1, 2): (-60, 80), (2, 2): (-90, -50)}.items():
        x, y = xy[n[i, j]]
        xy[n[i, j]] = (x + dx, y + dy)
    slab, cols = box(0, 0, 900, 900), [col(0, 0), col(900, 0), col(0, 900), col(900, 900)]
    judge = post.judge_of(lambda a, b, *_, **__: measured(a, b, slab, cols, (), P, False), P, slab, None)

    def squared():
        return reshape.square_up(xy, quads, [(c["x"], c["y"]) for c in cols], [], P, judge, judge(xy, quads), post._no_worse, outline._Outline(slab), cols)
    return xy, quads, n, squared


def test_the_last_step_squares_the_elements_up_and_leaves_the_columns_alone():
    xy, quads, n, squared = pushed()
    got, st = squared()
    assert sm.rect_share(xy, quads) < 0.7 and sm.rect_share(got, quads) == 1.0
    assert all(got[n[i, j]] == xy[n[i, j]] for i in (0, 3) for j in (0, 3)) and st["count"] == 0


def test_the_last_step_never_splits_a_bay(monkeypatch):
    """Review of 2026-12-24: on l04 it won 0.4 of shape price and split a bay, which counts 10 in the final pick."""
    xy, quads, _, squared = pushed()
    before = dict(xy)
    monkeypatch.setattr(sm, "split_bays", lambda pts, *_: (0 if dict(pts) == before else 1, 9))
    assert squared()[0] == before


@pytest.mark.parametrize("more, bad, thin, taken", [(0.2, 0, 0, True), (0.3, 0, 0, False), (0.0, 1, 0, False), (0.0, 0, 1, False)])
def test_a_near_rectangle_may_cost_a_quarter_element_and_no_bad_shape(monkeypatch, more, bad, thin, taken):
    """Near rectangles come before the fewest elements: l04 had 60 % of them where the hand mesh has 70 %, because no shape was allowed to get dearer."""
    from app import reshape
    xy, quads, _, squared = pushed()
    before, share = dict(xy), lambda pts: sum(sm.worst_corner([pts[u] for u in q]) <= reshape.FAIR for q in quads)

    def costs(pts, _):
        won = share(pts) - share(before)
        return {"shape_price": 5.0 + more * won, "elements_skew_over_45": bad * (won > 0), "thin_strips": thin * (won > 0)}
    monkeypatch.setattr(sm, "shape_costs", costs)
    monkeypatch.setattr(post, "_no_worse", lambda new, cur: True)
    got = squared()[0]
    assert (share(got) > share(before)) == taken and (taken or got == before)


def test_a_node_that_leaves_the_slab_edge_is_held_and_the_rest_still_moves(monkeypatch):
    """l04: one node slid off a bend of the slab edge, the overhang went up a step and the whole floor lost 13 near rectangles."""
    from app import reshape
    monkeypatch.setattr(reshape, "SQUARE_TURNS", 1)          # the later rounds try every element by itself
    xy, quads, n = grid([0, 300, 600, 900], [0, 300, 600, 900])
    for (i, j), (dx, dy) in {(1, 1): (90, 40), (2, 1): (80, -60), (1, 2): (-60, 80), (2, 2): (-90, -50)}.items():
        x, y = xy[n[i, j]]
        xy[n[i, j]] = (x + dx, y + dy)
    bend, other = n[1, 0], n[2, 3]
    xy[bend], xy[n[2, 0]], xy[other] = (450.0, -30.0), (600.0, -20.0), (470.0, 900.0)
    slab = Polygon([(0, 0), (450, -30), (900, 0), (900, 900), (0, 900)])
    cols, asked = [col(0, 0), col(900, 0), col(0, 900), col(900, 900)], []

    def judge(pts, _):
        asked.append(pts[bend] != xy[bend])
        return {"profile": {"outline_over": int(asked[-1])}, "m": {}}
    got, _ = reshape.square_up(xy, quads, [(c["x"], c["y"]) for c in cols], [], P, judge, {"profile": {"outline_over": 0}, "m": {}},
                               lambda new, cur: new["profile"]["outline_over"] <= cur["profile"]["outline_over"], outline._Outline(slab), cols)
    assert asked == [True, False] and got[bend] == xy[bend] and got[other] != xy[other]
    assert sm.rect_share(got, quads) > sm.rect_share(xy, quads)


def test_a_side_goes_straight_up_when_that_costs_no_shape():
    from app import reshape
    xy, quads, n = grid([0, 300, 600], [0, 300])
    at = n[1, 1]
    xy[at] = (340.0, 300.0)          # 7.6 deg off: near rectangles all the same
    a, b = (reshape._fine(xy, quads, [at], {}, 565.0, (), None, reshape.SQUARE, reshape.SQUARE_ROUNDS, 0.067, 14.7, 1.0, 0.0, level) for level in (0.0, reshape.SQUARE_LEVEL))
    assert a[at] == xy[at] and reshape.tilted(a, at, n[1, 0]) and not reshape.tilted(b, at, n[1, 0])


def test_the_last_step_takes_a_straight_side_with_no_near_rectangle_more():
    """The first element stays 20 deg off square between its columns; the side beside it, 7.6 deg off, can still go straight up."""
    from app import reshape
    xy, quads, n = grid([0, 300, 600, 900], [0, 300])
    xy[n[0, 1]], xy[n[1, 1]] = (110.0, 300.0), (260.0, 300.0)
    slab, cols = Polygon([(0, 0), (900, 0), (900, 300), (110, 300)]), [col(*xy[u]) for k, u in n.items() if k != (1, 1)]
    got, _ = reshape.square_up(xy, quads, [(c["x"], c["y"]) for c in cols], [], P, lambda *_: {"profile": {}, "m": {}}, {"profile": {}, "m": {}}, lambda new, cur: True, outline._Outline(slab), cols)
    assert sm.rect_share(got, quads) == sm.rect_share(xy, quads) < 1.0
    assert reshape.tilted(xy, n[1, 0], n[1, 1]) and not reshape.tilted(got, n[1, 0], n[1, 1])


def test_no_element_gets_narrower_than_the_narrowest_one_while_nodes_settle():
    from app import reshape
    from app.crossturn import _narrowest
    xy, quads, n = grid([0, 15, 300], [0, 120, 420])
    xy[n[1, 1]] = (75.0, 120.0)          # the strip is 15 in wide above and 75 below: its corner gets near square only when it gets narrower
    assert _narrowest(xy, quads) == 45.0
    a, b = (reshape._fine(xy, quads, [n[1, 1]], {}, 565.0, (), None, reshape.SQUARE, reshape.SQUARE_ROUNDS, 0.067, 14.7, 1.0, slim) for slim in (0.0, 45.0))
    assert _narrowest(a, quads) < 40.0 and _narrowest(b, quads) >= 44.9


def test_two_moves_far_apart_are_both_made():
    """Review of 2026-12-24: the second one comes from the memory of the first round. Its new node had the number that the new node of the first move has now, and
    the mesh was built with the wrong one of the two."""
    def cell(x0):
        return [wall(x0, 180, x0 + 600, 180), wall(x0 + 180, 180, x0 + 180, 480)], [col(x0 + 330, 0), col(x0, 0), col(x0 + 600, 0)]
    xs = [0, 180, 600, 1000, 1400, 1800, 2200, 2600, 3000, 3400, 3580, 4000]
    segs, cols = [], []
    xy, quads, n = grid(xs, [0, 180, 480])
    for x0 in (0, 3400):
        s, c = cell(x0)
        segs, cols = segs + s, cols + c
        xy[n[xs.index(x0 + 180), 0]] = (x0 + 330.0, 0.0)
    got, els, _, moves = ran(xy, quads, box(0, 0, 4000, 480), cols, segs)
    assert moves == 2
    assert measured(got, els, box(0, 0, 4000, 480), cols, segs)["wall_stops"] == 4
