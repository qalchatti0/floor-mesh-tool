"""
tune.py - pick the mesh density automatically.

THE PROBLEM IT SOLVES
    "Not too fine, not too coarse" is the subjective part of meshing a floor.
    The engine itself is deterministic; what is subjective is the two numbers
    you feed it: the target element size h, and the snap tolerance s (how far
    a grid line may bend to reach a column).

WHAT THIS IS - AND WHAT IT IS NOT
    This is a SEARCH, the classical-AI kind (Roadmap §5.1): try a fixed list of
    (h, s) pairs, finish the best of them, and keep the one with the lowest
    score (finalist_rank). It is exhaustive over a small grid, so it is
    deterministic too - same floor, same answer, every time.
    It is NOT machine learning (nothing is trained) and NOT the Phase 7
    metaheuristic (which would relax the full-span grid itself).

THE HARD RULES (all measured on the output, see hard_items; the search puts a mesh that passes them first):
    - every column on its own node            (columns_on_node == columns_total)
    - every wall/beam along mesh edges        (segments_fully_on_edges == segments_total)
    - no inverted or non-convex element       (bad_elements == 0)
    - mesh area within AREA_TOL of the slab   (|area_error| <= AREA_TOL, M7)
    - no element corner sharper than MIN_ANGLE or flatter than MAX_ANGLE (M2)
    - no two nodes closer than the minimum node spacing, no zero-length edge (M3)

SCORE in the search (grid-bend-1.7): whether more than 5 % of elements sit outside the 30-150 deg band,
then fewest elements plus KINK_COST per line turning more than KINK_TARGET (30 deg) and KINK_HARD_COST more per
line turning more than KINK_HARD (45 deg, rule M13) - a few extra elements are worth a straighter mesh (Qusay 2026-12-10:
"ok to add shell elements to make things more uniform") - then band count, then the largest smallest angle.
The finished meshes are put in order by finalist_rank: no core rule broken, no element over an opening, no bend over 45 deg and no side over the
limit, then fewest elements plus the prices of split bays, bends, bad shapes and broken rules. What the picked mesh breaks is listed: the search never hides a failure.
"""
from __future__ import annotations

import logging
import math
from dataclasses import replace

from .engine import MAX_ASPECT, Params, mesh_floor

AREA_TOL = 0.015
MIN_ANGLE = 20.0
MAX_ANGLE = 165.0
GAP_WIDTH_MAX = 12.0     # a piece of unmeshed slab wider than this (inscribed, in) breaks the outline rule
OUTLINE_PCT_MAX = 0.05   # unmeshed slab (rims inside cores excluded) / mesh beyond the slab, % of the slab area each
NEW_HARD_CHECKS = True   # False = the pre-1.8 rule set (kinks over 45 / aspect / side limits not checked); golden tests pin this
BAND_SHARE = 0.05   # up to 5% of elements may sit outside 30-150 deg before element count stops winning

SIZES = [300.0, 350.0, 400.0, 450.0, 500.0, 550.0, 600.0]
SNAP_FRACTIONS = [0.3, 0.375, 0.45]
log = logging.getLogger(__name__)
KINK_COST = 2       # elements one line kink over 30 deg is worth in the score (M13)
BROKEN_COST = 6     # elements one broken thing is worth between two finished meshes
KINK_HARD_COST = 6  # ... and one over 45 deg (on top of KINK_COST)
OUTLINE_COST = 2    # ... and one piece of gap or overhang at the slab edge (12 in of width or 0.05 % of the slab) to a step that takes a line out (post.for_fewer)
EDGE_COST = 4       # ... and to the final pick, where no later step can close it any more
SPLIT_COST = 10     # elements one column bay split in two is worth between two finished meshes (owner 12-18: one element per bay, then straight lines,
                    # then near-rectangles, then the fewest elements); what the shape of an element costs is in shape_metrics.bay_price
STOP_COST = 1       # ... and one line that stops at a wall (owner 12-24: allowed, the hand meshes have 38 on the 12 floors), so that it buys something
LEAN_COST = 16      # ... and one line that leans from a slab corner to a column (owner 12-24: the line of the column goes straight on to the slab edge). A shape he turned
                    # down costs more than a split bay: at 6 such a line came back on l02, where the mesh with it had 15 elements and 3 split bays less


def hard_items(m: dict, params: Params | None = None, shape: bool = False) -> list[tuple[str, int, str]]:
    """The hard rules a mesh breaks, as (kind, how many things, text). The one place the rules are written down.
    shape=True adds the shape rules the final-pass judges use (dev 4): no element corner outside 30-150 deg (angle_band), a mesh line
    through every column on a node, both ways (col_lines, the study ruler's R10), and no line leaning from a slab corner to a column (leaning). The parameter search (auto_tune's cheap ranking) and the
    default callers keep the rule set without them, so the pre-dev-4 choices and tests are unchanged."""
    params = params or Params()
    out = []
    if m["columns_on_node"] < m["columns_total"]:
        n = m["columns_total"] - m["columns_on_node"]
        out.append(("columns", n, f"{n} column(s) not on a node"))
    if m["segments_fully_on_edges"] < m["segments_total"]:
        n = m["segments_total"] - m["segments_fully_on_edges"]
        out.append(("walls", n, f"{n} wall/beam(s) not fully on mesh edges"))
    if m["bad_elements"]:
        out.append(("bad_elements", m["bad_elements"], f"{m['bad_elements']} inverted/non-convex element(s)"))
    if abs(m["area_error"]) > AREA_TOL:
        out.append(("area", 1, f"area off by {m['area_error'] * 100:.1f}%"))
    if m["min_angle_deg"] < MIN_ANGLE:
        out.append(("min_angle", 1, f"sharpest corner {m['min_angle_deg']:.0f} deg"))
    if m["max_angle_deg"] > MAX_ANGLE:
        out.append(("max_angle", 1, f"flattest corner {m['max_angle_deg']:.0f} deg"))
    if m["close_node_pairs"]:
        out.append(("close_nodes", m["close_node_pairs"], f"{m['close_node_pairs']} node pair(s) closer than the minimum node spacing"))
    if m["zero_length_edges"]:
        out.append(("zero_edges", m["zero_length_edges"], f"{m['zero_length_edges']} zero-length edge(s)"))
    if NEW_HARD_CHECKS and m.get("hanging_nodes", 0):
        out.append(("hanging", m["hanging_nodes"], f"{m['hanging_nodes']} hanging node(s): elements not connected"))
    if NEW_HARD_CHECKS and m.get("crowded_nodes", 0):
        out.append(("crowded", m["crowded_nodes"], f"{m['crowded_nodes']} node(s) with more than 4 elements"))
    if NEW_HARD_CHECKS and m.get("overlapping_elements", 0):
        out.append(("overlap", m["overlapping_elements"], f"{m['overlapping_elements']} element(s) on top of another element or slab"))
    if NEW_HARD_CHECKS and m.get("kinks_all_over_45", 0):
        out.append(("kinks45", m["kinks_all_over_45"], f"{m['kinks_all_over_45']} line kink(s) over 45 deg"))
    if NEW_HARD_CHECKS and shape and m.get("elements_outside_angle_band", 0):
        out.append(("angle_band", m["elements_outside_angle_band"], f"{m['elements_outside_angle_band']} element(s) with a corner outside 30-150 deg"))
    if NEW_HARD_CHECKS and shape and m.get("columns_lines_both", m["columns_on_node"]) < m["columns_on_node"]:
        n = m["columns_on_node"] - m["columns_lines_both"]
        out.append(("col_lines", n, f"{n} column(s) without a mesh line through them both ways"))
    lean = m.get("leaning_lines", 0) + (0 if params.spokes else m.get("leaning_at_openings", 0))
    if NEW_HARD_CHECKS and shape and lean:
        out.append(("leaning", lean, f"{lean} mesh line(s) leaning from a slab corner to a column"))
    if NEW_HARD_CHECKS and m.get("elements_aspect_over_15", 0):
        out.append(("aspect", m["elements_aspect_over_15"], f"{m['elements_aspect_over_15']} element(s) with aspect over {MAX_ASPECT:g}"))
    if NEW_HARD_CHECKS and m.get("longest_side_interior", 0.0) > params.max_side + 1e-6:
        out.append(("side_interior", 1, f"longest interior side {m['longest_side_interior']:.0f} in over the {params.max_side:g} in limit"))
    if NEW_HARD_CHECKS and m.get("longest_side_edge", 0.0) > params.edge_max_side + 1e-6:
        out.append(("side_edge", 1, f"longest side at the mesh edge {m['longest_side_edge']:.0f} in over the {params.edge_max_side:g} in limit"))
    if NEW_HARD_CHECKS:
        if m.get("wall_ends_ok", 0) < m.get("wall_ends_total", 0):
            n = m["wall_ends_total"] - m["wall_ends_ok"]
            out.append(("wall_ends", n, f"{n} wall end(s) not on a node or an element edge"))
        if m.get("elements_over_openings", 0):
            out.append(("over_openings", m["elements_over_openings"], f"{m['elements_over_openings']} element(s) over an opening"))
        gw, gp = m.get("outline_gap_widest_in", 0.0), m.get("outline_gap_pct", 0.0)
        wide = GAP_WIDTH_MAX if params.edge_tol is None else min(GAP_WIDTH_MAX, max(params.edge_tol, 1.0))
        if gw > wide or gp > OUTLINE_PCT_MAX:
            # the count grows with the width and the area, so a pass that makes a gap bigger is "worse" even if it was already broken
            n = (math.ceil(gw / wide) if gw > wide else 0) + (math.ceil(gp / OUTLINE_PCT_MAX) if gp > OUTLINE_PCT_MAX else 0)
            out.append(("outline_gap", n, f"slab not meshed: {gp:.2f}% of the slab, widest piece {gw:.0f} in"))
        if m.get("outline_over_pct", 0.0) > OUTLINE_PCT_MAX:
            out.append(("outline_over", math.ceil(m["outline_over_pct"] / OUTLINE_PCT_MAX), f"mesh beyond the slab edge: {m['outline_over_pct']:.2f}% of the slab"))
    return out


def hard_checks(m: dict, params: Params | None = None, shape: bool = False) -> list[str]:
    """
    THE hard-check function: every rule a mesh must pass, as a list of what is broken (empty = passes).
    m = the metrics of any mesh (engine result["metrics"] or measure_mesh output); params gives the side limits.
    Rules: columns on nodes, walls on edges, no bad element, area, corner angles 20-165, node spacing, zero-length edges,
    (grid-bend-1.8) no all-node kink over 45 deg, aspect <= MAX_ASPECT, longest side within max_side (interior) /
    edge_max_side (elements on the mesh boundary).
    """
    return [t for _, _, t in hard_items(m, params, shape)]


def broken_rules(m: dict, params: Params | None = None) -> list[str]:
    """What the report of a finished mesh names: the hard checks and the lines that lean from a slab corner to a column."""
    return hard_checks(m, params) + [text for kind, _, text in hard_items(m, replace(params or Params(), spokes=True), True) if kind == "leaning"]


def broken_count(m: dict, params: Params | None = None, shape: bool = False) -> int:
    """How many things break a hard rule (columns off a node, walls off the edges ...), not how many KINDS of rule.
    Each column, wall, bad element, kink over 45 and aspect-over-limit element counts one; the other rules count one each,
    except an outline gap / overhang, which counts one per 12 in of width and per 0.05 % of the slab."""
    return sum(n for _, n, _ in hard_items(m, params, shape))


CORE_KINDS = frozenset({"columns", "walls", "bad_elements", "area", "min_angle", "max_angle", "close_nodes", "zero_edges", "hanging", "overlap"})   # the pre-1.8 rules, connected elements, none on top of another


def core_broken_count(m: dict, params: Params | None = None, shape: bool = False) -> int:
    """Things broken among the pre-1.8 rules (columns, walls, bad elements, area, angles, node spacing). These come BEFORE the
    1.8 rules (kinks, aspect, sides, gaps) in every ranking: a mesh that loses a column is never better than one that has a kink."""
    return sum(n for k, n, _ in hard_items(m, params, shape) if k in CORE_KINDS)


def broken_profile(m: dict, params: Params | None = None, shape: bool = False) -> dict:
    """How many things are broken per KIND of hard rule: {kind: n}. 'No worse' = no kind has more than before."""
    return {k: n for k, n, _ in hard_items(m, params, shape)}


def profile_no_worse(new: dict, cur: dict) -> bool:
    """True when no kind of broken rule has more things broken in `new` than in `cur` (a new kind counts as worse)."""
    return all(n <= cur.get(k, 0) for k, n in new.items())


def ask(judge, xy, quads, cur):
    """judge(xy, quads) for a move that is only wanted when no rule is worse than in cur. A judge that can (post.judge_of) stops measuring as soon as one
    is; the profile then holds that rule, so every 'no worse' says no, as it would after the full measure."""
    return getattr(judge, "against", lambda a, b, _: judge(a, b))(xy, quads, cur)


def _broken_cost(m: dict, params: Params) -> float:
    """What is wrong with a finalist that does not pass, in elements: BROKEN_COST per broken thing (the shape rules included), EDGE_COST per
    piece of gap or overhang at the slab edge, KINK_HARD_COST more per line kink over 45 deg. The shapes have their price in _shape_score.
    With one price for all, a spike at a column weighed no more than one small edge gap (l06_t3: 56 elements with 3 sharp kinks beat 63 with none)."""
    prof = broken_profile(m, params, True)
    prof.pop("leaning", 0)          # priced in _shape_score, whether another rule is broken or not
    edge = sum(n for k, n in prof.items() if k in ("outline_gap", "outline_over"))
    return BROKEN_COST * (sum(prof.values()) - edge) + EDGE_COST * edge + KINK_HARD_COST * m.get("kinks_all_over_45", 0)


def _shape_score(m: dict) -> float:
    return (m["element_count"] + KINK_COST * m.get("kinks_all_over_30", 0) + SPLIT_COST * m.get("split_bays", 0) + LEAN_COST * m.get("leaning_lines", 0)
            + STOP_COST * m.get("wall_stops", 0) + m.get("shape_price", 0.0))


def finalist_rank(m: dict, params: Params) -> tuple:
    """The order of finished meshes: no core rule broken, no element over an opening, no node with more than 4 elements, no bend over 45 deg and no side over the limit, then fewest elements plus the price of split bays, bends, bad
    shapes and what is wrong. A mesh that passes every rule no longer goes before all others (owner's order: one element per bay comes first): on p01 a gap of 48 in at the slab edge
    weighed more than 14 split bays."""
    core = core_broken_count(m, params)
    prof = broken_profile(m, params)
    if "area" in prof and 100.0 * (abs(m["area_error"]) - AREA_TOL) <= m.get("outline_gap_pct", 0.0) + m.get("outline_over_pct", 0.0):
        core -= 1          # what gap and overhang do not explain is within the area rule: that rule is gap minus overhang, so a mesh that overhangs more can pass it: here both are counted on their own (still broken, still priced)
    return core, m.get("elements_over_openings", 0) + m.get("crowded_nodes", 0), m.get("kinks_all_over_45", 0) > 0 or bool({"side_interior", "side_edge"} & set(prof)), _shape_score(m) + _broken_cost(m, params)


NEAR_TIE = 0.01         # finished meshes that break a rule and score within this share of the best are equal: the price of what is broken is an estimate


def best_first(ms: list, params: Params) -> list:
    """The order of these finished meshes (positions in ms), best first: by finalist_rank, but when the best one breaks a rule, the ones that score within
    NEAR_TIE of it are put in order of broken rules away from the slab edge, then elements plus the price of bends, split bays and skewed elements (_shape_score).
    One node a few inches off no longer swaps two meshes."""
    ranks = [finalist_rank(m, params) for m in ms]
    order = sorted(range(len(ms)), key=lambda i: (ranks[i], i))
    if not order or not broken_count(ms[order[0]], params):
        return order
    top = ranks[order[0]]
    near = [i for i in order if ranks[i][:3] == top[:3] and ranks[i][3] <= top[3] * (1.0 + NEAR_TIE)]

    def inside(i):
        return sum(n for k, n in broken_profile(ms[i], params).items() if k not in ("outline_gap", "outline_over"))
    return sorted(near, key=lambda i: (inside(i), _shape_score(ms[i]), ranks[i], i)) + [i for i in order if i not in near]


def broken_kinds(m: dict, params: Params | None = None, shape: bool = False) -> frozenset:
    """Which KINDS of hard rule are broken (a set of short names)."""
    return frozenset(k for k, _, _ in hard_items(m, params, shape))


FINALISTS = 9       # search candidates that get the full treatment (R14 thin-bay merge + final passes)
FINALISTS_TOP = 3   # of them, the top three by the plain score; the rest are the best of each other target size by the kinds score
# The cheap score cannot see what R14 will save (a 581-element grid with thin bays ends at 386, a 554-element one at 434), so besides the
# top three the best cheap candidate of each other target size is finished too. Each is one independent build; they run in parallel worker
# processes when the machine has the cores. The answer never depends on how many workers there are.
CUT_BEST = 3        # the openings are cut into this many finished meshes of the solid slab, the best ones first, and into the grid each was made from
CUT_APART = 1       # ... and into this many of those from the search with split_leaning: its best mesh won on one slab part of 18, its second best on none
JOIN_BEST = 5       # of every separate slab this many different meshes are tried beside the best ones of the other slabs
MAX_WORKERS = 24
WORKER_TIMEOUT = 900      # s; a worker that hangs is stopped and its share is built in this process


def _workers(n: int, long: bool = False) -> int:
    """How many of n jobs run at once. long = jobs of a minute and more: two of them on one core take nearly twice as long each, so there is one for each real core
    (half of what the system counts on a large machine)."""
    import os
    env = os.environ.get("MESH_TUNE_WORKERS")
    if env and env.isdigit():
        return max(1, min(n, int(env)))
    cpus = os.cpu_count() or 1
    return max(1, min(n, MAX_WORKERS, cpus // 2 if long and cpus >= 16 else cpus - 1))


def _do(job: tuple) -> dict:
    """One job of a worker: ("build", floor, params), ("cut", floor, params, result for the solid slab, grid, flip) or ("join", floor, params, results per slab)."""
    what, *a = job
    if what == "build":
        return mesh_floor(*a)
    if what == "join":
        from .engine import join_slabs
        return join_slabs(*a)
    from .cutin import finish
    try:
        return finish(*a, once=a[-1])      # the second order of the sides only when it makes a difference
    except Exception as e:                 # one way to cut the openings that fails is one candidate less, not the end of the run
        from .engine import _rejected
        log.warning("auto_tune: one cut of the openings failed (%s: %s)", type(e).__name__, e, exc_info=True)
        return {**_rejected(f"{type(e).__name__}: {e}"), "failed": True}


def _build_many(floor: dict, params: list) -> list:
    """mesh_floor(floor, p) for every p, in order."""
    return _do_many([("build", floor, p) for p in params])


def _do_many(jobs: list, one_each: bool = False, together: list | None = None) -> list:
    """The result of every job, in order. Parallel in worker processes (app._final_worker) when possible, each worker taking every n-th one, or, with one_each,
    a process for each job (long ones of different length; together = lists of positions, one list for each process, in the order they start); any trouble with a worker falls back to doing its share in this process, so the result is the
    same either way."""
    n = _workers(len(jobs), one_each)
    if n <= 1 or len(jobs) < 2:
        return [_do(j) for j in jobs]
    import os
    import pickle
    import subprocess
    import sys
    from concurrent.futures import ThreadPoolExecutor
    env = {"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", **os.environ}          # else every worker reserves 0.8 GB for threads the engine never uses
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    env["PYTHONPATH"] = root + os.pathsep + env.get("PYTHONPATH", "")

    shares = together or ([[i] for i in range(len(jobs))] if one_each else [range(k, len(jobs), n) for k in range(n)])

    def share(which):
        mine = [jobs[i] for i in which]
        try:
            proc = subprocess.run([sys.executable, "-m", "app._final_worker"], input=pickle.dumps((mine, NEW_HARD_CHECKS), protocol=pickle.HIGHEST_PROTOCOL),
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=root, env=env, check=True, timeout=WORKER_TIMEOUT)
            return pickle.loads(proc.stdout)
        except Exception as e:
            why = (getattr(e, "stderr", None) or b"").decode("utf-8", "replace").strip().splitlines()[-1:]
            log.warning("auto_tune worker %d failed (%s %s); doing its %d jobs in this process", which[0], type(e).__name__, " ".join(why), len(mine))
            return [_do(j) for j in mine]

    out = [None] * len(jobs)
    with ThreadPoolExecutor(max_workers=n) as ex:
        for which, rs in zip(shares, ex.map(share, shares)):
            for i, r in zip(which, rs):
                out[i] = r
    return out


def cut_openings(floor: dict, base: Params, solids: list, best: list | None = None) -> list:
    """The openings cut into the finished meshes of the solid slab (those at the positions `best`, else the first CUT_BEST) and into their grids. Into the meshes with the sides of each
    opening in either order; into the grids in one, for the other never came out better by more than 0.2 of 145 points on 12 floors and made the longest runs.
    Returns [(result, which solid mesh, grid, flip, spokes)], best first by the order of finished meshes: which solid mesh is best says little about the mesh with the openings."""
    ways = [(k, grid, flip) for k in (range(min(CUT_BEST, len(solids))) if best is None else best) for grid in (False, True) if not grid or solids[k].get("plain")
            for flip in ((False,) if grid else (False, True))]
    ways = [(*w, False) for w in ways] + [(k, False, False, True) for k in sorted({w[0] for w in ways})]          # and every mesh once more with Params.spokes
    jobs = [("cut", floor, replace(base, spokes=True) if spokes else base, solids[k], grid, flip) for k, grid, flip, spokes in ways]
    done = _do_many(jobs, one_each=True)
    done = [done[i - 1] if r is None else r for i, r in enumerate(done)]          # None: the same as the first order of the sides (cutin.run)
    good = [(r, *w) for r, w in zip(done, ways) if r["status"] == "SUCCEEDED"]
    if not good:
        return [(done[0], *ways[0])]
    lost = sum(bool(r.get("failed")) for r in done)
    if lost:
        for r in {id(g[0]): g[0] for g in good}.values():
            xs, ys = zip(*((n["x"], n["y"]) for n in r["nodes"]))          # x, y = the middle of the slab: slabs apart each say it for themselves
            r["validation_warnings"] = [{"kind": "OPENING", "uid": "cutting", "reason": f"{lost} of {len(done)} ways to cut the openings failed and were left out",
                                         "x": round((min(xs) + max(xs)) / 2, 1), "y": round((min(ys) + max(ys)) / 2, 1)}, *r.get("validation_warnings", ())]
            if "target" in r:          # one of the warnings that stay when the slabs of a floor are joined
                r["target"] = {**r["target"], "warnings": r["target"]["warnings"] + 1}
    return [good[i] for i in best_first([g[0]["metrics"] for g in good], base)]


def _mesh_of(r: dict) -> tuple:
    return tuple((n["x"], n["y"]) for n in r.get("nodes", ())), tuple(tuple(e["nodes"]) for e in r.get("elements", ()))


def put_together(floor: dict, base: Params, each: list) -> tuple:
    """The meshes of the separate slabs as one floor (engine.join_slabs); each = the finished meshes of every slab, best first. The joint is cleared when they are
    joined, so which mesh of a slab is best depends on the one beside it: the best JOIN_BEST different ones of every slab are tried beside the best of the others,
    and the best floor is picked. Returns (result or None, the mesh used of every slab)."""
    lists = []
    for rs in each:
        first = {}
        for r in rs:
            first.setdefault(_mesh_of(r), r)
        lists.append(list(first.values())[:JOIN_BEST])
    best = [0] * len(lists)
    picks = [best] + [best[:k] + [j] + best[k + 1:] for k, rs in enumerate(lists) for j in range(1, len(rs))]
    used = [[rs[j] for rs, j in zip(lists, c)] for c in picks]
    good = [(r, u) for r, u in zip(_do_many([("join", floor, base, u) for u in used]), used) if r is not None]
    return good[best_first([r["metrics"] for r, _ in good], base)[0]] if good else (None, used[0])


def auto_tune(floor: dict, base: Params | None = None, sizes=None, fractions=None, finalists: int = FINALISTS) -> dict:
    """
    grid-bend-1.8: SEARCH FAST, FINISH THE BEST. Stage 1 tries every (h, s, conflict_aware) in the 1.3 order - columns
    claim their nodes first; only when no candidate passes every rule does stage 2 repeat the search with chains_first
    (wall / beam lines straightened and locked BEFORE the columns claim). Every search build runs with line_merge and
    the final passes OFF (about 0.3 s each). Then up to `finalists` (9) candidates are built again with the user's
    line_merge / post settings (R14 thin-bay merge + app/post.py): the top three by the plain score (core rules, broken
    things, ...) and the best candidate of every other target size by the kinds score (core rules, broken KINDS, ...),
    because the cheap score cannot see what R14 saves. The builds are independent and run in worker processes when the
    machine has cores (_build_many; same answer with 1 worker). The winner is the first of best_first: no core rule broken,
    no bend over 45 deg, then the fewest elements plus the price of bends, split bays, bad shapes and what is broken.
    The user's settings (mesh_core_slab, edge_max_side, max_side, min_strip, widen, opening_growth, fill_size ...)
    are carried unchanged into every candidate, never tuned. Same floor and settings give the same answer.
    Openings (app/cutin.py): the search and the finished meshes are those of the solid slab; the openings are cut into the best few of them, and the winner is
    picked from the meshes WITH the openings (cut_openings). Separate slabs are tuned and cut each on its own; the best few of each are tried side by side (put_together).
    """
    base = base or Params()
    from .slab import prepared
    ready = prepared(floor, base, lambda f, q: auto_tune(f, q, sizes, fractions, finalists))
    if ready is not None:
        return ready
    if base.split_slabs:
        from .engine import better_whole, of_floor, slab_parts
        parts = slab_parts(floor, base)
        if len(parts) > 1:                  # separate slabs: each is tuned on its own, then they are put together
            r, used = put_together(floor, base, [_tuned(f, q, sizes, fractions, finalists) for f, q in zip(parts, of_floor(base, parts))])
            if r is not None:
                tun = [e["tuning"] for e in used]
                lead = max(range(len(used)), key=lambda k: used[k]["metrics"]["slab_area"])
                r["tuning"] = {"trials": [t for u in tun for t in u["trials"]], "chosen": tun[lead]["chosen"], "chosen_per_slab": [u["chosen"] for u in tun],
                               "finalists": [f for u in tun for f in u["finalists"]], "passed_all_rules": not broken_rules(r["metrics"], base)}
            return better_whole(r, lambda: auto_tune(floor, replace(base, split_slabs=False), sizes, fractions, finalists), base, used)
    return _tuned(floor, base, sizes, fractions, finalists)[0]


def _tuned(floor: dict, base: Params, sizes, fractions, finalists: int) -> list:
    """auto_tune for one slab: its finished meshes, best first, each with the report of the search ("tuning")."""
    with_openings, wanted = floor, base
    if floor.get("openings"):
        from .cutin import solid_floor
        floor, base = solid_floor(floor), replace(base, keep_target=True)
    search_base = replace(base, line_merge=False, post_passes=False, beside="")          # the finishing passes clear the joint to the next slab
    trials = []
    ranked = []
    # a line of its own for a column and a slab corner that would else share a leaning one (Params.split_leaning) helps on one floor and costs lines on the next, which
    # shows only in the finished mesh: both ways are searched and finished, and the best of each get their openings
    ways = (False, True) if base.outline_corners else (False,)
    stages = [False, True] if base.chains_first else [False]
    for first in stages:
        if ranked and min(ranked)[0][1] == 0:
            break
        candidates = [(h, f, aware, apart) for apart in ways for h in sizes or SIZES for f in fractions or SNAP_FRACTIONS for aware in (True, False)]
        builds = _build_many(floor, [replace(search_base, target_size=h, snap_tol=round(h * f, 1), conflict_aware=aware, chains_first=first, split_leaning=apart)
                                     for h, f, aware, apart in candidates])
        for (h, f, aware, apart), r in zip(candidates, builds):
            # both ways of placing the grid lines are candidates: keeping close columns on separate
            # lines (grid-bend-1.3) saves columns on some floors, costs extra lines on others
            p = replace(search_base, target_size=h, snap_tol=round(h * f, 1), conflict_aware=aware, chains_first=first, split_leaning=apart)
            if r["status"] != "SUCCEEDED":
                continue
            m = r["metrics"]
            broken = hard_checks(m, base)
            # lexicographic score: how many things are broken; then whether more than BAND_SHARE of the
            # elements sit outside the 30-150 deg band; then element count (M8: the hand
            # mesh is about one element per column bay) plus a cost per line kink over 30 deg (all nodes), then band count, then angle.
            over = m["elements_outside_angle_band"] > BAND_SHARE * m["element_count"]
            tail = (m["element_count"] + KINK_COST * m.get("kinks_all_over_30", m.get("kinks_over_30", 0)),
                    m["elements_outside_angle_band"], -m["min_angle_deg"])
            score = (core_broken_count(m, base), broken_count(m, base), over) + tail
            kscore = (core_broken_count(m, base), len(broken_kinds(m, base)), over) + tail   # kinds, not things: R14 fixes many aspect elements at once
            trials.append({"target_size": h, "snap_tol": p.snap_tol, "conflict_aware": aware, "chains_first": first, "split_leaning": apart,
                           "element_count": m["element_count"],
                           "min_angle_deg": m["min_angle_deg"], "max_angle_deg": m["max_angle_deg"],
                           "elements_outside_angle_band": m["elements_outside_angle_band"], "area_error": m["area_error"],
                           "kinks_over_30": m.get("kinks_over_30", 0), "kinks_over_45": m.get("kinks_over_45", 0),
                           "kinks_all_over_30": m.get("kinks_all_over_30", 0),
                           "rect_share": m.get("rect_share"),
                           "broken_rules": broken})
            ranked.append((score, len(ranked), p, r, kscore))
    if not ranked:
        return [{"status": "REJECTED", "rejection_reason": "no parameter pair produced a mesh", "trials": trials}]
    ranked.sort(key=lambda t: t[:2])
    finals = []
    if base.line_merge or base.post_passes:
        # the top `finalists_top` by the plain score, then the best of every other target size by the kinds score. Two settings that gave the same mesh count once.
        picked, seen, sizes_seen, large = [], set(), set(), []

        def take(p, r):
            mesh = _mesh_of(r)
            if mesh not in seen:
                seen.add(mesh)
                picked.append(p)
                large.append(len(r["elements"]))
                sizes_seen.add(p.target_size)
        for apart in ways:
            mine, had = [t for t in ranked if t[2].split_leaning == apart], len(picked)
            sizes_seen.clear()
            for _, _, p, r, _ in mine:
                if len(picked) - had >= min(FINALISTS_TOP, max(1, finalists)):
                    break
                take(p, r)
            for _, _, p, r, _ in sorted(mine, key=lambda t: (t[4], t[1])):
                if len(picked) - had >= max(1, finalists):
                    break
                if p.target_size not in sizes_seen:
                    take(p, r)
        picked = [replace(p, line_merge=base.line_merge, post_passes=base.post_passes, beside=base.beside, draft=with_openings is not floor) for p in picked]
        order = [[k] for k in sorted(range(len(picked)), key=lambda k: -large[k])]          # the longest builds start first; the order of the results stays
        for q, r in zip(picked, _do_many([("build", floor, q) for q in picked], one_each=True, together=order)):
            if r["status"] == "SUCCEEDED":
                m = r["metrics"]
                finals.append(((core_broken_count(m, base), broken_count(m, base), m["element_count"] + KINK_COST * m.get("kinks_all_over_30", 0)), len(finals), q, r))

    if not finals:
        finals = [((core_broken_count(r["metrics"], base), broken_count(r["metrics"], base), 0), 0, replace(p, line_merge=base.line_merge, post_passes=base.post_passes), r)
                  for _, _, p, r, _ in ranked[:1]]
    finals = [finals[i] for i in best_first([t[3]["metrics"] for t in finals], base)]
    about = [{"target_size": q.target_size, "snap_tol": q.snap_tol, "conflict_aware": q.conflict_aware, "chains_first": q.chains_first, "split_leaning": q.split_leaning, "broken": k[1], "core_broken": k[0],
              "score": k[2], "element_count": r["metrics"]["element_count"], "split_bays": r["metrics"].get("split_bays"),
              "skewed_elements": r["metrics"].get("skewed_elements")} for k, _, q, r in finals]

    def reported(r, k, **more):
        """r, made with the settings of finalist k, with the report of the search."""
        return {**r, "tuning": {"trials": trials, "chosen": {a: about[k][a] for a in ("target_size", "snap_tol", "conflict_aware", "chains_first", "split_leaning")}, "finalists": about,
                                **more, "passed_all_rules": not broken_rules(r["metrics"], base)}}
    if with_openings is floor:
        return [reported(t[3], k) for k, t in enumerate(finals)]
    best = sorted(k for apart in ways for k in [k for k, t in enumerate(finals) if t[2].split_leaning == apart][:CUT_APART if apart else CUT_BEST])
    cuts = cut_openings(with_openings, wanted, [t[3] for t in finals], best)
    if cuts[0][0]["status"] != "SUCCEEDED":
        return [cuts[0][0]]
    tried = [{"finalist": k, "from_grid": grid, "level_sides_first": flip, "spokes": spokes, "element_count": r["metrics"]["element_count"], "split_bays": r["metrics"].get("split_bays"),
              "broken": broken_count(r["metrics"], base)} for r, k, grid, flip, spokes in cuts]
    return [reported(r, k, cuts=tried) for r, k, *_ in cuts]
