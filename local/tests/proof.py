"""proof.py - the local tool gives the same mesh as mesh-service, node for node, on every floor in fixtures/.

    python local/tests/proof.py                  every floor, fixed density (the engine's one run)
    python local/tests/proof.py --auto l01 p03   the named floors with the automatic density search
    python local/tests/proof.py --jobs 4         floors in parallel
    python local/tests/proof.py --options off    edge tolerance 0, lines do not stop on walls, nothing left out
    python local/tests/proof.py --options on     edge tolerance 12, lines stop on walls, the smallest slab type and one single slab part left out
P01 and P1M are meshed last.

Reference: the floor posted to mesh-service's POST /mesh with the settings the web page sends by default. Its MeshParams has no wall_stops, so with
--options off the reference is mesh-service's own build() (what POST /mesh calls), given wall_stops=False.
Local: the floor stored in a project folder, run by the local tool, read back from its run file.
"""
import argparse
import glob
import json
import os
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, "local", "server"))
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

# what the web page posts by default (frontend/src/lib/meshParams.js)
WEB = {"target_size": 400, "snap_tol": 150, "wall_snap_tol": 40, "opening_growth": 0, "opening_snap": 0, "mesh_core_slab": True,
       "edge_max_side": 565, "min_strip": 200, "exclude_column_sections": ["DriftRecorder"], "line_edits": []}


def fixtures():
    return sorted(f for f in glob.glob(os.path.join(REPO, "fixtures", "*", "*.json")) if not f.endswith("index.json"))


def leave_out(floor):
    """(slab types, single parts) to leave out: the smallest type when there are several, and the smallest part of a type that keeps another one."""
    from shapely.geometry import Polygon

    import service
    pts = {q["uid"]: (q["x"], q["y"]) for q in floor["points"]}
    shells = [s for s in floor["shells"] if not service.is_dummy_slab(s.get("section"))]
    area = {s["uid"]: Polygon([pts[u] for u in (s.get("vertices") or s.get("corners"))]).area for s in shells}
    kinds = sorted({s["section"] for s in shells}, key=lambda n: (sum(area[s["uid"]] for s in shells if s["section"] == n), n))
    types = kinds[:1] if len(kinds) > 1 else []
    rest = [s for s in shells if s["section"] not in types]
    several = [s for s in rest if sum(o["section"] == s["section"] for o in rest) > 1]
    return types, [str(min(several, key=lambda s: (area[s["uid"]], str(s["uid"])))["uid"])] if several else []


def one(path, auto, options=None):
    from fastapi.testclient import TestClient

    import service
    import drawn
    from app.main import app, build
    from app.models import Floor, MeshParams
    from project import Project

    t0 = time.time()
    with open(path, encoding="utf-8") as f:
        floor = json.load(f)
    name = os.path.relpath(path, REPO).replace("\\", "/")
    if "shells" not in floor or "points" not in floor:
        return {"floor": name, "skipped": "not a floor file"}
    types, parts = leave_out(floor) if options == "on" else ([], [])
    web = dict(WEB)
    if options:
        web.update(edge_tol=12 if options == "on" else 0, exclude_sections=types, exclude_slab_uids=parts)
    if options == "off":
        ref = build(Floor.model_validate(floor).model_dump(), {**MeshParams(**web).model_dump(), "wall_stops": False}, auto)
        ref = json.loads(json.dumps(ref))
    else:
        got = TestClient(app).post("/mesh", json={"floor": floor, "params": web, "auto_tune": auto})
        got.raise_for_status()
        ref = got.json()
    with tempfile.TemporaryDirectory() as tmp:
        p = Project.create(os.path.join(tmp, "p"))
        fid = service.add_floors(p, [floor])["floors"][0]["id"]
        service.set_settings(p, {"mesh_dummy_sections": [s["section"] for s in floor["shells"] if service.is_dummy_slab(s.get("section"))],
                                 "exclude_slab_sections": types, **({"slab_edge_tol": web["edge_tol"], "wall_stops": options == "on"} if options else {})})
        if parts:                                      # as the page does it: one edit of the level
            drawn.level(p, fid).take([{"no": 1, "op": "do", "step": {"what": "Delete", "d": {"n": [], "f": [], "s": {"out": [dict(drawn.EMPTY), {**drawn.EMPTY, "slab": parts}]}}}}])
        found = service.check_columns(p, fid)["suspects"]          # asked last: slab left out takes its columns with it
        service.set_settings(p, {"column_choices": {c["key"]: c.get("section") == "DriftRecorder" for c in found}})
        run = p.run(service.mesh_and_store(p, service.prepare(p, fid, {"auto_tune": auto})), fid)
    out = {"floor": name, "options": options, "types_out": types, "parts_out": parts, "auto": auto, "status": ref["status"], "removed": sum(c.get("section") == "DriftRecorder" for c in found),
           "kept_suspects": sum(c.get("section") != "DriftRecorder" for c in found), "seconds": round(time.time() - t0, 1)}
    want_n = [[n["local_uid"], n["x"], n["y"]] for n in ref.get("nodes") or []] if ref["status"] == "SUCCEEDED" else []
    want_e = [[e["local_uid"], e["nodes"]] for e in ref.get("elements") or []] if ref["status"] == "SUCCEEDED" else []
    have_n = [[n["local_uid"], n["x"], n["y"]] for n in run["nodes"]]
    have_e = [[e["local_uid"], e["nodes"]] for e in run["elements"]]
    out.update(nodes=len(want_n), elements=len(want_e),
               same=run["status"] == ref["status"] and want_n == have_n and want_e == have_e)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--auto", action="store_true")
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--options", choices=("off", "on"))
    ap.add_argument("only", nargs="*", help="part of a fixture path")
    a = ap.parse_args()
    files = [f for f in fixtures() if not a.only or any(o in os.path.relpath(f, REPO).replace("\\", "/") for o in a.only)]
    files.sort(key=lambda f: any(n in os.path.basename(f).lower() for n in ("p01", "p1m")))
    bad = 0
    with ProcessPoolExecutor(max_workers=a.jobs) as pool:
        for done in as_completed([pool.submit(one, f, a.auto, a.options) for f in files]):
            r = done.result()
            bad += r.get("same") is False
            print(("SAME " if r.get("same") else "SKIP " if "skipped" in r else "DIFF ") + json.dumps(r), flush=True)
    print(f"floors {len(files)}, different {bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
