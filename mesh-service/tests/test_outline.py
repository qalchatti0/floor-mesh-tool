"""
Guard tests for the edge passes (app/outline.py) and the slab splitting (Params.split_slabs), dev session 4.
Small hand-made meshes: what each pass must do, and what it must never touch (rule M0).
"""
import copy
import math

import pytest
from shapely.geometry import Polygon

from app import outline as ol
from app import post
from app.engine import Params, measure_mesh, mesh_floor, over_openings, slab_parts
from app.tune import CORE_KINDS, auto_tune, broken_profile


def grid(xs, ys):
    """A plain grid mesh: (xy, quads, id of node (i, j))"""
    nid = {(i, j): j * len(xs) + i + 1 for j in range(len(ys)) for i in range(len(xs))}
    xy = {nid[i, j]: (float(xs[i]), float(ys[j])) for (i, j) in nid}
    quads = [[nid[i, j], nid[i + 1, j], nid[i + 1, j + 1], nid[i, j + 1]] for j in range(len(ys) - 1) for i in range(len(xs) - 1)]
    return xy, quads, nid


def setup(domain, cols=(), segs=()):
    p = Params()
    cols = [{"uid": str(k), "x": x, "y": y} for k, (x, y) in enumerate(cols)]

    def judge(xy, quads):
        cxy, cq, _ = post.compact(xy, quads)
        return post._score(lambda *_: measure_mesh(cxy, cq, domain, cols, list(segs), p, [], area_domain=domain)["metrics"], p, xy, quads, domain, None)

    def better(new, old):
        return post._no_worse(new, old) and new["count"] < old["count"]
    return p, judge, better, post.Geo(cols, list(segs), domain)


def test_nudge_lengthens_a_short_side_and_leaves_the_column():
    xy, quads, n = grid([0, 310, 620], [0, 20, 220])          # 310 x 20: aspect 15.5
    xy[n[0, 1]], xy[n[2, 1]] = (0.0, 30.0), (620.0, 30.0)
    dom = Polygon([(0, 0), (620, 0), (620, 220), (0, 220)])
    col = xy[n[1, 0]]
    p, judge, better, geo = setup(dom, [col])
    cur = judge(xy, quads)
    assert cur["profile"]["aspect"] == 2
    new, st, moved = ol.nudge(xy, quads, geo, judge, cur, better)
    assert moved >= 1 and "aspect" not in st["profile"]
    assert new[n[1, 0]] == col


def test_slide_straightens_a_line_that_kinks_at_the_slab_edge():
    """A column 15 in inside the edge, the edge node of its row 18 in higher (the P1M C169 case): the edge node slides down the edge, the column stays."""
    xy, quads, n = grid([0, 15, 300, 600], [0, 200, 400])
    xy[n[0, 1]] = (0.0, 218.0)
    dom = Polygon([(0, 0), (600, 0), (600, 400), (0, 400)])
    wall = {"uid": "W", "kind": "WALL", "x1": 0.0, "y1": 218.0, "x2": 0.0, "y2": 400.0}
    col = xy[n[1, 1]]
    p, judge, better, _ = setup(dom, [col], [wall])
    cur = judge(xy, quads)
    assert cur["profile"].get("kinks45") == 1
    new, st, moved = ol.slide(xy, quads, set(), [col], ol._Outline(dom), judge, cur, better)
    assert moved == 1 and "kinks45" not in st["profile"]
    assert new[n[1, 1]] == col and new[n[0, 1]][0] == 0.0 and new[n[0, 1]][1] < 218.0
    assert st["m"]["segments_fully_on_edges"] == 1 and st["m"]["wall_ends_ok"] == st["m"]["wall_ends_total"]      # the wall is still lined end to end


def run_follow(xy, quads, dom, cols=(), segs=()):
    p, judge, _, _ = setup(dom, cols, segs)
    cur = judge(xy, quads)
    return cur, ol.follow(xy, quads, set(), list(cols), list(segs), ol._Outline(dom), p, judge, cur, post._no_worse)


def test_follow_moves_edge_nodes_onto_a_slanted_edge():
    xy, quads, _ = grid([0, 200, 400, 600], [0, 200, 400])
    dom = Polygon([(0, 0), (600, 0), (600, 340), (0, 400)])
    before, (new, q, after, info) = run_follow(xy, quads, dom)
    assert "outline_over" in before["profile"] and not {"outline_over", "outline_gap"} & set(after["profile"])
    assert info["moved"] >= 2 and len(q) == len(quads)


def test_follow_fills_the_bare_strip_outside_edge_columns():
    """Edge columns 30 in inside the slab edge: one thin element per bay is added, no column moves."""
    xy, quads, n = grid([0, 200, 400], [30, 230])
    dom = Polygon([(0, 0), (400, 0), (400, 230), (0, 230)])
    cols = [xy[n[i, 0]] for i in range(3)]
    before, (new, q, after, info) = run_follow(xy, quads, dom, cols)
    assert "outline_gap" in before["profile"] and "outline_gap" not in after["profile"]
    assert info["filled"] == 2 and all(new[n[i, 0]] == cols[i] for i in range(3))
    assert all(len(set(e)) == 4 for e in q)


def test_follow_leaves_a_floor_that_passes_alone():
    xy, quads, _ = grid([0, 200, 400], [0, 200])
    _, (new, q, _, info) = run_follow(xy, quads, Polygon([(0, 0), (400, 0), (400, 200), (0, 200)]))
    assert new == xy and q == quads and info == {"moved": 0, "dropped": 0, "filled": 0}


def two_slabs(gap):
    rects = {"S": (0, 0, 1200, 600), "N": (0, 600 + gap, 1200, 1200)}
    pts, shells = [], []
    for nm, (a, b, c, d) in rects.items():
        ids = [f"{nm}{k}" for k in range(4)]
        pts += [{"uid": u, "x": x, "y": y} for u, (x, y) in zip(ids, ((a, b), (c, b), (c, d), (a, d)))]
        shells.append({"uid": nm, "vertices": ids, "section": "SLAB"})
    return {"story_label": "J", "points": pts, "shells": shells, "plan_columns": [], "plan_segments": []}


@pytest.mark.parametrize("gap", [15, 30])
def test_the_mesh_does_not_run_across_an_expansion_joint(gap):
    f = two_slabs(gap)
    r = mesh_floor(f, Params(target_size=400, snap_tol=120))
    xy = {n["local_uid"]: (n["x"], n["y"]) for n in r["nodes"]}
    joint = Polygon([(0, 600), (1200, 600), (1200, 600 + gap), (0, 600 + gap)])
    assert r["status"] == "SUCCEEDED"
    assert sum(Polygon([xy[u] for u in e["nodes"]]).intersection(joint).area for e in r["elements"]) < 1.0
    assert not {"outline_over", "outline_gap"} & set(broken_profile(r["metrics"]))


def test_separate_slabs_are_meshed_on_their_own_lines():
    """Columns of the north slab must not cut strips through the south slab, and no column, wall or slab is lost when the slabs are put together."""
    f = two_slabs(30)
    f["plan_columns"] = [{"uid": "N1", "x": 330, "y": 900, "section": "COL"}, {"uid": "S1", "x": 600, "y": 300, "section": "COL"}]
    f["plan_segments"] = [{"uid": "W", "kind": "WALL", "x1": 1200, "y1": 0, "x2": 1200, "y2": 1200}]      # runs through both slabs
    before = copy.deepcopy(f)
    r = mesh_floor(f, Params(target_size=400, snap_tol=120))
    m = r["metrics"]
    assert f == before
    xy = {n["local_uid"]: (n["x"], n["y"]) for n in r["nodes"]}
    assert sorted(xy) == list(range(1, len(xy) + 1))
    assert [round(x) for x, y in xy.values() if y < 600 and abs(x - 330) < 20] == []
    assert m["columns_on_node"] == m["columns_total"] == 2 and m["segments_fully_on_edges"] == m["segments_total"] == 1
    assert {e["parent_uid"] for e in r["elements"]} == {"N", "S"} and len(r["slabs"]) == 2 and "target" not in r
    one = mesh_floor(f, Params(target_size=400, snap_tol=120, split_slabs=False))
    assert m["element_count"] <= one["metrics"]["element_count"]


def test_corners_of_two_slabs_three_inches_apart_share_a_node():
    f = two_slabs(3)
    r = mesh_floor(f, Params(target_size=400, snap_tol=120))
    assert r["metrics"]["close_node_pairs"] == 0 and r["metrics"]["hanging_nodes"] == 0 and len(r["slabs"]) == 2


def test_a_node_half_an_inch_from_the_other_slab_does_not_hang():
    """The real l04 case: a node of one slab 0.48 in off a side of the other. Same-slab nodes and column nodes stay where they are."""
    from app.engine import _clear_joint, _hanging_nodes
    xy = {1: (0.0, 0.0), 2: (200.0, 0.0), 3: (200.0, 100.0), 4: (0.0, 100.0),
          5: (-100.0, 100.48), 6: (100.0, 100.48), 7: (100.0, 200.0), 8: (-100.0, 200.0)}
    quads, slab = [[1, 2, 3, 4], [5, 6, 7, 8]], {u: int(u > 4) for u in range(1, 9)}
    rim = [(1, 2), (2, 3), (3, 4), (1, 4), (5, 6), (6, 7), (7, 8), (5, 8)]
    hang = lambda p: len(_hanging_nodes([{"x": p[u][0], "y": p[u][1]} for u in range(1, 9)], rim))
    assert hang(xy) == 2
    a = dict(xy)
    _clear_joint(a, quads, slab, [], [])
    assert hang(a) == 0 and all(math.dist(a[u], xy[u]) < 0.15 for u in xy)
    b = dict(xy)
    _clear_joint(b, quads, slab, [xy[6], xy[4]], [])          # both stand on columns: fixed geometry wins
    assert b == xy


def test_one_slab_is_not_split_and_a_scrap_stays_with_its_neighbour():
    f = two_slabs(30)
    assert [len(q["shells"]) for q in slab_parts(f, Params())] == [1, 1]
    f["points"] += [{"uid": f"t{k}", "x": x, "y": y} for k, (x, y) in enumerate(((1300, 0), (1350, 0), (1350, 50), (1300, 50)))]
    f["shells"].append({"uid": "T", "vertices": ["t0", "t1", "t2", "t3"], "section": "SLAB"})
    assert sorted(len(q["shells"]) for q in slab_parts(f, Params())) == [1, 2]
    g = two_slabs(0)
    assert slab_parts(g, Params()) == [g]


def test_auto_tune_tunes_every_slab_on_its_own():
    r = auto_tune(two_slabs(30), Params())
    assert len(r["tuning"]["chosen_per_slab"]) == 2 and r["tuning"]["passed_all_rules"]


def test_the_edge_passes_are_deterministic():
    f = two_slabs(30)
    p = Params(target_size=400, snap_tol=120)
    a, b = mesh_floor(f, p), mesh_floor(f, p)
    assert a["nodes"] == b["nodes"] and a["elements"] == b["elements"]
    assert math.isclose(a["metrics"]["area_error"], 0.0, abs_tol=1e-6)


def test_a_fill_never_leaves_a_hanging_node_or_a_slit():
    """A notch 200 in deep beside an element that is only 100 in deep: the fill may not run its side through the corner of that element."""
    xy = {1: (0, 0), 2: (200, 0), 3: (400, 0), 4: (600, 0), 5: (0, 200), 6: (200, 200), 7: (400, 200), 8: (600, 200), 9: (400, 300), 10: (600, 300), 11: (0, 400), 12: (200, 400)}
    xy = {k: (float(a), float(b)) for k, (a, b) in xy.items()}
    quads = [[1, 2, 6, 5], [2, 3, 7, 6], [3, 4, 8, 7], [5, 6, 12, 11], [7, 8, 10, 9]]
    dom = Polygon([(0, 0), (600, 0), (600, 300), (400, 300), (400, 400), (0, 400)])
    cols = [xy[k] for k in xy]                            # every node is held by a column
    _, (new, q, after, info) = run_follow(xy, quads, dom, cols)
    assert after["m"]["hanging_nodes"] == 0
    assert all(new[k] == xy[k] for k in xy)


def test_a_hanging_node_is_a_broken_core_rule():
    xy = {1: (0., 0.), 2: (200., 0.), 3: (200., 200.), 4: (0., 200.), 5: (400., 0.), 6: (400., 100.), 7: (200., 100.)}
    _, judge, _, _ = setup(Polygon([(0, 0), (400, 0), (400, 100), (200, 100), (200, 200), (0, 200)]))
    st = judge(xy, [[1, 2, 3, 4], [2, 5, 6, 7]])
    assert st["profile"].get("hanging") == 1 and "hanging" in CORE_KINDS



def test_a_spike_costs_more_than_a_few_small_edge_gaps():
    """auto_tune, two finalists that both break a rule: 63 elements without a kink beat 56 with three sharp ones (floor l06_t3)."""
    from app import tune
    m = dict(mesh_floor(two_slabs(60), Params(target_size=400, snap_tol=120))["metrics"])
    clean = tune._broken_cost(dict(m, kinks_all_over_45=0), Params())
    assert tune._broken_cost(dict(m, kinks_all_over_45=3), Params()) == clean + 3 * (tune.BROKEN_COST + tune.KINK_HARD_COST)


def test_square_up_straightens_free_nodes_only():
    """A bent inner node goes back on its lines; a node on a column, on a wall or on the slab edge stays where it is."""
    xy, quads, n = grid([0, 300, 600, 900], [0, 300, 600, 900])
    xy[n[1, 1]] = (390.0, 360.0)                    # free
    xy[n[2, 2]] = (640.0, 540.0)                    # a column
    dom = Polygon([(0, 0), (900, 0), (900, 900), (0, 900)])
    col = xy[n[2, 2]]
    p, judge, _, geo = setup(dom, [col])
    cur = judge(xy, quads)
    new, st, moved = ol.square_up(xy, quads, geo, p, judge, cur, post._no_worse)
    assert moved >= 1 and st["m"]["rect_share"] >= cur["m"]["rect_share"] and st["m"]["edges_straight_share"] > cur["m"]["edges_straight_share"]
    assert new[n[2, 2]] == col
    for (i, j), u in n.items():                     # an edge node may slide along its edge, never off it; slab corners stay
        if i in (0, 3):
            assert new[u][0] == xy[u][0]
        if j in (0, 3):
            assert new[u][1] == xy[u][1]
    again = ol.square_up(xy, quads, geo, p, judge, cur, post._no_worse)
    assert again[0] == new and again[2] == moved


def test_the_mesh_over_an_opening_is_measured_one_by_one():
    xy, quads, _ = grid([0, 300, 600], [0, 300])
    dom = Polygon([(0, 0), (600, 0), (600, 300), (0, 300)], [[(250, 100), (320, 100), (320, 200), (250, 200)], [(400, 100), (450, 100), (450, 200), (400, 200)],
                                                            [(500, 100), (505, 100), (505, 110), (500, 110)]])          # the last one is a crack
    assert over_openings(xy, quads, ol.openings(dom)) == [pytest.approx(7000.0), pytest.approx(5000.0)]
    assert over_openings(xy, quads[:1], ol.openings(dom)) == [pytest.approx(5000.0), 0.0]


@pytest.mark.slow
def test_the_edge_passes_stay_out_of_a_drawn_opening_when_openings_grow():
    """P01 at 10 %: the mesh left 378 sq in of one grown strip and crept 5 sq in into the drawn opening beside it. A total hid that."""
    from test_opening_growth import load, real_holes
    f = load("gravity", "p01")
    r = mesh_floor(f, Params(opening_growth=10, target_size=450, snap_tol=135.0, conflict_aware=True, chains_first=True))
    xy = {n["local_uid"]: (n["x"], n["y"]) for n in r["nodes"]}
    assert max(over_openings(xy, [e["nodes"] for e in r["elements"]], real_holes(f))) < 1.0


# ---------------------------------------------------------------- separate slabs: gate C findings, 12-18
def side_by_side(gap, cols, segs=()):
    w = 1000
    rects = [(0, 0, w, 800), (w + gap, 0, 2 * w + gap, 800)]
    pts, shells = [], []
    for k, (a, b, c, d) in enumerate(rects):
        ids = [f"p{k}_{i}" for i in range(4)]
        pts += [{"uid": u, "x": x, "y": y} for u, (x, y) in zip(ids, ((a, b), (c, b), (c, d), (a, d)))]
        shells.append({"uid": f"s{k}", "vertices": ids, "section": "SLAB"})
    return {"story_label": "J", "points": pts, "shells": shells,
            "plan_columns": [{"uid": f"c{i}", "x": x, "y": y, "section": "C"} for i, (x, y) in enumerate(cols)],
            "plan_segments": [{"uid": f"w{i}", "kind": k, "x1": a, "y1": b, "x2": c, "y2": d} for i, (k, a, b, c, d) in enumerate(segs)]}


WEST = [(x, y) for x in (200, 500, 800) for y in (100, 400, 700)]


def test_elements_on_top_of_each_other_are_counted_and_break_a_core_rule():
    from app.engine import overlapping_pairs
    from app.tune import core_broken_count, hard_checks
    xy = {1: (0, 0), 2: (100, 0), 3: (100, 100), 4: (0, 100), 5: (90, 0), 6: (200, 0), 7: (200, 100), 8: (90, 100)}
    quads = [[1, 2, 3, 4], [5, 6, 7, 8]]
    assert [(i, j, round(a)) for i, j, a in overlapping_pairs(xy, quads)] == [(0, 1, 1000)]
    dom = Polygon([(0, 0), (200, 0), (200, 100), (0, 100)])
    warnings = []
    m = measure_mesh(xy, quads, dom, [], [], Params(), warnings)["metrics"]
    assert m["overlapping_elements"] == 1 and core_broken_count(m, Params()) >= 1
    assert any("on top of" in t for t in hard_checks(m, Params())) and any("lies on top of" in w["reason"] for w in warnings)


def test_neighbours_that_share_a_side_do_not_overlap():
    from app.engine import overlapping_pairs
    xy = {1: (0, 0), 2: (100, 0), 3: (100, 100), 4: (0, 100), 5: (200, 0), 6: (200, 100)}
    assert overlapping_pairs(xy, [[1, 2, 3, 4], [2, 5, 6, 3]]) == []


def test_closing_a_joint_never_pulls_a_node_off_a_wall():
    f = side_by_side(3, WEST + [(x + 1003, y) for x, y in WEST], [("WALL", 1003, 100, 1003, 700)])
    m = mesh_floor(f, Params())["metrics"]
    assert m["segments_fully_on_edges"] == m["segments_total"] == 1
    assert m["hanging_nodes"] == 0 and m["overlapping_elements"] == 0


@pytest.mark.parametrize("gap", [0.4, 3])
def test_closing_a_joint_leaves_no_hanging_node(gap):
    m = mesh_floor(side_by_side(gap, WEST), Params())["metrics"]
    assert m["hanging_nodes"] == 0 and m["overlapping_elements"] == 0 and m["close_node_pairs"] == 0
