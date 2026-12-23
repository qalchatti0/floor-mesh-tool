"""
meshcache.py - finished meshes on disk, so a floor is not built twice with the same engine.

Off unless MESH_CACHE_DIR names a folder; used by the checks and the studies, not by the app. The key is every engine file, the floor, the
settings and the library versions: any change of the engine makes a new key.
"""
from __future__ import annotations

import glob
import hashlib
import json
import os
import pickle
import tempfile
from dataclasses import asdict

HERE = os.path.dirname(os.path.abspath(__file__))
_engine = None


def _engine_key():
    global _engine
    if _engine is None:
        import numpy
        import shapely
        h = hashlib.sha256(f"{shapely.__version__} {shapely.geos_version} {numpy.__version__}".encode())
        for f in sorted(glob.glob(os.path.join(HERE, "*.py"))):
            if os.path.basename(f) not in ("main.py", "models.py", "runjob.py", "meshcache.py"):      # these only pass the engine's answer on
                h.update(os.path.basename(f).encode())
                h.update(open(f, "rb").read())
        _engine = h.hexdigest()
    return _engine


def key(what, floor, params, extra=()):
    from . import tune
    return hashlib.sha256(json.dumps([what, _engine_key(), floor, asdict(params), tune.NEW_HARD_CHECKS, list(extra)], sort_keys=True, default=str).encode()).hexdigest()


def tuned(floor, params=None):
    """auto_tune(floor, params), from the disk when this engine has built it before."""
    from .engine import Params
    from .tune import auto_tune
    params = params or Params()
    folder = os.environ.get("MESH_CACHE_DIR")
    if not folder:
        return auto_tune(floor, params)
    path = os.path.join(folder, key("auto_tune", floor, params) + ".pickle")
    if os.path.exists(path):
        with open(path, "rb") as f:
            return pickle.load(f)
    r = auto_tune(floor, params)
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder)
    with os.fdopen(fd, "wb") as f:
        pickle.dump(r, f)
    os.replace(tmp, path)
    return r
