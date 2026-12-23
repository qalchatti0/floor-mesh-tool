import json
import os
import sys

import pytest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..")))
os.environ.setdefault("MESH_TUNE_WORKERS", "2")      # the suite itself runs in parallel: 16 tests x 10 workers would swamp the machine
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MESH_CACHE_DIR", os.path.join(HERE, ".mesh_cache"))      # finished meshes, keyed by engine files + floor + settings (app/meshcache.py)
FIXTURES = os.path.abspath(os.path.join(HERE, "..", "..", "fixtures"))


def load(kind, story):
    with open(os.path.join(FIXTURES, kind, f"floor_{story}.json")) as f:
        return json.load(f)


def pytest_configure(config):
    config.addinivalue_line("markers", "slow: takes more than about 30 s (R14 on a large floor)")
    config.addinivalue_line("markers", "xdist_group(name): tests that share one cached build run on the same worker")


def pytest_collection_modifyitems(items):
    """Parallel runs (pytest -n 16 --dist loadgroup): tests that read the same cached build stay on one worker, so no floor is built
    twice. Without pytest-xdist the marks do nothing."""
    for it in items:
        mod = it.module.__name__.split(".")[-1]
        args = it.callspec.params if hasattr(it, "callspec") else {}
        if mod in ("test_mesh_rules", "test_shape_rules", "test_opening_growth") and "story" in args:
            key = f"{mod}-{args['story']}-{args.get('pct', '')}"
        elif mod == "test_rules_1_8" and "p02" in it.fixturenames:
            key = "rules-p02"
        else:
            continue
        it.add_marker(pytest.mark.xdist_group(key))


@pytest.fixture
def rect_floor():
    """A 1200 x 800 in slab with one column in the middle and one wall on its left edge."""
    return {
        "story_label": "TEST",
        "points": [
            {"uid": "1", "x": 0, "y": 0}, {"uid": "2", "x": 1200, "y": 0},
            {"uid": "3", "x": 1200, "y": 800}, {"uid": "4", "x": 0, "y": 800},
        ],
        "shells": [{"uid": "S1", "vertices": ["1", "2", "3", "4"], "section": "SLAB_A"}],
        "plan_columns": [{"uid": "C1", "x": 610, "y": 395, "section": "COL"}],
        "plan_segments": [{"uid": "W1", "kind": "WALL", "x1": 0, "y1": 100, "x2": 0, "y2": 700}],
    }


# Pre-1.8 test modules check the old rules / geometry on many floors; the R14 sweep and the final passes (1.8 defaults) only
# add minutes there. They run with both switched off (line_merge=False, post_passes=False) - no assertion is changed. The 1.8
# rules are covered in test_rules_1_8.py with the real defaults (P01 / P1M gates are marked slow).
# test_opening_growth is NOT pinned (dev session 3): its hard-rule tests check the full 1.8 rule list and must run the engine as shipped
# (R14 + post passes). Its golden digest and unit tests pass their old flags explicitly, so they never needed the pin.
PRE_18_MODULES = {"test_engine", "test_fixed_geometry", "test_mesh_rules", "test_shape_rules"}


@pytest.fixture(autouse=True)
def _pin_pre_18_speed_switches(request):
    if request.module.__name__.split(".")[-1] not in PRE_18_MODULES:
        yield
        return
    from dataclasses import fields
    from app.engine import Params
    names = [f.name for f in fields(Params)]
    saved = Params.__init__.__defaults__
    d = list(saved)
    off = len(names) - len(d)
    for n in ("line_merge", "post_passes"):
        d[names.index(n) - off] = False
    pins = os.environ.get("PIN_OLD", "")       # experiment switch: "all" or a comma list of 1.8 flags to put back to the old value
    pins = {"fill_size", "hole_tight", "straight_last", "outline_snap", "hard"} if pins == "all" else set(pins.split(","))
    for n, v in (("fill_size", 0.0), ("hole_tight", 0.0), ("straight_last", False), ("outline_snap", False)):
        if n in pins:
            d[names.index(n) - off] = v
    Params.__init__.__defaults__ = tuple(d)
    from app import tune
    saved_hard = tune.NEW_HARD_CHECKS
    if "hard" in pins:
        tune.NEW_HARD_CHECKS = False
    try:
        yield
    finally:
        Params.__init__.__defaults__ = saved
        tune.NEW_HARD_CHECKS = saved_hard
