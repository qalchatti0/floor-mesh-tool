"""Guard tests for app/lineturn.py: one element per bay (owner rule 12-14, built 12-17)."""
from shapely.geometry import Polygon

from app import lineturn, post
from app.engine import Params, measure_mesh, mesh_floor
from test_outline import grid


def turned(cols, segs=(), xs=(0, 200, 400, 600, 800, 1000, 1200, 1400), ys=(0, 250, 450, 700)):
    """A row of 450 in bays cut in two by the line y = 250."""
    xy, quads, nid = grid(xs, ys)
    dom = Polygon([(xs[0], ys[0]), (xs[-1], ys[0]), (xs[-1], ys[-1]), (xs[0], ys[-1])])
    cs = [{"uid": str(k), "x": x, "y": y} for k, (x, y) in enumerate(cols)]
    p = Params()

    def judge(a, b):
        ca, cb, _ = post.compact(a, b)
        return post._score(lambda *_: measure_mesh(ca, cb, dom, cs, list(segs), p, [], area_domain=dom)["metrics"], p, a, b, dom, None)
    hold = list(cols) + [(g[a], g[b]) for g in segs for a, b in (("x1", "y1"), ("x2", "y2"))]
    return quads, judge, lineturn.run(xy, quads, hold, list(segs), p, judge, judge(xy, quads), post._no_worse)


def test_a_line_stops_at_the_last_column_that_needs_it(monkeypatch):
    """With five elements allowed at a node; with four (owner 12-26) it runs on to the slab edge."""
    from app import shape_metrics as sm
    cols = [(200.0, 250.0)]
    assert sm.crowded_nodes(turned(cols)[2][1]) == 0
    monkeypatch.setattr(sm, "MAX_AT_NODE", 5)
    old, _, (xy, quads, st, turns, saved, at) = turned(cols)
    assert turns >= 1 and saved >= 2 and len(quads) == len(old) - saved
    assert st["count"] == 0 and st["m"]["columns_on_node"] == 1 and st["m"]["hanging_nodes"] == 0
    assert 1 <= len(at) <= turns and at <= {u for q in quads for u in q} and lineturn.bends_at(xy, quads, at) <= len(at)
    assert not any(x > 900 and abs(y - 250) < 1 for x, y in (xy[u] for q in quads for u in q))          # the line is gone from the far bays


def test_a_column_further_along_keeps_the_line():
    cols = [(200.0, 250.0), (1200.0, 250.0)]
    _, _, (xy, quads, st, _, _, _) = turned(cols)
    assert st["m"]["columns_on_node"] == 2 and st["count"] == 0


def test_a_line_along_a_wall_is_never_removed():
    wall = {"uid": "W", "kind": "WALL", "x1": 600.0, "y1": 250.0, "x2": 1000.0, "y2": 250.0}
    _, _, (_, _, st, _, _, _) = turned([(200.0, 250.0)], [wall])
    assert st["m"]["segments_fully_on_edges"] == 1 and st["m"]["wall_ends_ok"] == st["m"]["wall_ends_total"]


def test_same_mesh_every_time():
    a, b = turned([(200.0, 250.0)])[2], turned([(200.0, 250.0)])[2]
    assert a[0] == b[0] and a[1] == b[1]


def test_the_engine_uses_it(rect_floor):
    r = mesh_floor(rect_floor, Params())
    assert "line_turns" in r["post"]
