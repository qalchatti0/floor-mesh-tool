"""Guards for the faults the reviewer found after the shape rules (session 11)."""
import copy
import math
import random
from dataclasses import replace

import pytest
from shapely.geometry import Polygon

from app import cutin, lineturn, main, tune
from app import engine as eng
from app import shape_metrics as sm
from app.engine import Params, mesh_floor
from conftest import load
from test_opening_growth import real_holes
from test_openings import P, hole, with_holes


def rect(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def floor(slabs, cols=(), ops=()):
    at, shells = {}, []
    for k, poly in enumerate(slabs):
        shells.append({"uid": f"S{k + 1}", "vertices": [at.setdefault(q, f"p{len(at) + 1}") for q in poly], "section": "SLAB"})
    return {"story_label": "T", "points": [{"uid": u, "x": float(x), "y": float(y)} for (x, y), u in at.items()], "shells": shells,
            "plan_columns": [{"uid": f"C{i + 1}", "x": float(x), "y": float(y), "section": "COL"} for i, (x, y) in enumerate(cols)],
            "plan_segments": [], "openings": [hole(*o, uid=f"A{i + 1}") for i, o in enumerate(ops)]}


@pytest.fixture(autouse=True)
def _one_process(monkeypatch):
    monkeypatch.setenv("MESH_TUNE_WORKERS", "1")          # the patches below must be in the process that builds


SMALL = dict(sizes=[400.0], fractions=[0.45], finalists=2)
ONE_BAY = floor([rect(0, 0, 360, 360)], rect(0, 0, 360, 360))


# ---------------------------------------------------------------- 1. the corners of a long hole
def test_the_corners_of_a_long_hole_are_slab_corners_and_of_a_small_one_not():
    """Only the outer edge was looked at, so a line could lean from the corner of a hole many bays long."""
    big, small = rect(400, 400, 1400, 1040), rect(1500, 100, 1700, 300)
    found = {(x, y) for x, y, _, _ in sm.slab_corners(Polygon(rect(0, 0, 1800, 1440), [big, small]))}
    assert found == set(rect(0, 0, 1800, 1440)) | set(big)


def test_a_slab_with_a_long_hole_has_no_line_leaning_from_a_hole_corner_to_a_column():
    """A ring slab got a leaning side from each of the four corners of its 1000 x 640 hole, and the report counted none."""
    ring = [rect(0, 0, 1800, 400), rect(0, 1040, 1800, 1440), rect(0, 400, 400, 1040), rect(1400, 400, 1800, 1040)]
    cols = [(x, y) for x in (200, 667, 1133, 1600) for y in (200, 1240)] + [(200, 720), (1600, 720)]
    r = tune.auto_tune(floor(ring, cols), Params(), **SMALL)
    at = {n["local_uid"]: (n["x"], n["y"]) for n in r["nodes"]}
    near = lambda p, qs: any(math.dist(p, q) < 1.0 for q in qs)
    leaning = []
    for e in r["elements"]:
        for a, b in zip(e["nodes"], e["nodes"][1:] + e["nodes"][:1]):
            (x, y), (u, v) = at[a], at[b]
            if near((x, y), rect(400, 400, 1400, 1040)) and near((u, v), cols) and 20 < math.degrees(math.atan2(abs(v - y), abs(u - x))) < 70:
                leaning.append(((x, y), (u, v)))
    assert leaning == [] and r["metrics"]["leaning_lines"] == 0


# ---------------------------------------------------------------- 2. a side over the limit
@pytest.mark.parametrize("where", ["interior", "edge"])
def test_a_side_over_the_limit_comes_after_any_number_of_split_bays(where):
    """A long side was only priced, so a mesh over the 565 in limit beat one that keeps it but splits bays."""
    m = mesh_floor(ONE_BAY, Params())["metrics"]
    over = {**m, f"longest_side_{where}": 600.0, "split_bays": 0}
    kept = {**m, "split_bays": 40}
    assert tune.finalist_rank(kept, Params()) < tune.finalist_rank(over, Params())
    assert tune.best_first([over, kept], Params()) == [1, 0] and tune.best_first([kept, over], Params()) == [0, 1]


def test_columns_600_in_apart_give_no_side_over_the_limit():
    """3 x 3 columns at 600 in, each a little off: the pick had sides of 598 in although a mesh within the limit was there."""
    rnd = random.Random(3)
    cols = [(120 + 600 * a + rnd.randint(-20, 20), 120 + 600 * b + rnd.randint(-20, 20)) for a in range(3) for b in range(3)]
    m = tune.auto_tune(floor([rect(0, 0, 1440, 1440)], cols), Params(), **SMALL)["metrics"]
    assert max(m["longest_side_interior"], m["longest_side_edge"]) <= 565.0


# ---------------------------------------------------------------- 3. where the outline starts
def test_the_corner_the_slab_outline_starts_from_does_not_change_the_mesh():
    """A column as far from two slab edges took the edge drawn first: 36, 36, 25 and 35 nodes for the same slab."""
    base = floor([rect(0, 0, 1720, 1540)], [(x, y) for x in (240, 880, 1480) for y in (120, 660, 1300)])
    meshes = []
    for k in range(4):
        f = copy.deepcopy(base)
        v = f["shells"][0]["vertices"]
        f["shells"][0]["vertices"] = v[k:] + v[:k]
        r = mesh_floor(f, Params(target_size=600, snap_tol=270.0))
        meshes.append(sorted((round(n["x"], 2), round(n["y"], 2)) for n in r["nodes"]))
    assert meshes[1:] == meshes[:1] * 3


# ---------------------------------------------------------------- 4. a leaning line is a broken rule in the report
def leaning(build):
    """build, its mesh reported with one leaning line."""
    def one(*a, **k):
        r = build(*a, **k)
        r["metrics"]["leaning_lines"] = 1
        return r
    return one


def test_the_report_of_the_service_names_a_leaning_line(monkeypatch):
    """The lines that lean were counted but not named among the broken rules of a run."""
    r = mesh_floor(ONE_BAY, Params())
    monkeypatch.setattr(main, "auto_tune", leaning(lambda *a: copy.deepcopy(r)))
    said = main.build(ONE_BAY, {"mesh_core_slab": True, "edge_max_side": 565.0, "min_strip": 0.0}, True)["metrics"]["broken_rules"]
    assert any("leaning" in t for t in said)
    m = {**r["metrics"], "leaning_lines": 1}
    assert any("leaning" in t for t in tune.broken_rules(m, Params())) and not any("leaning" in t for t in tune.hard_checks(m, Params()))


@pytest.mark.parametrize("slabs", [1, 2])
def test_a_mesh_with_a_leaning_line_has_not_passed_all_rules(monkeypatch, slabs):
    """passed_all_rules said True for a mesh with leaning lines, on one slab and on separate slabs joined."""
    f = ONE_BAY if slabs == 1 else floor([rect(0, 0, 360, 360), rect(600, 0, 960, 360)], rect(0, 0, 360, 360) + rect(600, 0, 960, 360))
    monkeypatch.setattr(tune, "mesh_floor", leaning(tune.mesh_floor))
    monkeypatch.setattr(eng, "join_slabs", leaning(eng.join_slabs))
    r = tune.auto_tune(f, Params(), **SMALL)
    assert r["metrics"]["leaning_lines"] == 1 and len(r.get("slabs", [1])) == slabs
    assert r["tuning"]["passed_all_rules"] is False


# ---------------------------------------------------------------- 5. ways to cut that failed, on separate slabs
def test_the_warning_of_failed_cuts_stays_when_separate_slabs_are_joined(monkeypatch):
    """Joining the slabs dropped the warning that some ways to cut the openings had failed."""
    real, failed = cutin.finish, []

    def some_fail(floor_, p, r, grid=False, flip=False, once=False):
        if flip:
            failed.append(1)
            raise ValueError("twisted")
        return real(floor_, p, r, grid, flip, once)
    monkeypatch.setattr(cutin, "finish", some_fail)
    cols = [(x + d, y) for d in (0, 950) for x in (200, 700) for y in (200, 700)]
    r = tune.auto_tune(floor([rect(0, 0, 900, 900), rect(950, 0, 1850, 900)], cols, ops=[(400, 400, 550, 550)]), Params(), **SMALL)
    assert r["status"] == "SUCCEEDED" and failed and len(r["slabs"]) == 2
    assert any(w["uid"] == "cutting" and "failed" in w["reason"] for w in r["validation_warnings"])


# ---------------------------------------------------------------- 6. a dropped line never trades one opening for another
def test_the_line_merge_puts_no_more_of_the_mesh_over_any_opening():
    """Real floor P01, its columns and walls named in another order: a line was dropped that put 157 sq in more of the mesh over one opening."""
    f = load("target", "p01")
    holes, rnd = real_holes(f), random.Random(3)
    for key in ("plan_columns", "plan_segments"):
        names = [q["uid"] for q in f[key]]
        rnd.shuffle(names)
        for q, name in zip(f[key], names):
            q["uid"] = name
    over = []
    for merge in (False, True):
        r = mesh_floor(f, Params(opening_growth=10, target_size=450, snap_tol=135.0, conflict_aware=True, chains_first=True, post_passes=False,
                                 line_merge=merge, r14_max_rebuilds=24))       # the bad drop is among the first 24 tries
        at = {n["local_uid"]: (n["x"], n["y"]) for n in r["nodes"]}
        cells = [Polygon([at[u] for u in e["nodes"]]).buffer(0) for e in r["elements"]]
        over.append([sum(c.intersection(h).area for c in cells) for h in holes])
    assert [(k, round(a), round(b)) for k, (a, b) in enumerate(zip(over[1], over[0])) if a > b + 0.5] == []


@pytest.mark.parametrize("without, taken", [([0.0, 200.0], False), ([200.0, 0.0], True)])
def test_a_line_is_not_dropped_when_that_moves_the_mesh_onto_another_opening(monkeypatch, without, taken):
    """Only the number of elements over openings was compared, so fewer elements were bought with one opening covered in place of another.
    The builds are made up: one thin bay, and without its line one element less. The second case (same opening) shows the line is then dropped."""
    m = mesh_floor(ONE_BAY, Params())["metrics"]

    def build(floor_, p):
        gone = bool(p.drop_lines)
        return {"status": "SUCCEEDED", "grid_lines": ([0.0, 400.0] if gone else [0.0, 40.0, 400.0], [0.0, 400.0]),
                "metrics": {**m, "element_count": 9 if gone else 10, "elements_over_openings": 1, "over_each_opening": without if gone else [200.0, 0.0]}}
    monkeypatch.setattr(eng, "_mesh_once", build)
    r = eng._merge_lines(ONE_BAY, Params(min_strip=100.0, target_size=450, post_passes=False))
    assert r["line_merge"]["dropped"] == ([["X", 40.0]] if taken else [])


# ---------------------------------------------------------------- 7. what a bay made whole is worth
def test_a_bay_that_becomes_one_element_counts_three_elements_with_spokes():
    """It counted 10, as in the final pick, so the first such move won over all others. Best on real floors, not around a small opening in a bay."""
    xy = {1: (0, 0), 2: (300, 0), 3: (300, 300), 4: (0, 300), 5: (150, 0), 6: (150, 300)}
    cols = [{"uid": str(i), "x": x, "y": y} for i, (x, y) in enumerate(rect(0, 0, 300, 300))]
    two, one = [[1, 5, 6, 4], [5, 2, 3, 6]], [[1, 2, 3, 4]]
    whole = sm.split_bays(xy, two, cols)[0] - sm.split_bays(xy, one, cols)[0]
    assert whole > 0
    for spokes, each in ((True, 3), (False, tune.SPLIT_COST)):
        assert lineturn.worth(1, xy, one, xy, two, cols, spokes) - lineturn.worth(1, xy, one, xy, two) == pytest.approx(each * whole)


def test_a_small_opening_in_a_bay_comes_out_the_same_whichever_way_it_is_cut(monkeypatch):
    """One of the column bays' lanes went first and left 40 elements and up to 5 split bays. With four elements at a node at most (owner 12-26) the lines go through to the
    slab edge, 55 elements; with five allowed, as before, every way still ends with 33 and no split bay."""
    from app import shape_metrics
    f = with_holes(hole(690, 690, 810, 810))
    solid = mesh_floor(cutin.solid_floor(f), replace(P, keep_target=True))
    monkeypatch.setenv("MESH_TUNE_WORKERS", "1")
    for most, want in ((4, (55, 9)), (5, (33, 0))):
        monkeypatch.setattr(shape_metrics, "MAX_AT_NODE", most)
        got = {}
        for grid_ in (False, True):
            for flip in (False, True):
                m = cutin.finish(f, replace(P, spokes=True), solid, grid_, flip)["metrics"]
                got[grid_, flip] = m["element_count"], m["split_bays"]
        assert got == {w: want for w in got}
        m = mesh_floor(f, P)["metrics"]          # and the pick takes it
        assert (m["element_count"], m["split_bays"]) == want
