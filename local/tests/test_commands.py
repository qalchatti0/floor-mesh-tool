"""Draw Line, Delete, Unfinished places, typed lengths, Even Out, Copy To Floors and Optimize in a real browser (Plan L53, blocks 4 and 5)."""
import copy
import json

import grid
import pytest

import engine_bridge as eng
import optimize
import service
from test_draw import Drawing, drawing  # noqa: F401  (the fixture)

GOOD = {"columns_on_node": 1, "columns_total": 1, "segments_fully_on_edges": 1, "segments_total": 1, "bad_elements": 0, "area_error": 0, "min_angle_deg": 90, "max_angle_deg": 90,
        "close_node_pairs": 0, "zero_length_edges": 0, "broken_rules": []}


def panel(d):
    return d.page.inner_text("#mtSide")


def prompt(d):
    return d.page.inner_text("#mtPrompt")


def move(d, x, y):
    d.page.mouse.move(*d.at(x, y))
    d.page.wait_for_timeout(50)


def worst(d):
    """how far the worst corner of the mesh is from square, in degrees"""
    return d.page.evaluate("Math.max(...[...MT.doc.mesh.F.values()].flatMap(f => { const r = MT.doc.mesh.ring(f), n = r.length; return r.map((p, i) => Math.abs(90 - MeshDoc.G.bend(r[(i + n - 1) % n], p, r[(i + 1) % n]))); }))")


def overlay(d, css):
    return d.page.evaluate("c => [...document.querySelectorAll('#gOver .' + c)].length", css)


# ---------- Draw Line ----------
def test_draw_line_two_clicks(drawing):
    d, start = drawing, drawing.flat()
    d.key("l")
    move(d, 252, 3)
    assert overlay(d, "sn") == 1                           # the snap marker, before the first click
    d.click(125, 0)                                        # the middle of a side
    move(d, 125, 750)
    assert overlay(d, "dl") == 1 and "750 in" in d.page.inner_text("#mtTyped")
    d.click(125, 750)
    assert d.n() == 15 and {(125, 0), (125, 250), (125, 500), (125, 750)} <= d.nodes()
    d.said("Draw line: 12 -> 15 elements")
    d.undo_gives(start)
    d.click(250, 250)
    d.key("Escape")                                        # drops the first click, the command stays
    assert "click the start" in prompt(d) and d.flat() == start
    d.click(20, 100)
    d.click(200, 120)                                      # inside one element: no line, and it says so
    d.said("No line")
    assert d.flat() == start


def test_draw_line_counts_from_the_first_to_the_last_mesh_line(drawing):
    d = drawing
    d.key("l")
    d.key("F3")
    d.click(100, 300)
    d.click(700, 300)
    assert {(250, 300), (500, 300)} <= {(x, round(y / 5) * 5) for x, y in d.nodes()} and d.n() == 13        # only the element it crosses from side to side
    assert not any(x in (0, 750) and abs(y - 300) < 5 for x, y in d.nodes())


def test_draw_line_ortho_and_typed_length(drawing):
    d, start = drawing, drawing.flat()
    d.key("l")
    d.key("F8")
    d.click(0, 125)
    move(d, 400, 135)
    for k in "500":
        d.key(k)
    assert d.page.inner_text("#mtTyped") == "500"
    d.key("Enter")
    assert d.n() == 14 and {(0, 125), (250, 125), (500, 125)} <= d.nodes() and (750, 125) not in d.nodes()
    d.undo_gives(start)
    d.click(0, 125)
    move(d, 400, 125)
    for k in ("2", "0", "'", "1", "0", '"'):
        d.key(k)
    d.key("Enter")                                         # 20'10" = 250 in
    assert d.n() == 13 and (250, 125) in d.nodes()
    d.undo_gives(start)
    d.click(0, 125)
    d.key("9")
    d.key("Escape")                                        # takes the number away, not the first click
    assert "click the end" in prompt(d)


def test_typed_distance_while_moving(drawing):
    d, start = drawing, drawing.flat()
    d.key("m")
    d.drag((375, 500), (375, 520), up=False)
    for k in "36":
        d.key(k)
    d.key("Enter")
    d.page.mouse.up()
    assert (250, 536) in d.nodes() and (500, 500) in d.nodes()
    d.undo_gives(start)
    d.drag((250, 250), (270, 260), up=False)
    for k in "24,-12":
        d.key(k)
    d.key("Enter")
    d.page.mouse.up()
    assert (274, 238) in d.nodes()
    d.undo_gives(start)


# ---------- Delete ----------
def test_delete_columns_walls_and_elements(drawing):
    d, start = drawing, drawing.flat()
    d.key("d")
    d.click(500, 500)
    assert "1 picked" in prompt(d)
    d.key("Enter")
    d.said("Delete: 1 column")
    assert d.flat() == start and d.page.evaluate("MT.doc.out.col") == ["c0"]
    assert d.page.evaluate("document.querySelectorAll('#gModel .col.no').length") == 1
    d.click(500, 500)
    d.said("Deleted already")
    d.key("Control+z")
    assert d.page.evaluate("MT.doc.out.col.length") == 0 and d.page.evaluate("document.querySelectorAll('#gModel .col.no').length") == 0
    d.page.select_option("#mtDelKind", "wall")
    d.click(625, 250)
    d.key("Enter")
    assert d.page.evaluate("MT.doc.out.wall.length") == 1
    d.key("Control+z")
    d.page.select_option("#mtDelKind", "slab")
    assert "Stays an opening" in panel(d) and d.page.is_checked("#mtDelKeep")
    d.drag((-20, -20), (260, 260))                         # left to right: what lies in the box
    assert "1 picked" in prompt(d)
    d.click(125, 125, button="right")
    assert "0 picked" in prompt(d)
    d.drag((300, 300), (200, 200))                         # right to left: what it touches
    assert "4 picked" in prompt(d)
    d.key("Escape")
    d.click(125, 125)
    d.key("Enter")
    assert d.n() == 11 and len(d.page.evaluate("MT.doc.holes")) == 1
    d.undo_gives(start)
    assert d.page.evaluate("MT.doc.holes.length") == 0
    d.page.uncheck("#mtDelKeep")
    d.click(125, 125)
    d.key("Enter")
    assert d.n() == 11 and d.page.evaluate("MT.doc.holes.length") == 0
    d.key("Control+z")
    d.drag((-20, -20), (1020, 770))
    d.key("Enter")
    d.said("that is the whole mesh")
    assert d.flat() == start


def test_what_is_deleted_goes_to_the_next_auto_mesh(drawing, monkeypatch):
    d, got = drawing, []

    def mesh(job, floor, params, auto):
        got.append((floor, params))
        return {"status": "CANCELLED"}
    monkeypatch.setattr(eng, "mesh", mesh)
    d.key("d")
    d.click(500, 500)
    d.key("Enter")
    d.page.select_option("#mtDelKind", "slab")
    d.click(125, 125)
    d.key("Enter")
    d.key("Alt+a")
    d.page.evaluate("Object.keys(MT.open).forEach(k => MT.open[k] = true); ['openings', 'cols'].forEach(k => MT.open[k] = true); panel()")
    assert "Deleted By You (1)" in panel(d) and "Deleted by you: 1 column" in panel(d)
    d.key("r")
    for _ in range(80):
        if got:
            break
        d.page.wait_for_timeout(100)
    floor, params = got[-1]
    left = {str(c["uid"]) for c in floor["plan_columns"]} - {str(u) for u in params.get("exclude_column_uids") or []}
    assert not left
    assert any(abs(sum(p[0] for p in o["vertices"]) / 4 - 125) < 1 for o in floor.get("openings") or [])


def test_delete_a_slab_part_before_meshing(drawing):
    d = drawing
    d.key("Alt+a")
    d.page.evaluate("undoMeshForTest = async () => { MT.doc.swap('none', null, false); shown(); render(); }; undoMeshForTest()")
    d.page.wait_for_timeout(80)
    d.key("d")
    assert "Slab Parts" in d.page.inner_text("#mtDelKind") and d.page.is_visible("#mtApply")
    d.page.select_option("#mtDelKind", "slab")
    d.click(400, 400)
    d.key("Enter")
    d.said("Delete: 1 slab part")
    assert d.page.evaluate("MT.doc.out.slab") == ["S1"]
    d.key("Control+z")
    assert d.page.evaluate("MT.doc.out.slab.length") == 0


# ---------- Unfinished ----------
def test_unfinished_list_rings_and_next(drawing):
    d = drawing
    assert d.page.evaluate("document.querySelectorAll('#gUn .un').length") == 0
    d.key("n")
    d.said("No unfinished places")
    d.key("x")
    d.click(375, 260)                                      # the neighbour below now has 5 nodes
    rings = d.page.evaluate("document.querySelectorAll('#gUn .un').length")
    assert rings >= 1
    s = d.page.evaluate("cad.st.s")
    d.key("n")
    d.said(f"Unfinished 1 of {rings}: element with 5 nodes")
    c = d.page.evaluate("[cad.st.s, cad.st.cx, -cad.st.cy]")
    assert c[0] == s and [round(v) for v in c[1:]] == [round(v) for v in d.page.evaluate("MT.doc.unfinished()[0].p")]
    d.key("u")
    assert d.page.evaluate("document.querySelectorAll('#gUn .un').length") == 0
    d.key("u")
    assert d.page.evaluate("document.querySelectorAll('#gUn .un').length") == rings
    d.page.evaluate("MT.open.un = true; panel(); cad.fit()")
    d.page.click("li[data-un='0']")
    assert d.page.evaluate("cad.st.cx") == c[1]


# ---------- Even Out ----------
def test_even_out_shows_first_then_does_it(drawing):
    d = drawing
    d.key("m")
    d.key("F3")
    d.drag((250, 250), (330, 310))
    bent, was = d.flat(), worst(d)
    d.key("o")
    d.drag((-20, -20), (1020, 770))
    d.page.wait_for_function("EO.mv", timeout=8000)
    d.page.wait_for_timeout(60)
    assert overlay(d, "gh") == 1 and d.flat() == bent and "will move" in prompt(d)
    d.key("Escape")
    assert overlay(d, "gh") == 0 and d.flat() == bent
    d.drag((-20, -20), (1020, 770))
    d.page.wait_for_function("EO.mv", timeout=8000)
    d.key("Enter")
    d.said("Even out")
    q = d.nodes()
    assert (500, 500) in q and {(500, 250), (750, 250)} <= q and not any(abs(x - 330) < 2 and abs(y - 310) < 2 for x, y in q)
    assert worst(d) < was / 2
    d.undo_gives(bent)


# ---------- Copy To Floors ----------
def test_copy_to_like_floors(drawing):
    d = drawing
    from project import Project
    p = Project.open(d.page.evaluate('MT.project.folder'))
    f = {k: v for k, v in p.floor(p.floor_ids()[0]).items() if k != "id"}
    other = copy.deepcopy(f)
    other["story_label"] = "L3"
    other["points"] += [{"uid": "q1", "x": 400, "y": 0, "z": 0}, {"uid": "q2", "x": 400, "y": 750, "z": 0}]            # another thickness on part of the floor
    other["shells"] = [{**other["shells"][0], "vertices": ["p0", "q1", "q2", "p3"]}, {**other["shells"][0], "uid": "S2", "section": "SLAB12", "vertices": ["q1", "p1", "p2", "q2"]}]
    same = {**copy.deepcopy(f), "story_label": "L2"}
    service.add_floors(p, [same, other])
    d.open()
    first = d.page.evaluate("MT.view.floor.story_label")
    d.key("x")
    d.click(375, 260)
    d.key("d")
    d.click(500, 500)
    d.key("Enter")
    d.key("c")
    d.page.wait_for_function("CP.L", timeout=8000)
    t = panel(d)
    assert "Not the same" in t and "Also delete the same columns and walls there (1)" in t and not d.page.is_checked("#mtCpAlso")
    assert d.page.evaluate("CP.L.map(f => [f.story_label, f.same])") == [["L2", True], ["L3", False]] and d.page.is_disabled("[data-cpf]:not([checked])")
    assert "1 floor" in prompt(d)
    d.key("Enter")
    d.said(f"Copied {first} to L2")
    d.page.wait_for_function("CMD.cur && CMD.cur.id === 'copy'")          # stays on until Esc
    assert d.page.evaluate("CP.on.size") == 0
    d.page.select_option("#mtFloor", label="L2")
    d.page.wait_for_function("MT.view.floor.story_label === 'L2' && MT.doc.mesh")
    assert d.n() == 13 and (375, 250) in d.nodes() and d.page.evaluate("MT.doc.out.col.length") == 0
    d.key("Control+z")
    assert d.page.evaluate("MT.doc.mesh") is None          # that floor had no mesh before
    print("PASS FB034")


# ---------- Optimize ----------
def test_optimize(drawing, monkeypatch):
    d, start = drawing, drawing.flat()

    def mesh(job, floor, params, auto):
        n = 5 if params.get("edge_tol") == 60 or 60 in params.values() else 8
        q = grid.grid([1000 * i / n for i in range(n + 1)], [250 * i for i in range(4)])
        return {"status": "SUCCEEDED", "engine_version": "t", "params": params, "nodes": [{"local_uid": u, "x": x, "y": y} for u, (x, y) in q.xy.items()],
                "elements": [{"local_uid": i + 1, "nodes": r, "parent_uid": "S1", "section": "SLAB"} for i, r in enumerate(q.quads)],
                "metrics": {**GOOD, "element_count": len(q.quads), "split_bays": n - 5}, "validation_warnings": []}
    monkeypatch.setattr(eng, "mesh", mesh)
    asked, real = [], optimize.start
    monkeypatch.setattr(optimize, "start", lambda p, f, change, request=None: asked.append(request) or real(p, f, change, request))
    d.key("Alt+a")
    d.page.evaluate("MT.open.opt = true; panel()")
    assert "drawn edits are not in these tries" in panel(d)
    d.page.click("[data-act=tryStart]")
    d.page.wait_for_function("OPT.job && OPT.job.state === 'DONE'", timeout=15000)
    d.page.wait_for_timeout(100)
    assert asked == [d.page.evaluate("inputs()")] and set(asked[0]) == {"column_source", "openings", "opening_list_id"}      # the tries stand on the ticked openings, as a run does
    assert d.flat() == start and d.page.locator("tr[data-tryrow]").count() >= 2 and "Recommended" in panel(d)
    d.page.locator("tr[data-tryrow]").nth(1).click()
    d.page.wait_for_function("OPT.i === 1")
    d.page.wait_for_timeout(60)
    seen = d.flat()
    assert seen != start and "not taken yet" in panel(d) and "Try 2" in d.page.inner_text("#mtName")
    d.key("Alt+d")                                         # back to drawing: the own mesh is there again
    assert d.flat() == start
    d.key("Alt+a")
    d.page.locator("tr[data-tryrow]").nth(1).click()
    d.page.wait_for_function("OPT.i === 1")
    d.page.click("[data-act=tryUse]")
    d.said("from Optimize")
    assert json.loads(d.flat())[1] == json.loads(seen)[1]
    d.key("Control+z")
    d.key("Control+z")
    assert d.flat() == start


def test_a_try_cuts_the_ticked_openings(monkeypatch):
    seen = {}
    monkeypatch.setattr(service, "prepare", lambda p, f, req: seen.update(req) or (_ for _ in ()).throw(optimize.Refused("stop here")))
    monkeypatch.setattr(service, "settings", lambda p: {"slab_edge_tol": 12, "opening_snap": 0})
    with pytest.raises(optimize.Refused, match="stop here"):
        optimize.start(None, 1, {"slab_edge_tol": [60]}, {"openings": ["O1"], "opening_list_id": 3, "column_source": "P3D", "line_edits": [1]})
    assert seen == {"openings": ["O1"], "opening_list_id": 3, "column_source": "P3D"}


# ---------- the pointer off the plan ----------
def test_picks_stay_with_the_pointer_off_the_plan(drawing):
    d = drawing
    d.key("d")
    d.click(500, 500)
    d.page.wait_for_timeout(50)
    b = d.page.locator("#mtSide").bounding_box()
    for i in range(4):
        d.page.mouse.move(b["x"] + 40 + 20 * i, b["y"] + 60 + 30 * i)
    d.page.wait_for_timeout(50)
    assert d.page.evaluate("DL.s.size") == 1 and d.page.evaluate("$('gOver').innerHTML.length") > 0
