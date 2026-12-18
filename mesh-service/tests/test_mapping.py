"""Step 7, level mapping: layout_compare, map_mesh and the /map and /layout routes.

Fast cases use small synthetic floors. The P02 -> P03 / P04 cases need a P02 mesh (about 30 s, built once per module with the
fixed settings) and are marked slow.
"""
import copy
import math

import pytest
from fastapi.testclient import TestClient

from app.engine import Params, mesh_floor
from app.main import app
from app.mapping import layout_compare, map_mesh
from app.tune import broken_kinds
from conftest import load

client = TestClient(app)
FAST = Params(target_size=300, snap_tol=100, line_merge=False)   # one plain build: a fraction of a second


def mesh_of(floor, params=FAST):
    r = mesh_floor(floor, params)
    assert r["status"] == "SUCCEEDED"
    return r


def shifted(floor, dx=0.0, dy=0.0, col_dx=0.0):
    """The same floor moved: the whole layout by (dx, dy), then every column by a further col_dx."""
    f = copy.deepcopy(floor)
    for p in f["points"]:
        p["x"] += dx
        p["y"] += dy
    for c in f["plan_columns"]:
        c["x"] += dx + col_dx
        c["y"] += dy
    for g in f["plan_segments"]:
        g["x1"] += dx; g["x2"] += dx; g["y1"] += dy; g["y2"] += dy
    f["story_label"] = floor["story_label"] + "B"
    return f


# ------------------------------------------------------------------ layout_compare
def test_identical_floor_is_the_same(rect_floor):
    r = layout_compare(rect_floor, copy.deepcopy(rect_floor))
    assert r == {"same": True, "differences": [], "notes": [], "max_shift_in": 0.0}


def test_small_shift_is_the_same_and_reported(rect_floor):
    r = layout_compare(rect_floor, shifted(rect_floor, dx=0.3))
    assert r["same"] and r["max_shift_in"] == pytest.approx(0.3, abs=1e-3)


def test_shift_over_half_an_inch_differs(rect_floor):
    b = shifted(rect_floor)
    b["plan_columns"][0]["x"] += 0.6
    r = layout_compare(rect_floor, b)
    assert not r["same"] and any("column" in d for d in r["differences"])


def test_extra_column_wall_or_opening_differs(rect_floor):
    b = copy.deepcopy(rect_floor)
    b["plan_columns"].append({"uid": "C9", "x": 100, "y": 100, "section": "COL"})
    assert not layout_compare(rect_floor, b)["same"]
    b = copy.deepcopy(rect_floor)
    b["plan_segments"].append({"uid": "W9", "kind": "WALL", "x1": 0, "y1": 100, "x2": 300, "y2": 100})
    assert not layout_compare(rect_floor, b)["same"]
    b = copy.deepcopy(rect_floor)       # an opening: a second slab object does not make a hole, so cut one into the outline
    b["points"] += [{"uid": f"h{k}", "x": x, "y": y} for k, (x, y) in enumerate([(500, 300), (700, 300), (700, 500), (500, 500)])]
    b["shells"] = [{"uid": "S1", "vertices": ["1", "2", "3", "4"], "section": "SLAB_A"},
                   {"uid": "S2", "vertices": ["h0", "h1", "h2", "h3"], "section": "SLAB_A"}]
    c = copy.deepcopy(b)
    c["shells"] = c["shells"][:1]
    assert layout_compare(b, c)["same"] is True       # a slab inside a slab does not change the union
    c["points"][0]["x"] = 5.0                         # but a moved outline corner does
    assert not layout_compare(b, c)["same"]


def test_drift_recorder_columns_are_ignored(rect_floor):
    b = copy.deepcopy(rect_floor)
    b["plan_columns"].append({"uid": "DR", "x": 900, "y": 700, "section": "DriftRecorder"})
    assert layout_compare(rect_floor, b)["same"]


def test_order_does_not_matter(rect_floor):
    a = copy.deepcopy(rect_floor)
    a["plan_columns"].append({"uid": "C2", "x": 300, "y": 300, "section": "COL"})
    b = copy.deepcopy(a)
    b["plan_columns"].reverse()
    b["plan_columns"][0]["uid"] = "other"
    assert layout_compare(a, b)["same"]


# ------------------------------------------------------------------ map_mesh on synthetic floors
def test_map_keeps_topology_and_moves_columns_exactly(rect_floor):
    src = mesh_of(rect_floor)
    b = shifted(rect_floor, col_dx=0.3)
    out = map_mesh(src, rect_floor, b, FAST)
    assert out["status"] == "SUCCEEDED"
    assert [e["nodes"] for e in out["elements"]] == [e["nodes"] for e in src["elements"]]
    assert [n["local_uid"] for n in out["nodes"]] == [n["local_uid"] for n in src["nodes"]]
    xy = {(round(n["x"], 4), round(n["y"], 4)) for n in out["nodes"]}
    assert all((round(c["x"], 4), round(c["y"], 4)) in xy for c in b["plan_columns"])
    assert out["metrics"]["columns_on_node"] == out["metrics"]["columns_total"]
    assert out["mapping"]["max_node_move_in"] <= 0.3 + 0.01
    assert out["mapping"]["source_story"] == rect_floor["story_label"]
    assert out["mapping"]["layout"]["same"] is True


def test_map_is_deterministic(rect_floor):
    src = mesh_of(rect_floor)
    b = shifted(rect_floor, dx=0.2, col_dx=0.1)
    assert map_mesh(src, rect_floor, b, FAST) == map_mesh(src, rect_floor, b, FAST)


def test_map_refuses_a_different_layout(rect_floor):
    src = mesh_of(rect_floor)
    b = shifted(rect_floor)
    b["plan_columns"][0]["y"] += 3.0
    out = map_mesh(src, rect_floor, b, FAST)
    assert out["status"] == "REJECTED" and out["nodes"] == [] and out["elements"] == []
    assert "differs" in out["rejection_reason"] and out["mapping"]["layout"]["same"] is False


def test_map_node_on_a_wall_stays_on_the_wall(rect_floor):
    src = mesh_of(rect_floor)
    b = shifted(rect_floor, dx=0.4)           # the wall (x = 0) is now at x = 0.4: nodes that were on it follow
    out = map_mesh(src, rect_floor, b, FAST)
    on_wall = [n for n in src["nodes"] if abs(n["x"]) < 0.01 and 100 - 0.01 <= n["y"] <= 700 + 0.01]
    assert on_wall
    got = {n["local_uid"]: n for n in out["nodes"]}
    assert all(abs(got[n["local_uid"]]["x"] - 0.4) < 0.01 for n in on_wall)
    assert out["metrics"]["segments_fully_on_edges"] == out["metrics"]["segments_total"]


def test_map_refuses_a_mesh_that_breaks_a_new_rule(rect_floor):
    src = mesh_of(rect_floor)
    col = rect_floor["plan_columns"][0]
    cn = next(n for n in src["nodes"] if abs(n["x"] - col["x"]) < 0.01 and abs(n["y"] - col["y"]) < 0.01)
    nb = next(n for e in src["elements"] if cn["local_uid"] in e["nodes"] for u in e["nodes"]
              for n in src["nodes"] if n["local_uid"] == u and u != cn["local_uid"])
    nb["x"], nb["y"] = cn["x"] + 6.2, cn["y"]                  # a neighbour 6.2 in away: legal (minimum spacing 6 in)
    assert "close_nodes" not in broken_kinds(map_mesh(src, rect_floor, rect_floor, FAST)["metrics"], FAST)
    b = shifted(rect_floor, col_dx=0.4)                         # the column moves 0.4 toward it: 5.8 in, a new kind of break
    out = map_mesh(src, rect_floor, b, FAST)
    assert out["status"] == "REJECTED" and "close_nodes" in out["rejection_reason"]
    assert out["mapping"]["max_node_move_in"] > 0


def test_map_needs_ids_one_to_n(rect_floor):
    src = mesh_of(rect_floor)
    src["nodes"][0]["local_uid"] = 999
    out = map_mesh(src, rect_floor, shifted(rect_floor), FAST)
    assert out["status"] == "REJECTED" and "1..n" in out["rejection_reason"]


# ------------------------------------------------------------------ the routes
def payload(a, b, mesh, **params):
    return {"source_floor": a, "source_mesh": {"nodes": mesh["nodes"], "elements": mesh["elements"]},
            "target_floor": b, "params": {"target_size": 300, "snap_tol": 100, **params}}


def test_layout_route(rect_floor):
    r = client.post("/layout", json={"floor_a": rect_floor, "floor_b": shifted(rect_floor, dx=0.2)})
    assert r.status_code == 200 and r.json()["same"] is True
    b = shifted(rect_floor)
    b["plan_columns"][0]["x"] += 9
    r = client.post("/layout", json={"floor_a": rect_floor, "floor_b": b})
    assert r.status_code == 200 and r.json()["same"] is False and r.json()["differences"]


def test_map_route_ok_and_mismatch_is_not_a_500(rect_floor):
    src = mesh_of(rect_floor)
    r = client.post("/map", json=payload(rect_floor, shifted(rect_floor, col_dx=0.2), src))
    assert r.status_code == 200 and r.json()["status"] == "SUCCEEDED" and r.json()["mapping"]["nodes_moved"] > 0
    bad = shifted(rect_floor)
    bad["plan_columns"] = []
    r = client.post("/map", json=payload(rect_floor, bad, src))
    assert r.status_code == 200 and r.json()["status"] == "REJECTED" and r.json()["mapping"]["layout"]["differences"]


def test_map_route_validates_the_request(rect_floor):
    src = mesh_of(rect_floor)
    p = payload(rect_floor, rect_floor, src)
    p["source_mesh"]["elements"][0]["nodes"] = [1, 2, 3]
    assert client.post("/map", json=p).status_code == 422


# ------------------------------------------------------------------ the real floors
FIXED = Params(target_size=450, snap_tol=120, fill_size=420, conflict_aware=True, chains_first=True)


def real_floor(story):
    g, t = load("gravity", story), load("target", story)
    g["plan_columns"] = t["plan_columns"]
    return g


@pytest.fixture(scope="module")
def p02():
    floor = real_floor("p02")
    return floor, mesh_floor(floor, FIXED)


def check_mapped(a, src, b, out, lay):
    """The step 7 guarantees for one mapped level."""
    assert out["status"] == "SUCCEEDED", out["rejection_reason"]
    assert [e["nodes"] for e in out["elements"]] == [e["nodes"] for e in src["elements"]]      # identical topology
    assert [n["local_uid"] for n in out["nodes"]] == [n["local_uid"] for n in src["nodes"]]
    assert out["mapping"]["max_node_move_in"] <= lay["max_shift_in"] + 0.01
    nodes = [(n["x"], n["y"]) for n in out["nodes"]]
    real = [c for c in b["plan_columns"] if c.get("section") != "DriftRecorder"]
    assert all(any(math.dist((c["x"], c["y"]), q) <= 0.01 for q in nodes) for c in real)       # every real column on a node
    assert broken_kinds(out["metrics"], FIXED) <= broken_kinds(src["metrics"], FIXED)          # no new failing rule kind


@pytest.mark.slow
def test_p02_to_p03(p02):
    a, src = p02
    b = real_floor("p03")
    lay = layout_compare(a, b)
    assert lay["same"], lay["differences"]
    out = map_mesh(src, a, b, FIXED)
    check_mapped(a, src, b, out, lay)
    print("p03 max node move", out["mapping"]["max_node_move_in"], "in; elements", len(out["elements"]), "nodes moved", out["mapping"]["nodes_moved"])


@pytest.mark.slow
def test_p02_to_p04_notes_the_beam_only_p02_has(p02):
    """P04 has no beam 3470 (a 64 in stub on P02). A beam only the source has is a note, not a difference: the copy meets every guarantee.
    The other way round (the target has a beam the source mesh has no line for) is refused."""
    a, src = p02
    b = real_floor("p04")
    lay = layout_compare(a, b)
    assert lay["same"], lay["differences"]
    assert len(lay["notes"]) == 1 and "3470" in lay["notes"][0]
    out = map_mesh(src, a, b, FIXED)
    check_mapped(a, src, b, out, lay)
    back = layout_compare(b, a)
    assert not back["same"] and any("3470" in d for d in back["differences"])
    print("p04 max node move", out["mapping"]["max_node_move_in"], "in; elements", len(out["elements"]), "nodes moved", out["mapping"]["nodes_moved"])


@pytest.mark.slow
def test_p02_to_p01_is_refused(p02):
    a, src = p02
    out = map_mesh(src, a, real_floor("p01"), FIXED)
    assert out["status"] == "REJECTED" and out["mapping"]["layout"]["same"] is False
    assert not layout_compare(a, real_floor("p01"))["same"]


@pytest.mark.slow
def test_p02_map_is_deterministic(p02):
    a, src = p02
    b = real_floor("p03")
    assert map_mesh(src, a, b, FIXED) == map_mesh(src, a, b, FIXED)


def test_a_copy_that_breaks_a_rule_more_often_than_the_source_is_refused(rect_floor, monkeypatch):
    """Not only a new KIND of broken rule: one more wall off the mesh edges is refused too."""
    from app import mapping
    real, calls = mapping._measure, []

    def fake(*a, **k):
        ms, w, par = real(*a, **k)
        calls.append(1)
        ms["metrics"]["segments_total"] = 3
        ms["metrics"]["segments_fully_on_edges"] = 2 if len(calls) == 1 else 1        # the source misses one wall, the copy two
        return ms, w, par
    src = mesh_floor(rect_floor, Params())
    assert map_mesh(src, rect_floor, copy.deepcopy(rect_floor), Params())["status"] == "SUCCEEDED"
    monkeypatch.setattr(mapping, "_measure", fake)
    r = map_mesh(src, rect_floor, copy.deepcopy(rect_floor), Params())
    assert r["status"] == "REJECTED" and "walls" in r["rejection_reason"]
