"""
Guard tests for grid-bend-1.8 (prototype v4 flags on by default, all-node kink measure, one hard-check function).
Fixture P02: the gravity floor with plan_columns taken from the target (hand) floor, as the v4 prototype does.
"""
import copy
import json

import pytest
from shapely.geometry import Polygon
from shapely.ops import unary_union

from conftest import load
from app import post
from app import shape_metrics as sm
from app.engine import ENGINE_VERSION, MAX_ASPECT, NODE_TOL, Params, mesh_floor
from app.tune import broken_count, hard_checks

P02_PARAMS = dict(target_size=450, snap_tol=120, conflict_aware=True, chains_first=True)
OLD_FLAGS = dict(fill_size=0.0, hole_tight=0.0, straight_last=False, outline_snap=False, line_merge=False, post_passes=False)


def p02_floor():
    g = load("gravity", "p02")
    g["plan_columns"] = load("target", "p02")["plan_columns"]
    return g


@pytest.fixture(scope="module")
def p02():
    floor = p02_floor()
    before = copy.deepcopy(floor)
    r = mesh_floor(floor, Params(**P02_PARAMS))
    return floor, before, r


def test_version_and_defaults():
    p = Params()
    assert ENGINE_VERSION == "grid-bend-1.8"
    assert (p.fill_size, p.hole_tight, p.straight_last, p.outline_snap) == (550.0, 12.0, True, True)
    assert p.drop_lines == ()
    assert (p.max_side, p.edge_max_side) == (565.0, 565.0)          # owner 12-18


def test_old_flags_give_a_different_mesh_than_the_defaults():
    f = p02_floor()
    a = mesh_floor(f, Params(**P02_PARAMS))
    b = mesh_floor(f, Params(**P02_PARAMS, **OLD_FLAGS))
    assert a["metrics"]["element_count"] != b["metrics"]["element_count"]


def _without_seconds(r):
    r = copy.deepcopy(r)
    r["line_merge"].pop("seconds")      # the only run-to-run difference: how long it took
    return json.dumps(r, sort_keys=True)


def test_two_runs_are_byte_identical(p02):
    floor, _, r = p02
    r2 = mesh_floor(p02_floor(), Params(**P02_PARAMS))
    assert _without_seconds(r) == _without_seconds(r2)


def test_the_input_floor_is_not_changed(p02):
    floor, before, _ = p02
    assert floor == before


def test_every_column_has_a_node_at_its_exact_input_xy(p02):
    floor, _, r = p02
    skip = set(Params().exclude_column_sections)
    nodes = [(n["x"], n["y"]) for n in r["nodes"]]
    missing = [c["uid"] for c in floor["plan_columns"] if c.get("section") not in skip
               and not any(abs(x - c["x"]) <= NODE_TOL and abs(y - c["y"]) <= NODE_TOL for x, y in nodes)]
    assert missing == []
    m = r["metrics"]
    assert m["columns_on_node"] == m["columns_total"]


def test_all_elements_are_quads_and_the_mesh_is_conforming(p02):
    """No node lies on the side of an element, except where a mesh line stops at a wall (owner rule 2026-12-24: "yes, at walls only"): then the node stands
    on a wall and the side runs along that wall. Checked here from the walls of the floor, without the engine's own conform()."""
    from shapely.geometry import LineString, Point
    floor, _, r = p02
    walls = [LineString([(g["x1"], g["y1"]), (g["x2"], g["y2"])]) for g in floor["plan_segments"] if g["kind"] == "WALL"]
    stops = 0
    m = r["metrics"]
    assert all(len(e["nodes"]) == 4 and len(set(e["nodes"])) == 4 for e in r["elements"])
    assert m["bad_elements"] == 0
    assert m["edges_shared_by_3plus"] == 0
    # no hanging node: no node lies inside the interior of an element edge
    pos = {n["local_uid"]: (n["x"], n["y"]) for n in r["nodes"]}
    edges = set()
    for e in r["elements"]:
        ids = e["nodes"]
        for k in range(4):
            edges.add(frozenset((ids[k], ids[(k + 1) % 4])))
    for ed in edges:
        a, b = tuple(ed)
        (x1, y1), (x2, y2) = pos[a], pos[b]
        L2 = (x2 - x1) ** 2 + (y2 - y1) ** 2
        for nid, (x, y) in pos.items():
            if nid in ed or not (min(x1, x2) - 0.05 <= x <= max(x1, x2) + 0.05 and min(y1, y2) - 0.05 <= y <= max(y1, y2) + 0.05):
                continue
            t = ((x - x1) * (x2 - x1) + (y - y1) * (y2 - y1)) / L2
            d = abs((x - x1) * (y2 - y1) - (y - y1) * (x2 - x1)) / L2 ** 0.5
            if 0.001 < t < 0.999 and d < 0.05:
                side = LineString([(x1, y1), (x2, y2)])
                run = max((side.intersection(w.buffer(1.0)).length for w in walls if w.distance(Point(x, y)) <= 1.0), default=0.0)
                assert run >= 12.0 - 2.0, f"node {nid} hangs on edge {sorted(ed)} and no wall runs there"
                stops += 1
    assert stops == m["wall_stops"] and m["hanging_nodes"] == 0


def test_grid_lines_are_reported(p02):
    _, _, r = p02
    xs, ys = r["grid_lines"]
    assert len(xs) > 2 and len(ys) > 2 and xs == sorted(xs) and ys == sorted(ys)


def test_the_new_metrics_are_present(p02):
    m = p02[2]["metrics"]
    for k in ("kinks_all_over_30", "kinks_all_over_45", "kink_all_max_deg", "zigzags", "edges_grid5_pct",
              "elements_aspect_over_15", "longest_side_interior", "longest_side_edge"):
        assert k in m, k
    assert m["kinks_all_over_45"] <= m["kinks_all_over_30"]


# ------------------------------------------------------------ all-node kink measure on a hand-made mesh
def grid_3x3(bend=0.0):
    """3 x 3 elements of 100 in. Node (1, 1) is lifted by `bend` in y: the row y = 100 turns there (and a little at (2, 1))."""
    xy, quads = {}, []
    for j in range(4):
        for i in range(4):
            xy[j * 4 + i + 1] = (100.0 * i, 100.0 * j + (bend if (i, j) == (1, 1) else 0.0))
    for j in range(3):
        for i in range(3):
            a = j * 4 + i + 1
            quads.append([a, a + 1, a + 5, a + 4])
    return xy, quads


def test_a_flat_3x3_mesh_has_no_kinks_and_four_slab_corners():
    xy, quads = grid_3x3(0.0)
    passes, corners, zig = sm.kink_passes(xy, quads)
    assert all(abs(p["turn"]) < 1e-9 for p in passes)
    assert sorted(corners) == [1, 4, 13, 16]        # the slab corners are not kinks
    assert zig == []
    s = sm.all_node_summary(xy, quads)
    assert (s["kinks_all_over_30"], s["kinks_all_over_45"], s["kink_all_max_deg"], s["zigzags"]) == (0, 0, 0.0, 0)
    assert s["edges_grid5_pct"] == 100.0


def test_one_bent_line_gives_the_expected_angle():
    xy, quads = grid_3x3(30.0)
    passes, corners, zig = sm.kink_passes(xy, quads)
    import math
    turns = {p["node"]: abs(p["turn"]) for p in passes if abs(p["turn"]) > 1e-6}
    # node 6 = (1, 1): the row goes (0,100) -> (100,130) -> (200,100): 2 * atan(0.3) = 33.4 deg; node 7 = (2, 1) turns atan(0.3) = 16.7 deg
    assert turns[6] == pytest.approx(2 * math.degrees(math.atan(0.3)), abs=1e-6)
    assert turns[7] == pytest.approx(math.degrees(math.atan(0.3)), abs=1e-6)
    assert [n for n in turns if n not in (6, 7)] == [] or all(turns[n] < 20 for n in turns if n not in (6, 7))
    s = sm.all_node_summary(xy, quads)
    assert s["kinks_all_over_30"] == 1 and s["kinks_all_over_45"] == 0 and s["kink_all_max_deg"] == 33.4
    assert s["zigzags"] == 1          # the two kinks on one row turn opposite ways, both >= 10 deg


def test_a_slab_corner_is_not_counted_as_a_kink():
    xy = {1: (0, 0), 2: (100, 0), 3: (100, 100), 4: (0, 100)}
    passes, corners, _ = sm.kink_passes(xy, [[1, 2, 3, 4]])
    assert passes == [] and sorted(corners) == [1, 2, 3, 4]
    # an L-shaped outline: its convex corners are slab corners, and nothing on it counts as a kink
    xy = {i: p for i, p in enumerate([(0, 0), (100, 0), (200, 0), (200, 100), (100, 100), (100, 200), (0, 200), (0, 100)], 1)}
    quads = [[1, 2, 5, 8], [8, 5, 6, 7], [2, 3, 4, 5]]
    passes, corners, _ = sm.kink_passes(xy, quads)
    assert sorted(corners) == [1, 3, 4, 6, 7] and all(abs(p["turn"]) < 1e-9 for p in passes)


# ------------------------------------------------------------ the one hard-check function
def test_hard_checks_flag_the_new_rules():
    base = {"columns_total": 1, "columns_on_node": 1, "segments_total": 1, "segments_fully_on_edges": 1, "bad_elements": 0,
            "area_error": 0.0, "min_angle_deg": 80.0, "max_angle_deg": 100.0, "close_node_pairs": 0, "zero_length_edges": 0,
            "kinks_all_over_45": 0, "elements_aspect_over_15": 0, "longest_side_interior": 400.0, "longest_side_edge": 500.0}
    p = Params()
    assert hard_checks(base, p) == [] and broken_count(base, p) == 0
    for key, val in (("kinks_all_over_45", 2), ("elements_aspect_over_15", 1), ("longest_side_interior", 566.0), ("longest_side_edge", 566.0)):
        m = dict(base, **{key: val})
        assert len(hard_checks(m, p)) == 1 and broken_count(m, p) >= 1, key
    assert MAX_ASPECT == 15.0
    assert hard_checks(dict(base, longest_side_edge=590.0), Params(edge_max_side=600.0)) == []


# ------------------------------------------------------------ R14 thin-bay merge + final passes (steps 4-5), Gate B numbers on P02
def test_r14_reports_what_it_dropped(p02):
    _, _, r = p02
    lm = r["line_merge"]
    assert set(lm) == {"dropped", "rebuilds", "seconds", "stopped_at_limit", "fell_back_to_plain", "rejected_merge"}
    assert lm["rebuilds"] >= len(lm["dropped"]) > 0
    assert all(a in ("X", "Y") and isinstance(c, float) for a, c in lm["dropped"])
    assert r["metrics"]["element_count"] < 515      # fewer elements than without R14


def test_gate_b_p02_with_the_prototype_settings(p02):
    _, _, r = p02
    m = r["metrics"]
    assert m["element_count"] <= 386
    assert hard_checks(m, Params(**P02_PARAMS)) == []
    assert m["max_aspect"] <= MAX_ASPECT
    # owner 12-17: the cap stays 7, leaving out only the bend every line turn has at its own new node (post.line_turn_bends)
    assert m["kinks_all_over_45"] == 0 and m["kinks_all_over_30"] - r["post"]["line_turn_bends"] <= 7
    assert r["post"]["line_turn_bends"] <= r["post"]["line_turns"]
    assert m["columns_on_node"] == m["columns_total"] and m["segments_fully_on_edges"] == m["segments_total"]


def test_m0_the_final_passes_never_drop_a_sharp_slab_corner_node(p02):
    """The final passes keep every slab-corner node the plain build had. (The plain 1.8 build itself lacks a node at 8 of
    the 25 sharp P02 opening / outline corners and R14 line drops lose 3 more: reported, not a hard check yet.)"""
    floor, _, _ = p02
    pts = {p["uid"]: (p["x"], p["y"]) for p in floor["points"]}
    dom = unary_union([Polygon([pts[u] for u in (s.get("vertices") or s.get("corners"))]) for s in floor["shells"]])
    sharp = []
    for poly in getattr(dom, "geoms", [dom]):
        for ring in list(poly.interiors) + [poly.exterior]:
            cs = list(ring.coords)[:-1]
            for i, q in enumerate(cs):
                a, b = cs[i - 1], cs[(i + 1) % len(cs)]
                if abs(sm._turn_deg((q[0] - a[0], q[1] - a[1]), (b[0] - q[0], b[1] - q[1]))) >= sm.CORNER_TURN:
                    sharp.append(q)
    assert len(sharp) >= 20

    def missing(r):
        nodes = [(n["x"], n["y"]) for n in r["nodes"]]
        return {c for c in sharp if not any(abs(x - c[0]) <= NODE_TOL and abs(y - c[1]) <= NODE_TOL for x, y in nodes)}
    base = dict(P02_PARAMS, fill_size=420.0, line_merge=False)
    assert missing(mesh_floor(floor, Params(**base))) <= missing(mesh_floor(floor, Params(**base, post_passes=False)))


@pytest.fixture(scope="module")
def p02_plain():
    """P02, no R14: the final passes alone (fast)."""
    return p02_floor()


def _plain(floor, **kw):
    return mesh_floor(floor, Params(**P02_PARAMS, fill_size=420.0, line_merge=False, **kw))


def _cores(floor):
    pts = {p["uid"]: (p["x"], p["y"]) for p in floor["points"]}
    dom = unary_union([Polygon([pts[u] for u in (s.get("vertices") or s.get("corners"))]) for s in floor["shells"]])
    return post.find_cores(floor["plan_segments"], dom, floor["plan_columns"])


def _elements_in(r, poly):
    xy = {n["local_uid"]: (n["x"], n["y"]) for n in r["nodes"]}
    return sum(1 for e in r["elements"] if poly.contains(Polygon([xy[u] for u in e["nodes"]]).representative_point()))


def _covered(r, poly):
    """How much of poly the elements cover (sq in), each spot counted once."""
    xy = {n["local_uid"]: (n["x"], n["y"]) for n in r["nodes"]}
    return unary_union([Polygon([xy[u] for u in e["nodes"]]) for e in r["elements"]]).intersection(poly).area


def test_core_off_removes_only_cores_without_inner_walls(p02_plain):
    """Compared by the slab covered, not by the number of elements (owner 2026-12-24): since a mesh line may stop at a core wall, a core that keeps its slab
    can hold one element less when the slab of another core is gone."""
    cores = _cores(p02_plain)
    assert sorted(c["inner"] for c in cores) == [False, True, True]     # P02: one bare core, two with walls inside
    on = _plain(p02_plain)
    off = _plain(p02_plain, mesh_core_slab=False)
    for c in cores:
        n_on, n_off = _elements_in(on, c["poly"]), _elements_in(off, c["poly"])
        assert n_on > 0
        if c["inner"]:
            assert n_off > 0 and _covered(off, c["poly"]) == pytest.approx(_covered(on, c["poly"]), abs=1.0)
        else:
            assert n_off == 0 and _covered(off, c["poly"]) == pytest.approx(0.0, abs=1.0)
    assert hard_checks(off["metrics"], Params(**P02_PARAMS)) == []
    assert off["metrics"]["columns_on_node"] == off["metrics"]["columns_total"]


def test_edge_max_side_560_gives_fewer_or_equal_elements_than_520(p02_plain):
    a = _plain(p02_plain, edge_max_side=520.0)
    b = _plain(p02_plain, edge_max_side=560.0)
    assert b["metrics"]["element_count"] <= a["metrics"]["element_count"]
    assert b["metrics"]["longest_side_edge"] <= 560.0 + 1e-6 and a["metrics"]["longest_side_edge"] <= 520.0 + 1e-6


def test_widening_raises_the_narrowest_strip(p02_plain, monkeypatch):
    """The widen pass itself gives the narrowest strip 10 in or more, and no later pass takes it back. (Comparing the finished mesh with and without
    widening says nothing since 12-18: joining rows removes the 10 in strip of this floor without it too.)"""
    seen, widen = [], post._widen

    def spy(xy, quads, *a, **k):
        out = widen(xy, quads, *a, **k)
        seen.append((min(post.strip_widths(xy, quads)), min(post.strip_widths(out, quads))))
        return out
    monkeypatch.setattr(post, "_widen", spy)
    off = _plain(p02_plain, widen=False)
    assert not seen and not off["post"]["widened"]
    on = _plain(p02_plain, widen=True)
    before, after = seen[0]
    assert on["post"]["widened"] and after > before + 10
    xy = {n["local_uid"]: (n["x"], n["y"]) for n in on["nodes"]}
    assert min(post.strip_widths(xy, [e["nodes"] for e in on["elements"]])) >= after - 0.5
    wide = _plain(p02_plain, min_strip=300.0)
    assert hard_checks(wide["metrics"], Params(**P02_PARAMS)) == []


def test_post_passes_never_move_a_column_or_a_wall(p02_plain):
    r = _plain(p02_plain)
    m = r["metrics"]
    assert m["columns_on_node"] == m["columns_total"] and m["segments_fully_on_edges"] == m["segments_total"]
    assert m["edges_shared_by_3plus"] == 0 and m["bad_elements"] == 0
    assert p02_plain == p02_floor()                  # input untouched


def test_r14_off_gives_a_plain_build():
    r = mesh_floor(p02_floor(), Params(**P02_PARAMS, line_merge=False, post_passes=False))
    assert "line_merge" not in r and "post" not in r and r["metrics"]["element_count"] == 515      # 559 with the 450 in limit (565 in: owner 12-18)


@pytest.mark.slow
def test_gate_b_p01_with_the_prototype_settings():
    g = load("gravity", "p01")
    g["plan_columns"] = load("target", "p01")["plan_columns"]
    p = Params(target_size=450, snap_tol=165, conflict_aware=True, chains_first=True, fill_size=380)
    r = mesh_floor(g, p)
    assert r["metrics"]["element_count"] <= 412 and hard_checks(r["metrics"], p) == []


def test_r14_rebuild_budget_stops_the_sweep_and_keeps_a_valid_mesh():
    r = mesh_floor(p02_floor(), Params(**P02_PARAMS, r14_max_rebuilds=2))
    lm = r["line_merge"]
    assert lm["stopped_at_limit"] is True and lm["rebuilds"] <= 2
    m = r["metrics"]
    assert m["columns_on_node"] == m["columns_total"] and m["segments_fully_on_edges"] == m["segments_total"]


def test_result_does_not_depend_on_the_clock(monkeypatch):
    """Determinism: a very slow machine (every clock read jumps 1000 s) must give the identical mesh."""
    import time
    p = Params(**P02_PARAMS)
    a = mesh_floor(p02_floor(), p)
    tick = [0.0]

    def slow():
        tick[0] += 1000.0
        return tick[0]
    monkeypatch.setattr(time, "time", slow)
    monkeypatch.setattr(time, "perf_counter", slow)
    monkeypatch.setattr(time, "monotonic", slow)
    b = mesh_floor(p02_floor(), p)
    assert a["line_merge"]["stopped_at_limit"] is False and b["line_merge"]["stopped_at_limit"] is False
    assert a["line_merge"]["dropped"] == b["line_merge"]["dropped"]
    assert a["nodes"] == b["nodes"] and a["elements"] == b["elements"]


def test_no_worse_is_per_rule_a_trade_between_rules_is_refused():
    from app.tune import profile_no_worse
    assert profile_no_worse({"aspect": 1}, {"aspect": 2})
    assert profile_no_worse({}, {"aspect": 2})
    assert not profile_no_worse({"kinks45": 1}, {"aspect": 2})            # new kind, even though the total falls
    assert not profile_no_worse({"aspect": 3}, {"aspect": 2})


def test_a_wider_gap_counts_as_more_broken_than_a_narrower_one():
    base = {"columns_on_node": 1, "columns_total": 1, "segments_fully_on_edges": 1, "segments_total": 1, "bad_elements": 0,
            "area_error": 0.0, "min_angle_deg": 80, "max_angle_deg": 100, "close_node_pairs": 0, "zero_length_edges": 0,
            "outline_gap_pct": 0.01, "outline_gap_widest_in": 37.0}
    wide = dict(base, outline_gap_widest_in=122.0)
    assert broken_count(wide, Params()) > broken_count(base, Params()) > 0


def test_a_widen_move_never_makes_an_element_cover_an_opening():
    """P02 and its R14 + widen result: no element over an opening, and widening alone never creates one."""
    r = mesh_floor(p02_floor(), Params(**P02_PARAMS, line_merge=False))
    before = mesh_floor(p02_floor(), Params(**P02_PARAMS, line_merge=False, widen=False))
    assert r["metrics"]["elements_over_openings"] <= before["metrics"]["elements_over_openings"]


def test_original_nodes_are_kept_by_identity_through_the_final_passes():
    r = mesh_floor(p02_floor(), Params(**P02_PARAMS, line_merge=False))
    cols = {(c["x"], c["y"]) for c in p02_floor()["plan_columns"] if c.get("section") != "DriftRecorder"}
    orig = {(n["x"], n["y"]) for n in r["nodes"] if n["is_original"]}
    assert all(any(abs(x - cx) <= NODE_TOL and abs(y - cy) <= NODE_TOL for x, y in orig) for cx, cy in cols)


# ---------------------------------------------------------------------------------------------------------------------
# dev session 3: an opening corner with no node gets one (Params.split_opening_corners)
# P01 at the fixed settings used by the study ruler. Open points, NOT asserted away: the corners listed in P01_OPEN_CORNERS
# have no node (the slab corner / wall-beam joint claims hold the lines 20-50 in off; fixing them needs extra lines).
P01_OPEN_CORNERS = {(301, 588), (679, -1199), (679, -1525), (779, -1525), (893, -1525), (993, -1525), (993, -1182)}


@pytest.mark.slow
def test_p01_no_element_over_an_opening_and_the_big_corner_is_a_node():
    from app.engine import _opening_corners, over_opening, real_openings
    g = load("gravity", "p01")
    g["plan_columns"] = load("target", "p01")["plan_columns"]
    r = mesh_floor(g, Params(target_size=450, snap_tol=165, fill_size=380, conflict_aware=True, chains_first=True))
    assert r["status"] == "SUCCEEDED"
    pts = {pt["uid"]: (float(pt["x"]), float(pt["y"])) for pt in g["points"]}
    domain = unary_union([Polygon([pts[u] for u in (s.get("vertices") or s.get("corners")) if u in pts]).buffer(0) for s in g["shells"]
                          if s.get("section") not in Params().exclude_sections])
    nodes = {n["local_uid"]: (n["x"], n["y"]) for n in r["nodes"]}
    holes = real_openings(domain)
    over = [e["local_uid"] for e in r["elements"] if over_opening(Polygon([nodes[u] for u in e["nodes"]]), holes)]
    assert over == [], f"elements over an opening: {over}"
    corners, _ = _opening_corners(domain)
    missing = {(round(x), round(y)) for x, y in corners if min(((nx - x) ** 2 + (ny - y) ** 2) ** 0.5 for nx, ny in nodes.values()) > 0.5}
    assert (1265, 1034) not in missing                       # the corner next to column 3214 that used to be bridged by one element
    assert missing <= P01_OPEN_CORNERS, f"opening corners without a node that are not on the open list: {sorted(missing - P01_OPEN_CORNERS)}"


# ---------------------------------------------------------------------------------------------------------------------
# dev session 4. (P1M is out of scope, owner 12-17: no slab floor in P3D, never meshed by hand.)
def test_hard_checks_flag_angle_band_and_column_lines():
    base = {"columns_total": 2, "columns_on_node": 2, "columns_lines_both": 2, "segments_total": 1, "segments_fully_on_edges": 1, "bad_elements": 0,
            "area_error": 0.0, "min_angle_deg": 80.0, "max_angle_deg": 100.0, "close_node_pairs": 0, "zero_length_edges": 0,
            "elements_outside_angle_band": 0}
    p = Params()
    assert hard_checks(base, p, True) == []
    assert len(hard_checks(dict(base, elements_outside_angle_band=2), p, True)) == 1
    assert broken_count(dict(base, columns_lines_both=1), p, True) == 1 and len(hard_checks(dict(base, columns_lines_both=1), p, True)) == 1
    assert hard_checks(dict(base, elements_outside_angle_band=2, columns_lines_both=0), p) == []      # the default rule set (parameter search, public callers) is unchanged
