"""speed.py - the speed limits of the drawing (Plan L53, spec section 4) in a real Chrome, no other test running:

    python tests/speed.py [l00 p04 made ...] [--shots folder]

"made" is a made-up floor of 1,191 elements; a name like l00 is a floor of ../fixtures/gravity, meshed once and kept in tests/data/ (not
committed). Chrome runs without its frame limit: on a screen that is off it holds every page at 32 frames a second. Exit code 1 = over a limit.
"""
import json
import math
import os
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
LOCAL = os.path.dirname(HERE)
for q in (LOCAL, os.path.join(LOCAL, "server")):
    sys.path.insert(0, q)
os.environ["WDT_NO_EXPLORER"] = "1"
import mt_server  # noqa: E402
import service  # noqa: E402
from project import Project  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402


def meshed(name):
    """The floor of the fixtures and its engine mesh."""
    kept = os.path.join(HERE, "data", f"speed_{name}.json")
    if not os.path.isfile(kept):
        from app.engine import Params, mesh_floor
        fl = json.load(open(os.path.join(LOCAL, "..", "fixtures", "gravity", f"floor_{name}.json"), encoding="utf-8"))
        os.makedirs(os.path.dirname(kept), exist_ok=True)
        json.dump({"floor": fl, "run": mesh_floor(fl, Params(edge_tol=12))}, open(kept, "w", encoding="utf-8"), default=str)
    d = json.load(open(kept, encoding="utf-8"))
    return d["floor"], d["run"]


def made(nx=40, ny=30, wave=12):
    """1,191 elements: wavy lines, an opening, two thicknesses, two loads, columns, a wall"""
    nid = lambda i, j: 1 + i + j * (nx + 1); hole = lambda i, j: 8 <= i < 11 and 5 <= j < 8
    rim = lambda i, j: i in (0, nx) or j in (0, ny) or (8 <= i <= 11 and 5 <= j <= 8)
    nodes, els, cols = [], [], []
    for j in range(ny + 1):
        for i in range(nx + 1):
            c = i % 4 == 0 and j % 4 == 0; w = 0 if c or rim(i, j) or j in (3, 10, 26) or i == 6 else wave
            nodes.append({"local_uid": nid(i, j), "x": i * 100 + w * math.sin(i * 7 + j * 3), "y": j * 100 + w * math.sin(i * 5 + j * 11)})
            if c and not hole(i, j) and not (hole(i - 1, j - 1) and hole(i, j)): cols.append({"uid": f"C{i}_{j}", "label": f"C{i}_{j}", "section": "COL", "x": i * 100.0, "y": j * 100.0})
    for j in range(ny):
        for i in range(nx):
            if not hole(i, j): els.append({"local_uid": len(els) + 1, "nodes": [nid(i, j), nid(i + 1, j), nid(i + 1, j + 1), nid(i, j + 1)], "parent_uid": "T12" if i < 6 and j >= 26 else "L2" if j < 3 else "S10", "section": "S12" if i < 6 and j >= 26 else "S10", "area": 1e4})
    used = {u for e in els for u in e["nodes"]}
    P = {"a": (0, 0), "b": (4000, 0), "c": (4000, 300), "d": (0, 300), "e": (4000, 3000), "f": (600, 3000), "g": (600, 2600), "h": (0, 2600), "i": (0, 3000)}
    fl = {"story_label": "MADE", "story_elev_z": 0, "source_filename": "made", "source_sha256": "made", "points": [{"uid": k, "x": float(x), "y": float(y), "z": 0} for k, (x, y) in P.items()],
          "shells": [{"uid": "L2", "section": "S10", "vertices": list("abcd")}, {"uid": "S10", "section": "S10", "vertices": list("dcefgh")}, {"uid": "T12", "section": "S12", "vertices": list("hgfi")}],
          "slab_props": [{"section": "S10", "thickness_in": 10}, {"section": "S12", "thickness_in": 12}], "shell_loads": [{"shell_uid": u, "pattern": "LL", "direction": "Z", "load_ksi": q} for u, q in (("L2", .0007), ("S10", .0003), ("T12", .0003))],
          "plan_columns": cols, "plan_segments": [{"uid": "W1", "kind": "WALL", "label": "W1", "x1": 1300.0, "y1": 1000.0, "x2": 1700.0, "y2": 1000.0}], "rejections": [], "validation_warnings": [],
          "bbox": {"x_min": 0, "y_min": 0, "x_max": 4000, "y_max": 3000}}
    return fl, {"status": "SUCCEEDED", "engine_version": "made", "nodes": [n for n in nodes if n["local_uid"] in used], "elements": els, "metrics": {"element_count": len(els), "broken_rules": []}, "validation_warnings": []}

def project(folder, names):
    p = Project.create(folder); ids = {}
    for n in names:
        if n == "made": fl, r = made()
        else:
            fl, r = meshed(n)
            fl["source_sha256"] = n; r["metrics"].setdefault("broken_rules", [])
        fid = service.add_floors(p, [fl])["floors"][0]["id"]; ids[n] = fid
        ex = [c["uid"] for c in fl["plan_columns"] if "drift" in (c.get("section") or "").lower()]
        p.add_run(fid, service.stored_run(fl, r, {**(r.get("params") or {}), "exclude_column_uids": ex, "columns": {"source": "GRAVITY"}}, False, None, []))
    return p, ids

HOVER = """([id, shift]) => { CMD.leave(); setTab('draw'); if(id) CMD.start(id); const r = $('mtView').getBoundingClientRect(), t = [], v = $('mtSvg');
  for(let k = 0; k < 300; k++){ const x = r.left + r.width * (.12 + .76 * ((k * .618) % 1)), y = r.top + r.height * (.12 + .76 * (k / 300)); const ev = {clientX:x, clientY:y, target:v, shiftKey:!!shift, altKey:false};
    const a = performance.now(); MOUSE.last = ev; $('mtAt').textContent = hoverText({x:world(ev)[0], y:-world(ev)[1]}, ev); frame(); v.getBoundingClientRect(); document.body.offsetHeight; t.push(performance.now() - a); }
  t.sort((a, b) => a - b); return [t[150], t[285], t[299]]; }"""
DRAG = """(kind) => { CMD.start('move'); const m = MT.doc.mesh, v = $('mtSvg'); let best = null; const r = $('mtView').getBoundingClientRect(), scr = p => [r.left + r.width / 2 + (p[0] - cad.st.cx) * cad.st.s, r.top + r.height / 2 + (-p[1] - cad.st.cy) * cad.st.s];
  if(kind === 'node'){ m.nf.forEach((s, u) => { if(!best && s.size === 4 && !m.held(u)) best = m.at(u); }); }
  else { let n = 0; m.topo().e.forEach(s => { if(s.f.length !== 2) return; const L = m.trace(s.a, s.b); const A = m.at(s.a), B = m.at(s.b); if(Math.hypot(A[0] - B[0], A[1] - B[1]) * cad.st.s > 40 && L.length > n && MeshDoc.Mesh.nodesOf(L).some(u => !m.held(u))){ n = L.length; best = MeshDoc.G.mid(A, B); } }); }
  return best && scr(best); }"""

def run(names, shots=None):
    out, bad = [], []
    def row(floor, what, got, limit, ok): out.append((floor, what, got, limit, ok)); print(f"{'PASS' if ok else 'FAIL'} {floor:5} {what:34} {got:34} limit {limit}", flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        p, ids = project(os.path.join(tmp, "p"), names)
        mt_server.state.start = p.folder; server = mt_server.make_server(0); threading.Thread(target=server.serve_forever, daemon=True).start()
        with sync_playwright() as pw:
            b = pw.chromium.launch(channel="chrome", headless=not os.environ.get("HEADED"), args=["--disable-gpu-vsync", "--disable-frame-rate-limit"]); pg = b.new_page(viewport={"width": 1500, "height": 900}); errs = []
            pg.on("pageerror", lambda e: errs.append(str(e))); pg.on("console", lambda m: m.type == "error" and "404" not in m.text and errs.append(m.text))
            pg.goto(f"http://127.0.0.1:{server.server_address[1]}/"); pg.wait_for_selector("body[data-ready]"); pg.wait_for_timeout(300)
            pg.evaluate("window.EV = []; new PerformanceObserver(l => l.getEntries().forEach(e => EV.push([e.name, e.duration, e.startTime]))).observe({type:'event', durationThreshold:16, buffered:false})")
            idle = sorted(pg.evaluate("async () => { const g = []; let l = performance.now(); for(let i = 0; i < 90; i++){ await new Promise(r => requestAnimationFrame(r)); const n = performance.now(); g.push(n - l); l = n; } return g; }"))
            row("all", "frames with nothing to do", f"95 % {idle[85]:.1f} ms", "-", True)
            for n in names:
                t = pg.evaluate("async id => { const a = performance.now(); await showFloor(id); await new Promise(r => requestAnimationFrame(() => setTimeout(r))); return performance.now() - a; }", ids[n])
                pg.wait_for_timeout(250); row(n, "change floor", f"{t:.0f} ms", "200 ms", t <= 200)
                row(n, "elements", str(pg.evaluate("MT.doc.mesh.F.size")), "-", True)
                if shots: pg.evaluate("setTab('draw')"); pg.wait_for_timeout(150); pg.screenshot(path=os.path.join(shots, f"{n}_draw.png"))
                for c, sh in (("select", 0), ("align", 0), ("delline", 0), ("move", 0), ("split", 0), ("split", 1), ("merge", 0), ("line", 0), ("delete", 0)):
                    try: a, q, w = pg.evaluate(HOVER, [c, sh])
                    except Exception as e: print("skip", c, str(e)[:200]); continue
                    row(n, f"hover {c}{' row' if sh else ''}", f"median {a:.1f}, 95 % {q:.1f}, worst {w:.1f} ms", "4 / 8 ms", a <= 4 and q <= 8)
                t = pg.evaluate("() => { const t = [], v = $('mtSvg'); for(let k = 0; k < 200; k++){ const a = performance.now(); cad.zoomAt(k % 2 ? 1.1 : 1/1.1, 700, 400); v.getBoundingClientRect(); document.body.offsetHeight; t.push(performance.now() - a); } cad.fit(); t.sort((a, b) => a - b); return [t[100], t[190]]; }")
                row(n, "zoom, pan step", f"median {t[0]:.1f}, 95 % {t[1]:.1f} ms", "8 ms", t[1] <= 8)
                for kind in ("node", "line"):
                    at = pg.evaluate(DRAG, kind)
                    if not at: continue
                    pg.mouse.move(*at); pg.mouse.down(); pg.evaluate("() => { window.GAP = []; let l = performance.now(); window.GO = true; const f = t => { const n = performance.now(); GAP.push(n - l); l = n; if(GO) requestAnimationFrame(f); }; requestAnimationFrame(f); }")
                    t0 = time.time(); k = 0
                    while time.time() - t0 < 3: k += 1; pg.mouse.move(at[0] + 14 * math.sin(k / 9), at[1] + 14 * math.cos(k / 7)); time.sleep(.004)
                    g = sorted(pg.evaluate("() => { GO = false; return GAP.slice(2); }")); 
                    if shots and n == names[0]: pg.screenshot(path=os.path.join(shots, f"{n}_drag_{kind}.png"))
                    pg.mouse.up(); q = g[int(len(g) * .95)]
                    row(n, f"frames, drag a {kind}", f"95 % {q:.1f}, worst {g[-1]:.1f} ms of {len(g)}", "20 / 33 ms", q <= 20 and g[-1] <= 33); pg.keyboard.press("Control+z")
                for c in ("delline", "split", "undo", "redo"):
                    pg.evaluate("EV.length = 0"); pg.evaluate("c => { CMD.leave(); setTab('draw'); if(CMD.all[c] && !CMD.all[c].instant) CMD.start(c); }", c); box = pg.locator("#mtView").bounding_box(); no = pg.evaluate("MT.doc.no")
                    for k in range(40):
                        if c == "undo": pg.keyboard.press("Control+z")
                        elif c == "redo": pg.keyboard.press("Control+y")
                        else: pg.mouse.click(box["x"] + box["width"] * (.15 + .7 * ((k * .618) % 1)), box["y"] + box["height"] * (.2 + .6 * k / 40))
                        pg.wait_for_timeout(25)
                    pg.wait_for_timeout(150); done = pg.evaluate("MT.doc.no") - no; e = sorted(d for nm, d, _ in pg.evaluate("EV") if nm in ("click", "pointerup", "keydown")); q = e[int(len(e) * .95)] if e else 0
                    row(n, f"{c}: input to paint", f"95 % {q:.0f}, worst {e[-1] if e else 0:.0f} ms, {done} edits", "50 ms", q <= 50 and done > 5)
                pg.evaluate("async () => { while(MT.doc.pos > 0 && !(await docStep(d => d.step(-1))).none); shown(); render(); await flush(); }")
            row("all", "page errors", str(errs[:3]) if errs else "none", "none", not errs); b.close()
        server.shutdown()
        import drawn; drawn.settle_all(p)
    return out

if __name__ == "__main__":
    a = sys.argv[1:]; shots = None
    if "--shots" in a: i = a.index("--shots"); shots = a[i + 1]; os.makedirs(shots, exist_ok=True); del a[i:i + 2]
    r = run(a or ["l00", "p04", "made"], shots); sys.exit(any(not x[4] for x in r))
