"""The check before an export, the ETABS model file and elements with any number of corners (Block 6 of plan L53).

The model file is compared with the JS it is ported from: the files of origin/build/etabs-model-export are read from git into a
temporary folder and run with node.
"""
import copy
import glob
import io
import json
import os
import shutil
import subprocess

import pytest
from openpyxl import load_workbook

import check_export
import etabs_model as em
import export_etabs as ex
import rings
import service
from helpers import project_with_mesh
from test_draw import Drawing, drawing  # noqa: F401  (the fixture)

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
BRANCH = "origin/build/etabs-model-export"


def node(script, cwd, data=None):
    done = subprocess.run(["node", script], input=json.dumps(data), capture_output=True, text=True, encoding="utf-8", cwd=cwd, timeout=90,
                          env={**os.environ, "MESH_JS": os.path.join(HERE, "..", "page", "mesh.js")})
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


# ---------- made-up floors ----------
def pt(uid, x, y, z=100):
    return {"uid": uid, "x": x, "y": y, "z": z}


def sample():
    """The floor of backend/tests/etabsModel.test.js: two slabs side by side."""
    floor = {"story_label": "L02", "story_elev_z": 100, "source_filename": "sample.accdb", "source_sha256": "abc",
             "points": [pt("1", 0, 0), pt("2", 120, 0), pt("3", 240, 0), pt("4", 240, 120), pt("5", 120, 120), pt("6", 0, 120)],
             "shells": [{"uid": "S1", "diaphragm": "D1", "vertices": ["1", "2", "5", "6"]}, {"uid": "S2", "diaphragm": None, "vertices": ["2", "3", "4", "5"]}],
             "shell_loads": [{"shell_uid": "S1", "pattern": "LIVE", "direction": "Gravity", "load_ksi": 0.0003}],
             "slab_props": [{"section": "SLAB8", "thickness_in": 8, "material": "C5"}, {"section": "SLAB10", "thickness_in": 10, "material": "C5"}],
             "plan_columns": [{"uid": "C1", "label": "C1", "x": 0, "y": 0, "pt_i_uid": "900", "pt_j_uid": "1"}],
             "plan_segments": [{"uid": "W1", "kind": "WALL", "label": "W1", "x1": 240, "y1": 0, "x2": 240, "y2": 120}], "openings": []}
    run = {"id": 9, "engine_version": "x", "params": {},
           "nodes": [{"local_uid": u, "x": x, "y": y} for u, x, y in [(1, 0, 0), (2, 120, 0), (3, 240, 0), (4, 0, 120), (5, 120, 120), (6, 240, 120)]],
           "elements": [{"local_uid": 1, "nodes": [1, 2, 5, 4], "section": "SLAB8", "parent_uid": "S1"},
                        {"local_uid": 2, "nodes": [2, 5, 6, 3], "section": "SLAB10", "parent_uid": "S2"}]}
    return floor, run


def changed(change):
    floor, run = sample()
    change(floor, run)
    return {"floor": floor, "run": run}


def rect(x1, y1, x2, y2):
    return [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]


def add_node(run, uid, x, y):
    run["nodes"].append({"local_uid": uid, "x": x, "y": y})


def five_and_three(f, r):
    add_node(r, 7, 60, 0)
    r["elements"][0]["nodes"] = [1, 7, 2, 5, 4]                                     # 5 corners
    r["elements"][1]["nodes"] = [2, 3, 6]                                           # 3
    r["elements"].append({"local_uid": 3, "nodes": [2, 6, 5], "section": "SLAB10", "parent_uid": "S2"})


def six(f, r):
    r["elements"] = [{"local_uid": 1, "nodes": [1, 2, 3, 6, 5, 4], "section": "SLAB8", "parent_uid": "S1"}]


def with_(**more):
    return lambda f, r: f.update(more)


MADE = [lambda f, r: None, five_and_three, six,
        lambda f, r: f["plan_columns"].append({"uid": "C9", "label": "C9", "section": "COL", "x": 60, "y": 60}),
        lambda f, r: f["plan_columns"].append({"uid": "C9", "section": "DriftRecorder", "x": 60, "y": 60}),
        lambda f, r: f["plan_segments"][0].update(x1=200, x2=200, y2=80.125),
        lambda f, r: f["points"].__setitem__(0, pt("1", 0, 0, 99)),
        with_(openings=[{"uid": "O1", "vertices": rect(40, 40, 80, 80)}]),
        lambda f, r: (f.update(shells=f["shells"][:1]), r["elements"][1].update(parent_uid="S1")),
        lambda f, r: r["elements"][1].update(parent_uid=None),
        lambda f, r: r["elements"][0].update(nodes=[1, 2, 3, 3]),
        lambda f, r: r["elements"][0].update(nodes=[1, 2, 4, 5]),
        lambda f, r: (add_node(r, 7, 120.005, 0), r["elements"][1].update(nodes=[7, 5, 6, 3])),
        lambda f, r: r["elements"][0].update(section=None),
        lambda f, r: f["shell_loads"][0].update(direction="Global-X"),
        lambda f, r: f["shell_loads"][0].update(direction="global z")]


def grid_on(floor, n=9, m=7):
    """A rough mesh over a fixture floor: what is wrong with it is what the two have to agree about."""
    b = floor["bbox"]
    xs = [b["x_min"] + (b["x_max"] - b["x_min"]) * i / n for i in range(n + 1)]
    ys = [b["y_min"] + (b["y_max"] - b["y_min"]) * j / m for j in range(m + 1)]
    nodes = [{"local_uid": j * (n + 1) + i + 1, "x": x, "y": y} for j, y in enumerate(ys) for i, x in enumerate(xs)]
    els, parents = [], [s["uid"] for s in floor["shells"]]
    for j in range(m):
        for i in range(n):
            a = j * (n + 1) + i + 1
            ring = [a, a + 1, a + n + 2, a + n + 1]
            els.append({"local_uid": len(els) + 1, "nodes": ring[:3] if len(els) % 11 == 3 else ring, "section": "SLAB", "parent_uid": parents[len(els) % len(parents)]})
    floor["openings"] = [{"uid": "O1", "vertices": rect(xs[2], ys[2], xs[4], ys[4])}]
    return {"floor": floor, "run": {"id": 4, "engine_version": "g", "params": {}, "nodes": nodes, "elements": els}, "newer": "later.accdb"}


def fixture_cases():
    out = []
    for f in sorted(glob.glob(os.path.join(REPO, "fixtures", "gravity", "floor_*.json"))):
        with open(f, encoding="utf-8") as h:
            out.append(grid_on(json.load(h)))
    for f in sorted(glob.glob(os.path.join(HERE, "data", "speed_*.json"))):          # engine meshes of fixture floors
        with open(f, encoding="utf-8") as h:
            d = json.load(h)
        out.append({"floor": d["floor"], "run": {"id": 2, "engine_version": "e", "params": {}, **d["run"]}})
    return out


@pytest.fixture(scope="module")
def js(tmp_path_factory):
    if not shutil.which("node"):
        pytest.skip("node is not on this PC")
    d = tmp_path_factory.mktemp("js")
    for name in ("export/etabsModel", "export/meshExport", "parser/buildFloors", "services/openingList"):
        got = subprocess.run(["git", "show", f"{BRANCH}:backend/src/{name}.js"], capture_output=True, cwd=REPO)
        if got.returncode:
            pytest.skip(f"{BRANCH} is not in this clone")
        (d / name).parent.mkdir(exist_ok=True)
        (d / f"{name}.js").write_bytes(got.stdout)
    (d / "package.json").write_text('{"type": "module"}')
    (d / "run.js").write_text("""import { buildEtabsModel, checkEtabsModel } from './export/etabsModel.js'
let s = ''; process.stdin.on('data', d => s += d).on('end', () => console.log(JSON.stringify(JSON.parse(s).map(c =>
  ({ problems: checkEtabsModel(c.floor, c.run, { newerUpload: c.newer || null }), model: buildEtabsModel(c.floor, c.run) })))))
""")
    return lambda cases: node("run.js", d, cases)


def compare(js, cases):
    """Python = JS: the reasons, and the model wherever every element can be written (order too)."""
    built = 0
    for k, (case, want) in enumerate(zip(cases, js(cases))):
        floor, run = case["floor"], case["run"]
        assert em.check_etabs_model(floor, run, case.get("newer")) == want["problems"], k
        got = json.loads(json.dumps(em.build_etabs_model(floor, run)))
        if any("has no area" in p or "bow-tie" in p or "only Gravity" in p for p in want["problems"]):
            continue
        assert got == want["model"], k
        assert [list(a) for a in got["areas"]] == [list(a) for a in want["model"]["areas"]]
        built += 1
    return built


def test_etabs_model_equals_js_on_made_up_floors(js):
    cases = [changed(c) for c in MADE] + [{**changed(MADE[0]), "newer": "later.accdb"}]
    assert compare(js, cases) >= 12
    got = em.build_etabs_model(**{k: v for k, v in changed(five_and_three).items()})
    assert [len(a["nodes"]) for a in got["areas"]] == [5, 3, 3]


def test_etabs_model_equals_js_on_the_fixture_floors(js):
    cases = fixture_cases()
    assert len(cases) >= 14 and compare(js, cases) == len(cases)
    print("PASS FB031")


def test_an_element_that_cannot_be_written_is_left_out():
    floor, run = sample()
    run["elements"][0]["nodes"] = [1, 2, 3, 3]
    got = em.build_etabs_model(floor, run)
    assert [a["id"] for a in got["areas"]] == ["FM9-F2"] and len(got["nodes"]) == 4


def test_the_ring_of_a_drawn_element_is_written():
    floor, run = sample()
    add_node(run, 7, 60, 0)
    run["elements"][0]["ring"] = [1, 7, 2, 5, 4]
    assert len(em.build_etabs_model(floor, run)["areas"][0]["nodes"]) == 5
    rows = ex.build_etabs_tables(floor, run)["tables"]["Floor Object Connectivity"]["rows"]
    assert rows[0][3:] == ["1", "FM9-P7", "2", "5", rows[0][7], 14400, 1]
    assert rows[1] == ["FM9-F1", None, None, "6", None, None, None, None, None, 2]


# ---------- the tables: 3 and 5+ corners ----------
def test_tables_take_any_number_of_corners():
    floor, run = sample()
    five_and_three(floor, run)
    t = ex.build_etabs_tables(floor, run)["tables"]
    rows = t["Floor Object Connectivity"]["rows"]
    assert [r[0] for r in rows] == ["FM9-F1", "FM9-F1", "FM9-F2", "FM9-F3"]
    assert rows[1] == ["FM9-F1", None, None, "6", None, None, None, None, None, 2] and rows[2][6] is None and rows[2][9] == 1
    assert len(t["Area Assignments - Summary"]["rows"]) == 3                # one row per element, however many corners
    run["elements"][0]["nodes"] = [1, 2, 2, 1]
    assert [r[0] for r in ex.build_etabs_tables(floor, run)["tables"]["Floor Object Connectivity"]["rows"]] == ["FM9-F2", "FM9-F3"]
    print("PASS FB030")


def test_the_check_sheet():
    floor, run = sample()
    for lines, rows in (([], [(None, "nothing found", None, None)]),
                        ([{"kind": "rule", "text": "a", "at": None}, {"kind": "node", "text": "b", "at": [1, 2]}], [("rule", "a", None, None), ("node", "b", 1, 2)])):
        wb = load_workbook(io.BytesIO(ex.build_workbook(floor, run, lines)))
        assert wb.sheetnames[-2:] == ["Check", "README"]
        assert [tuple(r) for r in wb["Check"].iter_rows(values_only=True)] == [("kind", "what", "x", "y"), *rows]
        assert [r for r in wb["README"].iter_rows(values_only=True)][-1][:2] == ("Check lines", len(lines))


# ---------- the list of the page and of the server ----------
def unfinished_mesh():
    """5 x 4 cells of 100 in with: a 6-corner element, triangles, 5 elements at a node, a bow-tie, a column inside an element,
    and on two sides a node of a mesh line that stops there (one on a wall, one not)."""
    n = 5
    at = lambda i, j: j * (n + 1) + i + 1
    nodes = {at(i, j): (100 * i, 100 * j) for j in range(5) for i in range(n + 1)}
    els = {(i, j): [at(i, j), at(i + 1, j), at(i + 1, j + 1), at(i, j + 1)] for j in range(4) for i in range(n)}
    els[0, 0] = [at(0, 0), at(1, 0), at(2, 0), at(2, 1), at(1, 1), at(0, 1)]
    del els[1, 0]
    a, b, c, d = els.pop((2, 2))                       # split from node a: a then has 5 elements
    els["t1"], els["t2"] = [a, b, c], [a, c, d]
    a, b, c, d = els[4, 3]
    els[4, 3] = [a, b, d, c]                           # bow-tie
    for uid, x, y, (i, j) in ((100, 350, 100, (3, 1)), (101, 350, 200, (3, 1))):   # one on a wall, one not
        nodes[uid] = (x, y)
    els[3, 0] = [at(3, 0), at(4, 0), at(4, 1), 100, at(3, 1)]                       # already in one of the two neighbours
    cols = [{"uid": "c1", "x": 30, "y": 340}, {"uid": "c2", "x": 0, "y": 200}]
    walls = [{"uid": "w1", "kind": "WALL", "x1": 300, "y1": 100, "x2": 400, "y2": 100}]
    run = {"id": 1, "nodes": [{"local_uid": u, "x": x, "y": y} for u, (x, y) in nodes.items() if u != 101],
           "elements": [{"local_uid": k + 1, "nodes": r, "parent_uid": "S1", "section": "S"} for k, r in enumerate(els.values())]}
    return run, {"plan_columns": cols, "plan_segments": walls}


def test_page_and_server_give_the_same_unfinished_list(tmp_path):
    if not shutil.which("node"):
        pytest.skip("node is not on this PC")
    run, floor = unfinished_mesh()
    (tmp_path / "list.js").write_text("""const M = require(process.env.MESH_JS); let s = '';
process.stdin.on('data', d => s += d).on('end', () => { const {run, floor} = JSON.parse(s);
  const doc = new M.Doc({columns:floor.plan_columns, walls:floor.plan_segments, tol:12, mat:p => p}, {ver:1}); doc.keep(1, M.Mesh.ofRun(doc.floor, run));
  console.log(JSON.stringify({list:doc.unfinished(), rings:[...doc.mesh.F.values()].map(f => [f.id, f.r])})); });
""")
    page = node("list.js", tmp_path, {"run": run, "floor": floor})
    mesh = rings.of_run(run)
    assert {k: f["r"] for k, f in mesh["faces"].items()} == dict(page["rings"])
    got = rings.unfinished(mesh, floor, floor["plan_columns"])
    key = lambda u: (u["key"], u["what"], u["red"], round(u["p"][0], 6), round(u["p"][1], 6))
    assert sorted(map(key, got)) == sorted(map(key, page["list"]))
    whats = {u["what"] for u in got}
    assert {"folded element", "element with 3 nodes", "element with 6 nodes", "5 elements at one node", "column with no element corner on it"} <= whats, whats


# ---------- the check ----------
def test_check_lines_one_per_place(tmp_path):
    p, fid, rid = project_with_mesh(tmp_path, cols=[(125, 125)])
    assert [(l["kind"], l["at"]) for l in check_export.check(p, rid)] == [("column", [125, 125])]     # said once, not twice
    run = p.run(rid, fid)
    # an element with no area
    run["metrics"] = {"broken_rules": ["2 column(s) without node"]}
    run.pop("id"); run["ringed"] = True; run["elements"][0]["nodes"] = [1, 2, 3, 3]
    lines = check_export.check(p, p.add_run(fid, run))
    assert [(l["kind"], l["red"]) for l in lines if "F1 " in l["text"]] == [("no area", True)]
    assert any(l["kind"] == "rule" and l["at"] is None for l in lines)
    assert len({(l["text"], str(l["at"])) for l in lines}) == len(lines)


def test_a_hole_in_the_mesh_has_its_place_beside_triangles(tmp_path):
    p, fid, rid = project_with_mesh(tmp_path)
    run = p.run(rid, fid)
    run.pop("id")
    xy = {n["local_uid"]: (n["x"], n["y"]) for n in run["nodes"]}
    gone, cut = run["elements"].pop(), run["elements"].pop(0)
    a, b, c, d = cut["nodes"]
    run["elements"] += [{**cut, "nodes": [a, b, c]}, {**cut, "local_uid": 99, "nodes": [a, c, d]}]
    used = {u for e in run["elements"] for u in e["nodes"]}
    run["nodes"] = [n for n in run["nodes"] if n["local_uid"] in used]
    m = rings.measure(rings.of_run({**run, "id": 0}), p.floor(fid), run["params"])["metrics"]
    size = abs(rings.area([xy[u] for u in gone["nodes"]]))
    whole = size + sum(abs(rings.area([xy[u] for u in e["nodes"]])) for e in run["elements"])
    assert abs(m["area_error"] + size / whole) < 1e-3 and abs(m["outline_gap_pct"] - 100 * size / whole) < 0.5       # only the hole, not the triangles
    run["metrics"] = m
    run["ringed"] = True
    holes = [l for l in check_export.check(p, p.add_run(fid, run)) if l["text"].startswith("slab not meshed")]
    x, y = zip(*(xy[u] for u in gone["nodes"]))
    assert len(holes) == 1 and min(x) < holes[0]["at"][0] < max(x) and min(y) < holes[0]["at"][1] < max(y)
    print("PASS FB035")


def test_nothing_found_and_a_newer_upload(tmp_path):
    p, fid, rid = project_with_mesh(tmp_path)
    assert check_export.check(p, rid) == []
    p.add_floor({**p.floor(fid), "source_sha256": "y", "source_filename": "later.accdb"})
    assert ["older version" in l["text"] for l in check_export.check(p, rid)] == [True]


# ---------- in the browser ----------
def test_export_page_lists_marks_and_writes(drawing, tmp_path):
    d, page = drawing, drawing.page
    d.key("l")
    d.click(0, 0)
    d.click(250, 250)                                   # across one element: two triangles
    d.key("Escape")
    d.key("Control+Shift+e")
    page.wait_for_selector("#mtChecks li")
    lines = page.locator("#mtChecks li")
    texts = [lines.nth(i).inner_text().split(". ", 1)[1] for i in range(lines.count())]
    assert sum("3 nodes" in t for t in texts) == 2 and f"{len(texts)} lines" in page.inner_text("#mtChecks")
    assert not any("not meshed" in t or "area off" in t for t in texts)          # the triangles are not a hole
    assert "Not tried in ETABS yet." in page.inner_text("#mtPage") and page.is_enabled("#mtExpGo") and page.is_enabled("#mtModGo")

    xlsx, model = str(tmp_path / "out" / "a.xlsx"), str(tmp_path / "out" / "a.json")
    for box, path in (("mtExp", xlsx), ("mtMod", model)):
        page.fill(f"#{box}Path", path)
        page.click(f"#{box}Go")
        page.wait_for_function(f"document.getElementById('{box}Out').textContent.startsWith('Written')")
    sheet = [tuple(r) for r in load_workbook(xlsx)["Check"].iter_rows(values_only=True)][1:]
    assert [r[1] for r in sheet] == texts
    assert all(r[2] is not None for r in sheet if r[0] != "rule")
    places = sum(r[2] is not None for r in sheet)
    with open(model, encoding="utf-8") as f:
        got = json.load(f)
    assert len(got["areas"]) == 13 and sorted(len(a["nodes"]) for a in got["areas"])[:3] == [3, 3, 4]

    before = page.evaluate("cad.st.w ?? cad.st.scale ?? null")
    lines.nth(0).click()
    page.wait_for_function("MT.tab === 'draw' && !MT.page")
    assert page.locator("#gUn .ck").count() == places and page.locator("#gUn .ck.on").count() == 1
    at = page.evaluate("[+document.querySelector('#gUn .ck.on').getAttribute('cx'), +document.querySelector('#gUn .ck.on').getAttribute('cy')]")
    assert at == pytest.approx([sheet[0][2], -sheet[0][3]])
    assert page.evaluate("[cad.st.cx, -cad.st.cy]") == pytest.approx([sheet[0][2], sheet[0][3]])
    assert page.evaluate("cad.st.w ?? cad.st.scale ?? null") == before
    d.key("Escape")
    assert page.locator("#gUn .ck").count() == 0
    d.key("Control+Shift+e")                             # checked again; the next edit takes the marks away
    page.wait_for_selector("#mtChecks li")
    page.locator("#mtChecks li").nth(0).click()
    assert page.locator("#gUn .ck").count() == places
    d.key("Control+z")
    page.wait_for_function("!document.querySelector('#gUn .ck')")
    print("PASS FB029")
