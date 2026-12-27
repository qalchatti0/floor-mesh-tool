"""optimize.py - Optimize: the auto mesh of one level tried with other settings, one after another, in the background.

Only the settings the user ticked change. Nothing is stored and nothing on the plan changes until the user takes a try (use).
Drawn edits are not in the tries: each one is a new mesh from the inputs.
"""
from __future__ import annotations

import copy
import itertools
import threading
import time
import uuid

from shapely.geometry import Polygon
from shapely.ops import unary_union

import engine_bridge as eng
import service
from project import Refused

CHOICES = {"slab_edge_tol": (12, 24, 60), "opening_snap": (0, 60)}
WRONG = {"columns", "bad_elements", "zero_edges", "hanging", "crowded", "overlap"}      # a mesh with one of these is wrong; the other rules are a matter of shape
KEEP = 3                      # finished searches kept in memory, the newest


def plan(p, floor_id, change):
    """[{"slab_edge_tol", "opening_snap"}]: the settings now first, then every other pair of the ticked values."""
    s = service.settings(p)
    base = {k: s[k] for k in CHOICES}
    pick = {k: sorted({*(v for v in CHOICES[k] if v in (change.get(k) or [])), base[k]}) if change.get(k) else [base[k]] for k in CHOICES}
    rows = [dict(zip(pick, v)) for v in itertools.product(*pick.values())]
    return [base] + [r for r in rows if r != base]


def _not_meshed(floor, params, result):
    """sq ft of the slab as modelled, without the parts and openings left out, that no element covers."""
    pts = {q["uid"]: (float(q["x"]), float(q["y"])) for q in floor["points"]}
    out, uids = set(params.get("exclude_sections") or []), {str(u) for u in params.get("exclude_slab_uids") or []}
    slab = unary_union([Polygon([pts[u] for u in s["vertices"]]).buffer(0) for s in floor["shells"] if s.get("section") not in out and str(s["uid"]) not in uids and len(s["vertices"]) > 2])
    holes = [Polygon(o["vertices"]).buffer(0) for o in floor.get("openings") or [] if len(o["vertices"]) > 2]
    xy = {n["local_uid"]: (n["x"], n["y"]) for n in result["nodes"]}
    mesh = unary_union([Polygon([xy[u] for u in e["nodes"]]).buffer(0) for e in result["elements"]])
    return slab.difference(unary_union(holes) if holes else Polygon()).difference(mesh).area / 144


def row(floor, params, result, tries, seconds):
    from app import tune
    from rings import params_of
    if result.get("status") != "SUCCEEDED":
        return {**tries, "ok": False, "why": result.get("rejection_reason") or "no mesh came out", "seconds": seconds}
    m = result["metrics"]
    return {**tries, "ok": True, "elements": m["element_count"], "split_bays": m.get("split_bays", 0), "bad_corners": m.get("elements_outside_angle_band", 0),
            "thin_strips": m.get("thin_strips", 0), "not_meshed": round(_not_meshed(floor, params, result)), "broken": sum(n for k, n, _ in tune.hard_items(m, params_of(params), True) if k in WRONG), "seconds": seconds}


def recommend(rows):
    """(index, one line why). First nothing wrong in it, then one element per bay, then shapes, then fewer elements, then more slab covered."""
    ok = [i for i, r in enumerate(rows) if r and r["ok"]]
    if not ok:
        return None, "no try gave a mesh"
    best = min(ok, key=lambda i: (rows[i]["broken"], rows[i]["split_bays"], rows[i]["bad_corners"] + rows[i]["thin_strips"], rows[i]["elements"], rows[i]["not_meshed"], i))
    r, now = rows[best], rows[0]
    if best == 0:
        others = [rows[i] for i in ok if i]
        return best, "The settings now are the best of these." if others else "This is the only try."
    if not now or not now["ok"]:
        return best, "The settings now give no mesh."
    said = [f"{r[k]} {name} against {now[k]}" for k, name in (("broken", "wrong places"), ("split_bays", "split bays"), ("bad_corners", "bad corners"), ("thin_strips", "thin strips"), ("elements", "elements")) if r[k] != now[k]]
    more = r["not_meshed"] - now["not_meshed"]
    return best, "; ".join(said[:3]) + (f". {more:,} sq ft more slab is not meshed." if more > 0 else ".")


def start(p, floor_id, change, request=None):
    """request: column_source, openings, opening_list_id as in run/start, so a try stands on the same ticked openings as a mesh."""
    with service.lock:
        busy = service.active_job()
        if busy:
            raise Refused(f"{busy['story_label']} is still being meshed. Wait for it or cancel it first.", 409)
        tries = plan(p, floor_id, change or {})
        if len(tries) < 2:
            raise Refused("tick at least one other value to try")
        q = service.prepare(p, floor_id, {k: v for k, v in (request or {}).items() if k in ("column_source", "openings", "opening_list_id")})
        job = {"id": uuid.uuid4().hex, "kind": "TRIES", "floor_id": int(floor_id), "story_label": q["floor"]["story_label"], "auto_tune": q["auto"], "state": "RUNNING", "started": time.time(),
               "tries": tries, "rows": [None] * len(tries), "results": [None] * len(tries), "at": 0, "project": p.folder}
        for old in [k for k, j in service.jobs.items() if j.get("kind") == "TRIES"][:-(KEEP - 1) or None]:
            service.jobs.pop(old)
        service.jobs[job["id"]] = job

    def work():
        try:
            for i, t in enumerate(tries):
                if job["state"] != "RUNNING":
                    break
                job["at"] = i
                r = copy.deepcopy({k: q[k] for k in ("params", "extra", "columns", "openings", "columns_on_dummy", "floor_id", "auto", "parent")})
                r["floor"] = q["floor"]
                r["params"].update(opening_snap=t["opening_snap"], **({eng.edge_tol_name(): t["slab_edge_tol"]} if eng.edge_tol_name() else {}))
                r["extra"]["slab_edge_tol"] = t["slab_edge_tol"]
                t0 = time.time()
                job["running"] = f"{job['id']}-{i}"
                out = eng.mesh(job["running"], q["floor"], r["params"], q["auto"])
                if job["state"] != "RUNNING" or out.get("status") == "CANCELLED":
                    break
                r["seconds"] = round(time.time() - t0, 1)
                job["results"][i] = (r, out)
                job["rows"][i] = row(q["floor"], r["params"], out, t, r["seconds"])
        except Exception as e:                   # shown to the user; the trace goes to the window
            import traceback
            traceback.print_exc()
            job.update(state="FAILED", error=f"the search stopped: {e}")
        finally:
            job["ended"] = time.time()
            if job["state"] == "RUNNING":
                job["state"] = "DONE"
    threading.Thread(target=work, daemon=True).start()
    return view(job["id"])


def _job(job_id):
    j = service.jobs.get(job_id)
    if not j or j.get("kind") != "TRIES":
        raise Refused("this search is not there any more", 404)
    return j


def view(job_id):
    j = _job(job_id)
    done = sum(r is not None for r in j["rows"])
    best, why = recommend(j["rows"]) if done else (None, "")
    return {k: j.get(k) for k in ("id", "floor_id", "story_label", "state", "at", "tries", "rows", "error")} | {
        "left": len(j["tries"]) - done, "best": best, "why": why, "elapsed_s": round((j.get("ended") or time.time()) - j["started"])}


def stop(job_id):
    """The finished tries stay in the table."""
    j = _job(job_id)
    with service.lock:
        if j["state"] == "RUNNING":
            j.update(state="CANCELLED", ended=time.time())
            if j.get("running"):
                eng.cancel(j["running"])
    return view(job_id)


def _run(j, i):
    if not 0 <= int(i) < len(j["results"]) or not j["results"][int(i)] or j["results"][int(i)][1].get("status") != "SUCCEEDED":
        raise Refused("this try gave no mesh")
    q, out = j["results"][int(i)]
    result = copy.deepcopy(out)
    params = service._record_openings({**(result.get("params") or q["params"]), **q["extra"], "columns": q["columns"], "run_seconds": q["seconds"]}, q["openings"], result)
    left = service.left_out_report(q["floor"], q["params"], q["extra"].get("slab_edge_tol", 0), result, q["columns_on_dummy"])
    if left:
        params["left_out"] = left
    service._name_dummy_columns(result, q["columns_on_dummy"])
    return service.stored_run(q["floor"], result, params, q["auto"], None, params.get("line_edits") or [])


def show(job_id, i):
    """The mesh of one try, for the plan. Nothing is stored."""
    return _run(_job(job_id), i)


def use(p, job_id, i):
    """The try becomes a run of its level. -> its id"""
    j = _job(job_id)
    if j["project"] != p.folder:
        raise Refused("this search belongs to another project")
    with service.lock:
        return p.add_run(j["floor_id"], _run(j, i))
