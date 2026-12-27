"""The page layout (Plan L53, section 5): bars, tabs, plan, command line, panel, keys, and the kit conformance checks."""
import os
import shutil
import subprocess
import threading

import pytest

from test_edit_service import project_with_mesh

HERE = os.path.dirname(os.path.abspath(__file__))
pw = pytest.importorskip("playwright.sync_api")


@pytest.fixture()
def served(tmp_path, monkeypatch):
    """A server with a meshed project; no Windows dialog ever opens: /api/pick answers WDT_PICK."""
    import mt_server
    if not os.path.isdir(mt_server.KIT):
        pytest.skip("the shared kit (_ToolKit) is not beside the repository")
    monkeypatch.setattr(mt_server, "PROJECTS", str(tmp_path / "Projects"))
    monkeypatch.setenv("MT_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("WDT_NO_EXPLORER", "1")
    p, fid, rid = project_with_mesh(tmp_path)
    monkeypatch.setenv("WDT_PICK", p.folder)
    server = mt_server.make_server(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/", p, mt_server.KIT
    server.shutdown()


def browser_of(p):
    for how in ({}, {"channel": "chrome"}):
        try:
            return p.chromium.launch(**how)
        except Exception:
            continue
    pytest.skip("no browser for Playwright")


def test_kit_conformance(served):
    url, _, kit = served
    modules = os.environ.get("MT_NODE_PATH") or os.path.join(kit, "..", "FlexuralZoneDetailingTool", "node_modules")
    if not shutil.which("node") or not os.path.isdir(modules):
        pytest.skip("node or the Node playwright package is not there (MT_NODE_PATH)")
    r = subprocess.run(["node", os.path.join(HERE, "layout_conformance.js"), url, kit], env={**os.environ, "NODE_PATH": os.path.abspath(modules)},
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
    lines = r.stdout.splitlines()
    print("\n".join(lines))
    assert "DONE" in lines, r.stdout[-3000:] + r.stderr[-3000:]
    # R49 (a Panes group in the File / Edit menus) does not apply: this tool has one drawing and no panes
    failed = [x for x in lines if x.startswith("FAIL") and not x.startswith("FAIL R49")]
    assert failed == []
    for rule in ("R56", "R57", "R62", "R63", "R65"):
        assert any(x.startswith(f"PASS {rule}") for x in lines), rule


class Page:
    def __init__(self, browser, url):
        self.page = browser.new_page(viewport={"width": 1280, "height": 800})
        self.errors = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.goto(url)
        self.page.wait_for_selector("body[data-ready]")
        self.press("Control+o")
        self.page.wait_for_function("MT.run && MT.run.status === 'SUCCEEDED'")

    def press(self, key):
        self.page.keyboard.press(key)

    def said(self, text):
        self.page.wait_for_function("t => (document.getElementById('mtLog').textContent + '|' + document.getElementById('mtPrompt').textContent).includes(t)",
                                    arg=text, timeout=15000)

    def plan_at(self):
        """Where the plan is on the screen and how it is zoomed: the box and the matrix."""
        return self.page.evaluate("() => { const s = document.getElementById('mtSvg'), r = s.getBoundingClientRect(), m = s.getScreenCTM();"
                                  " return [r.x, r.y, r.width, r.height, m.a, m.b, m.c, m.d, m.e, m.f]; }")

    def over_plan(self):
        """Elements taken out of the flow that lie over the plan (a dropdown under its own button excepted)."""
        return self.page.evaluate("""() => { const v = document.getElementById('mtView').getBoundingClientRect(), svg = document.getElementById('mtSvg');
            return [...document.querySelectorAll('body *')].filter(e => { if(svg.contains(e) || e.closest('.tkm-d')) return false;
              const c = getComputedStyle(e); if(!/absolute|fixed|sticky/.test(c.position) || c.visibility === 'hidden') return false;
              const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && Math.min(r.right, v.right) - Math.max(r.left, v.left) > 1
                && Math.min(r.bottom, v.bottom) - Math.max(r.top, v.top) > 1; }).map(e => e.tagName + '#' + e.id + '.' + e.className); }""")


def bar_faults(page):
    """Buttons of the two bars that are clipped or wrapped at this width."""
    return page.evaluate("""() => { const bad = [];
        for(const bar of ['mtTitle', 'mtCmdRow', 'mtCardHead']){ const b = document.getElementById(bar);
          if(b.scrollWidth > b.clientWidth + 1) bad.push(bar + ' is wider than the window');
          b.querySelectorAll('button, select').forEach(e => { if(!e.getClientRects().length) return; const r = e.getBoundingClientRect(), c = b.getBoundingClientRect();
            if(r.right > c.right + .5 || r.left < c.left - .5) bad.push(bar + ' clips ' + e.textContent);
            if(e.scrollWidth > e.clientWidth + 1 || e.scrollHeight > e.clientHeight + 1) bad.push(bar + ' wraps ' + e.textContent); }); }
        return bad; }""")


def test_bars_plan_and_panel(served):
    url, _, _ = served
    with pw.sync_playwright() as p:
        b = browser_of(p)
        s = Page(b, url)
        page = s.page
        zoom = s.plan_at()
        for tab, key in (("auto", "Alt+a"), ("draw", "Alt+d")):
            s.press(key)
            assert bar_faults(page) == [], tab
            assert s.plan_at() == zoom, "both tabs show the same plan, same zoom"
            assert s.over_plan() == []
            sizes = page.eval_on_selector_all("#tab-auto, #tab-draw", "l => l.map(e => [e.offsetWidth, e.offsetHeight])")
            assert sizes == [[140, 30], [140, 30]]
            assert page.locator("#tab-auto .x, #tab-draw .x").count() == 0
        for cmd in page.eval_on_selector_all("#mtBar [data-cmd]", "l => l.filter(e => e.getClientRects().length).map(e => e.dataset.cmd)"):
            page.click(f"#mtBar [data-cmd={cmd}]:visible")
            assert s.plan_at() == zoom, cmd
            assert s.over_plan() == [], cmd
            assert bar_faults(page) == [], cmd
            page.click("[data-fold=cmd]")
            assert s.plan_at() == zoom, cmd + " folded"
            page.click("[data-fold=cmd]")
            assert s.plan_at() == zoom, cmd + " unfolded"
        for sel in ("#tkm-file", "#tkm-edit"):
            page.click(sel)
            assert s.over_plan() == []
            s.press("Escape")
        assert s.errors == []
        b.close()


def test_every_key(served):
    url, _, _ = served
    with pw.sync_playwright() as p:
        b = browser_of(p)
        s = Page(b, url)
        page = s.page
        title = lambda: page.inner_text("[data-sec=cmd] .sh b")
        s.press("Alt+d")
        assert page.get_attribute("#tab-draw", "class").split()[-1] == "on"
        for key, name in (("v", "Select Nodes"), ("a", "Align"), ("m", "Move"), ("l", "Draw Line"), ("e", "Delete Line"), ("x", "Split Element"),
                          ("j", "Merge Elements"), ("o", "Even Out"), ("d", "Delete"), ("c", "Copy To Floors")):
            s.press(key)
            assert title() == name, key
            assert name.split()[0].lower() in page.inner_text("#mtPrompt").lower() or key in "ax", key
        s.press("v")
        s.said("Select Nodes: not built yet")
        s.press("Escape")
        assert title() == "No Command"
        s.press("Enter")                                # Enter with no command repeats the last one
        assert title() == "Select Nodes"
        s.press("Escape")
        s.press("Space")                                # and so does a tap of Space
        assert title() == "Select Nodes"
        s.press("a")
        page.keyboard.press("y")                        # in Align, x / y give the direction
        assert page.input_value("#mtOpt_axis") == "y"
        page.keyboard.press("x")
        assert page.input_value("#mtOpt_axis") == "x" and title() == "Align"
        s.press("Delete")
        assert title() == "Delete"
        s.press("Escape")
        s.press("u")
        s.said("No unfinished places yet")
        s.press("n")
        s.said("No next unfinished place")
        for key, word, box in (("F3", "Snap off", "#mt-snap"), ("F8", "Ortho on", "#mt-ortho")):
            before = page.get_attribute(box, "class")
            s.press(key)
            s.said(word)
            assert page.get_attribute(box, "class") != before
        s.press("Control+z")
        s.said("Nothing to undo")
        s.press("Control+y")
        s.said("Nothing to redo")
        s.press("r")
        s.said("Run Mesh is on the Auto Mesh tab")
        s.press("p")
        assert page.is_hidden("#mtSide") and page.is_visible("#mtPanelBar")
        s.press("p")
        assert page.is_visible("#mtSide")
        s.press("Alt+a")
        assert page.get_attribute("#tab-auto", "class").split()[-1] == "on" and page.locator("[data-sec=settings]").count() == 1
        s.press("Control+Shift+I")
        assert page.is_visible("#mtPage") and page.inner_text("#mtPage h2") == "Import"
        s.press("Control+Shift+E")
        assert page.inner_text("#mtPage h2") == "Export" and page.locator("#mtChecks").count() == 1
        s.press("Escape")
        assert page.is_hidden("#mtPage")
        s.press("r")
        s.said("finished in")
        assert s.errors == []
        b.close()
