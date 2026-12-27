"""The drawing commands in a real browser: each does what is drawn, at once, and one undo takes it back exactly (Plan L53, block 2)."""
import json
import os
import subprocess
import threading

import pytest

from helpers import project_with_mesh

HERE = os.path.dirname(os.path.abspath(__file__))
pw = pytest.importorskip("playwright.sync_api")
FLAT = "() => { const m = MT.doc.mesh; return JSON.stringify([[...m.nf.keys()].sort((a, b) => a - b).map(u => [u, ...m.at(u)]), [...m.F.values()].map(f => [f.id, f.r, f.par]).sort((a, b) => a[0] - b[0])]); }"


def test_the_mesh_module():
    """2,000 random edits on made-up floors: slab area kept, thicknesses never joined, undo and redo exact, the steps alone rebuild the mesh."""
    r = subprocess.run(["node", os.path.join(HERE, "mesh_test.js")], capture_output=True, text=True, encoding="utf-8", timeout=300)
    assert r.returncode == 0 and "FAIL" not in r.stdout, r.stdout[-3000:] + r.stderr[-2000:]


@pytest.fixture()
def drawing(tmp_path, monkeypatch):
    import mt_server
    if not os.path.isdir(mt_server.KIT):
        pytest.skip("the shared kit (_ToolKit) is not beside the repository")
    monkeypatch.setattr(mt_server, "PROJECTS", str(tmp_path / "Projects"))
    monkeypatch.setenv("MT_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("WDT_NO_EXPLORER", "1")
    p, fid, rid = project_with_mesh(tmp_path, cols=[(500, 500)], walls=[(500, 250, 750, 250)])
    monkeypatch.setattr(mt_server.state, "start", p.folder)
    server = mt_server.make_server(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with pw.sync_playwright() as q:
        for how in ({}, {"channel": "chrome"}):
            try:
                b = q.chromium.launch(**how)
                break
            except Exception:
                b = None
        if not b:
            pytest.skip("no browser for Playwright")
        d = Drawing(b.new_page(viewport={"width": 1400, "height": 850}), f"http://127.0.0.1:{server.server_address[1]}/")
        yield d
        assert d.errors == []
        b.close()
    server.shutdown()


class Drawing:
    def __init__(self, page, url):
        self.page, self.errors, self.url = page, [], url
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.open()

    def open(self):
        self.page.goto(self.url)
        self.page.wait_for_selector("body[data-ready]")
        self.page.wait_for_function("MT.doc && MT.doc.mesh")
        self.key("Alt+d")
        self.page.wait_for_timeout(100)

    def key(self, k):
        self.page.keyboard.press(k)
        self.page.wait_for_timeout(40)

    def at(self, x, y):
        return self.page.evaluate("([x, y]) => { const s = document.getElementById('mtSvg'), p = s.createSVGPoint(); p.x = x; p.y = -y; const q = p.matrixTransform(s.getScreenCTM()); return [q.x, q.y]; }", [x, y])

    def click(self, x, y, **kw):
        self.page.mouse.move(*self.at(x, y))
        self.page.wait_for_timeout(40)
        self.page.mouse.click(*self.at(x, y), **kw)
        self.page.wait_for_timeout(40)

    def drag(self, a, b, up=True):
        self.page.mouse.move(*self.at(*a))
        self.page.mouse.down()
        self.page.mouse.move(*self.at((a[0] + b[0]) / 2, (a[1] + b[1]) / 2))
        self.page.mouse.move(*self.at(*b))
        self.page.wait_for_timeout(50)
        if up:
            self.page.mouse.up()
            self.page.wait_for_timeout(50)

    def n(self):
        return self.page.evaluate("MT.doc.mesh.F.size")

    def nodes(self):
        return {tuple(round(v, 1) for v in q) for q in self.page.evaluate("[...MT.doc.mesh.nf.keys()].map(u => MT.doc.mesh.at(u))")}

    def flat(self):
        return self.page.evaluate(FLAT)

    def said(self, t):
        self.page.wait_for_function("t => document.getElementById('mtLog').lastElementChild.textContent.includes(t)", arg=t, timeout=5000)

    def undo_gives(self, before):
        after = self.flat()
        assert after != before
        self.key("Control+z")
        assert self.flat() == before
        self.key("Control+y")
        assert self.flat() == after
        self.key("Control+z")


def test_split_click_and_row(drawing):
    d, start = drawing, drawing.flat()
    d.key("x")
    d.click(375, 260)
    assert d.n() == 13 and (375, 250) in d.nodes()          # the one element; its neighbour gets the node, no line in it
    d.said("Split: 12 -> 13 elements")
    d.undo_gives(start)
    d.page.keyboard.down("Shift")
    d.click(375, 260)
    d.page.keyboard.up("Shift")
    assert d.n() == 15 and {(375, 0), (375, 750)} <= d.nodes()
    d.undo_gives(start)


def test_merge(drawing):
    d, start = drawing, drawing.flat()
    d.key("j")
    d.click(125, 125)
    d.click(125, 375)
    assert "2 picked" in d.page.inner_text("#mtPrompt")
    d.key("Enter")
    assert d.n() == 11
    d.undo_gives(start)
    d.click(125, 125)
    d.click(875, 625)                                      # not side by side: nothing happens, and it says why
    d.key("Enter")
    d.said("Not joined")
    assert d.flat() == start


def test_merge_leaves_the_others_as_they_are(drawing):
    d = drawing
    d.key("j")
    for q in ((125, 125), (375, 125), (125, 375)):         # 3 of the 4 elements round (250, 250)
        d.click(*q)
    d.key("Enter")
    assert d.n() == 10 and (250, 250) in d.nodes()         # it stays the corner of the fourth one
    assert d.page.evaluate("MT.doc.mesh.faceAt([375, 375]).r.length") == 4
    print("PASS FB032")


def test_esc_drops_the_picks_of_select(drawing):
    d = drawing
    d.click(250, 250)
    assert "1 picked" in d.page.inner_text("#mtPrompt")
    d.key("Escape")
    assert "0 picked" in d.page.inner_text("#mtPrompt")
    print("PASS FB033")


def test_delete_line_takes_the_whole_line(drawing):
    d, start = drawing, drawing.flat()
    d.key("e")
    d.click(250, 125)
    assert d.n() == 9 and (250, 250) not in d.nodes()
    d.undo_gives(start)


def test_move_a_node_and_a_line(drawing):
    d, start = drawing, drawing.flat()
    d.key("m")
    d.key("F3")                                            # snap off
    d.drag((250, 250), (290, 270))
    assert any(abs(x - 290) < 2 and abs(y - 270) < 2 for x, y in d.nodes())
    d.undo_gives(start)
    d.drag((375, 500), (375, 540))                         # the line at y = 500: its node on the column stays
    q = d.nodes()
    assert (500, 500) in q and any(x == 250 and abs(y - 540) < 2 for x, y in q) and (250, 500) not in q
    d.undo_gives(start)
    d.drag((250, 250), (290, 270), up=False)               # Esc while the button is down: nothing moved
    assert d.page.is_visible("#mtTyped")
    d.key("Escape")
    d.page.mouse.up()
    assert d.flat() == start and d.page.is_hidden("#mtTyped")


def test_ortho_wins_over_snap(drawing):
    d = drawing
    d.key("m")
    d.key("F8")
    d.drag((250, 250), (300, 262))
    assert any(abs(x - 300) < 2 and y == 250 for x, y in d.nodes())


def test_select_then_align(drawing):
    d, start = drawing, drawing.flat()
    d.key("m")
    d.key("F3")
    d.drag((250, 250), (250, 262))
    d.key("Escape")
    bent = d.flat()
    d.key("a")
    d.click(0, 250)                                        # the node that gives the y
    d.key("Enter")
    assert (250, 250) in d.nodes()
    d.undo_gives(bent)
    d.key("Escape")
    d.key("Escape")
    d.drag((200, 200), (300, 300))                         # a box picks, with no command
    assert "1 picked" in d.page.inner_text("#mtPrompt")
    d.click(250, 262, button="right")
    assert "0 picked" in d.page.inner_text("#mtPrompt")
    d.key("Control+z")
    assert d.flat() == start


def test_drawing_goes_on_while_the_save_hangs(drawing):
    d, start = drawing, drawing.flat()
    held = []
    d.page.route("**/api/drawn/push", lambda r: held.append(r))           # the server gives no answer
    d.key("x")
    t = []
    for x, y in ((125, 200), (375, 200), (625, 100), (875, 200)):
        t.append(d.page.evaluate("([x, y]) => { const a = performance.now(); edit(d => d.split([x, y], false)); return performance.now() - a; }", [x, y]))
    d.page.wait_for_timeout(600)
    assert len(held) == 1 and d.n() == 16 and max(t) < 50
    now = d.flat()
    held[0].abort()                                        # it was lost: the page sends it again by itself
    d.page.unroute("**/api/drawn/push")
    d.page.wait_for_function("DRAWN.sync.q.length === 0", timeout=15000)
    d.open()
    assert d.flat() == now != start


def test_the_drawing_is_there_after_a_reload(drawing):
    d, start = drawing, drawing.flat()
    d.key("x")
    d.click(375, 260)
    now = d.flat()
    d.page.evaluate("flush()")
    d.open()
    assert d.flat() == now
    d.key("Control+z")                                     # and so are its undo steps
    assert d.flat() == start
    assert json.loads(start) == json.loads(d.flat())
