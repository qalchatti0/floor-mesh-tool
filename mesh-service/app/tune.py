"""
tune.py - pick the mesh density automatically.

THE PROBLEM IT SOLVES
    "Not too fine, not too coarse" is the subjective part of meshing a floor.
    The engine itself is deterministic; what is subjective is the two numbers
    you feed it: the target element size h, and the snap tolerance s (how far
    a grid line may bend to reach a column).

WHAT THIS IS - AND WHAT IT IS NOT
    This is a SEARCH, the classical-AI kind (Roadmap §5.1): try a fixed list of
    (h, s) pairs, throw away every mesh that breaks a hard rule, and keep the
    one with the fewest elements. It is exhaustive over a small grid, so it is
    deterministic too - same floor, same answer, every time.
    It is NOT machine learning (nothing is trained) and NOT the Phase 7
    metaheuristic (which would relax the full-span grid itself).

THE RULES A CANDIDATE MUST PASS (all measured on the output):
    - every column on its own node            (columns_on_node == columns_total)
    - every wall/beam along mesh edges        (segments_fully_on_edges == segments_total)
    - no inverted or non-convex element       (bad_elements == 0)
    - mesh area within AREA_TOL of the slab   (|area_error| <= AREA_TOL, M7)
    - no element corner sharper than MIN_ANGLE or flatter than MAX_ANGLE (M2)
    - no two nodes closer than the minimum node spacing, no zero-length edge (M3)

SCORE among the survivors (grid-bend-1.7): whether more than 5 % of elements sit outside the 30-150 deg band,
then fewest elements plus KINK_COST per line turning more than KINK_TARGET (30 deg) and KINK_HARD_COST more per
line turning more than KINK_HARD (45 deg, rule M13) - a few extra elements are worth a straighter mesh (Qusay 2026-12-10:
"ok to add shell elements to make things more uniform") - then band count, then the largest smallest angle.
If none survive, the least-bad one is returned with its broken rules listed -
the search never hides a failure.
"""
from __future__ import annotations

from dataclasses import replace

from .engine import Params, mesh_floor

AREA_TOL = 0.015
MIN_ANGLE = 20.0
MAX_ANGLE = 165.0
BAND_SHARE = 0.05   # up to 5% of elements may sit outside 30-150 deg before element count stops winning

SIZES = [300.0, 350.0, 400.0, 450.0, 500.0, 550.0, 600.0]
SNAP_FRACTIONS = [0.3, 0.375, 0.45]
KINK_COST = 2       # elements one line kink over 30 deg is worth in the score (M13)
KINK_HARD_COST = 6  # ... and one over 45 deg (on top of KINK_COST)


def broken_rules(m: dict) -> list[str]:
    out = []
    if m["columns_on_node"] < m["columns_total"]:
        out.append(f"{m['columns_total'] - m['columns_on_node']} column(s) not on a node")
    if m["segments_fully_on_edges"] < m["segments_total"]:
        out.append(f"{m['segments_total'] - m['segments_fully_on_edges']} wall/beam(s) not fully on mesh edges")
    if m["bad_elements"]:
        out.append(f"{m['bad_elements']} inverted/non-convex element(s)")
    if abs(m["area_error"]) > AREA_TOL:
        out.append(f"area off by {m['area_error'] * 100:.1f}%")
    if m["min_angle_deg"] < MIN_ANGLE:
        out.append(f"sharpest corner {m['min_angle_deg']:.0f} deg")
    if m["max_angle_deg"] > MAX_ANGLE:
        out.append(f"flattest corner {m['max_angle_deg']:.0f} deg")
    if m["close_node_pairs"]:
        out.append(f"{m['close_node_pairs']} node pair(s) closer than the minimum node spacing")
    if m["zero_length_edges"]:
        out.append(f"{m['zero_length_edges']} zero-length edge(s)")
    return out


def broken_count(m: dict) -> int:
    """How many things break a hard rule (columns off a node, walls off the edges ...), not how many KINDS of rule."""
    return (m["columns_total"] - m["columns_on_node"]) + (m["segments_total"] - m["segments_fully_on_edges"]) +         m["bad_elements"] + (1 if abs(m["area_error"]) > AREA_TOL else 0) +         (1 if m["min_angle_deg"] < MIN_ANGLE else 0) + (1 if m["max_angle_deg"] > MAX_ANGLE else 0) +         m["close_node_pairs"] + m["zero_length_edges"]


def auto_tune(floor: dict, base: Params | None = None, sizes=None, fractions=None) -> dict:
    """
    Two stages (grid-bend-1.4). Stage 1 tries every (h, s, conflict_aware) in the 1.3 order - columns claim
    their nodes first. Only when no candidate there passes every rule does stage 2 repeat the search with
    chains_first (wall / beam lines straightened and locked BEFORE the columns claim), which keeps a
    column beside a wall from dragging the wall's nodes off its line at the cost of extra grid lines.
    A floor that already passes is therefore meshed exactly as before.
    opening_growth (grid-bend-1.6) is the user's value: it is carried unchanged into every candidate, never tuned.
    """
    base = base or Params()
    trials = []
    best = None
    stages = [False, True] if base.chains_first else [False]
    for first in stages:
        if best is not None and best[0][0] == 0:
            break
        candidates = [(h, f, aware) for h in sizes or SIZES for f in fractions or SNAP_FRACTIONS for aware in (True, False)]
        for h, f, aware in candidates:
            # both ways of placing the grid lines are candidates: keeping close columns on separate
            # lines (grid-bend-1.3) saves columns on some floors, costs extra lines on others
            p = replace(base, target_size=h, snap_tol=round(h * f, 1), conflict_aware=aware, chains_first=first)
            r = mesh_floor(floor, p)
            if r["status"] != "SUCCEEDED":
                continue
            m = r["metrics"]
            broken = broken_rules(m)
            # lexicographic score: how many things are broken; then whether more than BAND_SHARE of the
            # elements sit outside the 30-150 deg band; then element count (M8: the hand
            # mesh is about one element per column bay), then band count, then angle.
            # A strict "fewest out-of-band first" doubles the element count for a
            # handful of 150-160 deg corners, which the hand mesh does not do.
            over = m["elements_outside_angle_band"] > BAND_SHARE * m["element_count"]
            score = (broken_count(m), over,
                     m["element_count"] + KINK_COST * m.get("kinks_over_30", 0) + KINK_HARD_COST * m.get("kinks_over_45", 0),
                     m["elements_outside_angle_band"], -m["min_angle_deg"])
            trials.append({"target_size": h, "snap_tol": p.snap_tol, "conflict_aware": aware, "chains_first": first,
                           "element_count": m["element_count"],
                           "min_angle_deg": m["min_angle_deg"], "max_angle_deg": m["max_angle_deg"],
                           "elements_outside_angle_band": m["elements_outside_angle_band"], "area_error": m["area_error"],
                           "kinks_over_30": m.get("kinks_over_30", 0), "kinks_over_45": m.get("kinks_over_45", 0),
                           "rect_share": m.get("rect_share"),
                           "broken_rules": broken})
            if best is None or score < best[0]:
                best = (score, p, r)
    if best is None:
        return {"status": "REJECTED", "rejection_reason": "no parameter pair produced a mesh", "trials": trials}
    _, p, r = best
    r["tuning"] = {"trials": trials, "chosen": {"target_size": p.target_size, "snap_tol": p.snap_tol, "conflict_aware": p.conflict_aware,
                                                 "chains_first": p.chains_first},
                   "passed_all_rules": best[0][0] == 0}
    return r
