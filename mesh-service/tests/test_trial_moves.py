"""The short cuts of the trial moves (settling, measuring) give what the plain way gives."""
import math
import random

import shapely
from shapely.geometry import LineString, Point, Polygon, box

from app import outline, post, shape_metrics as sm
from app.engine import Params, measure_mesh, mesh_floor
from app.lineturn import on_lines
from app.tune import ask, profile_no_worse
from conftest import load

SLAB = Polygon([(0, 0), (2400, 0), (2400, 900), (1500, 1300), (0, 1300)], [[(400, 400), (700, 400), (700, 620), (400, 620)]])


def test_a_node_slides_to_the_nearest_point_of_its_edge():
    ol, rnd = outline._Outline(SLAB), random.Random(3)
    for ring in ol.rings:
        for _ in range(60):
            at = ring.interpolate(rnd.uniform(0, ring.length))
            slide = ol.track((at.x, at.y))
            for _ in range(5):
                x, y = at.x + rnd.uniform(-300, 300), at.y + rnd.uniform(-300, 300)
                assert abs(math.dist(slide(x, y), (x, y)) - ring.distance(Point(x, y))) < 1e-6
    assert ol.track((1200, 700)) is None          # on no edge


def test_the_walls_a_node_stands_on():
    rnd = random.Random(5)
    segs = [dict(zip(("x1", "y1", "x2", "y2"), (rnd.randrange(0, 900, 100) for _ in range(4)))) for _ in range(25)]
    xy = {k: (rnd.randrange(0, 900, 50), rnd.randrange(0, 900, 50) + rnd.choice((0, 0.4, 0.6))) for k in range(200)}
    lines = [LineString([(g["x1"], g["y1"]), (g["x2"], g["y2"])]) for g in segs]
    assert on_lines(xy, segs) == {u: {k for k, w in enumerate(lines) if w.distance(Point(q)) <= 0.5} for u, q in xy.items()}
    assert on_lines(xy, []) == {u: set() for u in xy}


def test_a_trial_move_that_stops_early_is_refused_by_the_full_measure_too():
    floor = load("gravity", "l06_t3")
    p = Params(target_size=350.0, snap_tol=131.2, line_merge=False)
    r = mesh_floor(floor, p)
    at = {q["uid"]: (q["x"], q["y"]) for q in floor["points"]}
    slab = shapely.union_all([Polygon([at[u] for u in s["vertices"]]).buffer(0) for s in floor["shells"]])
    cols, segs = [c for c in floor["plan_columns"] if c.get("section") != "DriftRecorder"], floor["plan_segments"]
    xy, quads = {n["local_uid"]: (n["x"], n["y"]) for n in r["nodes"]}, [list(e["nodes"]) for e in r["elements"]]
    seen = []

    def measure(a, b, target, rim, stop=None):
        m = measure_mesh(a, b, slab, cols, segs, p, [], area_domain=target, rim_cores=rim, pairs=False, stop=stop)["metrics"]
        seen.append("outline_gap_pct" in m)
        return m
    judge = post.judge_of(measure, p, slab, None)
    cur, rnd, answers = judge(xy, quads), random.Random(7), set()
    for reach in (3, 20, 80, 200) * 10:
        u = rnd.choice(sorted(xy))
        pts = {**xy, u: (xy[u][0] + rnd.uniform(-reach, reach), xy[u][1] + rnd.uniform(-reach, reach))}
        quick, full = ask(judge, pts, quads, cur), judge(pts, quads)
        same = profile_no_worse(quick["profile"], cur["profile"])
        assert same == profile_no_worse(full["profile"], cur["profile"])
        assert quick["m"]["kinks_all_over_30"] == full["m"]["kinks_all_over_30"]
        answers.add(same)
    assert answers == {True, False} and not all(seen)          # both answers came up, and some measures did stop early


def test_the_edges_of_a_slab_are_kept_by_object_and_only_for_the_last_few():
    made = []
    keep = sm.Kept(lambda g: made.append(g) or g.area, size=2)
    a, b, c = box(0, 0, 1, 1), box(0, 0, 2, 1), box(0, 0, 3, 1)
    assert [keep(g) for g in (a, b, a, b, c, c, a)] == [1, 2, 1, 2, 3, 3, 1]
    assert len(made) == 4 and len(keep.have) == 2
