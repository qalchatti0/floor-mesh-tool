"""
main.py - the HTTP face of the mesher. Stateless: no database, no auth, no
files. A floor goes in, a mesh comes out. The Node backend owns everything
else (Roadmap Phase 3 scope cap).

    GET  /health   -> {"ok": true, "engine_version": ...}
    POST /mesh     -> one deterministic run, or an auto-tuned one if auto_tune=true
"""
from fastapi import FastAPI

from .engine import ENGINE_VERSION, Params, mesh_floor
from .models import MeshRequest
from .tune import auto_tune

app = FastAPI(title="Floor Mesh Service", version=ENGINE_VERSION)


@app.get("/health")
def health():
    return {"ok": True, "engine_version": ENGINE_VERSION}


@app.post("/mesh")
def mesh(req: MeshRequest):
    floor = req.floor.model_dump()
    pr = req.params.model_dump()
    params = Params(**pr)
    if req.auto_tune:
        return auto_tune(floor, params)
    return mesh_floor(floor, params)
