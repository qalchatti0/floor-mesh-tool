"""Guard tests for app/crossturn.py and the round-corner fills of app/outline.py: one element per bay, second step (owner 12-18)."""
import math

import pytest
from shapely.geometry import Point, Polygon

from app import crossturn, lineturn, post
from app import outline as ol
from app import shape_metrics as sm
from app.engine import Params, mesh_floor
from app import tune
from app.tune import best_first, finalist_rank, hard_checks
from conftest import load
from test_outline import grid, setup


def rect(w, h):
    return Polygon([(0, 0), (w, 0), (w, h), (0, h)])


def at(xy, quads, x, y, tol=1.0):
    return any(math.dist(xy[u], (x, y)) <= tol for q in quads for u in q)


def merged(xy, quads, dom, cols, segs=(), no_worse=post._no_worse):
    p, judge, _, _ = setup(dom, cols, segs)
    hold = list(cols) + [(g[a], g[b]) for g in segs for a, b in (("x1", "y1"), ("x2", "y2"))] + list(ol._Outline(dom).corners)
    return judge, crossturn.merge_rows(xy, quads, hold, list(segs), p, judge, judge(xy, quads), no_worse, ol._Outline(dom))


# ---- two lines side by side
def test_two_lines_through_neighbouring_columns_become_one():
    xy, quads, _ = grid([0, 300, 600, 900, 1200], [0, 300, 350, 650])
    cols = [(300.0, 300.0), (600.0, 350.0), (900.0, 300.0)]
    _, (xy, out, st, rows, became) = merged(xy, quads, rect(1200, 650), cols)
    assert rows == 1 and len(out) == len(quads) - 4 and st["count"] == 0
    assert st["m"]["columns_on_node"] == 3 and all(at(xy, out, *c, tol=0.01) for c in cols)
    assert not set(became) & {u for q in out for u in q}          # a node that went is not used any more


def test_two_lines_with_a_column_each_at_the_same_place_stay_two():
    xy, quads, _ = grid([0, 300, 600, 900], [0, 300, 350, 650])
    _, (_, out, st, rows, _) = merged(xy, quads, rect(900, 650), [(300.0, 300.0), (300.0, 350.0)])
    assert rows == 0 and len(out) == len(quads) and st["m"]["columns_on_node"] == 2


def test_a_line_along_a_wall_stays_on_the_wall():
    xy, quads, _ = grid([0, 300, 600, 900], [0, 300, 350, 650])
    wall = {"uid": "W", "kind": "WALL", "x1": 300.0, "y1": 350.0, "x2": 600.0, "y2": 350.0}
    _, (_, _, st, rows, _) = merged(xy, quads, rect(900, 650), [(300.0, 350.0), (600.0, 350.0)], [wall])
    assert rows == 1 and st["m"]["segments_fully_on_edges"] == 1 and st["m"]["wall_ends_ok"] == st["m"]["wall_ends_total"]


def test_a_line_that_only_ends_on_a_wall_can_go():
    """Nothing needs the line y = 300; its ends stand on the two perimeter walls, which are lined all the same without it."""
    xy, quads, _ = grid([0, 300, 600, 900], [0, 200, 300, 500])
    walls = [{"uid": str(x), "kind": "WALL", "x1": x, "y1": 0.0, "x2": x, "y2": 500.0} for x in (0.0, 900.0)]
    _, (_, out, st, rows, _) = merged(xy, quads, rect(900, 500), [(300.0, 200.0)], walls)
    assert rows >= 1 and len(out) <= 6 and st["count"] == 0 and st["m"]["segments_fully_on_edges"] == 2 and st["m"]["columns_on_node"] == 1


def test_a_wall_end_is_a_fixed_point():
    xy, quads, _ = grid([0, 300, 600, 900], [0, 200, 300, 500])
    walls = [{"uid": "W", "kind": "WALL", "x1": 0.0, "y1": 0.0, "x2": 0.0, "y2": 300.0}]
    _, (xy, out, st, _, _) = merged(xy, quads, rect(900, 500), [(300.0, 200.0)], walls)
    assert at(xy, out, 0, 300, 0.01) and st["m"]["segments_fully_on_edges"] == 1


def stepped():
    """The top of floor l05_t3: a slab edge at y = 430 left of x = 300 and at y = 550 right of it. The line through the columns at y = 430 starts at the
    step, the line at y = 330 carries on to the left: from the step on they run side by side."""
    xy = {1: (0, 0), 2: (300, 0), 3: (600, 0), 4: (900, 0), 5: (0, 330), 6: (300, 330), 7: (600, 330), 8: (900, 330),
          9: (0, 430), 10: (300, 430), 11: (600, 430), 12: (900, 430), 13: (300, 550), 14: (600, 550), 15: (900, 550)}
    xy = {k: (float(x), float(y)) for k, (x, y) in xy.items()}
    quads = [[1, 2, 6, 5], [2, 3, 7, 6], [3, 4, 8, 7], [5, 6, 10, 9], [6, 7, 11, 10], [7, 8, 12, 11], [10, 11, 14, 13], [11, 12, 15, 14]]
    return xy, quads, Polygon([(0, 0), (900, 0), (900, 550), (300, 550), (0, 430)])


def test_a_row_that_starts_at_a_step_of_the_mesh_edge_goes():
    xy, quads, dom = stepped()
    runs = crossturn._part_rows(quads)
    assert any(els == {4, 5} and steps == {3: (10, 13)} for _, els, steps in runs)
    judge, (new, out, st, rows, _) = merged(xy, quads, dom, [(600.0, 430.0), (0.0, 330.0)])          # the line at y = 330 is needed left of the step only
    assert rows == 1 and len(out) == 6 and at(new, out, 600, 430, 0.01) and at(new, out, 0, 330, 0.01)
    assert set(st["profile"]) <= {"outline_gap"} and st["count"] < judge(xy, quads)["count"] / 5          # and the open corner at the step is filled


def test_part_rows_finds_nothing_in_a_plain_grid():
    assert crossturn._part_rows(grid([0, 1, 2, 3], [0, 1, 2, 3])[1]) == []


# ---- two lines that cross
def crossed(cols, segs=()):
    xs, ys = [0, 250, 500, 750, 1000, 1250], [0, 250, 500, 750, 1000, 1250]
    xy, quads, _ = grid(xs, ys)
    dom = rect(1250, 1250)
    p, judge, _, _ = setup(dom, cols, segs)
    hold = list(cols) + list(ol._Outline(dom).corners)
    return quads, crossturn.run(xy, quads, hold, list(segs), p, judge, judge(xy, quads), post._no_worse, ol._Outline(dom))


def test_two_lines_needed_on_one_side_only_become_one(monkeypatch):
    """With five elements allowed at a node; with four (owner 12-26) both lines stay."""
    cols = [(250.0, 500.0), (500.0, 250.0), (500.0, 500.0)]
    assert sm.crowded_nodes(crossed(cols)[1][1]) == 0
    monkeypatch.setattr(sm, "MAX_AT_NODE", 5)
    old, (xy, quads, st, n, saved, ids) = crossed(cols)
    assert n >= 1 and saved >= 1 and len(quads) == len(old) - saved and st["count"] == 0
    assert all(at(xy, quads, *c, tol=0.01) for c in cols) and st["m"]["hanging_nodes"] == 0 and st["m"]["overlapping_elements"] == 0
    assert ids <= {u for q in quads for u in q}


def test_crossing_turns_give_the_same_mesh_every_time():
    cols = [(250.0, 500.0), (500.0, 250.0), (500.0, 500.0)]
    assert crossed(cols)[1][:2] == crossed(cols)[1][:2]


# ---- straight lines
def test_a_bent_line_is_straightened_and_the_column_stays():
    xy, quads, n = grid([0, 300, 600, 900], [0, 300, 600, 900])
    xy[n[1, 1]] = (300.0, 420.0)
    dom, col = rect(900, 900), xy[n[2, 2]]
    p, judge, _, _ = setup(dom, [col])
    cur = judge(xy, quads)
    assert cur["m"]["kinks_all_over_30"] >= 1
    new, st, steps = crossturn.straighten(xy, quads, [col] + list(ol._Outline(dom).corners), [], p, judge, cur, post._no_worse, ol._Outline(dom))
    assert steps >= 1 and st["m"]["kinks_all_over_30"] == 0 and new[n[2, 2]] == col
    assert all(Point(new[u]).distance(dom) == 0 for u in new)


# ---- a line from a corner that points into the slab
def test_a_line_that_starts_at_an_opening_corner_can_turn(monkeypatch):
    """Only the corner (300, 250) of the opening needs the line y = 250. Ending it inside the slab makes a node with five elements: refused, unless five are allowed."""
    xs, ys = [0, 300, 500, 700, 900, 1100, 1300, 1500, 1700], [0, 250, 450, 700]
    xy, quads, n = grid(xs, ys)
    quads = quads[1:]          # no slab in the first bay
    dom = rect(1700, 700).difference(Polygon([(0, 0), (300, 0), (300, 250), (0, 250)]))
    p, judge, _, _ = setup(dom)
    hold = list(ol._Outline(dom).corners)
    assert sm.crowded_nodes(lineturn.run(xy, quads, hold, [], p, judge, judge(xy, quads), post._no_worse)[1]) == 0
    monkeypatch.setattr(sm, "MAX_AT_NODE", 5)
    xy, out, st, turns, saved, _ = lineturn.run(xy, quads, hold, [], p, judge, judge(xy, quads), post._no_worse)
    assert turns >= 1 and saved >= 1 and st["count"] == 0 and at(xy, out, 300, 250, 0.01)


def test_a_thin_row_on_the_mesh_edge_goes_and_the_edge_stays_on_the_slab():
    xy, quads, _ = grid([0, 300, 600, 900], [0, 300, 350])
    _, (new, out, st, rows, _) = merged(xy, quads, rect(900, 350), [])
    assert rows >= 1 and len(out) <= 3 and st["count"] == 0 and {y for _, y in new.values()} == {0.0, 350.0}


def test_only_a_node_with_three_sides_is_a_line_turn():
    xy, quads, n = grid([0, 300, 600], [0, 300, 600])
    xy[n[1, 1]] = (300.0, 450.0)
    assert sm.kink_passes(xy, quads)[0] and lineturn.bends_at(xy, quads, {n[1, 1]}) == 0


def test_the_two_ways_to_finish_are_compared_with_the_full_measure(monkeypatch):
    """Split bays, skewed elements and overlaps are left out while the passes run, so the choice between the two finished meshes has to measure them."""
    seen, pick = [], tune.best_first

    def spy(ms, params):
        seen.append(ms)
        return pick(ms, params)
    monkeypatch.setattr(post, "best_first", spy)
    floor = load("gravity", "l05_t3")
    floor["plan_columns"] = load("target", "l05_t3")["plan_columns"]
    mesh_floor(floor, Params(line_merge=False))
    assert seen and all(len(ms) == 2 and all("split_bays" in m and "skewed_elements" in m for m in ms) for ms in seen)


# ---- what the judge may trade
def state(n, **broken):
    return {"m": {"element_count": n}, "profile": dict(broken), "count": sum(broken.values())}


def test_fewer_elements_may_cost_a_little_edge_only_where_the_edge_is_broken_already():
    ok = post.for_fewer(post._no_worse)
    assert ok(state(94, outline_gap=5), state(100, outline_gap=3))                     # 6 elements for 2 pieces
    assert not ok(state(96, outline_gap=5), state(100, outline_gap=3))                 # 4 elements are not worth 2 pieces
    assert not ok(state(50, outline_gap=1), state(100))                                # the edge rule passes: it still has to pass
    assert not ok(state(50, outline_gap=3, kinks45=1), state(100, outline_gap=3))      # every other rule is as strict as before
    assert not ok(state(50, outline_gap=4, columns=1), state(100, outline_gap=3))
    assert ok(state(99, outline_over=3), state(100, outline_gap=3))                    # gap and overhang are one sum


def test_a_gap_that_cancels_an_overhang_does_not_win_the_final_pick():
    """Floor l05_t3: 55 elements, gap 2.93 % and overhang 1.49 % (area 1.54 % off) lost to 64 elements with 2.80 % and 2.30 % (0.5 % off)."""
    base = {"columns_on_node": 1, "columns_total": 1, "segments_fully_on_edges": 0, "segments_total": 0, "bad_elements": 0, "min_angle_deg": 60.0, "max_angle_deg": 120.0,
            "close_node_pairs": 0, "zero_length_edges": 0, "rect_share": 0.8}
    a = {**base, "element_count": 55, "area_error": -0.0154, "outline_gap_pct": 2.93, "outline_over_pct": 1.49, "outline_gap_widest_in": 99.0}
    b = {**base, "element_count": 64, "area_error": -0.005, "outline_gap_pct": 2.80, "outline_over_pct": 2.30, "outline_gap_widest_in": 98.0}
    p = Params()
    assert finalist_rank(a, p) < finalist_rank(b, p)
    assert any("area" in t for t in hard_checks(a, p))          # the check itself is as strict as before
    gap = {**base, "element_count": 6, "area_error": -0.02174, "outline_gap_pct": 2.118, "outline_over_pct": 0.0, "outline_gap_widest_in": 99.0}
    both = {**gap, "element_count": 54, "area_error": -0.0079, "outline_over_pct": 1.385}
    assert finalist_rank(gap, p) < finalist_rank(both, p)         # the gap is measured a little smaller than the area is off (its 0.25 in buffer)
    d = {**a, "area_error": -0.08}
    assert finalist_rank(d, p)[0] == 1                            # more area off than gap and overhang explain: a core rule
    c = {**base, "element_count": 10, "area_error": -0.03}
    assert finalist_rank(c, p)[0] == 1                            # area off with no gap or overhang to explain it stays a core rule


def test_a_near_tie_between_meshes_that_break_a_rule_goes_to_the_cleaner_one():
    """Floor l02: 148 elements at 326.0 beat 136 elements at 326.4 after one node moved a few inches."""
    base = {"columns_on_node": 1, "columns_total": 1, "segments_fully_on_edges": 0, "segments_total": 0, "bad_elements": 0, "min_angle_deg": 60.0, "max_angle_deg": 120.0,
            "close_node_pairs": 0, "zero_length_edges": 0, "rect_share": 1.0, "area_error": 0.0, "outline_gap_pct": 0.0}
    p = Params()
    edge = lambda n, over, **k: {**base, "element_count": n, "outline_over_pct": over, **k}
    a, b = edge(300, 0.50), edge(301, 0.48)
    ra, rb = finalist_rank(a, p), finalist_rank(b, p)
    assert ra != rb and abs(ra[-1] - rb[-1]) <= 0.01 * min(ra[-1], rb[-1])
    assert best_first([a, b], p) == best_first([b, a], p)[::-1] == [0, 1]                        # the fewer elements, in whatever order they come
    thin = edge(299, 0.0501, elements_aspect_over_15=1)
    at_edge = finalist_rank(edge(100, 0.0501), p)[-1] - 100                                       # what the overhang costs in both
    near = edge(int(finalist_rank(thin, p)[-1] - at_edge) + 2, 0.0501)                           # two elements worse: a near tie
    assert finalist_rank(near, p)[-1] > 0 and best_first([thin, near], p)[0] == 1                 # a rule broken inside the mesh weighs more than elements
    one, two = edge(300, 0.0501, split_bays=1), edge(299, 0.0501, split_bays=2)
    assert best_first([two, one], p)[0] == 1                                                     # one element per bay comes before one element less
    far = edge(200, 0.0501)
    assert best_first([a, far], p)[0] == 1                                                       # not a tie: the score decides
    ok, ok2 = {**base, "element_count": 300, "outline_over_pct": 0.0}, {**base, "element_count": 299, "outline_over_pct": 0.0, "kinks_all_over_30": 1}
    assert best_first([ok, ok2], p)[0] == min((0, 1), key=lambda i: finalist_rank([ok, ok2][i], p))      # meshes that pass: the plain order


def test_split_bays_and_skewed_elements_are_counted():
    xy, quads, n = grid([0, 200, 400], [0, 300])
    cols = [{"x": x, "y": y} for x, y in ((0.0, 0.0), (400.0, 0.0), (0.0, 300.0))]
    assert sm.split_bays(xy, quads, cols) == (1, 2)               # 0-400 along x is cut at 200, 0-300 along y is one side
    assert sm.skewed_elements(xy, quads) == 0
    xy[n[1, 1]] = (390.0, 300.0)
    assert sm.skewed_elements(xy, quads) >= 1


# ---- rounded slab corners
def test_a_rounded_slab_corner_is_followed():
    arc = [(900 - 250 + 250 * math.sin(math.radians(a)), 900 - 250 + 250 * math.cos(math.radians(a))) for a in range(0, 91, 5)]
    dom = Polygon([(0, 0), (900, 0)] + arc[::-1] + [(0, 900)])
    xy, quads, _ = grid([0, 300, 600, 900], [0, 300, 600, 900])
    p, judge, _, _ = setup(dom)
    cur = judge(xy, quads)
    new, out, st, _ = ol.follow(xy, quads, set(), [], [], ol._Outline(dom), p, judge, cur, post.edge_as_one(post._no_worse))
    assert cur["profile"]["outline_over"] >= 1
    assert st["count"] < cur["count"] and sum(st["profile"].get(k, 0) for k in ("outline_gap", "outline_over")) < cur["profile"]["outline_over"]
    assert st["m"]["min_angle_deg"] >= 30 and st["m"]["max_angle_deg"] <= 150


# ---- real floors
def plan(fl):
    g = load("gravity", fl)
    g["plan_columns"] = load("target", fl)["plan_columns"]
    return g


def test_l05_t3_is_as_coarse_as_the_hand_mesh():
    r = mesh_floor(plan("l05_t3"), Params(target_size=450.0, snap_tol=168.8, conflict_aware=True, chains_first=True, edge_tol=12.0))          # the app's edge tolerance (owner 12-26); without it four at a node leave a thin row, 48 elements
    m = r["metrics"]
    assert m["element_count"] <= 47 and m["split_bays"] <= 6          # by hand: 47 elements, 6 split bays
    assert m["columns_on_node"] == m["columns_total"] and m["segments_fully_on_edges"] == m["segments_total"]
