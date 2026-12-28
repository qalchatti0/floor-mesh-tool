"""Plan L53, block 3: fill = slab thickness, hatch = area load by its values, the same on every floor of a project; names in psf; a legend."""
import pytest

import service
from helpers import new_project, run
from test_leftout import made, plain, site, unfold          # noqa: F401  (site is a fixture)

psf = lambda v: v / 144000


def floor(label, slabs):
    """slabs: (thickness, [(pattern, psf)]), side by side, 600 x 600 in each."""
    f = made(label, shells=[(f"S{k}", f"T{t}", 600 * k, 0, 600 * (k + 1), 600) for k, (t, _) in enumerate(slabs)])
    f["slab_props"] = [{"section": f"T{t}", "thickness_in": t, "material": "C", "modeling_type": None} for t in {t for t, _ in slabs}]
    f["shell_loads"] = [{"shell_uid": f"S{k}", "pattern": n, "direction": "Gravity", "load_ksi": psf(v)} for k, (_, loads) in enumerate(slabs) for n, v in loads]
    return f


USUAL, ROOF, STORE = [("LL", 100), ("SDL", 35)], [("LL", 50), ("SDL", 15)], [("LL", 250), ("SDL", 35)]
# level 1: three thicknesses, three load sets; level 2 lacks 12 in and the roof load
ONE = [(10, USUAL), (10, USUAL), (12, ROOF), (14, STORE)]
TWO = [(14, STORE), (10, USUAL)]


def looks(page):
    """{slab thickness and load: (fill, hatch)} read from the drawing."""
    return page.evaluate("""(() => { const out = {}; MT.view.floor.shells.forEach(s => { const p = MT.parts.get(String(s.uid)), r = shellRing(s);
      const c = r.reduce((t, q) => [t[0] + q[0] / r.length, t[1] - q[1] / r.length], [0, 0]); const at = document.querySelectorAll('#gBase path[fill]'); let fill = '', hatch = '';
      at.forEach(e => { const pt = new DOMPoint(c[0], c[1]); if(!e.isPointInFill(pt)) return; const v = e.getAttribute('fill'); v.startsWith('url') ? hatch = v : fill = v; });
      out[p.thick + ' ' + p.name] = [fill, hatch]; }); return out; })()""")


def test_the_names_are_in_psf_with_one_decimal_at_most():
    f = floor("L1", [(10, [("LL", 100), ("ADL", 35)]), (10, [("SDL", 12.5)]), (10, [])])
    assert list(service.load_names(f).values()) == ["ADL 35 + LL 100 psf", "SDL 12.5 psf", "No load"]
    assert service.load_names(floor("L1", [(10, [("LL", 100.0000001)])]))["S0"] == "LL 100 psf"


def test_fb021_the_same_colour_and_hatch_on_every_floor(tmp_path, site):
    p, f1, f2 = new_project(tmp_path, floor("L1", ONE), floor("L2", TWO))
    plain(p)
    loads = service.project_loads(p)
    assert loads == {"sets": ["SDL 15 + LL 50 psf", "SDL 35 + LL 100 psf", "SDL 35 + LL 250 psf"], "usual": "SDL 35 + LL 100 psf"}
    page = site(p)
    a = looks(page)
    assert a["10 SDL 35 + LL 100 psf"] == ["#cfe3f7", ""] and a["12 SDL 15 + LL 50 psf"][0] == "#fbe0b4"
    assert a["14 SDL 35 + LL 250 psf"][0] == "#d6f0d2"
    hatches = [a["12 SDL 15 + LL 50 psf"][1], a["14 SDL 35 + LL 250 psf"][1]]
    assert all(h.startswith("url(#mtHatch") for h in hatches) and hatches[0] != hatches[1]
    page.select_option("#mtFloor", label="L2")
    page.wait_for_function("MT.view.floor.story_label === 'L2' && MT.doc")
    b = looks(page)
    assert b and all(b[k] == a[k] for k in b), (a, b)
    page.click("#mt-loads")
    assert all(v[1] == "" for v in looks(page).values())
    page.click("#mt-loads")
    page.click("#mt-thickness")
    assert {v[0] for v in looks(page).values()} == {"#eef2f8"}
    page.click("#mt-thickness")
    unfold(page, "leg")
    rows = page.locator('[data-sec="leg"] .lg').all_inner_texts()
    assert rows == ["10 in", "14 in", "SDL 35 + LL 100 psf", "SDL 35 + LL 250 psf", "Unfinished place", "Folded element", "Not used", "Left out"], rows
    page.hover("#mtView", position={"x": 20, "y": 20})
    box = page.evaluate("(() => { const r = document.querySelector('#gBase path[fill]').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })()")
    page.mouse.move(*box)
    page.wait_for_function("document.querySelector('#mtAt').textContent.includes('psf')")
    assert "0.00" not in page.inner_text("#mtAt")
    page.close()
    print("\nPASS FB021")
