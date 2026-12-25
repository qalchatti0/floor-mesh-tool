"""Edits on a stored run: own version, steps, undo / redo, never written over, refused edits change nothing."""
import os

import pytest

import edit_service
import service
from helpers import new_project
from project import Refused, write
import grid as g
from edits import core


def project_with_mesh(tmp_path):
    xs, ys = [0, 250, 500, 750, 1000], [0, 250, 500, 750]
    p, fid = new_project(tmp_path, {**g.floor(w=1000, h=750), "slab_props": [], "shell_loads": [], "rejections": [], "validation_warnings": [],
                                    "bbox": {"x_min": 0, "x_max": 1000, "y_min": 0, "y_max": 750}, "story_elev_z": 0,
                                    "source_filename": "t", "source_sha256": "x"})
    m = g.grid(xs, ys)
    run = {"status": "SUCCEEDED", "kind": "RUN", "params": {}, "line_edits": [], "validation_warnings": [], "metrics": {},
           "nodes": [{"local_uid": u, "x": x, "y": y, "is_original": False} for u, (x, y) in m.xy.items()],
           "elements": [{"local_uid": i + 1, "nodes": q} for i, q in enumerate(m.quads)]}
    return p, fid, p.add_run(fid, run)


def split_spec(point=(375, 250), element=6):
    return {"op": "split", "mode": "through", "element": element, "point": list(point)}


def test_an_edit_is_its_own_version_with_one_undo_step_each(tmp_path):
    p, fid, rid = project_with_mesh(tmp_path)
    source = p._run_file(fid, rid)
    before = open(source, encoding="utf-8").read()
    a = edit_service.apply(p, rid, split_spec())
    assert a["run"]["id"] != rid and a["run"]["kind"] == "EDIT" and a["run"]["source_run_id"] == rid
    assert len(a["run"]["elements"]) == 15 and "elements 12 → 15" in a["said"]
    m = core.Mesh.of_run(a["run"])
    pair = [g.element(m, 125, 125) + 1, g.element(m, 125, 375) + 1]
    b = edit_service.apply(p, a["run"]["id"], {"op": "merge", "mode": "line", "elements": pair})
    assert b["run"]["id"] == a["run"]["id"] and len(b["run"]["edits"]) == 2
    one = edit_service.step(p, b["run"]["id"], -1)["run"]
    assert len(one["elements"]) == 15 and one["can_redo"]
    assert len(edit_service.step(p, one["id"], -1)["run"]["elements"]) == 12
    with pytest.raises(Refused, match="nothing to undo"):
        edit_service.step(p, one["id"], -1)
    edit_service.step(p, one["id"], 1)
    assert len(edit_service.step(p, one["id"], 1)["run"]["elements"]) == len(b["run"]["elements"])
    assert open(source, encoding="utf-8").read() == before
    assert service.list_runs(p, fid)[0]["edit_count"] == 2
    assert "2 edit(s)" in _readme(p, one["id"])
    with pytest.raises(Refused):
        p.save_edit(p.run(rid))


def _readme(p, run_id):
    from openpyxl import load_workbook
    ws = load_workbook(service.export_xlsx(p, run_id)["path"])["README"]
    return dict((r[0].value, str(r[1].value)) for r in ws.iter_rows(min_row=2))["Mesh edits"]


def test_a_refused_edit_changes_nothing(tmp_path):
    p, fid, rid = project_with_mesh(tmp_path)
    before = sorted(os.listdir(os.path.dirname(p._run_file(fid, rid))))
    with pytest.raises(Refused, match="side by side"):
        edit_service.apply(p, rid, {"op": "merge", "elements": [1, 12]})
    assert sorted(os.listdir(os.path.dirname(p._run_file(fid, rid)))) == before


def test_align_is_shown_before_anything_moves(tmp_path):
    p, fid, rid = project_with_mesh(tmp_path)
    run = p.run(rid)
    node = next(n for n in run["nodes"] if (n["x"], n["y"]) == (250, 250))
    node["y"] = 268
    write(p._run_file(fid, rid), run)
    spec = {"op": "align", "axis": "y", "tol": 30, "pick": "node", "node": node["local_uid"], "target": "value", "value": 250}
    shown = edit_service.preview(p, rid, spec)
    assert [m["to"] for m in shown["moves"]] == [[250, 250]] and shown["refused"] is None and p.run_ids(fid) == [rid]
