"""Guard tests for two owner rules of 12-26: at most four elements share a node (app/seams.py, tune 'crowded'), and a core shaft is open from wall to wall (openings.whole_shafts)."""
from collections import Counter

import pytest
from shapely.geometry import Polygon, box

from app import crossturn, lineturn, openings, post, seams
from app import shape_metrics as sm
from app import tune
from app.engine import Params, measure_mesh
from test_outline import grid


def _setup(xs, ys, cols):
    xy, quads, _ = grid(xs, ys)
    dom = Polygon([(xs[0], ys[0]), (xs[-1], ys[0]), (xs[-1], ys[-1]), (xs[0], ys[-1])])
    cs, p = [{"uid": str(k), "x": x, "y": y} for k, (x, y) in enumerate(cols)], Params()

    def judge(a, b):
        ca, cb, _ = post.compact(a, b)
        return post._score(lambda *_: measure_mesh(ca, cb, dom, cs, [], p, [], area_domain=dom, pairs=False)["metrics"], p, a, b, dom, None)
    hold = list(cols) + [(xs[0], ys[0]), (xs[-1], ys[0]), (xs[-1], ys[-1]), (xs[0], ys[-1])]
    return xy, quads, cs, p, judge, hold


def most(quads):
    return max(Counter(u for q in quads for u in q).values())


def fan(n):
    """n elements round one node."""
    return [[0, 2 * k + 1, 2 * k + 2, (2 * k + 3) % (2 * n)] for k in range(n)]


def test_five_elements_at_a_node_break_a_rule():
    assert sm.crowded_nodes(fan(4)) == 0 and sm.crowded_nodes(fan(5)) == 1 and sm.crowded_nodes(fan(6)) == 2


def test_a_mesh_with_a_crowded_node_never_wins(rect_floor):
    from app.engine import mesh_floor
    m = mesh_floor(rect_floor, Params())["metrics"]
    assert m["crowded_nodes"] == 0
    worse = {**m, "crowded_nodes": 1, "element_count": 1}
    assert "crowded" in tune.broken_profile(worse) and tune.finalist_rank(m, Params()) < tune.finalist_rank(worse, Params())


def test_no_line_step_makes_a_crowded_node():
    """The case that ended a line inside the slab before 12-26: the steps may save elements, five at a node is refused."""
    xy, quads, cs, p, judge, hold = _setup((0, 200, 400, 600, 800, 1000, 1200, 1400), (0, 250, 450, 700, 950, 1200), [(200.0, 450.0)])
    a, q, st, *_ = lineturn.run(xy, quads, hold, [], p, judge, judge(xy, quads), post._no_worse, cs)
    assert most(q) <= 4
    b, r, *_ = crossturn.run(a, q, hold, [], p, judge, st, post._no_worse, None, cs)
    assert most(r) <= 4


# four lines a, b, c, d; the columns left and right stand on b, c, d and those in the middle on a, b, d: no two lines side by side are free of each other all the way
XS, YS = tuple(range(0, 2701, 300)), (0, 300, 420, 540, 660, 960)
COLS = [(float(x), float(y)) for x in XS[1:-1] for y in ((300, 420, 660) if 900 < x < 1800 else (420, 540, 660))]


def test_a_row_goes_that_steps_over_twice():
    xy, quads, cs, p, judge, hold = _setup(XS, YS, COLS)
    cur = judge(xy, quads)
    assert len(crossturn.merge_rows(xy, quads, hold, [], p, judge, cur, post._no_worse)[1]) == len(quads)          # no whole row and no row with one step can go
    a, q, st, rows, _ = seams.run(xy, quads, hold, [], p, judge, cur, post._no_worse, None, cs)
    assert rows >= 1 and len(q) <= len(quads) - len(XS) + 1 and most(q) <= 4 and post._no_worse(st, cur)
    assert st["m"]["columns_on_node"] == len(COLS) and st["m"]["hanging_nodes"] == 0


def test_the_row_step_gives_the_same_mesh_every_time():
    xy, quads, cs, p, judge, hold = _setup(XS, YS, COLS)
    one, two = (seams.run(xy, quads, hold, [], p, judge, judge(xy, quads), post._no_worse, None, cs)[:2] for _ in range(2))
    assert one == two


def test_two_columns_at_every_place_keep_both_lines():
    cols = [(float(x), y) for x in XS[1:-1] for y in (300.0, 420.0, 540.0)]
    xy, quads, cs, p, judge, hold = _setup(XS, YS, cols)
    _, q, st, _, _ = seams.run(xy, quads, hold, [], p, judge, judge(xy, quads), post._no_worse, None, cs)
    assert st["m"]["columns_on_node"] == len(cols)


ROOM = [{"uid": str(k), "kind": "WALL", "x1": a, "y1": b, "x2": c, "y2": d} for k, (a, b, c, d) in
        enumerate([(1000, 1000, 1400, 1000), (1400, 1000, 1400, 1400), (1400, 1400, 1000, 1400), (1000, 1400, 1000, 1000)])]
SLAB = box(0, 0, 4000, 4000)


def test_the_slab_strip_between_two_shaft_openings_goes():
    ops, said = openings.whole_shafts(SLAB, [box(1000, 1000, 1400, 1130), box(1000, 1250, 1400, 1400), box(3000, 3000, 3200, 3200)], [], ROOM)
    assert all(abs(q.symmetric_difference(box(1000, 1000, 1400, 1400)).area) < 5 for q in ops[:2]) and ops[2].equals(box(3000, 3000, 3200, 3200)) and len(said) == 1


def test_a_small_hole_or_a_single_one_makes_no_shaft():
    for two in ([box(1000, 1000, 1100, 1100), box(1300, 1300, 1400, 1400)], [box(1000, 1000, 1400, 1250)]):
        assert openings.whole_shafts(SLAB, two, [], ROOM) == (two, [])


def test_a_strip_with_a_column_stays():
    two = [box(1000, 1000, 1400, 1130), box(1000, 1250, 1400, 1400)]
    assert openings.whole_shafts(SLAB, two, [{"uid": "C", "x": 1200.0, "y": 1190.0}], ROOM) == (two, [])


TWO = [box(1000, 1000, 1400, 1130), box(1000, 1250, 1400, 1400)]


def test_a_column_on_the_edge_of_an_opening_keeps_its_slab_and_node():
    """Review 12-26: the column stood on the side between the opening and the strip, the strip went and the column with it."""
    for y in (1130.0, 1130.3, 1250.0):
        assert openings.whole_shafts(SLAB, TWO, [{"uid": "C", "x": 1200.0, "y": y}], ROOM) == (TWO, [])
    for x, y in ((1000.0, 1190.0), (1400.0, 1000.0), (1200.0, 1060.0)):          # on the walls around the room, or in an opening as drawn: nothing is lost
        assert len(openings.whole_shafts(SLAB, TWO, [{"uid": "C", "x": x, "y": y}], ROOM)[1]) == 1


def test_a_wall_or_beam_that_ends_in_the_strip_keeps_it():
    for kind, y in (("WALL", 1190), ("BEAM", 1190), ("WALL", 1130)):
        stub = {"uid": "s", "kind": kind, "x1": 1000, "y1": y, "x2": 1250, "y2": y}
        assert openings.whole_shafts(SLAB, TWO, [], ROOM + [stub]) == (TWO, [])


def test_slab_with_openings_all_around_it_stays():
    ring = box(1000, 1000, 1400, 1250).difference(box(1100, 1080, 1300, 1250))          # a C, closed by the second opening
    two = [ring, box(1000, 1250, 1400, 1300)]
    more = two + [box(1000, 1360, 1400, 1400)]
    assert openings.whole_shafts(SLAB, more, [{"uid": "C", "x": 1200.0, "y": 1160.0}], ROOM) == (more, [])


def test_a_gap_between_two_slab_parts_of_the_strip_does_not_keep_the_shaft_closed():
    for wide in (0.01, 0.1, 0.4, 8.0):
        slab = SLAB.difference(box(1100, 1190, 1300, 1190 + wide))
        got, report = openings.whole_shafts(slab, TWO, [], ROOM)
        assert len(report) == 1 and all(q.area == pytest.approx(160000, abs=5) and not q.interiors for q in got)
        inside = [{"uid": "C", "x": 1200.0, "y": 1190.0 + wide / 2}]
        assert openings.whole_shafts(slab, TWO, inside, ROOM) == (TWO, [])          # a column in the gap keeps it


def test_a_bay_between_beams_is_no_shaft():
    assert openings.whole_shafts(SLAB, TWO, [], [{**g, "kind": "BEAM"} for g in ROOM]) == (TWO, [])
    assert len(openings.whole_shafts(SLAB, TWO, [], [{**ROOM[0], "kind": "BEAM"}, *ROOM[1:]])[1]) == 1          # a coupling beam over the door


def test_openings_outside_a_core_stay_apart():
    two = [box(3000, 3000, 3400, 3130), box(3000, 3250, 3400, 3400)]
    assert openings.whole_shafts(SLAB, two, [], ROOM) == (two, [])


def test_what_is_remembered_never_changes_a_mesh():
    """outline.known: the passes come back to the same place of a mesh; the second time the answer is taken from the first."""
    from app import cutin, outline
    from app.engine import mesh_floor
    from test_review_s11 import floor, rect
    f = floor([rect(0, 0, 1800, 1080)], cols=[(x, y) for x in (360, 720, 1100, 1440) for y in (360, 720)], ops=[(400, 400, 690, 690), (1150, 380, 1300, 600)])
    solid = mesh_floor(cutin.solid_floor(f), Params(keep_target=True, draft=True))
    outline.SETTLED.clear()
    first = cutin.finish(f, Params(), solid)
    n = len(outline.SETTLED)
    again = cutin.finish(f, Params(), solid)
    assert n and len(outline.SETTLED) == n and first["nodes"] == again["nodes"] and first["elements"] == again["elements"]


def test_a_line_pulled_over_to_an_opening_gives_way_to_straight_ones(monkeypatch):
    """An opening 40 in off the column lines: the lines through the columns bent 45 deg to reach its corners, and no line may end in the slab to avoid it."""
    from app import cutin
    from app.engine import mesh_floor
    from test_review_s11 import floor, rect
    f, reached, cut = floor([rect(0, 0, 1080, 1080)], cols=[(x, y) for x in (360, 720) for y in (360, 720)], ops=[(400, 400, 690, 690)]), [], cutin.cut
    monkeypatch.setenv("MESH_TUNE_WORKERS", "1")
    monkeypatch.setattr(cutin, "cut", lambda *a, **k: reached.append(a[-1]) or cut(*a, **k))
    m = mesh_floor(f, Params(target_size=400, snap_tol=150))["metrics"]
    assert 0.0 in reached and m["kinks_all_over_45"] == 0 and m["crowded_nodes"] == 0 and m["columns_on_node"] == 4


def test_a_gap_with_no_width_between_two_slab_parts_has_no_corners():
    """12-26: on P03 two slab parts meet along a line and leave a ring of three points on it. It counted as a long opening, and the line of a column as leaning from its corner."""
    from shapely.geometry import Polygon
    from app.shape_metrics import slab_corners
    ring = [(0, 0), (3000, 0), (3000, 3000), (0, 3000)]
    plain = slab_corners(Polygon(ring))
    for up in (0.0, 0.1):
        gap = Polygon(ring, [[(1000, 1000), (1300, 1000 + up), (1700, 1000)]])
        assert slab_corners(gap) == plain and slab_corners(gap, small=True) == []
    assert len(slab_corners(Polygon(ring, [[(1000, 1000), (1700, 1000), (1700, 1030), (1000, 1030)]]))) == 8          # a narrow opening is one
