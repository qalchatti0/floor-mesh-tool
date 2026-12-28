"""Ported from backend/tests/columnJobs.test.js, mapRuns.test.js and userSettings.test.js (without accounts)."""
import time

import pytest
from openpyxl import load_workbook

import column_list as cl
import service
from helpers import Fake, floor_json, held, new_project, run
from project import Refused


def col(uid, x, y, section="COL"):
    return {"uid": uid, "label": uid, "section": section, "x": x, "y": y, "pt_i_uid": None, "pt_j_uid": None}


@pytest.fixture()
def fake(monkeypatch):
    return Fake().install(monkeypatch)


def refused(status, fn, *a, **k):
    with pytest.raises(Refused) as e:
        fn(*a, **k)
    assert e.value.status == status, str(e.value)
    return e.value


def ended(job_id):
    for _ in range(300):
        j = service.job(job_id)
        if j["state"] != "RUNNING":
            return j
        time.sleep(0.02)
    raise AssertionError("the job did not end")


def test_comparing_the_two_column_lists_every_gravity_column_is_accounted_for():
    g = [col("a", 0, 0), col("b", 500, 0), col("c", 900, 0), col("d", 0, 0, "DriftRecorder")]
    c = cl.compare_columns(g, [col("1", 1, 0), col("2", 525, 0), col("3", 2000, 0)])
    assert c["same"] == 1 and c["moved"] == [{"uid": "2", "gravity_uid": "b", "distance_in": 25}] and c["added"] == ["3"]
    assert [(x["uid"], x["moved"]) for x in c["left_out"]] == [("b", True), ("c", False), ("d", False)]
    assert c["same"] + len(c["left_out"]) == len(g)


def test_runs_with_the_p3d_columns(tmp_path, fake):
    p, f1, f2 = new_project(tmp_path, floor_json("P02"), floor_json("P03"))
    refused(400, run, p, f1, column_source="P3D")
    refused(400, run, p, f1, column_source="OTHER")
    assert service.floor_view(p, f1)["column_list"] is None

    def put(sha, x):
        p.add_list("columns", f"{sha}.accdb", sha, {"P02": {"columns": [col("9", x, 400), col("far", 5000, 400)], "unread": []}})
    put("one", 620)
    r = run(p, f1, column_source="P3D")
    assert [c["uid"] for c in fake.floors[-1]["plan_columns"]] == ["9"]
    assert (r["params"]["columns"]["source"], r["params"]["columns"]["source_filename"], r["params"]["columns"]["count"]) == ("P3D", "one.accdb", 1)
    assert r["column_compare"]["left_out"][0]["uid"] == "C1" and r["column_compare"]["left_out"][0]["moved"]
    shown = service.floor_view(p, f1)["column_list"]
    assert [c["uid"] for c in shown["columns"]] == ["9"] and shown["rejected"][0]["uid"] == "far"
    put("two", 640)
    assert service.floor_view(p, f1)["column_list"]["columns"][0]["x"] == 640
    assert service.full_run(p, r["id"])["plan_columns"][0]["x"] == 620
    # export and copy use the columns of the run
    r = run(p, f1, column_source="P3D")
    notes = {a[0].value: str(a[1].value) for a in load_workbook(service.export_xlsx(p, r["id"])["path"])["README"].iter_rows(min_row=2)}
    assert "1 columns of the P3D model two.accdb" in notes["Columns"] and "Gravity" in notes["Import into"]
    assert notes["CHECK"].startswith("1 of these columns")
    refused(400, service.copy_from, p, f2, r["id"])
    refused(400, service.layout_check, p, f2, source_run_id=r["id"])
    assert "no columns on P03" in str(refused(400, run, p, f2, column_source="P3D"))
    assert run(p, f1, column_source="GRAVITY")["params"]["columns"]["source"] == "GRAVITY"


def test_a_job_reports_itself_blocks_a_second_one_and_stores_its_run(tmp_path, fake):
    p, f1, f2 = new_project(tmp_path, floor_json("P02"), floor_json("P03"))
    gate = held(fake)
    j = service.start_job(p, f1, {})
    assert (j["state"], j["story_label"], j["floor_id"]) == ("RUNNING", "P02", f1)
    assert "P02 is still being meshed" in str(refused(409, service.start_job, p, f2, {}))
    gate.set()
    j = ended(j["id"])
    assert j["state"] == "DONE" and service.full_run(p, j["run_id"])["params"]["run_seconds"] >= 0
    assert service.active_job() is None


def test_a_cancelled_run_stops_the_engine_and_stores_nothing(tmp_path, fake):
    p, f1 = new_project(tmp_path, floor_json("P02"))
    held(fake)
    j = service.start_job(p, f1, {})
    assert service.cancel_job(j["id"])["state"] == "CANCELLED"
    assert j["id"] in fake.cancelled
    time.sleep(0.2)
    assert service.job(j["id"])["state"] == "CANCELLED" and service.list_runs(p, f1) == []
    fake.hold = None
    assert ended(service.start_job(p, f1, {})["id"])["state"] == "DONE"


def test_level_mapping(tmp_path, fake):
    p, f1, f2 = new_project(tmp_path, floor_json("P02"), floor_json("P03", 0.1))
    assert service.map_sources(p, f2) == []
    src = run(p, f1, target_size=300, snap_tol=100)
    s = service.map_sources(p, f2)
    assert len(s) == 1 and (s[0]["floor_id"], s[0]["story_label"], s[0]["run_id"]) == (f1, "P02", src["id"])
    assert service.map_sources(p, f1) == []
    ok = service.layout_check(p, f2, source_floor_id=f1)
    assert (ok["same"], ok["differences"], ok["source_story"]) == (True, [], "P02")
    fake.same_layout = False
    assert "column C1" in service.layout_check(p, f2, source_floor_id=f1)["differences"][0]
    fake.same_layout = True
    refused(400, service.layout_check, p, f2, source_floor_id=f2)
    refused(404, service.layout_check, p, f2, source_floor_id=99)
    r = service.copy_from(p, f2, src["id"])
    m = r["params"]["mapping"]
    assert r["status"] == "SUCCEEDED" and r["floor_id"] == f2
    assert (m["source_run_id"], m["source_floor_id"], m["source_story"], m["nodes_moved"]) == (src["id"], f1, "P02", 2)
    assert len(r["nodes"]) == 4 and [e["nodes"] for e in r["elements"]] == [[1, 2, 3, 4]]
    assert fake.maps[-1][2]["target_size"] == 300
    assert r["id"] in [x["id"] for x in service.list_runs(p, f2)] and len(service.list_runs(p, f1)) == 1
    fake.same_layout = False
    before = len(service.list_runs(p, f2))
    e = refused(409, service.copy_from, p, f2, src["id"])
    assert "layout differs" in str(e) and e.extra["mapping"]["layout"]["same"] is False
    assert len(service.list_runs(p, f2)) == before
    fake.same_layout, fake.map_status = True, "REJECTED"
    refused(409, service.copy_from, p, f2, src["id"])
    fake.map_status = "SUCCEEDED"
    refused(400, service.copy_from, p, f1, src["id"])
    refused(404, service.copy_from, p, f2, 999)


def test_user_settings_pass_through_and_are_range_checked(tmp_path, fake):
    p, f1 = new_project(tmp_path, floor_json("P02"))
    run(p, f1, mesh_core_slab=False, edge_max_side=300, min_strip=50)
    assert (fake.params[-1]["mesh_core_slab"], fake.params[-1]["edge_max_side"], fake.params[-1]["min_strip"]) == (False, 300, 50)
    run(p, f1, edge_max_side=1000, min_strip=400, mesh_core_slab=True)
    assert (fake.params[-1]["edge_max_side"], fake.params[-1]["min_strip"]) == (1000, 400)
    for bad in ({"edge_max_side": 299}, {"edge_max_side": 1001}, {"edge_max_side": "abc"}, {"min_strip": 49}, {"min_strip": 401}, {"min_strip": "x"}):
        refused(400, run, p, f1, **bad)
    refused(400, service.set_settings, p, {"mesh_core_slab": "yes"})
    refused(400, service.set_settings, p, {"nonsense": 1})
