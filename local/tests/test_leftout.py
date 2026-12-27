"""Plan L53, block 1: the engine's new options in the local tool (edge tolerance, lines that stop on a wall, slab types and single parts left out, the run report),
and the three faults of the web app that must not be here. Made-up floors, the real engine unless a fake stands in for the time."""
import os
import pickle
import threading
import time
import types

import pytest

import service
from helpers import Fake, new_project, run
from project import Project

pw = pytest.importorskip("playwright.sync_api")


def made(label="P02", cols=(), walls=(), shells=(), bbox=None):
    """shells: (uid, section, x0, y0, x1, y1); cols: (uid, x, y[, section]); walls: (uid, x1, y1, x2, y2)"""
    points, out = [], []
    for uid, section, x0, y0, x1, y1 in shells:
        ids = []
        for k, (x, y) in enumerate(((x0, y0), (x1, y0), (x1, y1), (x0, y1))):
            points.append({"uid": f"{uid}-{k}", "label": f"{uid}-{k}", "x": float(x), "y": float(y), "z": 0})
            ids.append(f"{uid}-{k}")
        out.append({"uid": uid, "label": "F" + uid[1:], "section": section, "vertices": ids, "diaphragm": None})
    xs, ys = [q["x"] for q in points], [q["y"] for q in points]
    return {"story_label": label, "story_elev_z": 0, "source_filename": "t.accdb", "source_sha256": "x" + label, "parse_engine_version": "t", "schema_version": "2.0",
            "bbox": bbox or {"x_min": min(xs), "x_max": max(xs), "y_min": min(ys), "y_max": max(ys)}, "points": points, "shells": out, "shell_loads": [],
            "slab_props": [{"section": s, "thickness_in": 10, "material": "C", "modeling_type": None} for s in {x[1] for x in shells}],
            "plan_columns": [{"uid": c[0], "label": c[0], "section": c[3] if len(c) > 3 else "COL", "x": float(c[1]), "y": float(c[2]), "pt_i_uid": None, "pt_j_uid": None} for c in cols],
            "plan_segments": [{"uid": w[0], "label": w[0], "kind": "WALL", "x1": float(w[1]), "y1": float(w[2]), "x2": float(w[3]), "y2": float(w[4])} for w in walls],
            "rejections": [], "validation_warnings": []}


SLABS = (("S1", "SLAB", 0, 0, 1200, 900), ("S2", "ROOF", 1200, 0, 1800, 900), ("S3", "SLAB", 0, 900, 1200, 1500))
GRID = [(f"C{i}{j}", 300 * i, 300 * j) for i in range(5) for j in range(6)]


def parts_floor(label="P02", **kw):
    return made(label, cols=GRID + [("FAR", 1500, 450), ("REC", 1500, 750, "DriftRecorder"), ("NEAR", 1218, 600)],
                walls=[("W1", 1350, 150, 1650, 150), ("W2", 300, 450, 600, 450)], shells=SLABS, **kw)


def core_floor():
    """Columns 300 in apart round a core whose inner walls end on its long side: the engine stops lines there (mesh-service/tests/test_wallstop.py)."""
    cols = [(f"C{i}{j}", 300 * i, 300 * j) for i in range(7) for j in range(6) if not (i == 3 and j in (2, 3))]
    walls = [(f"W{k}", *w) for k, w in enumerate([(750, 480, 1050, 480), (1050, 480, 1050, 1000), (750, 1000, 1050, 1000), (750, 480, 750, 1000), (750, 700, 1050, 700), (750, 810, 1050, 810)])]
    return made("P03", cols=cols, walls=walls, shells=(("S1", "SLAB", 0, 0, 1800, 1500),))


def plain(p):
    service.set_settings(p, {"auto_tune": False})
    return p


def keep_rec(p):
    """The recorder column of the made-up floor stays: answered, so no run waits for it."""
    service.set_settings(p, {"column_choices": {"GRAVITY:REC:DriftRecorder": False}})


def test_fb016_the_edge_tolerance_reaches_the_engine(tmp_path):
    p, f1 = new_project(tmp_path, parts_floor())
    keep_rec(plain(p))
    assert service.settings(p)["slab_edge_tol"] == 12
    assert run(p, f1)["params"]["edge_tol"] == 12
    service.set_settings(p, {"slab_edge_tol": 8})
    r = run(p, f1)
    assert (r["params"]["edge_tol"], r["params"]["slab_edge_tol"]) == (8, 8)          # edge_tol is the engine's own echo
    print("\nPASS FB016")


def test_fb017_lines_stop_on_a_wall_unless_unticked(tmp_path):
    p, f1 = new_project(tmp_path, core_floor())
    plain(p)
    assert service.settings(p)["wall_stops"] is True
    on = run(p, f1)
    service.set_settings(p, {"wall_stops": False})
    off = run(p, f1)
    assert on["params"]["wall_stops"] is True and off["params"]["wall_stops"] is False
    assert on["metrics"]["wall_stops"] >= 1 and off["metrics"]["wall_stops"] == 0
    assert [e["nodes"] for e in on["elements"]] != [e["nodes"] for e in off["elements"]]
    print("\nPASS FB017")


def test_fb019_the_report_names_what_went_with_the_left_out_slab(tmp_path):
    p, f1 = new_project(tmp_path, parts_floor())
    plain(p)
    service.set_settings(p, {"exclude_slab_sections": ["ROOF"], "column_choices": {}})
    r = run(p, f1)
    lo = r["params"]["left_out"]
    assert lo["columns"] == ["FAR", "REC"] and lo["walls"] == ["W1"] and lo["not_reached"] == ["NEAR"], (lo, r["validation_warnings"])
    words = [w["reason"] for w in r["validation_warnings"]]
    assert any("left out of the mesh as set" in t for t in words) and sum("stands on slab that is left out" in t for t in words) == 4
    print("\nPASS FB019")


def test_fb020_columns_only_on_left_out_slab_do_not_count_as_used(tmp_path):
    f = parts_floor()
    p, f1 = new_project(tmp_path, f)
    plain(p)
    all_ = len(f["plan_columns"])
    with pytest.raises(service.Refused):                  # meshed slab under the recorder: it is asked about
        run(p, f1)
    service.set_settings(p, {"exclude_slab_sections": ["ROOF"]})
    assert service.check_columns(p, f1)["suspects"] == []  # under left-out slab only: not asked
    assert service.check_columns(p, f1)["columns"]["count"] == all_ - 2          # FAR and REC; NEAR is near enough for the edge to try
    r = run(p, f1)
    assert r["params"]["columns"]["count"] == all_ - 2
    assert r["metrics"]["columns_total"] == all_ - 3 and r["metrics"]["columns_on_node"] == all_ - 3          # NEAR is 18 in from a column with a node: not reached
    print("\nPASS FB020 (columns)")


def test_fb020_a_run_over_300_s_is_not_cut_off(tmp_path, monkeypatch):
    import engine_bridge
    import mt_server
    from app import runjob, tune
    now = [1000.0]
    monkeypatch.setattr(service, "time", types.SimpleNamespace(time=lambda: now[0]))
    fake = Fake().install(monkeypatch)
    mesh = fake.mesh

    def slow(*a):
        now[0] += 400
        return mesh(*a)
    monkeypatch.setattr(engine_bridge, "mesh", slow)
    p, f1 = new_project(tmp_path, parts_floor())
    keep_rec(p)
    job = service.start_job(p, f1, {})
    for _ in range(200):
        if service.job(job["id"])["state"] != "RUNNING":
            break
        time.sleep(0.02)
    got = service.job(job["id"])
    assert got["state"] == "DONE" and got["elapsed_s"] >= 400, got
    assert service.full_run(p, got["run_id"])["params"]["run_seconds"] >= 400
    monkeypatch.undo()
    # nothing on the way has a clock of its own: the engine's process is waited for without a limit, the server never times a request out, a worker has more than 300 s
    waited = []

    class Child:
        returncode = 0

        def __init__(self, *a, **k):
            pass

        def communicate(self, data=None, timeout=None):
            waited.append(timeout)
            return pickle.dumps({"status": "SUCCEEDED"}), b""
    monkeypatch.setattr(runjob.subprocess, "Popen", Child)
    assert runjob.run("long", {}, {}, False) == {"status": "SUCCEEDED"} and waited == [None]
    assert mt_server.Handler.timeout is None and tune.WORKER_TIMEOUT > 300
    print("\nPASS FB020 (time)")


# ---- the page --------------------------------------------------------------------------------------------------------
@pytest.fixture()
def site(tmp_path, monkeypatch):
    """open(project) -> a page on that project."""
    import mt_server
    if not os.path.isdir(mt_server.KIT):
        pytest.skip("the shared kit (_ToolKit) is not beside the repository")
    monkeypatch.setattr(mt_server, "PROJECTS", str(tmp_path / "Projects"))
    monkeypatch.setenv("MT_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("WDT_NO_EXPLORER", "1")
    server = mt_server.make_server(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    errors = []
    with pw.sync_playwright() as q:
        b = None
        for how in ({"channel": "chrome"}, {}):
            try:
                b = q.chromium.launch(**how)
                break
            except Exception:
                pass
        if not b:
            pytest.skip("no browser for Playwright")

        def open_(p):
            monkeypatch.setattr(mt_server.state, "start", p.folder)
            page = b.new_page(viewport={"width": 1400, "height": 850})
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(f"http://127.0.0.1:{server.server_address[1]}/")
            page.wait_for_selector("body[data-ready]")
            page.wait_for_function("MT.view && MT.doc")
            return page
        yield open_
        b.close()
    server.shutdown()
    assert errors == []


def off_box(page):
    """The box of the white dashed slab, in model inches, or None."""
    return page.evaluate("(() => { const q = document.querySelector('#gBase path.off'); if(!q) return null; const b = q.getBBox(); return [b.x, -(b.y + b.height), b.x + b.width, -b.y].map(Math.round); })()")


def unfold(page, key):
    if not page.query_selector(f'[data-sec="{key}"] .sb'):
        page.click(f'[data-fold="{key}"]')


def test_fb016_a_typed_tolerance_with_a_unit_and_the_report_line(tmp_path, site):
    p, f1 = new_project(tmp_path, parts_floor())
    plain(p)
    service.set_settings(p, {"column_choices": {"GRAVITY:REC:DriftRecorder": False}})
    page = site(p)
    page.fill("#mtS_slab_edge_tol", "1'")
    page.press("#mtS_slab_edge_tol", "Tab")
    page.wait_for_function("MT.project.settings.slab_edge_tol === 12")
    page.fill("#mtS_slab_edge_tol", "6+2 in")
    page.press("#mtS_slab_edge_tol", "Enter")
    page.wait_for_function("MT.project.settings.slab_edge_tol === 8")
    page.click('[data-act="run"]')
    page.wait_for_function("MT.run && MT.run.params.slab_edge_tol === 8", timeout=120000)
    unfold(page, "vers")
    text = page.inner_text('[data-sec="vers"]')
    assert "edge tolerance 8 in" in text and "lines stop on walls: yes" in text, text
    page.close()
    print("\nPASS FB016 (typed)")


def test_fb018_slab_types_and_single_parts(tmp_path, site):
    p, f1 = new_project(tmp_path, parts_floor())
    plain(p)
    page = site(p)
    unfold(page, "slab")
    text = page.inner_text('[data-sec="slab"]')
    assert "F1" in text and "F3" in text and "F2" not in text          # a type with one part has no part rows
    assert "7,500 sq ft" in text and "5,000 sq ft" in text and off_box(page) is None, text
    page.hover('[data-part="S3"]')
    assert page.evaluate("document.querySelector('#gOver path.ho') !== null")
    page.mouse.move(5, 500)
    assert page.evaluate("document.querySelector('#gOver path.ho') === null")
    page.click('[data-part-tick="S3"]')
    page.wait_for_function("MT.doc.floor.out.slab.has('S3')")
    assert off_box(page) == [0, 900, 1200, 1500]
    assert page.is_checked('[data-slab="SLAB"]') and not page.is_checked('[data-part-tick="S3"]')
    page.wait_for_function("DRAWN.sync.q.length === 0")
    assert service.deleted_now(Project(page.evaluate("MT.project.folder")), f1)["slab"] == ["S3"]
    page.click('[data-part-tick="S3"]')          # ticked in again, and Ctrl+Z takes that back
    page.wait_for_function("!MT.doc.floor.out.slab.has('S3')")
    assert off_box(page) is None
    page.keyboard.press("Control+z")
    page.wait_for_function("MT.doc.floor.out.slab.has('S3')")
    page.keyboard.press("Control+z")
    page.wait_for_function("!MT.doc.floor.out.slab.has('S3')")
    page.click('[data-slab="ROOF"]')
    page.wait_for_function("MT.project.settings.exclude_slab_sections.includes('ROOF')")
    assert off_box(page) == [1200, 0, 1800, 900]          # a type left out looks like a part left out
    page.close()
    print("\nPASS FB018")


def test_fb020_a_stored_run_still_shades_what_it_left_out_after_a_reload(tmp_path, site):
    p, f1 = new_project(tmp_path, parts_floor())
    plain(p)
    service.set_settings(p, {"exclude_slab_sections": ["ROOF"]})
    run(p, f1)
    service.set_settings(p, {"exclude_slab_sections": []})          # the present settings mesh it: the run on the plan did not
    page = site(p)
    for _ in range(2):
        page.wait_for_function("MT.doc && MT.doc.mesh")
        assert off_box(page) == [1200, 0, 1800, 900]
        assert page.evaluate("[...document.querySelectorAll('#gModel rect.col.no')].length") == 2          # FAR and REC
        page.reload()
        page.wait_for_selector("body[data-ready]")
    page.close()
    print("\nPASS FB020 (shade)")
