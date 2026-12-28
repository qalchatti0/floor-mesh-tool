"""draw_service.py - what the page asks for while it draws: the level with its history, the save of the edits, the measure, Even out,
Copy to like floors and Optimize. The work itself is in drawn.py, evenout.py, copyfloors.py and optimize.py.
"""
from __future__ import annotations

import check_export
import copyfloors
import drawn
import evenout
import optimize
import rings
import service
from project import Refused


def floor_view(p, floor_id):
    """One answer for a change of floor: the level, its history and the mesh shown."""
    lv = drawn.level(p, floor_id)
    lv.settle()
    v = lv.view()
    return {**service.floor_view(p, floor_id), "thick": service.thicknesses(p),
            "loads": {**service.project_loads(p), "of": service.load_names(p.floor(floor_id))}, "drawn": v, "run": service.full_run(p, v["run_id"]) if v["run_id"] is not None else None}


def run_show(p, run_id):
    drawn.level(p, p.floor_of_run(run_id)).settle()
    return {"run": service.full_run(p, run_id)}


def run_start(p, floor_id, request):
    drawn.level(p, floor_id).settle()            # the history of the level is open before its new mesh is stored
    return {"job": service.start_job(p, floor_id, request)}


def push(p, floor_id, events):
    return drawn.level(p, floor_id).take(events or [])


def measure(p, floor_id):
    """The engine's measure of the drawn mesh shown, without the mesh."""
    lv = drawn.level(p, floor_id)
    lv.settle()
    rid = lv.view()["run_id"]
    if rid is None:
        raise Refused("this level shows no mesh")
    r = service.full_run(p, rid)
    return {"run": {k: v for k, v in r.items() if k not in ("nodes", "elements")}}


def delete_run(p, run_id):
    lv = drawn.level(p, p.floor_of_run(run_id))
    cut = lv.drop(int(run_id))
    service.delete_run(p, run_id)
    return {"ok": True, "steps_cut": cut}


def even(p, floor_id, body):
    """Even out: the page sends the mesh it shows, so nothing waits for the save."""
    lv = drawn.level(p, floor_id)
    v = lv.view()
    if v["run_id"] is None:
        raise Refused("this level shows no mesh")
    run = p.run(v["run_id"], int(floor_id))
    m = rings.make(body["mesh"]["nodes"], body["mesh"]["faces"], body["mesh"].get("rim") or ())
    floor = drawn.floor_out(service.floor_of_run(p, int(floor_id), run), v["out"])
    return evenout.even_out(m, floor, run.get("params") or {}, body.get("nodes") or [], v["out"]["col"])


ROUTES = {
    "floor/view": lambda p, b: floor_view(p, b["floor_id"]),
    "run/show": lambda p, b: run_show(p, b["run_id"]),
    "run/list": lambda p, b: {"runs": service.list_runs(p, b["floor_id"]), "map_sources": service.map_sources(p, b["floor_id"])},
    "run/start": lambda p, b: run_start(p, b["floor_id"], b.get("request") or {}),
    "run/delete": lambda p, b: delete_run(p, b["run_id"]),
    "check": lambda p, b: {"lines": check_export.check(p, b["run_id"])},
    "drawn/push": lambda p, b: push(p, b["floor_id"], b.get("events")),
    "drawn/measure": lambda p, b: measure(p, b["floor_id"]),
    "drawn/even": lambda p, b: even(p, b["floor_id"], b),
    "copy/like": lambda p, b: {"floors": copyfloors.like(p, b["floor_id"])},
    "copy/to": lambda p, b: {"done": copyfloors.copy(p, b["floor_id"], [int(f) for f in b.get("targets") or []], bool(b.get("also_delete")))},
    "tries/start": lambda p, b: optimize.start(p, b["floor_id"], b.get("change"), b.get("request")),
    "tries/view": lambda p, b: optimize.view(b["id"]),
    "tries/stop": lambda p, b: optimize.stop(b["id"]),
    "tries/show": lambda p, b: {"run": optimize.show(b["id"], b["i"])},
    "tries/use": lambda p, b: {"run_id": optimize.use(p, b["id"], b["i"])},
}
