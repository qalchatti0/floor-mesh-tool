"""What is drawn is kept step by step: numbered, sent again when lost, there after a stop (Block 2 of plan L53)."""
import json
import os
import random
import shutil
import subprocess

import pytest

import drawn
import rings
from helpers import floor_json, new_project

HERE = os.path.dirname(os.path.abspath(__file__))


@pytest.fixture(scope="module")
def day():
    if not shutil.which("node"):
        pytest.skip("node is not on this PC")
    return json.loads(subprocess.run(["node", os.path.join(HERE, "events.js")], capture_output=True, text=True, check=True, cwd=HERE).stdout)


def project(tmp_path, day):
    fl = floor_json("L1")
    pts = [("p0", 0, 0), ("p1", 2000, 0), ("p2", 2000, 1600), ("p3", 0, 1600)]
    fl.update(points=[{"uid": u, "label": u, "x": x, "y": y, "z": 0} for u, x, y in pts], plan_columns=[{**c, "label": c["uid"], "section": "COL"} for c in day["floor"]["columns"]],
              plan_segments=[{**w, "kind": "WALL", "label": w["uid"], "section": "W"} for w in day["floor"]["walls"]], bbox={"x_min": 0, "x_max": 2000, "y_min": 0, "y_max": 1600})
    p, fid = new_project(tmp_path, fl)
    run = {"status": "SUCCEEDED", "engine_version": "t", "params": {"edge_tol": 12}, "auto_tuned": False, "metrics": {}, "validation_warnings": [], "line_edits": [], **day["run"]}
    assert p.add_run(fid, dict(run)) == 1
    lv = drawn.level(p, fid)                                 # the page has run 1 on the plan; run 2 is the one that finishes later
    lv.dirty = True
    lv.settle()
    assert p.add_run(fid, dict(run)) == 2
    return p, fid


def same(lv, want):
    v = lv.view()
    assert [v[k] for k in ("ver", "drawn", "pos", "out", "holes")] == [want[k] for k in ("ver", "drawn", "pos", "out", "holes")]
    if want["drawn"]:
        m, w = lv._mesh(), want["mesh"]
        assert m["xy"] == {n[0]: [float(n[1]), float(n[2])] for n in w["nodes"]}
        assert m["faces"] == {f["id"]: {"id": f["id"], "r": f["r"], "par": f.get("par"), "sec": f.get("sec")} for f in w["faces"]}
        assert rings.whole(m) == ""


def test_every_event_gives_the_mesh_of_the_page(tmp_path, day):
    p, fid = project(tmp_path, day)
    lv = drawn.level(p, fid)
    for row in day["out"]:
        assert lv.take([row["e"]])["have"] == row["e"]["no"]
        if "s" in row:
            same(lv, row["s"])
            if row["s"]["drawn"]:
                fl = drawn.floor_out(p.floor(fid), row["s"]["out"])
                assert sorted(u["key"] for u in rings.unfinished(lv._mesh(), fl)) == row["s"]["unfinished"]


def test_lost_double_and_late_saves_change_nothing_and_a_stop_loses_nothing(tmp_path, day):
    p, fid = project(tmp_path, day)
    rows, have, rnd, stops = day["out"], 0, random.Random(12), 0
    while have < len(rows):
        lv = drawn.level(p, fid)
        assert lv.no == have
        a = max(0, have - rnd.randrange(3))                  # some come twice
        if rnd.random() < .2 and have + 2 < len(rows):       # one is lost: what follows is not taken, the answer says where to go on
            assert lv.take([rows[have + 1]["e"]])["have"] == have
        have = lv.take([r["e"] for r in rows[a:have + 1 + rnd.randrange(4)]])["have"]
        if rnd.random() < .3:
            lv.settle()
        if rnd.random() < .3:                                # the program stops without a word
            drawn.forget(p.folder)
            stops += 1
        if "s" in rows[have - 1]:
            same(drawn.level(p, fid), rows[have - 1]["s"])
    assert stops > 5
    lv = drawn.level(p, fid)
    lv.settle()
    drawn.forget(p.folder)
    same(drawn.level(p, fid), rows[-1]["s"])
    kept = p.run(lv.view()["run_id"], fid)
    assert kept["kind"] == "EDIT" and kept["ringed"] and kept["metrics"] and kept["unfinished"]
    assert all("ver" not in p.run(i, fid) and len(p.run(i, fid)["elements"]) == len(day["run"]["elements"]) for i in (1, 2))      # the runs are as they were
    vers = [p.run(i, fid).get("ver") for i in p.run_ids(fid)]
    assert len(vers) == len(set(vers)) + 1                   # no version twice (the two runs have none)


def test_half_a_line_in_the_log_is_left_out(tmp_path, day):
    p, fid = project(tmp_path, day)
    lv = drawn.level(p, fid)
    lv.take([r["e"] for r in day["out"][:5]])
    drawn.forget(p.folder)
    with open(lv.log, "a", encoding="utf-8") as f:
        f.write(json.dumps(day["out"][5]["e"])[:40])
    lv = drawn.level(p, fid)
    assert lv.no == 5
    lv.settle()
    assert lv.take([r["e"] for r in day["out"][5:7]])["have"] == 7
