"""
Guard tests for dev session 11: near-rectangles. The price of a bad shape, lines that lean from a slab corner to a column (and the line of its own that
prevents one), and the last look at the shape of the elements (app/reshape.py). Lengths are inches.
"""
import math

import pytest
from shapely import affinity
from shapely.geometry import Polygon, box

from app import outline, post, reshape, tune
from app import shape_metrics as sm
from app.engine import Params, _leaning_pairs, measure_mesh, mesh_floor
from app.lineturn import _bends_and_ends, _key, worth
from test_openings import grid as floor_grid, hole
from test_outline import grid


def col(x, y, uid="C"):
    return {"uid": uid, "x": float(x), "y": float(y)}


def pts(xy, quads):
    return [[xy[u] for u in q] for q in quads]


def judged(domain, cols=(), segs=(), p=None, shape=True):
    """The judge of the final passes for a hand-made mesh."""
    p = p or Params()

    def measure(a, b, *_, **__):
        return measure_mesh(a, b, domain, list(cols), list(segs), p, [], area_domain=domain)["metrics"]
    return post.judge_of(measure, p, domain, None, shape)


# ---- the price of a shape
def off_square(deg, side=200.0):
    """A rhombus whose corners stand deg off square."""
    s, c = side * math.sin(math.radians(deg)), side * math.cos(math.radians(deg))
    return [(0.0, 0.0), (side, 0.0), (side + s, c), (s, c)]


def test_a_near_rectangle_costs_nothing_one_element_at_30_deg_off_square_and_past_45_it_jumps():
    """Changed 12-24 (session 12): the price began with a jump from 0 to 1 at 30 deg, so 29 deg was as good as square and the tower floors had 60 % near rectangles
    against 70 % in the hand meshes. Now it rises evenly from 15 deg (a near rectangle) to 1 at 30 deg. From 30 deg on it is what it was."""
    price = sm.corner_price
    assert sm.bay_price(off_square(0)) == price(0) == price(15) == 0 and sm.bay_price(off_square(15)) == pytest.approx(0, abs=1e-6)
    assert price(22.5) == pytest.approx(0.5) and price(30) == pytest.approx(1)
    assert price(30.01) == pytest.approx(1, abs=0.01) and price(45) == pytest.approx(3) and price(45.05) == pytest.approx(3, abs=0.01)
    assert 1 < price(37.5) < 3
    assert price(45.06) - price(45.05) >= 3
    assert price(58) > price(50) > price(45.06)
    assert sm.bay_price(off_square(45)) == pytest.approx(3, abs=1e-6) and sm.bay_price(off_square(46)) > 6


def test_a_strip_under_60_in_has_a_price():
    def strip(w):
        return [(0.0, 0.0), (300.0, 0.0), (300.0, w), (0.0, w)]
    assert sm.width_of(strip(30)) == 30 and sm.width_of(strip(30)[1:] + strip(30)[:1]) == 30
    assert sm.bay_price(strip(30)) == pytest.approx(1.5) and sm.bay_price(strip(60)) == sm.bay_price(strip(200)) == 0
    assert sm.bay_price(strip(59)) > 0


def test_the_price_does_not_depend_on_the_first_corner_or_the_way_round():
    q = [(0.0, 0.0), (260.0, 10.0), (90.0, 45.0), (-20.0, 40.0)]
    ways = [w[k:] + w[:k] for w in (q, q[::-1]) for k in range(4)]
    assert sm.bay_price(q) > 3
    assert [sm.bay_price(w) for w in ways] == pytest.approx([sm.bay_price(q)] * 8)


def test_shape_costs_counts_the_bad_corners_and_the_strips():
    shapes = [off_square(0), off_square(45), off_square(50), [(0, 0), (300, 0), (300, 30), (0, 30)]]
    xy = {4 * i + k: q[k] for i, q in enumerate(shapes) for k in range(4)}
    quads = [[4 * i + k for k in range(4)] for i in range(4)]
    got = sm.shape_costs(xy, quads)
    assert (got["elements_skew_over_45"], got["thin_strips"]) == (1, 1)
    assert got["shape_price"] == pytest.approx(sum(sm.bay_price(q) for q in shapes), abs=0.01)


# ---- lines that lean from a slab corner to a column
SLAB = box(0, 0, 600, 600)


def leaning(column, slab=SLAB, through=None, turn=0.0, at=(0.0, 0.0)):
    """A side (or two, through a free node) from the slab corner `at` to the column, the whole floor turned by `turn` deg."""
    def spin(q):
        a = math.radians(turn)
        return q[0] * math.cos(a) - q[1] * math.sin(a), q[0] * math.sin(a) + q[1] * math.cos(a)
    xy = {1: spin(at), 2: spin(column), **({3: spin(through)} if through else {})}
    sides = {(1, 3): 2, (2, 3): 2} if through else {(1, 2): 2}
    corners = sm.slab_corners(affinity.rotate(slab, turn, origin=(0, 0)))
    return sm.leaning_lines(xy, sides, [col(*spin(column))], corners)


@pytest.mark.parametrize("turn", [0.0, 30.0])
def test_a_side_from_a_slab_corner_to_a_column_leans_at_45_deg_and_not_straight_up(turn):
    assert leaning((200, 200), turn=turn) == [(1, 2)]
    assert leaning((0, 300), turn=turn) == []                       # along the slab edge
    assert leaning((20, 300), turn=turn) == []                      # 4 deg off it
    assert leaning((200, 200), turn=turn, through=(90, 110)) == [(1, 2)]
    assert leaning((0, 300), turn=turn, through=(30, 150)) == []


def test_a_corner_of_the_slab_is_where_its_edge_turns():
    got = sm.slab_corners(Polygon([(0, 0), (300, 0), (600, 0), (600, 600), (0, 600)]))
    assert [c[:2] for c in got] == [(0, 0), (0, 600), (600, 0), (600, 600)]


def test_a_column_on_a_slab_corner_is_not_a_column_at_the_end_of_a_leaning_line():
    xy, sides = {1: (0.0, 0.0), 2: (190.0, 200.0)}, {(1, 2): 2}
    one, two = (0.0, 0.0, 0.0, 90.0), (190.0, 200.0, 0.0, 90.0)
    assert sm.leaning_lines(xy, sides, [col(190, 200)], [one]) == [(1, 2)]
    assert sm.leaning_lines(xy, sides, [col(190, 200)], [one, two]) == []
    assert sm.leaning_lines(xy, sides, [], [one]) == []


def test_a_side_shorter_than_the_least_length_does_not_lean():
    assert leaning((40, 40)) == [] and leaning((sm.LEAN_LEAST, sm.LEAN_LEAST)) == []
    assert leaning((70, 70)) == [(1, 2)]


# ---- it is a broken rule of the finished mesh
def test_a_leaning_line_is_a_broken_rule_only_for_the_shape_judge_and_is_priced_once():
    xy, quads, _ = grid([0, 300, 600], [0, 300, 600])
    m = measure_mesh(xy, quads, SLAB, [], [], Params(), [], area_domain=SLAB)["metrics"]
    bad = {**m, "leaning_lines": 2}
    assert m["leaning_lines"] == 0
    assert tune.broken_profile(bad, Params(), True) == {**tune.broken_profile(m, Params(), True), "leaning": 2}
    assert tune.broken_profile(bad, Params()) == tune.broken_profile(m, Params())
    assert [k for k, _, _ in tune.hard_items(bad, shape=True)] == ["leaning"] and tune.hard_checks(bad, Params()) == tune.hard_checks(m, Params())
    assert tune._shape_score(bad) - tune._shape_score(m) == pytest.approx(2 * tune.LEAN_COST) and tune.LEAN_COST > 0
    assert tune._broken_cost(bad, Params()) == tune._broken_cost(m, Params())


def test_a_leaning_line_weighs_more_than_a_split_bay_in_the_final_pick():
    """L02, 2026-12-24: the mesh with the line he had turned down (44 deg from a column to the corner of the notch) won over the clean one again."""
    xy, quads, _ = grid([0, 300, 600], [0, 300, 600])
    m = measure_mesh(xy, quads, SLAB, [], [], Params(), [], area_domain=SLAB)["metrics"]
    m = {**m, "split_bays": 2}
    leans, clean = {**m, "leaning_lines": 1}, {**m, "split_bays": 3, "element_count": m["element_count"] + 4}
    assert tune.finalist_rank(clean, Params()) < tune.finalist_rank(leans, Params())
    assert tune.best_first([leans, clean], Params())[0] == 1


def test_the_judge_of_the_final_passes_refuses_a_move_that_makes_a_leaning_line():
    """An L-shaped slab. In both meshes a node stands on the column at (400, 450); only in the second one does a side join it to the inner slab corner."""
    slab = Polygon([(0, 0), (900, 0), (900, 600), (600, 600), (600, 900), (0, 900)])
    xy, quads, n = grid([0, 300, 600, 900], [0, 300, 600, 900])
    quads = [q for q in quads if n[3, 3] not in q]
    del xy[n[3, 3]]
    before, after = {**xy, n[1, 1]: (400.0, 450.0)}, {**xy, n[1, 2]: (400.0, 450.0)}
    cols = [col(400, 450)]
    judge, plain = judged(slab, cols), judged(slab, cols, shape=False)
    old, new = judge(before, quads), judge(after, quads)
    assert (old["m"]["leaning_lines"], new["m"]["leaning_lines"]) == (0, 1)
    assert new["profile"] == {**old["profile"], "leaning": 1}
    assert not post._no_worse(new, old) and not post._no_worse(judge.against(after, quads, old), old)
    assert post._no_worse(plain(after, quads), plain(before, quads))          # nothing else is against it


# ---- a line each for a column and a slab corner
@pytest.mark.parametrize("column, want", [
    ((190, 200), [(0, 0, True, True)]), ((190, 20), [(0, 0, True, False)]), ((20, 190), [(0, 0, False, True)]),
    ((40, 50), []), ((301, 200), []), ((200, 301), [])])
def test_which_axes_a_column_and_a_slab_corner_must_not_share(column, want):
    assert _leaning_pairs([col(*column)], [(0.0, 0.0)], 60.0, 300.0) == want
    assert _leaning_pairs([col(-column[0], -column[1])], [(0.0, 0.0)], 60.0, 300.0) == want


# ---- the floor with a step in its edge
AT = (708, 1203)          # about 190 in to the side of the corner (900, 1400) and 200 in below it (floor L02)
SIX = [AT, (300, 300), (900, 300), (1500, 300), (300, 900), (1500, 900), (1500, 1500)]


def notch(cols=SIX):
    edge = [(0, 0), (1800, 0), (1800, 1716), (900, 1716), (900, 1400), (0, 1400)]
    return {"story_label": "T", "points": [{"uid": str(k), "x": x, "y": y} for k, (x, y) in enumerate(edge)],
            "shells": [{"uid": "S1", "vertices": [str(k) for k in range(len(edge))], "section": "SLAB"}],
            "plan_columns": [col(x, y, f"C{k}") for k, (x, y) in enumerate(cols)], "plan_segments": []}


def built(cols, h, apart, f=0.45):
    r = mesh_floor(notch(cols), Params(target_size=h, snap_tol=h * f, line_merge=False, post_passes=False, split_leaning=apart))
    assert r["status"] == "SUCCEEDED" and r["metrics"]["columns_on_node"] == len(cols)
    return r


@pytest.mark.parametrize("cols, h", [([AT], 400), (SIX, 300)])
def test_a_line_of_its_own_for_the_column_and_the_corner_ends_the_leaning_line(cols, h):
    assert built(cols, h, False)["metrics"]["leaning_lines"] == 1
    assert built(cols, h, True)["metrics"]["leaning_lines"] == 0


def test_the_tuned_floor_has_no_leaning_line_in_any_input_order(monkeypatch):
    monkeypatch.setenv("MESH_TUNE_WORKERS", "1")
    f = notch()
    back = {**f, **{k: f[k][::-1] for k in ("points", "shells", "plan_columns")}}
    r, q = (tune.auto_tune(x, sizes=[300], fractions=[0.45], finalists=1) for x in (f, back))
    m = r["metrics"]
    assert r["status"] == "SUCCEEDED" and m["leaning_lines"] == m["elements_skew_over_45"] == 0 and m["columns_on_node"] == len(SIX)
    assert r["nodes"] == q["nodes"] and [e["nodes"] for e in r["elements"]] == [e["nodes"] for e in q["elements"]]


# ---- the search goes both ways
def test_both_ways_are_searched_and_the_finalists_of_both_get_the_openings(monkeypatch):
    searched, got = [], []
    real = tune._build_many
    monkeypatch.setenv("MESH_TUNE_WORKERS", "1")
    monkeypatch.setattr(tune, "CUT_BEST", 1)          # one of each way, not the first one of all
    monkeypatch.setattr(tune, "_build_many", lambda floor, ps: searched.append([p.split_leaning for p in ps]) or real(floor, ps))

    def cut(floor, base, solids, best=None):
        got.append(best)
        return [(solids[best[0]], best[0], False, False, False)]
    monkeypatch.setattr(tune, "cut_openings", cut)
    f = {**notch(), "openings": [hole(1100, 1050, 1250, 1200)]}
    r = tune.auto_tune(f, sizes=[300], fractions=[0.45], finalists=1)
    assert set(searched[0]) == {False, True}
    best, finalists = got[0], r["tuning"]["finalists"]
    assert len(best) == 2 and {finalists[k]["split_leaning"] for k in best} == {False, True}


def test_the_openings_are_cut_only_into_the_meshes_asked_for(monkeypatch):
    jobs = []
    m = built([AT], 400, True)["metrics"]

    def fake(todo, *a, **k):
        jobs.extend(todo)
        return [{"status": "SUCCEEDED", "metrics": m} for _ in todo]
    monkeypatch.setattr(tune, "_do_many", fake)
    solids = [{"id": k, "plain": ({}, [])} for k in range(6)]
    got = tune.cut_openings({}, Params(), solids, best=[1, 4])
    assert [j[3]["id"] for j in jobs] == [1] * 3 + [4] * 3 + [1, 4] and {g[1] for g in got} == {1, 4}
    assert [j[2].spokes for j in jobs] == [False] * 6 + [True] * 2          # each mesh once more, the loose way around a small opening


# ---- the free nodes are evened out (app/reshape.py)
CORNERS = [(0.0, 0.0), (200.0, 0.0), (200.0, 200.0), (0.0, 200.0)]


def three():
    """A square split in three around a free node; the side from the node to the corner at the origin splits that square corner 35 / 55."""
    b = 100.0 * math.cos(math.radians(35)), 100.0 * math.sin(math.radians(35))
    xy = {1: (0.0, 0.0), 2: (200.0, 0.0), 3: (200.0, 80.0), 4: (200.0, 200.0), 5: (80.0, 200.0), 6: (0.0, 200.0), 7: b}
    return xy, [[1, 2, 3, 7], [1, 7, 5, 6], [7, 3, 4, 5]]


def evened(xy, quads, keep=CORNERS, segs=(), p=None, better=True, edge=None):
    def judge(a, b):
        return {"m": {}, "profile": {}}
    return reshape.even_out(xy, quads, keep, list(segs), p or Params(), judge, judge(xy, quads), lambda new, old: better, edge)[0]


@pytest.mark.parametrize("edge", [None, outline._Outline(box(0, 0, 200, 200))], ids=["edge fixed", "nodes slide"])
def test_a_side_in_a_square_corner_ends_up_halving_it_and_the_slab_corners_stay(edge):
    xy, quads = three()
    got = evened(xy, quads, edge=edge)
    x, y = got[7]
    assert math.degrees(math.atan2(y, x)) == pytest.approx(45.0, abs=sm.ANGLE_TOL)
    assert [got[u] for u in (1, 2, 4, 6)] == [xy[u] for u in (1, 2, 4, 6)]


@pytest.mark.parametrize("held", ["column", "wall"])
def test_a_node_on_a_column_or_a_wall_does_not_move(held):
    xy, quads = three()
    b = xy[7]
    keep = CORNERS + ([b] if held == "column" else [])
    segs = [{"uid": "W", "kind": "WALL", "x1": 0.0, "y1": 0.0, "x2": b[0], "y2": b[1]}] if held == "wall" else []
    assert evened(xy, quads, keep, segs)[7] == b


def test_a_mesh_the_judge_refuses_is_left_as_it_was():
    xy, quads = three()
    assert evened(xy, quads, better=False) == xy


def test_no_side_goes_over_the_limit_while_the_shapes_are_evened_out():
    ring = [(120.0, 0.0), (80.0, 113.0), (-50.0, 156.0), (-150.0, 0.0), (-90.0, -147.0), (80.0, -113.0)]
    xy = {**{k + 1: q for k, q in enumerate(ring)}, 7: (20.0, 10.0)}
    quads = [[1, 2, 3, 7], [3, 4, 5, 7], [5, 6, 1, 7]]

    def longest(P):
        return max(math.dist(c[k - 1], c[k]) for c in pts(P, quads) for k in range(4))
    assert longest(xy) < 194 and longest(evened(xy, quads, ring)) > 205          # without a limit it would go further
    got = evened(xy, quads, ring, p=Params(max_side=194.0, edge_max_side=194.0))
    assert got[7] != xy[7] and longest(got) <= 194


# ---- the last look at the shapes
def turned_side(by=30.0):
    """A grid of nine squares with the side between two of them turned: two corners far off square."""
    xy, quads, n = grid([0, 200, 400, 600], [0, 200, 400, 600])
    ring = reshape._ring(quads[3], quads[4], _key(n[1, 1], n[1, 2]))
    quads = [q for k, q in enumerate(quads) if k not in (3, 4)] + [ring[1:5], (ring + ring)[4:8]]
    return xy, quads, n


@pytest.mark.parametrize("column", [None, (1, 1), (1, 2)])
def test_a_side_is_turned_when_that_puts_the_shapes_right(column):
    xy, quads, n = turned_side()
    if column != (1, 1):
        xy[n[1, 1]] = (200.0, 170.0)
    if column != (1, 2):
        xy[n[1, 2]] = (200.0, 430.0)
    slab, cols = box(0, 0, 600, 600), [col(*xy[n[column]])] if column else []
    keep = [(0.0, 0.0), (600.0, 0.0), (600.0, 600.0), (0.0, 600.0)] + [(c["x"], c["y"]) for c in cols]
    judge = judged(slab, cols)

    def run():
        return reshape.run(xy, quads, keep, [], Params(), judge, judge(xy, quads), post._no_worse, outline._Outline(slab), cols)

    def price(P, els):
        b, e = _bends_and_ends(P, els)
        return len(els) + 2 * b + e + sm.shape_costs(P, els)["shape_price"]
    got, els, _, moves, became = run()
    assert sm.shape_costs(xy, quads)["elements_skew_over_45"] == 2 and sm.shape_costs(got, els)["elements_skew_over_45"] == 0
    assert moves >= 1 and len(els) <= len(quads) and price(got, els) <= price(xy, quads)
    assert set(keep) <= {got[u] for q in els for u in q}
    again = run()
    assert (again[0], again[1], again[3], again[4]) == (got, els, moves, became)


# ---- what a move is worth
def test_a_move_that_saves_more_but_skews_a_corner_is_worth_less():
    was, was_q, _ = grid([0, 200, 400, 600], [0, 200])
    one, one_q, _ = grid([0, 300, 600], [0, 200])
    skew = dict(enumerate(off_square(50, 400.0)))
    assert worth(2, one, one_q, was, was_q) > worth(1, one, one_q, was, was_q)
    assert worth(2, skew, [[0, 1, 2, 3]], was, was_q) < worth(1, one, one_q, was, was_q)


def test_a_bay_that_becomes_one_element_adds_to_what_a_move_is_worth():
    was, was_q, _ = grid([0, 200, 400], [0, 300])
    now, now_q, _ = grid([0, 400], [0, 300])
    cols = [col(0, 0, "A"), col(400, 0, "B")]
    assert sm.split_bays(was, was_q, cols) == (1, 1) and sm.split_bays(now, now_q, cols) == (0, 1)
    assert worth(1, now, now_q, was, was_q, cols) - worth(1, now, now_q, was, was_q) == pytest.approx(tune.SPLIT_COST)


# ---- a straight side is not worth a bad shape
def test_square_up_does_not_buy_a_straight_side_with_a_corner_over_45():
    slab = box(0, 0, 400, 400)
    xy, quads, n = grid([0, 200, 400], [0, 200, 400])
    for u, q in (((1, 1), (290, 290)), ((1, 0), (150, 0)), ((1, 2), (340, 400)), ((2, 1), (400, 250))):
        xy[n[u]] = (float(q[0]), float(q[1]))
    judge = judged(slab, shape=False)
    got = outline.square_up(xy, quads, post.Geo([], [], slab), Params(), judge, judge(xy, quads), post._no_worse,
                            corners=[(0, 0), (400, 0), (400, 400), (0, 400)])[0]
    before, after = sm.shape_costs(xy, quads), sm.shape_costs(got, quads)
    assert got != xy and after["shape_price"] <= before["shape_price"] and after["elements_skew_over_45"] == 0


# ---- far from the origin
def test_price_and_leaning_lines_are_the_same_far_from_the_origin():
    f = notch([AT])
    r = built([AT], 400, False)
    xy = {node["local_uid"]: (node["x"], node["y"]) for node in r["nodes"]}
    quads = [e["nodes"] for e in r["elements"]]
    sides = {}
    for q in quads:
        for k in range(4):
            e = _key(q[k - 1], q[k])
            sides[e] = sides.get(e, 0) + 1
    slab = Polygon([(p["x"], p["y"]) for p in f["points"]])

    def read(dx, dy):
        P = {u: (x + dx, y + dy) for u, (x, y) in xy.items()}
        cols = [col(c["x"] + dx, c["y"] + dy) for c in f["plan_columns"]]
        return sm.shape_costs(P, quads), sm.leaning_lines(P, sides, cols, sm.slab_corners(affinity.translate(slab, dx, dy)))
    costs, lines = read(0.0, 0.0)
    assert costs["shape_price"] > 0 and len(lines) == 1
    assert read(1e6, 2e6) == (costs, lines)


def test_square_up_starts_from_an_element_that_is_bad_already():
    """A free node beside an element that bends in stopped the whole run (TypeError); any place where no element is bad is better."""
    slab = box(0, 0, 400, 400)
    xy, quads, n = grid([0, 200, 400], [0, 200, 400])
    xy[n[1, 1]] = (40.0, 80.0)
    judge = judged(slab)
    before = judge(xy, quads)
    got, after, _ = outline.square_up(xy, quads, post.Geo([], [], slab), Params(), judge, before, post._no_worse, corners=[(0, 0), (400, 0), (400, 400), (0, 400)])
    assert after["count"] <= before["count"] and got[n[1, 1]] != xy[n[1, 1]]


# ---- the openings cut in either order of their sides
@pytest.mark.parametrize("sides, same", [((300, 300, 600, 600), True), ((400, 400, 500, 520), False)])
def test_the_second_order_of_the_sides_is_finished_only_where_it_makes_a_difference(sides, same):
    """Half of the cutting jobs gave a mesh that was there already; the job that is skipped gives exactly the mesh of the other order."""
    from dataclasses import replace
    from app import cutin
    p = Params(target_size=300, snap_tol=100, wall_snap_tol=20)
    floor = {**floor_grid(), "openings": [hole(*sides)]}
    solid = mesh_floor(cutin.solid_floor(floor), replace(p, keep_target=True))
    second = cutin.finish(floor, p, solid, flip=True)
    once = cutin.finish(floor, p, solid, flip=True, once=True)
    assert (once is None) == same
    assert tune._mesh_of(cutin.finish(floor, p, solid) if same else once) == tune._mesh_of(second)


# ---- the order of finished meshes
def test_a_small_gap_at_the_slab_edge_does_not_weigh_more_than_many_split_bays():
    """Floor p01: a mesh with 49 split bays and no gap went before one with 35 split bays, 5 elements less and gaps up to 48 in, because only it passed every rule."""
    m = mesh_floor(floor_grid(), Params(target_size=300, snap_tol=100, wall_snap_tol=20))["metrics"]
    p = Params()
    clean = {**m, "element_count": 296, "split_bays": 49}
    whole = {**m, "element_count": 291, "split_bays": 35, "outline_gap_pct": 0.2, "outline_gap_widest_in": 48.0}
    assert tune.hard_checks(whole, p) and not tune.hard_checks(clean, p)
    assert tune.best_first([clean, whole], p)[0] == 1
    assert tune.best_first([clean, {**whole, "split_bays": 49}], p)[0] == 0                       # with the same bays the mesh without the gap goes first
    assert tune.best_first([clean, {**whole, "columns_on_node": m["columns_on_node"] - 1}], p)[0] == 0      # a column off its node is never bought


def test_a_mesh_with_a_bend_over_45_never_goes_before_one_without():
    """Floor l04: seven bays more did not make up for a bend over 45 deg on a floor that had none."""
    m = mesh_floor(floor_grid(), Params(target_size=300, snap_tol=100, wall_snap_tol=20))["metrics"]
    bent, straight = {**m, "split_bays": 5, "kinks_all_over_45": 1}, {**m, "split_bays": 30}
    assert tune.best_first([bent, straight], Params()) == [1, 0]


# ---- the corner of the slab goes to the next node
def test_a_line_from_a_column_into_a_slab_corner_ends_on_the_edge_and_the_next_node_takes_the_corner():
    """Floor l05_t1t2: the line from the last column ran aslant into the slab corner and the next node of the edge was left 43 in off the slab."""
    slab = box(0, 0, 500, 500)
    xy = {1: (0.0, 500.0), 2: (350.0, 500.0), 3: (500.0, 500.0), 4: (0.0, 160.0), 5: (350.0, 160.0), 6: (500.0, 160.0), 7: (0.0, 0.0), 8: (500.0, 0.0), 9: (545.0, 0.0)}
    quads = [[1, 4, 5, 2], [2, 5, 6, 3], [4, 7, 8, 5], [5, 8, 9, 6]]
    cols = [col(350, 160)]
    judge = judged(slab, cols)
    cur = judge(xy, quads)
    assert cur["profile"].get("outline_over") and cur["profile"].get("leaning")
    ol = outline._Outline(slab)
    got, els, st, moves, became = reshape.run(xy, quads, [(350, 160), *ol.corners], [], Params(), judge, cur, post._no_worse, ol, cols)
    assert moves == 1 and len(els) == 4 and not st["profile"].get("outline_over") and not st["profile"].get("leaning")
    assert became == {8: 9}          # node 9 is the original one now: it stands on the corner
    assert got[9] == (500.0, 0.0) and got[8][1] == 0.0 and got[8][0] < 450.0 and got[5] == (350.0, 160.0)
    assert sm.shape_costs(got, els)["elements_skew_over_45"] == 0


def test_the_sides_from_a_small_opening_to_the_columns_of_its_bay_may_lean_with_spokes():
    """With the corners of the opening as slab corners the mesh around a small opening in a bay had 17 elements more instead of 4. The report never names these sides."""
    cols = [col(x, y) for x in (0, 300) for y in (0, 300)]
    slab = box(-100, -100, 400, 400).difference(box(90, 90, 210, 210))
    assert len(sm.slab_corners(slab)) == 4
    xy, quads, n = grid([0, 90, 210, 300], [0, 90, 210, 300])
    ring = [(0, 0), (3, 0), (3, 3), (0, 3)], [(1, 1), (2, 1), (2, 2), (1, 2)]
    spokes = [[n[ring[0][k - 1]], n[ring[0][k]], n[ring[1][k]], n[ring[1][k - 1]]] for k in range(4)]
    at = {u: k + 1 for k, u in enumerate(sorted({u for q in spokes for u in q}))}          # the judge wants the nodes numbered 1..n
    mesh = {k: xy[u] for u, k in at.items()}, [[at[u] for u in q] for q in spokes]
    assert not judged(slab, cols, p=Params(spokes=True))(*mesh)["profile"].get("leaning")
    st = judged(slab, cols)(*mesh)
    assert st["profile"]["leaning"] == 4 and st["m"]["leaning_lines"] == 0 and not any("leaning" in t for t in tune.broken_rules(st["m"], Params()))
