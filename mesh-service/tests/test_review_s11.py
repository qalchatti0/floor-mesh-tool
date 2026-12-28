"""
Guard tests for the faults the review of dev session 11 found: a twisted element, a cut that stopped the run, a mesh that followed the names of the
objects, an island slab counted as an opening, sloped walls not measured, lines of an opening that stays solid, a sharp bend. Lengths are inches.
"""
import copy
from dataclasses import replace

import pytest
from shapely.geometry import Polygon, box
from shapely.ops import unary_union

from app import cutin, tune
from app.engine import Params, measure_mesh, mesh_floor, real_openings
from test_openings import grid, hole, with_holes


@pytest.fixture(autouse=True)
def _no_cache(monkeypatch):
    """Every test builds its own mesh, and uses few processes."""
    monkeypatch.delenv("MESH_CACHE_DIR", raising=False)
    monkeypatch.setenv("MESH_TUNE_WORKERS", "2")


def floor(slabs, cols=(), walls=(), ops=()):
    pts, shells, at = [], [], {}
    for k, poly in enumerate(slabs):
        for q in poly:
            if q not in at:
                at[q] = f"p{len(at)}"
                pts.append({"uid": at[q], "x": q[0], "y": q[1]})
        shells.append({"uid": f"S{k}", "vertices": [at[q] for q in poly], "section": "SLAB"})
    return {"story_label": "T", "points": pts, "shells": shells, "openings": [hole(*o, uid=f"A{i}") for i, o in enumerate(ops)],
            "plan_columns": [{"uid": f"C{i}", "x": x, "y": y, "section": "COL"} for i, (x, y) in enumerate(cols)],
            "plan_segments": [{"uid": f"W{i}", "kind": "WALL", "x1": a, "y1": b, "x2": c, "y2": d} for i, (a, b, c, d) in enumerate(walls)]}


def rect(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def same_mesh(r):
    return sorted((n["x"], n["y"]) for n in r["nodes"]), len(r["elements"])


def test_a_node_that_would_twist_an_element_is_refused():
    """Splitting a row for a new node returned a twisted element; shapely then raised and the whole run stopped (random floor 23, opening_snap 60)."""
    xy, quads = {34: (226.0, 642.0), 35: (195.0, 562.0), 31: (392.0, 517.0), 24: (393.0, 529.0)}, [[34, 35, 31, 24]]
    assert Polygon([xy[u] for u in quads[0]]).is_valid
    assert cutin._node_at(xy, quads, (406.0, 525.0)) is None


def test_a_cut_that_fails_is_left_out_not_the_end_of_the_run(monkeypatch):
    """An exception in one way to cut the openings came out of auto_tune."""
    monkeypatch.setenv("MESH_TUNE_WORKERS", "1")          # in this process, where the patch is
    f, p = {**grid(3, 2), "openings": [hole(700, 380, 820, 500)]}, Params(target_size=300, snap_tol=100, line_merge=False, post_passes=False)
    solid = mesh_floor(cutin.solid_floor(f), replace(p, keep_target=True))
    real, calls = cutin.finish, []

    def boom(*a, **k):
        raise ValueError("twisted")

    def first_fails(*a, **k):
        calls.append(1)
        return boom() if len(calls) == 1 else real(*a, **k)

    monkeypatch.setattr(cutin, "finish", first_fails)
    done = tune.cut_openings(f, p, [solid])
    best = done[0][0]
    assert best["status"] == "SUCCEEDED" and not best.get("failed")
    said = [w for w in best["validation_warnings"] if w["uid"] == "cutting"]
    n = 5 if solid.get("plain") else 3          # the finished mesh and its grid, the sides of the opening in either order, and once with Params.spokes
    assert [(w["kind"], w["reason"]) for w in said] == [("OPENING", f"1 of {n} ways to cut the openings failed and were left out")]

    monkeypatch.setattr(cutin, "finish", boom)
    one = tune._do(("cut", f, p, solid, False, False))
    assert one["status"] == "REJECTED" and one["failed"] is True
    assert tune.cut_openings(f, p, [solid])[0][0]["status"] == "REJECTED"
    assert tune.auto_tune(f, p)["status"] == "REJECTED"


def reversed_names(f):
    """The same floor, the uids of columns, walls, slab objects and openings given in the opposite order."""
    g = copy.deepcopy(f)
    for key in ("shells", "plan_columns", "plan_segments", "openings"):
        for q, uid in zip(g[key], [q["uid"] for q in g[key]][::-1]):
            q["uid"] = uid
    return g


@pytest.mark.parametrize("passes", [False, True], ids=["plain", "passes_and_openings"])
def test_the_mesh_does_not_depend_on_the_names(passes):
    """Columns, walls, slab objects and openings were sorted by uid: renaming them gave another mesh. Now they are sorted by place."""
    f = floor([rect(0, 0, 400, 600), rect(400, 0, 700, 600)], cols=[(130, 190), (190, 410), (570, 110), (590, 470)],
              walls=[(300, 220, 400, 220), (400, 220, 450, 220), (300, 380, 450, 380)], ops=[(180, 260, 240, 340), (500, 260, 560, 340)])
    p = Params(target_size=500, snap_tol=225, line_merge=False, post_passes=passes)
    if not passes:
        f["openings"] = []
    a, b = mesh_floor(f, p), mesh_floor(reversed_names(f), p)
    assert a["status"] == "SUCCEEDED" and same_mesh(a) == same_mesh(b)


def lattice(xs, ys, keep):
    """A hand-made mesh: the cells of a grid whose middle `keep` accepts -> (xy, quads, the slab they cover)."""
    ids, quads, polys = {}, [], []
    for x0, x1 in zip(xs, xs[1:]):
        for y0, y1 in zip(ys, ys[1:]):
            if keep((x0 + x1) / 2, (y0 + y1) / 2):
                quads.append([ids.setdefault(q, len(ids) + 1) for q in rect(x0, y0, x1, y1)])
                polys.append(box(x0, y0, x1, y1))
    return {u: q for q, u in ids.items()}, quads, unary_union(polys)


def test_an_island_in_a_ring_slab_is_no_opening():
    """A slab in the hole of a ring-shaped slab counted as an opening: 2 or more elements over openings on a floor with none. The gap stays a hole."""
    ring, isle, gap = box(0, 0, 900, 900).difference(box(200, 200, 700, 700)), box(300, 300, 600, 600), (200, 700, 300, 600)

    def on_slab(x, y):
        return not (gap[0] < x < gap[1] and gap[0] < y < gap[1]) or (gap[2] < x < gap[3] and gap[2] < y < gap[3])
    xs = [0, 200, 300, 600, 700, 900]
    xy, quads, slab = lattice(xs, xs, on_slab)
    assert slab.area == pytest.approx(ring.area + isle.area)
    holes = real_openings(slab)
    assert [h.area for h in holes] == pytest.approx([500 * 500 - 300 * 300], abs=1)          # the ring-shaped gap, not the island
    assert measure_mesh(xy, quads, slab, [], [], Params(), [])["metrics"]["elements_over_openings"] == 0
    over_gap = lattice(xs, xs, lambda x, y: True)
    assert measure_mesh(*over_gap[:2], slab, [], [], Params(), [])["metrics"]["elements_over_openings"] > 0
    in_ring, in_isle = box(50, 50, 150, 150), box(400, 400, 500, 500)
    found = real_openings(ring.difference(in_ring).union(isle.difference(in_isle)))
    assert len(found) == 3 and all(any(h.symmetric_difference(o).area < 1 for h in found) for o in (in_ring, in_isle))


def test_a_sloped_wall_is_measured_along_itself():
    """A wall neither level nor upright counted as lying on mesh edges without being looked at."""
    xy, quads = {}, []
    for j in range(5):
        for i in range(5):
            xy[5 * j + i + 1] = (100.0 * i + 100.0 * min(j, 2), 100.0 * j)          # two rows of 45 deg edges, then two upright ones
    for j in range(4):
        for i in range(4):
            a = 5 * j + i + 1
            quads.append([a, a + 1, a + 6, a + 5])
    slab = unary_union([Polygon([xy[u] for u in q]) for q in quads])

    def measured(x0, y0, x1, y1):
        warnings = []
        m = measure_mesh(xy, quads, slab, [], [{"kind": "WALL", "uid": "W", "x1": x0, "y1": y0, "x2": x1, "y2": y1}], Params(), warnings)["metrics"]
        return m["segments_fully_on_edges"], [w["reason"] for w in warnings if w["uid"] == "W"]
    assert measured(100, 0, 300, 200) == (1, [])                                     # along element edges
    assert measured(150, 0, 350, 200) == (0, ["only 0% of its length lies on mesh edges"])          # through the elements
    assert measured(100, 0, 500, 400) == (0, ["only 50% of its length lies on mesh edges"])
    assert measured(2000, 0, 2200, 200) == (1, [])                                   # off the slab: nothing to lie on


def test_an_opening_that_stays_solid_leaves_no_lines():
    """A triangular opening cannot be cut, but its lines stayed in the mesh around it (more elements for nothing)."""
    p, g = Params(target_size=300, snap_tol=100, line_merge=False, post_passes=False), grid(3, 2)
    tri = {"uid": "T", "vertices": [[380, 380], [560, 380], [380, 560]]}
    solid, alone = mesh_floor(g, p), mesh_floor({**g, "openings": [tri]}, p)
    assert alone["openings"]["not_cut"] == ["T"] and same_mesh(alone) == same_mesh(solid)
    both = mesh_floor({**g, "openings": [tri, hole(700, 380, 820, 500)]}, p)
    assert both["openings"]["not_cut"] == ["T"] and both["openings"]["cut"] == ["A1"]
    assert same_mesh(both) == same_mesh(mesh_floor({**g, "openings": [hole(700, 380, 820, 500)]}, p))          # the same as without it (a line of A1 may run through it: no line ends inside the slab)


def test_no_bend_over_45_deg_beside_a_large_opening():
    """A 290 in opening 40 in off the column lines of a 2 x 2 column floor left two bends over 45 deg."""
    f = floor([rect(0, 0, 1080, 1080)], cols=[(x, y) for x in (360, 720) for y in (360, 720)], ops=[(400, 400, 690, 690)])
    r = tune.auto_tune(f, Params())
    assert r["status"] == "SUCCEEDED" and r["openings"]["cut"] == ["A0"]
    assert r["metrics"]["kinks_all_over_45"] == 0
