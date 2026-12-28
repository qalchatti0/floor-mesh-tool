import contextlib
import json
import os
import sys
import time

import pytest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..")))
os.environ.setdefault("MESH_TUNE_WORKERS", "2")      # the suite itself runs in parallel: 16 tests x 10 workers would swamp the machine
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MESH_CACHE_DIR", os.path.join(HERE, ".mesh_cache"))      # finished meshes, keyed by engine files + floor + settings (app/meshcache.py)
FIXTURES = os.path.abspath(os.path.join(HERE, "..", "..", "fixtures"))


# ---------------------------------------------------------------- one tuner run per cache key, also across xdist workers
@contextlib.contextmanager
def _file_lock(path):
    """An OS lock on a file: it is released when the holder closes it or dies, so a killed run leaves nothing stuck."""
    with open(path, "a+b") as f:
        while True:
            try:
                f.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                time.sleep(1.0)
        try:
            yield
        finally:
            f.seek(0)
            if os.name == "nt":
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(f, fcntl.LOCK_UN)


def _build_once():
    """meshcache.tuned alone lets two workers that miss at the same moment both run the tuner. Here the first builds and the others wait for its file.
    The key is meshcache's own (every engine file, the floor, the settings), so a changed engine is built again. Tests that call auto_tune / mesh_floor
    themselves (determinism, input unchanged) are not touched."""
    from app import meshcache
    plain = meshcache.tuned
    if getattr(plain, "_builds_once", False):
        return

    def tuned(floor, params=None):
        folder = os.environ.get("MESH_CACHE_DIR")
        if not folder:
            return plain(floor, params)
        from app.engine import Params
        params = params or Params()
        name = meshcache.key("auto_tune", floor, params)
        if os.path.exists(os.path.join(folder, name + ".pickle")):
            return plain(floor, params)
        os.makedirs(folder, exist_ok=True)
        with _file_lock(os.path.join(folder, name + ".lock")):
            return plain(floor, params)

    tuned._builds_once = True
    meshcache.tuned = tuned


_build_once()


def load(kind, story):
    with open(os.path.join(FIXTURES, kind, f"floor_{story}.json")) as f:
        return json.load(f)


def pytest_configure(config):
    config.addinivalue_line("markers", "slow: takes more than about 30 s (R14 on a large floor)")
    config.addinivalue_line("markers", "xdist_group(name): tests that share one cached build run on the same worker")
    if getattr(config.option, "dist", "no") != "no" and hasattr(config.option, "loadscopereorder"):
        config.option.loadscopereorder = False      # xdist would put the groups with most tests first; the order below (longest first) is kept instead


def _group(it):
    """The xdist group of a test: tests that read the same cached build share one. None: a unit of its own."""
    mod = it.module.__name__.split(".")[-1]
    args = it.callspec.params if hasattr(it, "callspec") else {}
    story, name = args.get("story"), getattr(it, "originalname", it.name)
    if mod in ("test_shape_rules", "test_opening_growth") and story:
        return f"{mod}-{story}-{args.get('pct', '')}"
    # auto_tune of the gravity floor with the pre-1.8 pin: the same build in all three modules
    if story and (mod == "test_mesh_rules"
                  or (mod == "test_fixed_geometry" and name in ("test_columns_counted_have_a_node_at_their_exact_input_position",
                                                               "test_walls_counted_covered_have_edges_on_their_exact_input_coordinates"))
                  or (mod == "test_engine" and name == "test_real_gravity_floor_meets_every_hard_rule")):
        return f"pin-{story}"
    # module fixtures that build a mesh: without a group every worker that gets one of their tests builds it again
    if mod == "test_rules_1_8" and "p02" in it.fixturenames:
        return "rules-p02"
    if mod == "test_mapping" and "p02" in it.fixturenames:
        return "map-p02"
    if mod == "test_openings" and {"solid", "one_hole"} & set(it.fixturenames):
        return "openings-fixtures"
    return None


# Rough cost of a unit in full tuner runs (R14 + final passes) of one floor; a search-only run (the pre-1.8 pin) counts as 0.3.
FLOOR_SIZE = {"p01": 1.3, "l00": 1.25, "l02": 1.15, "p03": 1.1, "p04": 1.1, "p02": 1.0, "l01": 0.9, "l03": 0.9, "l04": 0.9,
              "l05_t1t2": 0.6, "l05_t3": 0.4, "l06_t3": 0.6}


# Long single builds outside the whole-floor tunes, from a timed run on a loaded PC (seconds / 1000): a test or the group of a fixture.
MEASURED = {"rules-p02": 0.8, "test_r14_rebuild_budget_stops_the_sweep_and_keeps_a_valid_mesh": 0.33,
            "test_the_edge_passes_stay_out_of_a_drawn_opening_when_openings_grow": 0.32, "test_gate_b_p01_with_the_prototype_settings": 0.25,
            "test_old_flags_give_a_different_mesh_than_the_defaults": 0.21, "map-p02": 0.21, "test_widening_raises_the_narrowest_strip": 0.19,
            "openings-fixtures": 0.18, "test_edge_max_side_560_gives_fewer_or_equal_elements_than_520": 0.16, "test_two_openings_in_any_order": 0.13,
            "test_m0_the_final_passes_never_drop_a_sharp_slab_corner_node": 0.1, "test_core_off_removes_only_cores_without_inner_walls": 0.1,
            "test_both_ways_start_from_the_same_mesh_also_after_an_opening_is_cut": 0.09, "test_all_openings_of_a_slab_are_cut_in_one_go": 0.07,
            "test_post_passes_never_move_a_column_or_a_wall": 0.06}


def _cost(it):
    mod = it.module.__name__.split(".")[-1]
    args = it.callspec.params if hasattr(it, "callspec") else {}
    size, name = FLOOR_SIZE.get(args.get("story"), 1.0), getattr(it, "originalname", it.name)
    if name == "test_against_the_hand_made_p3d_floors":
        return 3.0                                              # ten search-only tunes, one after the other
    if mod == "test_opening_growth":
        if "pct" in args:
            return size * (2.0 if args["pct"] == 10 else 1.0)    # the 10 % group also builds the 0 % mesh
        return 0.3 * size if "story" in args else 0.0
    if mod == "test_shape_rules" and "story" in args:
        return size
    if _group(it) and _group(it).startswith("pin-"):
        return 0.3 * size
    if name == "test_the_input_floor_is_never_changed_by_auto_tune":
        return 0.3 * size
    return MEASURED.get(_group(it) or name, 0.0)


def _longest_first(items):
    """Order the units (groups and single tests) for xdist: the longest first, so none of them starts last and holds up the run.
    Each worker is handed two units at the start; the second round is taken from the cheapest, so no long unit waits behind another."""
    units = {}
    for i, it in enumerate(items):
        units.setdefault(_group(it) or i, []).append(it)
    ranked = sorted(units.values(), key=lambda u: -max(_cost(it) for it in u))       # stable: equal cost keeps the collection order
    n = int(os.environ.get("PYTEST_XDIST_WORKER_COUNT", "1"))
    if len(ranked) > 3 * n:
        ranked = ranked[:n] + ranked[-n:] + ranked[n:-n]
    out = []
    for u in ranked:
        # a 20 % group reads the 0 % mesh last: by then the 10 % group has usually built it
        u.sort(key=lambda it: getattr(it, "originalname", "") == "test_no_opening_ever_shrinks" and it.callspec.params["pct"] == 20)
        out.extend(u)
    items[:] = out


def pytest_collection_modifyitems(config, items):
    """Parallel runs (pytest -n 10 --dist loadgroup): tests that read the same cached build stay on one worker, and the long builds start first.
    Without pytest-xdist nothing changes."""
    for it in items:
        key = _group(it)
        if key:
            it.add_marker(pytest.mark.xdist_group(key))
    if hasattr(config, "workerinput"):
        _longest_first(items)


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
