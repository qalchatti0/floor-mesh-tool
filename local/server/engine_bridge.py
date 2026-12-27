"""engine_bridge.py - mesh-service/app used as it is, by import. No engine rule is written here.

Every call goes through the same pydantic models as the mesh service's HTTP face, so the engine gets exactly what it gets
from the web app.
"""
from __future__ import annotations

import json
import os
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SERVICE = os.path.join(REPO, "mesh-service")
if SERVICE not in sys.path:
    sys.path.insert(0, SERVICE)

from app import runjob                                                      # noqa: E402
from app.engine import ENGINE_VERSION, Params                              # noqa: E402,F401
from app.main import layout as _layout, map_ as _map                       # noqa: E402
from app.models import LayoutRequest, MapRequest, MeshParams, MeshRequest  # noqa: E402

# names the slab edge tolerance may come under in a later engine (the engine at de6156e has none)
EDGE_TOL_NAMES = ("slab_edge_tol", "slab_edge_tolerance", "edge_tol", "edge_tolerance")


def edge_tol_name():
    return next((n for n in EDGE_TOL_NAMES if n in MeshParams.model_fields), None)


# engine.Params takes these, the service's MeshParams does not: they go past its model to main.build
ENGINE_ONLY = ("wall_stops",)


def mesh_params(values: dict) -> dict:
    return {**MeshParams(**values).model_dump(), **{k: values[k] for k in ENGINE_ONLY if k in values}}


def _clean(result: dict) -> dict:
    return json.loads(json.dumps(result))          # as it arrives over HTTP


def mesh(job_id: str, floor: dict, params: dict, auto: bool) -> dict:
    """In a child process, so it can be cancelled."""
    req = MeshRequest(floor=floor, params=params, auto_tune=auto)
    pr = {**req.params.model_dump(), **{k: params[k] for k in ENGINE_ONLY if k in params}}
    return _clean(runjob.run(job_id, req.floor.model_dump(), pr, req.auto_tune))


def cancel(job_id: str) -> bool:
    return runjob.cancel(job_id)


def layout(floor_a: dict, floor_b: dict) -> dict:
    return _clean(_layout(LayoutRequest(floor_a=floor_a, floor_b=floor_b)))


def copy_mesh(source_floor: dict, source_mesh: dict, target_floor: dict, params: dict) -> dict:
    return _clean(_map(MapRequest(source_floor=source_floor, source_mesh=source_mesh, target_floor=target_floor, params=params)))
