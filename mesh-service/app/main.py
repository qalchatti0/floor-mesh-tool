"""
main.py - the HTTP face of the mesher. Stateless: no database, no auth, no
files. A floor goes in, a mesh comes out. The Node backend owns everything
else (Roadmap Phase 3 scope cap).

    GET  /health   -> {"ok": true, "engine_version": ...}
    POST /mesh     -> one deterministic run, or an auto-tuned one if auto_tune=true; with a job_id it can be cancelled
    POST /cancel/{job_id} -> stop that run
    POST /layout   -> is the layout of floor B the same as floor A? (read only)
    POST /map      -> copy the mesh of floor A onto floor B (same layout), or REJECTED with the reason
"""
from fastapi import FastAPI

from . import runjob
from .engine import ENGINE_VERSION, Params, mesh_floor
from .mapping import layout_compare, map_mesh
from .models import LayoutRequest, MapRequest, MeshRequest
from .tune import auto_tune, broken_rules

app = FastAPI(title="Floor Mesh Service", version=ENGINE_VERSION)


@app.get("/health")
def health():
    return {"ok": True, "engine_version": ENGINE_VERSION}


def build(floor: dict, pr: dict, auto: bool) -> dict:
    """The engine call behind /mesh; pr = MeshParams as a dict."""
    params = Params(**pr)
    result = auto_tune(floor, params) if auto else mesh_floor(floor, params)
    # the engine's params echo predates the user settings; keep them on the run so a copy to another level uses the same ones
    if "params" in result:
        result["params"].update({k: pr[k] for k in ("mesh_core_slab", "edge_max_side", "min_strip", "wall_stops") if k in pr})
    if result.get("status") == "SUCCEEDED":          # the rules this mesh breaks, in words, for the run report
        result["metrics"]["broken_rules"] = broken_rules(result["metrics"], params)
    return result


@app.post("/mesh")
def mesh(req: MeshRequest):
    floor, pr = req.floor.model_dump(), req.params.model_dump()
    return runjob.run(req.job_id, floor, pr, req.auto_tune) if req.job_id else build(floor, pr, req.auto_tune)


@app.post("/cancel/{job_id}")
def cancel(job_id: str):
    return {"cancelled": runjob.cancel(job_id)}


@app.post("/layout")
def layout(req: LayoutRequest):
    return layout_compare(req.floor_a.model_dump(), req.floor_b.model_dump())


@app.post("/map")
def map_(req: MapRequest):
    # a different layout is an answer, not an error: status REJECTED with the differences in "mapping" (like mesh_floor)
    params = Params(**req.params.model_dump())
    result = map_mesh(req.source_mesh.model_dump(), req.source_floor.model_dump(), req.target_floor.model_dump(), params)
    if result.get("status") == "SUCCEEDED":
        result["metrics"]["broken_rules"] = broken_rules(result["metrics"], params)
    return result
