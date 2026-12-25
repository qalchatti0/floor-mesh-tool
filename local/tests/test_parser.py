"""Ported from backend/tests/parser.test.js, plus the .accdb reader on a made-up database."""
import os

import pytest

import accdb
import build_floors as bf
import synthetic

HERE = os.path.dirname(os.path.abspath(__file__))


def tables():
    pts = [("1", 0, 0), ("2", 1000, 0), ("3", 1000, 1000), ("4", 0, 1000), ("5", 500, 1000.0),
           ("10", 500, 500), ("11", 500, 500), ("20", 200, 200), ("21", 200, 600), ("30", 600, 200), ("31", 606.5, 600)]
    return {
        "Story Definitions": [{"Name": "S1"}, {"Name": "S0"}],
        "Point Object Connectivity": [{"UniqueName": u, "Story": "S0" if u == "11" else "S1", "X": x, "Y": y, "Z": 0 if u == "11" else 120} for u, x, y in pts],
        "Floor Object Connectivity": [
            {"Unique Name": "F1", "Story": "S1", "FloorBay": "F1", "UniquePt1": "1", "UniquePt2": "2", "UniquePt3": "3", "UniquePt4": "5", "Area": 1e6, "Perimeter": 4000, "Order": 1},
            {"Unique Name": "F1", "Story": None, "UniquePt1": "4", "Order": 2}],
        "Wall Object Connectivity": [
            {"UniqueName": "W1", "Story": "S1", "WallBay": "W1", "UniquePt1": "20", "UniquePt2": "21", "UniquePt3": "99", "UniquePt4": "98"},
            {"UniqueName": "W2", "Story": "S1", "WallBay": "W2", "UniquePt1": "30", "UniquePt2": "31", "UniquePt3": "97", "UniquePt4": "96"}],
        "Column Object Connectivity": [{"Unique Name": "C1", "Story": "S1", "ColumnBay": "C1", "UniquePtI": "11", "UniquePtJ": "10"}],
        "Beam Object Connectivity": [],
        "Area Assignments - Section Properties": [{"UniqueName": "F1", "Section Property": "SLAB", "Property Type": "Slab"}],
        "Area Assignments - Summary": [],
        "Area Load Assignments - Uniform": [{"UniqueName": "F1", "Load Pattern": "LIVE", "Direction": "Gravity", "Load": 0.0003}],
        "Slab Property Definitions": [{"Name": "SLAB", "Slab Thickness": 10, "Material": "5 ksi"}],
        "Frame Assignments - Section Properties": [{"UniqueName": "C1", "Section Property": "24X24"}],
    }


def test_a_polygon_spread_over_several_rows_is_reassembled_in_order():
    assert bf.collect_floor_objects(tables()["Floor Object Connectivity"])["F1"]["vertexUids"] == ["1", "2", "3", "5", "4"]


def test_shoelace_area_of_a_unit_square_is_1():
    assert abs(bf.shoelace_area([{"x": 0, "y": 0}, {"x": 1, "y": 0}, {"x": 1, "y": 1}, {"x": 0, "y": 1}])) == 1


def test_plan_reduction_column_1_point_wall_2_points_skew_rejected_with_a_reason():
    f = bf.build_floors(tables())["stories"][0]
    assert f["story_label"] == "S1"
    assert len(f["shells"][0]["vertices"]) == 5
    assert [(c["uid"], c["x"], c["y"], c["section"]) for c in f["plan_columns"]] == [("C1", 500, 500, "24X24")]
    assert [(g["uid"], g["kind"], g["x1"], g["x2"]) for g in f["plan_segments"]] == [("W1", "WALL", 200, 200)]
    assert "skewed - off axis by 6.5000 in" in next(r for r in f["rejections"] if r["uid"] == "W2")["reason"]
    assert len(f["shell_loads"]) == 1


def test_missing_core_table_gives_a_named_file_error_not_a_crash():
    t = tables()
    t["Floor Object Connectivity"] = []
    assert "Floor Object Connectivity" in bf.build_floors(t)["fileErrors"][0]


@pytest.mark.skipif(not os.path.isfile(os.path.join(HERE, "data", "demo.accdb")), reason="no .accdb here (model files are not committed)")
def test_an_access_2010_file_reads_the_same_as_its_tables():
    with open(os.path.join(HERE, "data", "demo.accdb"), "rb") as f:
        read = accdb.read_access_tables(f.read())
    assert bf.build_floors(read)["stories"] == bf.build_floors(synthetic.tables())["stories"]


def test_a_file_that_is_no_database_is_refused():
    with pytest.raises(accdb.BadFile):
        accdb.read_access_tables(b"not a database" * 100)
