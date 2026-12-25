"""Ported from backend/tests/openings.test.js: the text model, which openings belong to a level, runs and copies."""
import math

import pytest
from openpyxl import load_workbook

import etabs_text as et
import opening_list as ol
import service
from helpers import Fake, floor_json, new_project, run
from project import Refused


def rect(x, y, w, h):
    return [[x, y], [x + w, y], [x + w, y + h], [x, y + h]]


def etabs(shapes, assigns, unit="IN"):
    out = ["$ CONTROLS", f'  UNITS  "KIP"  "{unit}"  "F"  ', '  STORY "P02"  HEIGHT 100 ', '  STORY "P03"  HEIGHT 100 ', '  STORY "Base"  ELEV 0 ']
    areas, n = ["$ AREA CONNECTIVITIES"], 0
    for i, v in shapes.items():
        ids = []
        for p in v:
            n += 1
            out.append(f'  POINT "{n}"  {p[0]} {p[1]} ')
            ids.append(f'"{n}"')
        areas.append(f'  AREA "{i}"  FLOOR  {len(v)}  {"  ".join(ids)}  {"  ".join("0" for _ in v)}  ')
    lines = [f'  AREAASSIGN  "{a[0]}"  "{a[1]}"  {a[2] if len(a) > 2 else chr(79) + "PENING " + chr(34) + "Yes" + chr(34)}  ' for a in assigns]
    return "\r\n".join(out + areas + ["$ AREA ASSIGNS", *lines, "$ END OF MODEL FILE"])


SHAPES = {"A1": rect(100, 100, 100, 100), "A2": rect(300, 100, 40, 40), "A3": rect(1150, 100, 200, 100), "A4": rect(2000, 0, 100, 100)}
MODEL = etabs(SHAPES, [("A1", "P02"), ("A2", "P02"), ("A3", "P02"), ("A4", "P02"), ("A9", "P02"), ("A1", "P03"),
                       ("A2", "P02", 'CARDINALPT "MIDDLE"'), ("A1", "L09")])


def wall(x1, y1, x2, y2):
    return {"kind": "WALL", "x1": x1, "y1": y1, "x2": x2, "y2": y2}


def offered(vertices, floor=None):
    return ol.entry_for_floor({"openings": [{"uid": "o", "vertices": vertices}], "unread": []}, floor or floor_json("P02"))["openings"][0]


def test_openings_by_story_unreadable_ones_named():
    got = et.parse_etabs_text(MODEL)
    s = got["stories"]
    assert got["fileErrors"] == []
    assert [o["uid"] for o in s["P02"]["openings"]] == ["A1", "A2", "A3", "A4"]
    assert s["P02"]["openings"][0]["vertices"] == rect(100, 100, 100, 100)
    assert s["P02"]["unread"] == [{"uid": "A9", "reason": "the file has no AREA line for it"}]
    assert [o["uid"] for o in s["P03"]["openings"]] == ["A1"]
    assert s["Base"] == {"openings": [], "unread": [], "wall": []}
    panel = et.parse_etabs_text(etabs({"W1": rect(0, 0, 10, 10)}, [("W1", "P02")]).replace('"W1"  FLOOR', '"W1"  PANEL'))
    assert panel["stories"]["P02"] == {"openings": [], "unread": [], "wall": ["W1"]}
    split = et.parse_etabs_text(etabs({"A1": rect(0, 0, 10, 10)}, [("A1", "P02", 'CARDINALPT "TOP"'), ("A1", "P02")]))
    assert len(split["stories"]["P02"]["openings"]) == 1


def test_other_length_units_and_other_files_are_refused():
    assert "FT length units" in et.parse_etabs_text(etabs(SHAPES, [("A1", "P02")], "FT"))["fileErrors"][0]
    assert "not an ETABS text model" in et.parse_etabs_text("hello")["fileErrors"][0]


def test_area_on_the_slab_counts_overlaps_once_and_follows_a_notch():
    o = rect(0, 0, 100, 100)
    assert ol.area_on_slab(o, [rect(0, 0, 60, 100), rect(40, 0, 60, 100)]) == pytest.approx(10000)
    assert ol.area_on_slab(o, [[[0, 0], [100, 0], [0, 100]]]) == pytest.approx(5000)
    assert ol.area_on_slab(o, [[[-50, -50], [150, -50], [150, 150], [50, 0], [-50, 150]]]) == pytest.approx(3750)


def test_half_on_the_slab_is_enough_less_is_listed_small_ones_start_unticked():
    out = ol.entry_for_floor(et.parse_etabs_text(MODEL)["stories"]["P02"], floor_json("P02"))
    assert [(o["uid"], o["area"], o["default_on"]) for o in out["openings"]] == [("A1", 10000, False), ("A2", 1600, False)]
    assert (ol.DEFAULT_ON_MIN_AREA, ol.DEFAULT_ON_MIN_RATIO, ol.CORE_COUNT_MIN_AREA) == (25000, 2, 20000)
    assert [offered(rect(100, 100, w, 100))["default_on"] for w in (249, 250)] == [False, True]
    assert [r["uid"] for r in out["not_used"]] == ["A9", "A3", "A4"]
    assert out["not_used"][1]["reason"] == "only 25 % of it lies on the slab of this level"
    assert out["not_used"][2]["reason"] == "no slab of this level under it"
    assert offered(rect(1150, 0, 100, 100))["on_slab"] == 0.5


def test_a_wall_core_more_than_a_third_open_starts_unticked():
    walls = [wall(200, 200, 400, 200), wall(500, 200, 800, 200), wall(800, 200, 800, 600), wall(800, 600, 200, 600), wall(200, 600, 200, 200), wall(1100, 200, 1100, 600)]
    floor = {"points": [{"uid": f"p{i}", "x": x, "y": y} for i, (x, y) in enumerate([(0, 0), (2000, 0), (2000, 900), (0, 900)])],
             "shells": [{"uid": "s", "vertices": ["p0", "p1", "p2", "p3"]}], "plan_segments": walls + [{"kind": "BEAM", "x1": 0, "y1": 0, "x2": 2000, "y2": 0}]}
    assert [[list(p) for p in h] for h in ol.wall_cores(walls)] == [[[200, 200], [800, 200], [800, 600], [200, 600]]]

    def ticks(*v):
        got = ol.entry_for_floor({"openings": [{"uid": f"o{i}", "vertices": r} for i, r in enumerate(v)], "unread": []}, floor)
        return [(o["default_on"], o.get("in_open_core", False)) for o in got["openings"]]
    out = rect(1300, 200, 200, 400)
    assert ticks(rect(250, 220, 400, 150), out) == [(True, False), (True, False)]
    assert ticks(rect(250, 220, 400, 150), rect(250, 400, 400, 150), out) == [(False, True), (False, True), (True, False)]
    assert ticks(rect(250, 250, 532, 150)) == [(True, False)]
    assert ticks(rect(250, 250, 534, 150)) == [(False, True)]
    assert offered(out, {**floor, "plan_segments": None})["default_on"] is True
    assert ticks(rect(250, 400, 210, 100)) == [(False, False)]
    assert ticks(rect(250, 220, 400, 150), rect(250, 400, 210, 100)) == [(False, True), (False, True)]


def test_two_walls_in_an_l_are_no_core_and_a_long_outer_wall_does_not_hide_one():
    def box(x, y, w, h):
        return [wall(x, y, x + w, y), wall(x + w, y, x + w, y + h), wall(x + w, y + h, x, y + h), wall(x, y + h, x, y)]
    assert ol.wall_cores([wall(0, 0, 300, 0), wall(0, 0, 0, 300)]) == []
    assert [ol.polygon_area(h) for h in ol.wall_cores([wall(-3000, 0, 3000, 0), *box(0, 140, 400, 600)])] == [400 * 600]
    for n in (5, 10, 20):
        pieces = [wall(-3000 + 6000 * i / n, 0, -3000 + 6000 * (i + 1) / n, 0) for i in range(n)]
        assert [ol.polygon_area(h) for h in ol.wall_cores([*pieces, *box(0, 140, 400, 600)])] == [400 * 600]


def with_columns(*cols):
    return {**floor_json("P02"), "plan_columns": [{"uid": str(i), "label": lab, "section": sec, "x": x, "y": y} for i, (lab, sec, x, y) in enumerate(cols)]}


def test_an_opening_with_a_column_in_it_starts_unticked_a_drift_recorder_is_no_column():
    f = with_columns(("C226", "COL", 600, 400), ("D1", "DriftRecorder", 200, 200))
    got = ol.entry_for_floor({"openings": [{"uid": "A134", "vertices": rect(500, 300, 400, 200)}, {"uid": "A1", "vertices": rect(100, 100, 200, 400)}], "unread": []}, f)
    a, b = got["openings"]
    assert (a["default_on"], a["columns_inside"]) == (False, ["C226"])
    assert (b["default_on"], b.get("columns_inside")) == (True, None)


def test_a_column_on_a_side_is_not_inside_one_strictly_inside_is():
    box = rect(500, 300, 400, 200)
    for x, y in ((700, 300), (700, 500), (500, 400), (900, 400), (500, 300), (700, 300.005), (500.005, 400)):
        o = offered(box, with_columns(("C1", "COL", x, y)))
        assert (x, y, o["default_on"], o.get("columns_inside")) == (x, y, True, None)
    for x, y in ((700, 400), (700, 300.02)):
        o = offered(box, with_columns(("C1", "COL", x, y)))
        assert (o["default_on"], o["columns_inside"]) == (False, ["C1"])
    shape = [[200, 100], [300, 100], [300, 300], [600, 300], [600, 400], [200, 400]]
    inside = lambda x, y: offered(shape, with_columns(("C1", "COL", x, y))).get("columns_inside")
    assert [inside(250, 200), inside(500, 350), inside(250, 350)] == [["C1"]] * 3
    assert [inside(450, 200), inside(450, 300), inside(300, 200), inside(300, 300)] == [None] * 4


def test_which_openings_start_ticked_by_size_and_shape():
    assert offered(rect(100, 100, 224, 91.6875))["default_on"] is False
    v = [[300, 300], [350, 400], [550, 300], [500, 200]]
    assert ol.polygon_area(v) == 25000 and ol.sides_of(v)[0] / ol.sides_of(v)[1] == pytest.approx(2)
    assert offered(v)["default_on"] is True
    w = math.sqrt(24999 / 2)
    assert offered(rect(100, 100, 2 * w, w))["default_on"] is False
    w = math.sqrt(60000 / 1.9)
    assert offered(rect(100, 100, 1.9 * w, w))["default_on"] is False

    def turn(v):
        c, s = math.cos(math.pi / 6), math.sin(math.pi / 6)
        return [[200 + c * x - s * y, 200 + s * x + c * y] for x, y in v]
    for ratio, on in ((2.5, True), (1.9, False)):
        w = math.sqrt(60000 / ratio)
        v = rect(0, 0, ratio * w, w)
        assert [offered([[x + 100, y + 100] for x, y in v])["default_on"], offered(turn(v))["default_on"]] == [on, on]
        assert ol.sides_of(turn(v))[0] == pytest.approx(ratio * w)


def test_the_same_outline_from_any_corner_either_way_round_within_1_in():
    a = rect(0, 0, 50, 80)
    assert ol.same_outline(a, [a[2], a[1], a[0], a[3]])
    assert ol.same_outline(a, [[x + 0.9, y] for x, y in a])
    assert not ol.same_outline(a, [[x + 1.1, y] for x, y in a])
    assert [o["uid"] for o in ol.match_openings([{"vertices": a}, {"vertices": a}], [{"uid": "t", "vertices": a}])] == ["t"]


A1 = SHAPES["A1"]
TWO = etabs({"A1": A1, "A2": SHAPES["A2"], "B7": [A1[2], A1[1], A1[0], A1[3]]}, [("A1", "P02"), ("A2", "P02"), ("B7", "P03"), ("A1", "L09")])


def load(p, tmp_path, text, name="model.$et"):
    f = tmp_path / name
    f.write_text(text, encoding="utf-8", newline="")
    return service.load_openings(p, str(f))["opening_list"]


def readme(p, run_id):
    wb = load_workbook(service.export_xlsx(p, run_id)["path"])
    return {r[0].value: str(r[1].value) for r in wb["README"].iter_rows(min_row=2)}


def refused(status, fn, *a, **k):
    with pytest.raises(Refused) as e:
        fn(*a, **k)
    assert e.value.status == status
    return e.value


def test_runs_and_copies_with_openings(tmp_path, monkeypatch):
    fake = Fake().install(monkeypatch)
    p, f1, f2 = new_project(tmp_path, floor_json("P02"), floor_json("P03"))
    # before a list: none offered, the run sends none, a name is refused
    assert service.floor_view(p, f1)["opening_list"] is None
    old = run(p, f1)
    assert fake.floors[-1]["openings"] == [] and "openings" not in old["params"]
    refused(400, run, p, f1, openings=["A1"])
    # loading: text models only; levels that match nothing are reported
    refused(400, load, p, tmp_path, TWO, "model.accdb")
    assert "MM length units" in str(refused(400, load, p, tmp_path, etabs(SHAPES, [("A1", "P02")], "MM")))
    info = load(p, tmp_path, TWO, "model.e2k")
    assert (info["source_filename"], info["levels"], info["openings"], info["floors_not_in_file"], info["file_levels_not_in_project"]) == ("model.e2k", 3, 4, [], ["L09"])
    assert [(o["uid"], o["default_on"]) for o in service.floor_view(p, f1)["opening_list"]["openings"]] == [("A1", False), ("A2", False)]
    # the ticked openings go to the engine and into the run; unknown ones are refused
    for bad in (["A1", "ZZ"], "A1"):
        refused(400, run, p, f1, openings=bad)
    for snap in (61, -1):
        refused(400, run, p, f1, opening_snap=snap)
    holed = run(p, f1, openings=["A1"], opening_snap=24)
    assert fake.floors[-1]["openings"] == [{"uid": "A1", "vertices": A1}]
    assert holed["params"]["opening_snap"] == 24 and holed["params"]["openings"]["uids"] == ["A1"]
    assert readme(p, holed["id"])["Openings cut out"] == "A1 (1 from model.e2k)"
    assert readme(p, old["id"])["Openings cut out"] == "none"
    # what the engine could not cut is kept with the run and named in the export
    fake.answer = {"openings": {"cut": ["A1"], "partly": [], "not_cut": ["A2"]}}
    r = run(p, f1, openings=["A1", "A2"])
    fake.answer = {}
    assert r["params"]["openings"]["not_cut"] == ["A2"]
    notes = readme(p, r["id"])
    assert notes["Openings cut out"] == "A1 (1 from model.e2k)" and "stayed solid: A2" in notes["CHECK"]
    # ticks made on an older list are refused
    list_id = service.floor_view(p, f1)["opening_list"]["id"]
    run(p, f1, openings=["A1"], opening_list_id=list_id)
    refused(409, run, p, f1, openings=["A1"], opening_list_id=list_id + 1)
    # a stored run keeps its openings after a newer list is loaded
    load(p, tmp_path, etabs({"A1": rect(500, 500, 100, 100), "B7": A1}, [("A1", "P02"), ("B7", "P03")]), "newer.$et")
    assert service.floor_view(p, f1)["opening_list"]["openings"][0]["vertices"][0] == [500, 500]
    service.layout_check(p, f2, source_run_id=holed["id"])
    a, b = fake.layouts[-1]
    assert a["openings"] == [{"uid": "A1", "vertices": A1}] and b["openings"] == [{"uid": "B7", "vertices": A1}]
    # copy: the target gets its own matching openings
    load(p, tmp_path, TWO, "model.e2k")
    c = service.copy_from(p, f2, holed["id"])
    a, b, _ = fake.maps[-1]
    assert [o["uid"] for o in a["openings"]] == ["A1"] and [o["uid"] for o in b["openings"]] == ["B7"]
    assert c["params"]["openings"]["uids"] == ["B7"] and c["params"]["openings"]["not_cut"] == []
    fake.openings = {"cut": [], "partly": [], "not_cut": ["B7"]}
    assert service.copy_from(p, f2, holed["id"])["params"]["openings"]["not_cut"] == ["B7"]
    fake.openings = None
    both = run(p, f1, openings=["A1", "A2"])
    fake.map_status = "REJECTED"
    refused(409, service.copy_from, p, f2, both["id"])
    assert [o["uid"] for o in fake.maps[-1][1]["openings"]] == ["B7"]
    fake.map_status = "SUCCEEDED"
    # a run without openings sends none, also after a list is loaded; the solid openings are named
    c = service.copy_from(p, f2, old["id"])
    a, b, _ = fake.maps[-1]
    assert (a["openings"], b["openings"]) == ([], []) and "openings" not in c["params"]
    assert any(w["kind"] == "OPENING" and w["uid"] == "B7" and "solid there" in w["reason"] for w in c["validation_warnings"])
    service.layout_check(p, f2, source_floor_id=f1)
    assert [f["openings"] for f in fake.layouts[-1]] == [[], []]
