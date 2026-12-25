"""Guards of this tool's own requests (local/requests/REQUESTS.json). Each prints PASS FBnnn."""
import json
import os

import pytest

import engine_bridge as eng
import mt_server
import service
from helpers import Fake, floor_json, new_project, run
from project import Project, Refused

HERE = os.path.dirname(os.path.abspath(__file__))


def suspect_floor(label="P02"):
    f = floor_json(label)
    c = f["plan_columns"][0]
    f["plan_columns"] += [{**c, "uid": f"{label}-R", "label": "R1", "section": "DriftRecorder", "x": 900},
                          {**c, "uid": f"{label}-D", "label": "Dummy 2", "section": "COL", "x": 300},
                          {**c, "uid": f"{label}-S", "label": "7", "section": "DUMMY-SEC", "x": 100}]
    return f


def test_fb001_no_recorder_or_dummy_column_is_removed_without_an_answer(tmp_path, monkeypatch):
    fake = Fake().install(monkeypatch)
    p, f1, f2 = new_project(tmp_path, suspect_floor("P02"), suspect_floor("P03"))
    with pytest.raises(Refused) as e:
        run(p, f1)
    assert e.value.status == 409 and [c["label"] for c in e.value.extra["suspects"]] == ["R1", "Dummy 2", "7"] and fake.floors == []
    keys = {c["label"]: c["key"] for c in e.value.extra["suspects"]}
    service.set_settings(p, {"column_choices": {keys["R1"]: True, keys["Dummy 2"]: False, keys["7"]: True}})
    r = run(p, f1)
    assert r["params"]["exclude_column_uids"] == ["P02-R", "P02-S"] and r["params"]["exclude_column_sections"] == []
    assert run(p, f2)["params"]["exclude_column_uids"] == ["P03-R", "P03-S"]      # one answer covers the column line
    print("\nPASS FB001")


def test_fb002_the_engine_gets_slab_types_and_the_edge_tolerance_only_when_it_knows_them(tmp_path, monkeypatch):
    fake = Fake().install(monkeypatch)
    p, f1 = new_project(tmp_path, floor_json("P02"))
    assert service.settings(p)["mesh_dummy_sections"] == [] and service.settings(p)["slab_edge_tol"] == 12
    service.set_settings(p, {"slab_edge_tol": 8})
    run(p, f1)
    name = eng.edge_tol_name()
    if name:
        assert fake.params[-1][name] == 8
    else:
        assert not set(eng.EDGE_TOL_NAMES) & set(fake.params[-1])
    print("\nPASS FB002")


def test_fb003_the_server_answers_its_own_page_only(tmp_path):
    import threading
    import urllib.error
    import urllib.request
    server = mt_server.make_server(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    assert server.server_address[0] == "127.0.0.1"

    def post(headers):
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/project/open", data=json.dumps({"folder": str(tmp_path)}).encode(), headers=headers)
        try:
            return urllib.request.urlopen(req).status
        except urllib.error.HTTPError as e:
            return e.code
    json_type = {"Content-Type": "application/json"}
    assert post({**json_type, "Origin": "http://example.com"}) == 403
    assert post({**json_type, "Host": "example.com"}) == 403
    assert post({"Content-Type": "text/plain"}) == 403
    assert post(json_type) == 404                       # let through: there is no project in that folder
    server.shutdown()
    print("\nPASS FB003")


def test_fb004_a_project_folder_is_never_written_over(tmp_path, monkeypatch):
    Fake().install(monkeypatch)
    p, f1 = new_project(tmp_path, floor_json("P02"))
    with pytest.raises(Refused):
        Project.create(p.folder)
    a = run(p, f1)
    path = os.path.join(p.folder, "runs", "floor_0001", "run_0001.json")
    before = open(path, encoding="utf-8").read()
    b = run(p, f1)
    service.delete_run(p, b["id"])
    c = run(p, f1)
    assert (a["id"], b["id"], c["id"]) == (1, 2, 3)     # ids are never reused
    assert open(path, encoding="utf-8").read() == before
    with pytest.raises(Refused):
        service.add_floors(p, [floor_json("P02")])
    print("\nPASS FB004")


def with_dummy_slab(label="P02"):
    f = floor_json(label)
    f["shells"].append({**f["shells"][0], "uid": "S2", "section": "DummySlab"})
    return f


def test_fb006_a_dummy_slab_is_not_meshed_unless_ticked_in(tmp_path, monkeypatch):
    fake = Fake().install(monkeypatch)
    p, f1, f2 = new_project(tmp_path, with_dummy_slab("P02"), with_dummy_slab("P03"))
    a = run(p, f1)
    assert fake.params[-1]["exclude_sections"] == ["DummySlab"]
    service.copy_from(p, f2, a["id"])
    assert fake.maps[-1][2]["exclude_sections"] == ["DummySlab"]
    service.set_settings(p, {"mesh_dummy_sections": ["DummySlab"]})
    run(p, f1)
    assert fake.params[-1]["exclude_sections"] == []
    print("\nPASS FB006")


def test_fb007_every_element_has_4_nodes_or_nothing_is_stored(tmp_path, monkeypatch):
    fake = Fake().install(monkeypatch)
    p, f1 = new_project(tmp_path, floor_json("P02"))
    for nodes in ([1, 2, 3], [1, 2, 3, 3], [1, 2, 3, 4, 1]):
        fake.answer = {"elements": [{"local_uid": 1, "nodes": nodes, "section": "SLAB", "parent_uid": "S1", "area": 100}]}
        with pytest.raises(Refused, match="4 nodes"):
            run(p, f1)
    assert service.list_runs(p, f1) == []
    print("\nPASS FB007")


def test_fb008_columns_only_on_a_dummy_slab_are_left_out_and_named(tmp_path, monkeypatch):
    fake = Fake().install(monkeypatch)
    f = floor_json("P02")
    n = len(f["points"])
    for k, (x, y) in enumerate(((5000, 0), (5600, 0), (5600, 600), (5000, 600))):
        f["points"].append({"uid": f"D{k}", "x": x, "y": y})
    f["shells"].append({**f["shells"][0], "uid": "S2", "section": "DummySlab", "vertices": ["D0", "D1", "D2", "D3"], "corners": ["D0", "D1", "D2", "D3"]})
    f["plan_columns"].append({**f["plan_columns"][0], "uid": "CD", "label": "C99", "x": 5300, "y": 300})
    assert [c["uid"] for c in service.columns_on_dummy_only(f, ["DummySlab"])] == ["CD"]
    assert service.columns_on_dummy_only(f, []) == []
    p, f1 = new_project(tmp_path, f)
    a = run(p, f1)
    assert "CD" in fake.params[-1]["exclude_column_uids"]
    assert "C99" in a["validation_warnings"][0]["uid"]
    service.set_settings(p, {"mesh_dummy_sections": ["DummySlab"]})
    run(p, f1)
    assert "CD" not in fake.params[-1]["exclude_column_uids"]
    print("\nPASS FB008")
