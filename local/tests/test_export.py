"""Ported from backend/tests/export.test.js (the AI prompt test is left out with the AI explanation)."""
import io

from openpyxl import load_workbook

import export_etabs as ex

FLOOR = {"story_label": "L02", "story_elev_z": 100, "points": [{"uid": "77", "x": 0, "y": 0, "z": 100}, {"uid": "78", "x": 0, "y": 0, "z": 0}],
         "shells": [{"uid": "S1", "diaphragm": "D1"}], "shell_loads": [{"shell_uid": "S1", "pattern": "LIVE", "direction": "Gravity", "load_ksi": 0.0003}],
         "rejections": []}
RUN = {"id": 9, "engine_version": "x", "status": "SUCCEEDED", "metrics": {"element_count": 1}, "validation_warnings": [],
       "nodes": [{"local_uid": i + 1, "x": x, "y": y} for i, (x, y) in enumerate([(0, 0), (10, 0), (10, 10), (0, 10)])],
       "elements": [{"local_uid": 1, "nodes": [1, 2, 3, 4], "section": "SLAB", "parent_uid": "S1"}]}


def test_a_node_on_an_existing_joint_at_this_story_reuses_its_etabs_name():
    got = ex.build_etabs_tables(FLOOR, RUN)
    assert (got["reusedJoints"], got["newJoints"]) == (1, 3)
    quad = got["tables"]["Floor Object Connectivity"]["rows"][0]
    assert quad[3:7] == ["77", "FM9-P2", "FM9-P3", "FM9-P4"]
    assert quad[8] == 100
    assert got["tables"]["Area Load Assignments - Uniform"]["rows"][0][3] == "LIVE"
    assert got["tables"]["Area Assignments - Summary"]["rows"][0][5] == "D1"


def test_the_workbook_has_the_five_tables_and_a_readme():
    wb = load_workbook(io.BytesIO(ex.build_workbook(FLOOR, RUN)))
    assert len(wb.sheetnames) == 6 and wb.sheetnames[-1] == "README"
    ws = wb["Floor Object Connectivity"]
    assert ws["A1"].value == "TABLE:  Floor Object Connectivity"
    assert ws["A2"].value == "Unique Name" and ws["I3"].value == "in²"
    notes = {r[0].value: str(r[1].value) for r in wb["README"].iter_rows(min_row=2)}
    assert notes["Openings cut out"] == "none" and "Gravity" in notes["Import into"]
