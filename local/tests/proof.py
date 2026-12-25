"""proof.py - the local tool gives the same mesh as mesh-service, node for node, on every floor in fixtures/.

    python local/tests/proof.py                  every floor, fixed density (the engine's one run)
    python local/tests/proof.py --auto l01 p03   the named floors with the automatic density search
    python local/tests/proof.py --jobs 4         floors in parallel

Reference: the floor posted to mesh-service's POST /mesh with the settings the web page sends by default.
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


def one(path, auto):
    from fastapi.testclient import TestClient

    import service
    from app.main import app
    from project import Project

    t0 = time.time()
    with open(path, encoding="utf-8") as f:
        floor = json.load(f)
    name = os.path.relpath(path, REPO).replace("\\", "/")
    if "shells" not in floor or "points" not in floor:
        return {"floor": name, "skipped": "not a floor file"}
    got = TestClient(app).post("/mesh", json={"floor": floor, "params": WEB, "auto_tune": auto})
    got.raise_for_status()
    ref = got.json()
    with tempfile.TemporaryDirectory() as tmp:
        p = Project.create(os.path.join(tmp, "p"))
        fid = service.add_floors(p, [floor])["floors"][0]["id"]
        found = service.check_columns(p, fid)["suspects"]
        service.set_settings(p, {"column_choices": {c["key"]: c.get("section") == "DriftRecorder" for c in found},
                                 "mesh_dummy_sections": [s["section"] for s in floor["shells"] if service.is_dummy_slab(s.get("section"))]})
        run = p.run(service.mesh_and_store(p, service.prepare(p, fid, {"auto_tune": auto})), fid)
    out = {"floor": name, "auto": auto, "status": ref["status"], "removed": sum(c.get("section") == "DriftRecorder" for c in found),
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
    ap.add_argument("only", nargs="*", help="part of a fixture path")
    a = ap.parse_args()
    files = [f for f in fixtures() if not a.only or any(o in os.path.relpath(f, REPO).replace("\\", "/") for o in a.only)]
    bad = 0
    with ProcessPoolExecutor(max_workers=a.jobs) as pool:
        for done in as_completed([pool.submit(one, f, a.auto) for f in files]):
            r = done.result()
            bad += r.get("same") is False
            print(("SAME " if r.get("same") else "SKIP " if "skipped" in r else "DIFF ") + json.dumps(r), flush=True)
    print(f"floors {len(files)}, different {bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
