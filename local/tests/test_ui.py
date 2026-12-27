"""The page in a real browser: every command of part 1, from the files to the Excel export. Small synthetic building."""
import os
import shutil
import threading

import pytest

import accdb
import synthetic

HERE = os.path.dirname(os.path.abspath(__file__))
pw = pytest.importorskip("playwright.sync_api")


# the newest line of the command line's log, or its prompt line
SAID = "t => ((document.querySelector('#mtLog').lastElementChild || {}).textContent + '|' + document.getElementById('mtPrompt').textContent).includes(t)"


@pytest.fixture()
def served(tmp_path, monkeypatch):
    import mt_server
    if not os.path.isdir(mt_server.KIT):
        pytest.skip("the shared kit (_ToolKit) is not beside the repository")
    monkeypatch.setattr(mt_server, "PROJECTS", str(tmp_path / "Projects"))
    monkeypatch.setenv("WDT_NO_EXPLORER", "1")          # no Windows dialog may ever open
    monkeypatch.setenv("WDT_PICK", "")
    server = mt_server.make_server(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    data = tmp_path / "files"
    data.mkdir()
    (data / "demo.$et").write_text(synthetic.etabs_text(), encoding="utf-8")
    real = os.path.join(HERE, "data", "demo.accdb")     # not committed: model files stay out of the repository
    if os.path.isfile(real):
        shutil.copy(real, data / "demo.accdb")
    else:
        (data / "demo.accdb").write_bytes(b"stand-in")
        monkeypatch.setattr(accdb, "read_access_tables", lambda raw: synthetic.tables())
    yield f"http://127.0.0.1:{server.server_address[1]}/", data, tmp_path
    server.shutdown()


def browser_of(p):
    for how in ({}, {"executable_path": "/opt/pw-browsers/chromium"}, {"channel": "chrome"}):
        try:
            return p.chromium.launch(**how)
        except Exception:
            continue
    pytest.skip("no browser for Playwright")


def test_every_command(served):
    url, data, tmp = served
    shots = os.environ.get("MT_SHOTS")
    with pw.sync_playwright() as p:
        b = browser_of(p)
        page = b.new_page(viewport={"width": 1500, "height": 850})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: m.type == "error" and "409" not in m.text and "404" not in m.text and errors.append(m.text))
        page.goto(url)
        page.wait_for_selector("body[data-ready]")

        def shot(name):
            if shots:
                page.screenshot(path=os.path.join(shots, name + ".png"))

        def msg(text, timeout=30000):
            page.wait_for_function(SAID, arg=text, timeout=timeout)

        # New Project (F4), Import the three files
        page.keyboard.press("F4")
        page.wait_for_function("MT.project && MT.project.name === 'Untitled'")
        page.keyboard.press("Control+Shift+I")
        for box, name, done in (("mtImpModel", "demo.accdb", "L02:"), ("mtImpP3d", "demo.accdb", "P3D columns"), ("mtImpText", "demo.$et", "opening(s)")):
            page.fill("#" + box, str(data / name))
            page.click(f"#{box}Go")
            page.wait_for_function("t => document.getElementById('mtImported').textContent.includes(t)", arg=done)
        shot("import")
        page.keyboard.press("Escape")
        os.environ["WDT_PICK"] = str(tmp / "proj_FloorMesh.json")     # the first Save asks for the file; restored by monkeypatch
        page.keyboard.press("Control+s")
        page.wait_for_function("MT.project.name === 'proj' && document.getElementById('mtStat').textContent === 'Saved'")

        # settings: fixed density; tick one opening; a slab type that is not meshed
        page.click("[data-act=expand]")
        page.click("#mtS_auto_tune")
        page.wait_for_function("MT.project.settings.auto_tune === false")
        page.check("input[data-opt=O1]")
        assert not page.is_checked("input[data-slab=DummySlab]")      # a dummy slab is not meshed unless ticked in
        assert "does not take the slab edge tolerance yet" not in page.inner_text("#mtSide")      # the engine knows Params.edge_tol since 9e19058

        # Run: the recorder and the dummy column are listed first, pre-ticked; nothing runs without the answer
        page.keyboard.press("r")
        msg("2 column(s) look like recorders or dummies: remove them?")      # one line in the command line, no box
        assert page.evaluate("MT.run") is None
        shot("suspects")
        page.keyboard.press("y")
        msg("finished in", 120000)
        page.wait_for_function("MT.run && MT.run.status === 'SUCCEEDED'")
        first = page.evaluate("MT.run.id")
        assert page.evaluate("MT.run.params.exclude_column_uids.length") == 2
        assert page.evaluate("MT.run.params.openings.uids") == ["O1"]
        assert page.evaluate("MT.run.params.exclude_sections") == ["DummySlab"]
        assert "every mesh rule passes" in page.inner_text("#mtHead")
        assert page.locator("#mtSvg path.mesh").count() == 1
        shot("run")

        # line edit: the next run carries it
        page.click("[data-line='X:ADD']")
        box = page.locator("#mtView").bounding_box()
        page.mouse.click(box["x"] + box["width"] * 0.62, box["y"] + box["height"] * 0.7)
        page.wait_for_function("MT.pending.length === 1")
        page.keyboard.press("Escape")
        page.keyboard.press("r")
        page.wait_for_function("id => MT.run && MT.run.id !== id", arg=first, timeout=120000)
        second = page.evaluate("MT.run.id")
        assert page.evaluate("MT.run.line_edits.length") == 1 and page.evaluate("MT.run.parent_run_id") == first
        assert page.evaluate("MT.view.runs.length") == 2

        # compare two runs
        page.check(f"input[data-cmp='{first}']")
        page.check(f"input[data-cmp='{second}']")
        page.wait_for_function("MT.compare !== null")
        assert "Elements" in page.inner_text("[data-sec=compare]")

        # an older run is picked from Meshes Of This Floor
        page.click(f"tr[data-run='{first}'] td:nth-child(2)")
        page.wait_for_function("id => MT.run && MT.run.id === id", arg=first)

        # export
        page.keyboard.press("Control+Shift+E")
        page.click("#mtExpGo")
        page.wait_for_function("document.getElementById('mtExpOut').textContent.startsWith('Written')")
        assert list((tmp / "exports").glob("mesh_L02_run*.xlsx"))
        page.keyboard.press("Escape")

        # copy the mesh to the other level
        page.select_option("#mtFloor", label="L03")
        page.wait_for_function("MT.view.floor.story_label === 'L03'")
        page.click("[data-act=layout]")
        page.wait_for_function("MT.layout !== null")
        assert "Same layout as L02" in page.inner_text("[data-sec=copy]")
        page.click("[data-act=copy]")
        msg("Mesh copied", 60000)
        assert page.evaluate("MT.run.params.mapping.source_run_id") in (first, second)
        shot("copied")

        # cancel: nothing is stored
        before = page.evaluate("MT.view.runs.length")
        page.click("#mtS_auto_tune")
        page.wait_for_function("MT.project.settings.auto_tune === true")
        page.keyboard.press("r")
        page.wait_for_selector("#mtCancel")
        page.click("#mtCancel")
        msg("cancelled")
        page.wait_for_timeout(500)
        assert page.evaluate("async () => (await api('floor/view', {floor_id: MT.floorId})).runs.length") == before

        # delete a run (asks first)
        page.click("[data-del]")
        msg("Delete run #")
        page.keyboard.press("y")
        page.wait_for_function("n => MT.view.runs.length === n", arg=before - 1)

        # Import and Export are tabs with an x; Esc and the x close them
        for key, name in (("Control+Shift+I", "Import"), ("Control+Shift+E", "Export")):
            page.keyboard.press(key)
            page.wait_for_function("t => document.getElementById('mtPage').textContent.includes(t)", arg=name)
            shot("page_" + name)
            page.keyboard.press("Escape")
            assert page.is_hidden("#mtPage")
        page.click("#tab-export .x")
        assert page.locator("#tab-export").count() == 0 and page.locator("#tab-import").count() == 1

        # a reload comes back to the same project
        page.reload()
        page.wait_for_selector("body[data-ready]")
        page.wait_for_function("MT.project && MT.project.name === 'proj' && MT.view")
        assert errors == []
        b.close()


def test_edit_commands_on_the_page(served):
    url, data, tmp = served
    shots = os.environ.get("MT_SHOTS")
    from test_edit_service import project_with_mesh
    p_, fid, rid = project_with_mesh(tmp)
    with pw.sync_playwright() as p:
        b = browser_of(p)
        page = b.new_page(viewport={"width": 1500, "height": 850})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url)
        page.wait_for_selector("body[data-ready]")
        os.environ["WDT_PICK"] = p_.folder
        page.keyboard.press("Control+O")
        page.wait_for_function("MT.run && MT.run.elements.length === 12")

        def msg(text):
            page.wait_for_function(SAID, arg=text, timeout=30000)

        def click(x, y):                       # a point of the plan, in inches
            at = page.evaluate("([x, y]) => { const s = document.getElementById('mtSvg'), p = s.createSVGPoint(); p.x = x; p.y = -y;"
                               " const q = p.matrixTransform(s.getScreenCTM()); return [q.x, q.y]; }", [x, y])
            page.mouse.click(*at)

        page.keyboard.press("x")
        msg("Split: click an element")
        click(375, 260)
        msg("Split: elements 12 → 15")
        page.keyboard.press("Control+z")
        msg("Undone")
        assert page.evaluate("MT.run.elements.length") == 12
        page.keyboard.press("Control+y")
        msg("Redone")
        page.keyboard.press("Escape")
        page.keyboard.press("j")
        click(125, 125)
        click(125, 375)
        msg("2 picked")
        page.keyboard.press("Enter")
        msg("Merge: elements 15")
        page.keyboard.press("Escape")
        page.keyboard.press("a")
        page.select_option("#mtOpt_target", "value")
        page.fill("#mtOpt_value", "520")
        page.press("#mtOpt_value", "Enter")
        page.fill("#mtOpt_tol", "25")
        page.press("#mtOpt_tol", "Enter")
        click(0, 500)
        page.click("#mtApply")
        msg("would move")
        if shots:
            page.screenshot(path=os.path.join(shots, "align.png"))
        page.keyboard.press("q")
        msg("click a node")
        page.keyboard.press("Escape")
        assert errors == []
        b.close()
