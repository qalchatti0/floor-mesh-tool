"""
engine.py - the deterministic floor mesher.

WHAT IT DOES, IN ONE PARAGRAPH
    Takes one story's coarse slab polygons, its columns, and its walls/beams,
    and returns a conforming quad mesh where every column sits on a mesh node
    and every wall or beam runs along mesh edges. "Conforming" means every
    interior edge is shared by exactly two elements - no hanging nodes - which
    is what Perform3D and the downstream section-cut classifier need.

THE FIVE STEPS (Roadmap §4.1, re-scoped 2026-10-16 to produce the bent-line
mesh the P3D model actually ships, not a pure orthogonal grid):

    1. HARVEST   collect every X and every Y the mesh is forced to have a line
                 at: column positions, wall/beam lines and ends, the straight
                 edges of the slab boundary.
    2. STAB      greedy interval stabbing on X and Y separately. Each forced
                 coordinate c says "I need a line somewhere in [c - s, c + s]".
                 Pick the fewest lines so every interval holds at least one.
                 s is the snap tolerance - the knob that merges two columns 3 in
                 apart onto one line instead of creating a 3 in sliver element.
    3. FILL      wherever two lines are further apart than the target element
                 size h, add evenly spaced lines in between.
    4. SNAP      build the grid, then MOVE grid nodes onto the exact feature
                 they stand for: the column, the wall end, the wall line, the
                 slab boundary. This is what bends the lines and is why the
                 output has trapezoids, exactly like the hand-made P3D floors.
    5. CLIP + INHERIT
                 keep the cells that lie on the slab, give each cell its parent
                 slab's section and loads (point-in-polygon on the centroid),
                 then validate.

GRID-BEND-1.7 (stacked rectangles: rules M13-M17, Qusay 2026-12-10)
    - fair_lines (default on): after the claims, every grid line is walked; pinned nodes (owners and locked
      nodes) stay, a free node between two pinned nodes moves onto the straight segment between them, a free
      node past the last pinned node keeps that node's offset. Perpendicular coordinate only, every move through
      _move_ok. This removes the chevron left when a column pulls ONE node and its neighbour stays on the old
      coordinate (MESH_GAP_ANALYSIS_20261209 G2). Element count unchanged; rectangle share roughly doubles.
    - outline_corners (default on): every vertex of the slab outline that turns >= CORNER_TURN, whatever the
      edge direction, is harvested as a forced X and Y and claims one of its nearest 2 x 2 nodes (before 1.7
      only the ends of axis-aligned edges did).
    - kink_limit (default 0 = off): _move_ok refuses a band move that turns a line more than this. Measured: it
      doubles the element count for little gain over fairing, so it stays an option.
    - metrics (shape_metrics.py, same ruler as the hand mesh): kink_max_deg, kink_p95_deg, kinks_over_30,
      kinks_over_45, edge_skew_p95_deg, edges_straight_share, rect_share, and the outline measured both ways
      (outline_gap_pct, outline_over_pct, outline_widest_in) - the old area_error nets a gap against an
      overhang. Each gap / overhang wider than OUTLINE_WARN_WIDTH gets an OUTLINE warning on the plan.
    - tune.py scores straightness (M17).

GRID-BEND-1.6 (opening growth input; 0 % = identical to 1.5)
    Params.opening_growth (percent, 0-20, default 0): each BARE axis-aligned side of an opening may move OUTWARD
    (the opening gets larger, never smaller) by up to that % of the opening's width (left / right sides) or depth
    (top / bottom sides), so a grid line that already exists can form the edge instead of a new line or a bent one.
    - an opening is an INTERIOR HOLE of the slab union (shapely interiors); a notch in the outer edge is not one;
    - a side is lined (never moves, rule M0) when a wall or beam runs along it; a side is also held when the strip
      it would sweep is not clear slab, holds a column, or is crossed by a wall / beam;
    - harvest: a growable side gives the one-sided interval [edge, edge + allowance] outward instead of the
      symmetric snap interval; after the grid lines are chosen each side takes the nearest grid line inside that
      band (growth 0 when a line is already on the edge). The mesh target (clip, boundary projection, smoothing
      area target, area check) is the slab minus the grown openings; any size between the real opening and the
      largest allowed is accepted. The result carries the actual growth per opening (result["opening_growth"]) and
      an info warning (kind OPENING) per opening that grew.

GRID-BEND-1.5 (rule M0: walls and columns NEVER relocate)
    Position and extent of every wall, beam and column are fixed; only mesh nodes move. REMOVED from 1.4,
    because each of them moved or extended drawn geometry or hid a miss behind a tolerance:
    - join_chain_ends / JOIN_END_GAP (a chain end within 12 in of another line was moved onto it, and the
      other chain's end was extended to meet it) and the end_snap coverage tolerance in _finish;
    - join_columns / JOIN_PERP / JOIN_BEYOND / Grid.col_join (a column within 6 in of a wall line, or 30 in
      past its end, was projected onto the wall and counted as "on a node" at the projection);
    - build_chains grouped lines by round(c, 1), so a member up to 0.05 in off its chain was meshed on the
      chain's line; now members share a line only to NODE_TOL (0.01 in). A chain is still carried across a gap
      of up to 1 in between collinear pieces as MESH edges only (no wall's own extent changes), and every wall's
      coverage is measured on its ORIGINAL segment.
    Checks are exact: a column counts only with a node within 0.01 in of its input x, y; wall coverage is the
    stretch of the original segment over the slab (a stretch over a void with no slab either side is not
    required - info warning, kept from 1.4). Where the drawn input makes a rule impossible (a column 3 in off a
    wall line, a wall end 3 in from the next wall) the engine emits an INPUT warning and the rule shows as
    broken: an honest failure, never a loosened rule.

GRID-BEND-1.4 (walls and beams on mesh edges, whole lines)
    - (removed in 1.5, rule M0) a chain end within 12 in of another chain's line joins that line (T / L junction = one node);
    - a node on a locked chain line keeps its coordinate exactly through claims, smoothing and the slab-edge
      projection (a slab corner 0.0102 in off the wall used to take the node 0.01 off it);
    - Params.chains_first: chain ends are claimed and the lines straightened and locked BEFORE the columns claim, so a
      column beside a wall gets its own node on its own (thin-strip) line; auto_tune uses it only when the
      plain order leaves a rule broken;
    - a wall's stretch over a slab opening (no slab either side) cannot carry an edge and is not counted
      as uncovered; the rest of the wall still has to be 100% on edges.

DETERMINISM
    Same floor + same parameters + same line edits  ->  identical output.
    No randomness, no dict-order dependence (everything sorted before use).
    That is the reproducibility contract in the Step 4 data model.

PYTHON SCOPE CAP (Roadmap Phase 3): numpy, shapely, pydantic, FastAPI, pytest.
"""
from __future__ import annotations

import collections
import functools
import math
import time
from bisect import bisect_left
from dataclasses import dataclass, field, replace

import numpy as np
import shapely
from shapely.geometry import Point, Polygon, LineString, box
from shapely.ops import unary_union
from shapely.prepared import prep

from . import shape_metrics as sm

ENGINE_VERSION = "grid-bend-1.8"
DEBUG_R14 = False

AXIS_TOL = 0.01          # same value as the parser - one rule, two places is how they drift
NODE_TOL = 0.01          # two nodes closer than this are the same node
MAX_PASSES = 6           # grid rebuilds allowed while features still lack a node
EDGE_TOL = 12.0          # M7: a column this close to the slab edge may sit on the outer ring; further in it gets an inner node
MIN_ANGLE_HARD = 20.0    # M2: a move that makes a cell corner sharper than this is refused
MAX_ANGLE_HARD = 165.0   # M2: ... or flatter than this (a quad that is really a triangle)
RELAXED_MIN_ANGLE = 10.0   # last pass only: a column or wall end may take a node that breaks M2, but not beyond this
RELAXED_MAX_ANGLE = 175.0
MIN_ANGLE_TARGET = 30.0  # M2 target band, measured on the output (hand mesh: 30.2 to 151.2)
MAX_ANGLE_TARGET = 150.0
SMOOTH_SWEEPS = 10       # quality smoothing: at most this many sweeps ...
SMOOTH_MIN_GAIN = 0.1    # ... or until no node improves its worst corner by more than this (deg)
SMOOTH_ACTIVE_W = 60.0   # only nodes touching a cell with a corner outside 30-150 deg (and their neighbours) are smoothed
OPENING_BUF = 1.0        # a wall within this of the slab counts as on it; only the stretch beyond is 'over an opening'
BOUNDARY_TOL = 0.01      # a node this close to the slab edge is "on the boundary" and may only slide along it
CONVEX_SIN = 1e-3        # a corner whose sin(angle) is below this counts as straight (180 deg), i.e. NOT convex
KINK_TARGET = 30.0       # M9 / M13: a mesh line should turn no more than this at a node (Qusay 2026-12-09)
KINK_HARD = 45.0         # M9 / M13: ... and never more than this (hand mesh max 44.9 deg)
OUTLINE_WARN_WIDTH = 12.0  # M16: a gap / overhang between mesh and slab outline wider than this gets a warning
MAX_ASPECT = 15.0        # hard check: an element whose longest / shortest side exceeds this
CORNER_TURN = 30.0       # M16: a slab outline vertex that turns at least this much is a corner: it gets its own lines and node

# Priority of a forced coordinate when choosing which one a grid line sits on.
# A wall line wins over a column: a column off the line only bends one node,
# a wall off the line bends every node along the wall.
PRI_WALL_LINE = 4
PRI_COLUMN = 3
PRI_SEG_END = 3
PRI_EDIT = 5
PRI_BOUNDARY = 2


@dataclass
class Params:
    target_size: float = 400.0     # h - largest element edge the fill step allows (in)
    snap_tol: float = 150.0        # s - columns / slab edges closer than this share a grid line (in)
    wall_snap_tol: float = 40.0    # walls and beams: kept on their own line unless closer than this (in)
    min_keep_fraction: float = 0.5 # a cell is kept if this share of it lies on the slab
    min_node_spacing: float = 6.0  # M3 / P3D H5 - no two mesh nodes closer than this (in)
    smooth: bool = True            # local repair: quality smoothing of free nodes + retry of lost features
    line_edits: list = field(default_factory=list)   # [{axis:'X'|'Y', coordinate, edit_type:'ADD'|'REMOVE'}]
    exclude_sections: list = field(default_factory=list)          # slab types that are not meshed ...
    exclude_slab_uids: list = field(default_factory=list)         # ... and single slab objects (app/slab.py)
    # edge_tol (in): how far the mesh edge may stop short of the slab edge or go past it to reach a column or wall line (app/slab.py). None = the slab as modelled.
    edge_tol: float | None = None
    # frames that are not real columns (recorder elements) - never mesh constraints
    exclude_column_sections: list = field(default_factory=lambda: ["DriftRecorder"])
    # columns the user switched off in the review screen, by ETABS unique name
    exclude_column_uids: list = field(default_factory=list)
    # keep two columns / wall ends that stand on one line of the other axis on separate grid
    # lines (grid-bend-1.3). False = the plain per-axis stabbing of 1.2; auto_tune tries both.
    conflict_aware: bool = True
    # grid-bend-1.4: straighten and lock every chain's line BEFORE the columns claim nodes, so a column
    # 30 in off a wall can never drag the wall's nodes off it (it gets its own node on its own line).
    # False = the 1.3 order (columns first; a column may bend a wall-line node). Costs extra grid lines
    # on some floors; auto_tune only turns it on when the plain order leaves a wall off the mesh edges.
    chains_first: bool = True
    # grid-bend-1.6: bare sides of slab openings (interior holes) may move outward by up to this % of the
    # opening's width / depth. 0 = off, the output is identical to grid-bend-1.5. auto_tune never changes it.
    opening_growth: float = 0.0
    # opening_snap (in): the sides of openings move out to a column, wall or beam line within this distance (app/openings.py). 0 = off.
    opening_snap: float = 0.0
    # grid-bend-1.7 (rules M13-M16, "stacked rectangles"):
    # kink_limit: while lines bend, a move that turns a mesh line more than this (deg) is refused unless it makes
    # nothing worse - a column that would need a sharper bend gets its own line instead (more elements, straight
    # lines). 0 = off (the 1.6 behaviour).
    kink_limit: float = 0.0
    # fair_lines: after the claims, free nodes between two pinned nodes of one line move onto the straight segment
    # between them (perpendicular coordinate only), and beyond the last pinned node keep its offset - no chevrons.
    fair_lines: bool = True
    # outline_corners: every slab outline vertex that turns >= CORNER_TURN (diagonal and curved edges included, not
    # only axis-aligned edges) forces grid lines and claims a node, so the mesh outline keeps the slab's shape.
    outline_corners: bool = True
    # grid-bend-1.8 side limits (in): the longest element side allowed inside the mesh, and for an element that
    # touches the mesh boundary (an edge used by one element). Checked, never enforced by moving anything.
    max_side: float = 565.0             # owner 12-18 (560 on 12-17, 450 before): the hand meshes span one bay, up to 540 in across the cores
    edge_max_side: float = 565.0
    # grid-bend-1.8 (prototype v4). All four ON by default; fill_size=0, hole_tight=0, straight_last=False,
    # outline_snap=False together give the 1.7 mesh.
    # fill_size: the fill step splits only bays wider than this (0 = target_size, the 1.7 rule).
    fill_size: float = 550.0
    # hole_tight: > 0 gives every axis-aligned opening side (24 in or longer) its own grid line within this tolerance (in).
    hole_tight: float = 12.0
    # straight_last: the last smoothing may not worsen a line kink, and fair_lines runs once more afterwards.
    straight_last: bool = True
    # outline_snap: a free edge node that is no column / wall end and lies on no wall or beam goes onto the slab outline.
    outline_snap: bool = True
    # outline_follow: the last two final passes (app/outline.py) put the mesh outline on the slab outline and straighten a line that kinks at the edge.
    outline_follow: bool = True
    # line_turns (dev 4, owner rule "one element per bay"): a mesh line needed only up to a column turns out of the row there (app/lineturn.py).
    line_turns: bool = True
    # row_shift: where the number of rows changes, the rows may be joined one over (app/crossturn.py, _shifted_rows).
    row_shift: bool = True
    # split_slabs (dev 4): a floor made of separate slabs (expansion joints) is meshed slab by slab, each on its own grid lines, so a line needed
    # in one slab never cuts strips through the other. False = one set of lines over the whole floor.
    split_slabs: bool = True
    # floor_area: internal, for one of several separate slabs: the slab area of the whole floor in sq in. The gap and the overhang at the slab edge count as shares
    # of it, as they do when the floor is measured as a whole; as shares of a small slab the same gap would count several times. NOT in the API.
    floor_area: float = 0.0
    # beside: internal, for one of several separate slabs: the slabs beside it (WKB as hex text). No element may lie on them: the finishing passes keep off them as
    # off an opening. Without it an element cut across the joint, and pulling it back afterwards left a strip without mesh (l02: 203 in wide). NOT in the API.
    beside: str = ""
    # draft: internal, for a finished solid mesh that is only the start of cutting the openings (tune.py): the edge passes run once instead of up to four times. NOT in the API.
    draft: bool = False
    keep_target: bool = False       # internal: the result also carries what _join_slabs needs. NOT in the API.
    # drop_lines: ((axis, coordinate), ...) grid lines removed AFTER fill. Internal (line-removal search); NOT in the API.
    drop_lines: tuple = ()
    # grid-bend-1.8 R14 thin-bay merge: after a normal build, interior grid lines beside a bay narrower than min_strip
    # (two bays together <= fill_size) are dropped one by one in a fixed order, each kept only if a rebuild passes the
    # hard checks at least as well and the element count drops (or the broken count falls). False = one plain build.
    line_merge: bool = True
    # r14_max_rebuilds: budget of the R14 sweep per floor, COUNTED in trial rebuilds (never seconds, so a slow machine
    # gives the same mesh); when it is used up the sweep stops and keeps what it accepted. 0 = no trial at all.
    r14_max_rebuilds: int = 250
    # split_opening_corners (dev 3): an opening corner with no node on it gets one (an element bridging the opening loses its corner
    # vertex to it and the element beside is split along the opening edge line); kept only if the shared hard checks are no worse.
    split_opening_corners: bool = True
    # line_merge_trade: True lets a drop that LOWERS the broken count keep even if it brings a new kind of broken rule
    # (e.g. clears aspect, adds kinks over 45 that the final passes may repair). Off by default; the plain-build fallback still guards.
    line_merge_trade: bool = False
    # split_leaning (owner 12-24): a column and a slab corner whose shared grid line would lean get a line each (_leaning_pairs). It costs lines on some floors:
    # auto_tune tries both and picks from the finished meshes. NOT in the API.
    split_leaning: bool = False
    # spokes: around an opening shorter than shape_metrics.BIG_HOLE the sides may lean from its corners to the columns of the bay, and a bay that becomes one element counts
    # less in the order of the moves (lineturn.WHOLE_BAY). Best for a small opening in the middle of a bay, worse on most real floors: tune.cut_openings tries it too. NOT in the API.
    spokes: bool = False
    # wall_stops (owner 12-24, as in the hand meshes): a mesh line may stop at a wall, with the end of the wall or a node on it standing on the side of the element
    # across the line of the wall (app/wallstop.py). Part of the last look at the shapes, so it needs line_turns.
    wall_stops: bool = True
    # min_strip: a strip narrower than this (in) is a thin strip (R14 candidates; the widen pass widens it). User setting.
    min_strip: float = 200.0
    # final passes on the finished mesh (app/post.py). mesh_core_slab: False removes the slab inside cores that hold no
    # wall / beam / column. widen: slide free nodes to widen thin strips. post_passes: internal switch, False = no passes
    # (the R14 sweep builds without them); not in the API.
    mesh_core_slab: bool = True
    widen: bool = True
    post_passes: bool = True


# --------------------------------------------------------------------------
# STEP 2 - greedy interval stabbing
# --------------------------------------------------------------------------
def _tol(t):
    """A tolerance is a number (symmetric, [c - t, c + t]) or (below, above): the one-sided band of an opening side."""
    return (t, t) if not isinstance(t, tuple) else t


def stab(values: list[tuple[float, int, float]], conflicts: dict | None = None) -> list[float]:
    """
    Choose grid-line positions so every forced coordinate is within its own
    tolerance of a line.

    IN : values  [(coordinate c, priority, tolerance t), ...]
         each one is the INTERVAL [c - t, c + t] - "put a line somewhere in here"
         (t may be a pair (below, above) for a one-sided interval [c - below, c + above])
    OUT: sorted list of chosen line positions

    THE GREEDY RULE (classic interval stabbing), and why it gives the fewest lines:
        Sort the intervals by their RIGHT end. Take the first one: some line must
        land inside it, and the furthest-right place it can go is its right end
        r - any line further left covers nothing extra to the right. So every
        interval whose left end is <= r can share that line. Remove them, repeat.
        Exchange argument: any optimal answer can slide its first line right to
        r without uncovering anything, so greedy never uses more lines.

    WHERE INSIDE THE SHARED WINDOW THE LINE GOES (does not change the count):
        the group's common window is [max left end, r]. If a forced coordinate
        lies in that window, the line goes ON it - highest priority first (a wall
        beats a column beats a slab edge), so walls stay exactly straight.

    Walls and beams carry a SMALL tolerance and columns a LARGE one. That is
    how two coupling-beam ends 48 in apart keep two separate lines while two
    columns 40 in apart share one line and bend it.

    conflicts (optional): {index into values: {indices it must NOT share a line with}}.
    Two point features that sit on the same line of the OTHER axis but at different
    positions along this one would claim the same grid node if one line covered both,
    and one of them would be lost. While a group grows, an interval that conflicts
    with a member is left for the next group. None = the plain rule above.
    """
    iv = sorted(((c - _tol(t)[0], c + _tol(t)[1], c, pri, idx) for idx, (c, pri, t) in enumerate(values)),
                key=lambda v: (v[1], v[0], -v[3]))
    lines: list[float] = []
    k = 0
    n = len(iv)
    while k < n:
        r = iv[k][1]
        group = []
        ids: set = set()
        while k < n and iv[k][0] <= r + 1e-9:
            if conflicts and group and not ids.isdisjoint(conflicts.get(iv[k][4], ())):
                break
            group.append(iv[k])
            ids.add(iv[k][4])
            k += 1
        lo = max(g[0] for g in group)
        inside = [g for g in group if lo - 1e-9 <= g[2] <= r + 1e-9]
        if inside:
            best = max(inside, key=lambda g: (g[3], g[2]))
            lines.append(best[2])
        else:
            lines.append(r)
    lines.sort()
    out: list[float] = []
    for v in lines:
        if not out or v - out[-1] > NODE_TOL:
            out.append(v)
    return out


# --------------------------------------------------------------------------
# STEP 3 - fill gaps wider than h
# --------------------------------------------------------------------------
def fill(lines: list[float], h: float) -> list[float]:
    out: list[float] = []
    for a, b in zip(lines, lines[1:]):
        out.append(a)
        k = math.ceil((b - a) / h - 1e-9)
        for m in range(1, k):
            out.append(a + (b - a) * m / k)
    if lines:
        out.append(lines[-1])
    return out


def nearest_index(arr: list[float], v: float) -> int:
    # arr is sorted: the nearest value is one of the two around v; a tie goes to the lowest index
    if not arr:
        return 0
    k = bisect_left(arr, v)
    if k == len(arr) or (k > 0 and abs(arr[k - 1] - v) <= abs(arr[k] - v)):
        k -= 1
    d = abs(arr[k] - v)
    while k > 0 and abs(arr[k - 1] - v) <= d:
        k -= 1
    return k


WALL_STRIP_TOL = 6.0  # a line added right beside a wall line: it may merge only with something this close
CONFLICT_GAP = 0.2   # x target size (never below the wall tolerance): the line gap the retry below also keeps


def _conflicts(feats, lines, axis, min_sep=NODE_TOL):
    """
    Which stab entries on `axis` must not share a line, given the lines chosen on the OTHER axis.

    feats  [(ix, iy, x, y)]: a point feature and the indices of its entries in the X and Y stab lists
    lines  the chosen lines of the other axis (sorted)
    Two features on the same line of the other axis whose positions along `axis` differ by more
    than min_sep are different nodes; a single line along `axis` would give them the same node.
    min_sep is the smallest gap between two lines worth having (the engine passes max(wall
    tolerance, 0.2 x target size), the same gap the lost-feature retry keeps): features closer than
    that still share a line and the retry deals with them - two lines 40 in apart are a sliver row,
    which measured worse on every floor than one bent line. NODE_TOL as min_sep = every pair.
    OUT: {entry index: {entry indices it conflicts with}}
    """
    groups: dict = {}
    for ix, iy, x, y in feats:
        if axis == "Y":
            groups.setdefault(nearest_index(lines, x), []).append((iy, y))
        else:
            groups.setdefault(nearest_index(lines, y), []).append((ix, x))
    out: dict = {}
    for members in groups.values():
        for a in range(len(members)):
            for b in range(a + 1, len(members)):
                (ia, va), (ib, vb) = members[a], members[b]
                if ia != ib and abs(va - vb) > min_sep:
                    out.setdefault(ia, set()).add(ib)
                    out.setdefault(ib, set()).add(ia)
    return out


def _pairs(pairs):
    """[(a, b), ...] -> {a: {b}, b: {a}}: entries that must never share a grid line."""
    out: dict = {}
    for a, b in pairs or ():
        out.setdefault(a, set()).add(b)
        out.setdefault(b, set()).add(a)
    return out


def _merge(c1, c2):
    out = {k: set(v) for k, v in c1.items()}
    for k, v in c2.items():
        out.setdefault(k, set()).update(v)
    return out or None


def stab_axes(vx, vy, feats, min_sep=NODE_TOL, max_rounds=3, sep_x=None, sep_y=None):
    """
    Stab X, then Y given where the X lines fell, then X again given the Y lines, until
    nothing changes (at most max_rounds). Without point features this is stab() twice.

    sep_x / sep_y: [(entry index, entry index)] pairs that must not share a line (a column that
    needs its own line 30 in from a wall line - see mesh_floor's lost-feature retry).
    """
    px, py = _pairs(sep_x), _pairs(sep_y)
    xs = stab(vx, px or None)
    ys = stab(vy, py or None)
    if not feats:
        return xs, ys
    for _ in range(max_rounds):
        ys2 = stab(vy, _merge(_conflicts(feats, xs, "Y", min_sep), py))
        xs2 = stab(vx, _merge(_conflicts(feats, ys2, "X", min_sep), px))
        done = xs2 == xs and ys2 == ys
        xs, ys = xs2, ys2
        if done:
            break
    return xs, ys



# --------------------------------------------------------------------------
# geometry helpers
# --------------------------------------------------------------------------
# The R14 sweep rebuilds a floor up to 250 times and only a few lines differ between two builds, so the same cells are measured again and
# again. These caches hold PURE functions of the corner coordinates: the mesh is the same with or without them. Emptied when full.
CACHE_MAX = 150_000
_cell_cache: dict = {}        # corner coordinates -> (folded?, signed area, min angle, max angle)
_domain_cache: dict = {}      # slab outline (wkb) -> {cell rectangle: (touches the slab?, kept?)}


def _cells_on(domain):
    """The cell cache of one slab outline (the last few outlines are held)."""
    key = domain.wkb
    got = _domain_cache.get(key)
    if got is None or sum(len(v) for v in _domain_cache.values()) > CACHE_MAX:      # the limit is for all outlines together (about 100 MB)
        if got is not None or len(_domain_cache) >= 8 or sum(len(v) for v in _domain_cache.values()) > CACHE_MAX:
            _domain_cache.clear()
        got = _domain_cache[key] = {}
    return got


def signed_area(q):
    a = 0.0
    for k in range(len(q)):
        x1, y1 = q[k]
        x2, y2 = q[(k + 1) % len(q)]
        a += x1 * y2 - x2 * y1
    return a / 2.0


@functools.lru_cache(maxsize=50000)
def _quad_facts(q):
    """(signed area, *quad_quality, longest side) of one element, by its corners. A trial move changes a few elements, so nearly all are looked up."""
    return signed_area(q), *quad_quality(q), max(math.hypot(q[m][0] - q[(m + 1) % len(q)][0], q[m][1] - q[(m + 1) % len(q)][1]) for m in range(len(q)))


def quad_quality(q):
    """
    Quality of one quad.

    OUT: (min interior angle deg, max/min edge ratio, convex?, max interior angle deg)

    CONVEX means every corner turns the same way by a real amount. The test is
    on sin(corner) = cross / (|e1| |e2|), not on the raw cross product: rounding
    can leave a 180 deg corner with a tiny positive cross product, and P3D
    refuses that element as concave (H2).
    """
    angles = []
    edges = []
    turns = []
    for k in range(4):
        p0, p1, p2 = q[k - 1], q[k], q[(k + 1) % 4]
        v1 = (p0[0] - p1[0], p0[1] - p1[1])
        v2 = (p2[0] - p1[0], p2[1] - p1[1])
        l1 = math.hypot(*v1)
        l2 = math.hypot(*v2)
        edges.append(l2)
        if l1 < 1e-9 or l2 < 1e-9:
            return 0.0, float("inf"), False, 0.0
        cosang = max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (l1 * l2)))
        angles.append(math.degrees(math.acos(cosang)))
        turns.append((-v1[0] * v2[1] + v1[1] * v2[0]) / (l1 * l2))     # sin of the turn at p1
    convex = all(t > CONVEX_SIN for t in turns) or all(t < -CONVEX_SIN for t in turns)
    return min(angles), max(edges) / max(min(edges), 1e-9), convex, max(angles)


def _cell_dev(p0, p1, p2, p3):
    """
    How far the worst corner of one quad is from square, max(max angle - 90, 90 - min angle);
    180 for a folded, inverted or non-convex quad. Same convexity test as quad_quality,
    without building lists - the smoother calls this tens of thousands of times.
    """
    worst = 0.0
    sgn = 0
    pts = (p0, p1, p2, p3)
    for k in range(4):
        a, b, c = pts[k - 1], pts[k], pts[(k + 1) % 4]
        v1x, v1y = a[0] - b[0], a[1] - b[1]
        v2x, v2y = c[0] - b[0], c[1] - b[1]
        l1 = math.hypot(v1x, v1y)
        l2 = math.hypot(v2x, v2y)
        if l1 < 1e-9 or l2 < 1e-9:
            return 180.0
        cross = (-v1x * v2y + v1y * v2x) / (l1 * l2)
        if cross > CONVEX_SIN:
            if sgn < 0:
                return 180.0
            sgn = 1
        elif cross < -CONVEX_SIN:
            if sgn > 0:
                return 180.0
            sgn = -1
        else:
            return 180.0
        ang = math.degrees(math.acos(max(-1.0, min(1.0, (v1x * v2x + v1y * v2y) / (l1 * l2)))))
        dev = ang - 90.0 if ang > 90.0 else 90.0 - ang
        if dev > worst:
            worst = dev
    return worst


def cells_area_of(node, c):
    ci, cj = c
    return abs(signed_area([node[(ci, cj)], node[(ci + 1, cj)], node[(ci + 1, cj + 1)], node[(ci, cj + 1)]]))


def axis_edges(poly_xy):
    """Axis-aligned edges of a polygon: [(x1,y1,x2,y2), ...]."""
    out = []
    n = len(poly_xy)
    for k in range(n):
        x1, y1 = poly_xy[k]
        x2, y2 = poly_xy[(k + 1) % n]
        if (abs(x1 - x2) <= AXIS_TOL or abs(y1 - y2) <= AXIS_TOL) and math.hypot(x2 - x1, y2 - y1) > AXIS_TOL:
            out.append((x1, y1, x2, y2))
    return out


# --------------------------------------------------------------------------
# the engine
# --------------------------------------------------------------------------

def build_chains(segs, join_gap=1.0):
    """
    Merge touching, collinear walls and beams into CHAINS.

    A core wall with coupling beams is exported as wall-beam-wall-beam-wall:
    several segments end to end on one line. What the downstream section-cut
    classifier needs is that the LINE lies along mesh edges - not that every
    piece's end is a mesh node. The hand-made P3D floors confirm it: on P03 the
    top core wall has 7 pieces and the slab mesh has nodes at only 5 of their
    8 ends.

    IN : segs  [{kind, uid, x1, y1, x2, y2}, ...]  (axis-aligned, from the parser)
    OUT: [{"tag": "V"|"H", "c": line coordinate, "lo", "hi", "members": [segs],
           "inner": [interior end coordinates along the line]}]
    """
    # rule M0: members of one chain share one line to within NODE_TOL (0.01 in), not round(c, 1) (0.05 in):
    # a member off the chain line would be meshed on a shifted line. Sorted by c, a new line starts when a
    # segment is more than NODE_TOL from the first member of the current line.
    groups: dict = {}
    for tag in ("V", "H"):
        items = []
        for sg in segs:
            vertical = abs(sg["x1"] - sg["x2"]) <= AXIS_TOL
            if vertical != (tag == "V"):
                continue
            c, a, b = (sg["x1"], sg["y1"], sg["y2"]) if vertical else (sg["y1"], sg["x1"], sg["x2"])
            items.append((c, min(a, b), max(a, b), sg))
        items.sort(key=lambda t: (t[0], t[1], t[2], str(t[3]["uid"])))
        k = -1
        c0 = None
        for c, lo, hi, sg in items:
            if c0 is None or c - c0 > NODE_TOL:
                k += 1
                c0 = c
            groups.setdefault((tag, k), []).append((lo, hi, c0, sg))
    chains = []
    for (tag, _), items in sorted(groups.items()):
        items.sort(key=lambda t: (t[0], t[1], str(t[3]["uid"])))
        cur = None
        for lo, hi, c, sg in items:
            if cur is not None and lo <= cur["hi"] + join_gap:
                cur["inner"].append(lo)
                cur["inner"].append(cur["hi"])
                cur["hi"] = max(cur["hi"], hi)
                cur["members"].append(sg)
            else:
                cur = {"tag": tag, "c": c, "lo": lo, "hi": hi, "members": [sg], "inner": []}
                chains.append(cur)
    for ch in chains:
        ch["inner"] = sorted({round(v, 4) for v in ch["inner"] if ch["lo"] + NODE_TOL < v < ch["hi"] - NODE_TOL})
    return chains


INPUT_NEAR_PERP = 6.0     # input warning only: a column this close to a wall line but not on it
INPUT_NEAR_END = 30.0     # ... or this close past a wall end; two wall ends this close to each other's line


def _input_warnings(cols, chains, warnings):
    """
    Rule M0: walls and columns are never moved, snapped, extended or joined. Where the drawn geometry
    misses by a few inches the mesh cannot honour every rule, and the fault is in the INPUT: say so.
    Nothing here changes any geometry or any check; it only reports (kind "INPUT").
    """
    for c in cols:
        for ch in chains:
            vert = ch["tag"] == "V"
            perp = abs((c["x"] if vert else c["y"]) - ch["c"])
            along = c["y"] if vert else c["x"]
            past = max(ch["lo"] - along, along - ch["hi"], 0.0)
            m = ch["members"][0]
            if NODE_TOL < perp <= INPUT_NEAR_PERP and past <= INPUT_NEAR_END:
                where = "" if past <= NODE_TOL else f" and {past:.1f} in past its end"
                warnings.append({"kind": "INPUT", "uid": f"COLUMN {c['uid']}",
                                 "reason": f"column is {perp:.2f} in off the line of {m['kind']} {m['uid']}{where} - "
                                           f"not moved (rule M0); it gets its own node, which may sit closer to the wall's nodes than the minimum spacing"})
            elif perp <= NODE_TOL and NODE_TOL < past <= INPUT_NEAR_END:
                warnings.append({"kind": "INPUT", "uid": f"COLUMN {c['uid']}",
                                 "reason": f"column stands on the line of {m['kind']} {m['uid']} but {past:.1f} in past its end - "
                                           f"wall and column are not joined (rule M0); two separate nodes, or one is reported lost"})
    for n, ch in enumerate(chains):
        for end in (ch["lo"], ch["hi"]):
            for n2, o in enumerate(chains):
                if o["tag"] == ch["tag"]:
                    continue
                d = abs(o["c"] - end)
                if NODE_TOL < d <= INPUT_NEAR_END * 0.4 and o["lo"] - INPUT_NEAR_END * 0.4 <= ch["c"] <= o["hi"] + INPUT_NEAR_END * 0.4:
                    warnings.append({"kind": "INPUT", "uid": f"{ch['members'][0]['kind']} {ch['members'][0]['uid']}",
                                     "reason": f"end is {d:.1f} in from the line of {o['members'][0]['kind']} {o['members'][0]['uid']} - "
                                               f"the two do not meet; neither is moved (rule M0)"})


# --------------------------------------------------------------------------
# grid-bend-1.6: opening growth
# --------------------------------------------------------------------------
GROWTH_COL_MARGIN = 1.0   # a column this close to the swept strip (on the slab side of the new edge) blocks the growth


def _clean_ring(pts):
    """Drop repeated and collinear vertices of a ring (without its closing point)."""
    out = list(pts)
    changed = True
    while changed and len(out) >= 3:
        changed = False
        for k in range(len(out)):
            a, b, c = out[k - 1], out[k], out[(k + 1) % len(out)]
            v1 = (b[0] - a[0], b[1] - a[1])
            v2 = (c[0] - b[0], c[1] - b[1])
            l1, l2 = math.hypot(*v1), math.hypot(*v2)
            if l1 <= NODE_TOL or l2 <= NODE_TOL or abs(v1[0] * v2[1] - v1[1] * v2[0]) <= 1e-9 * l1 * l2 and v1[0] * v2[0] + v1[1] * v2[1] > 0:
                del out[k]
                changed = True
                break
    return out


def find_openings(domain, segs, pct):
    """
    The openings of a slab = the interior holes of its union, each with its straight axis-aligned sides.
    [] when pct <= 0 (growth off). A notch in the outer edge is not an opening.

    OUT: [{"id", "bbox", "pts", "poly", "sides": [{"k", "axis": "V"|"H", "c", "lo", "hi", "sign", "name", "limit", "lined"}]}]
         sign = +1 / -1: which way is OUTWARD (away from the opening) along x (V) or y (H);
         limit = pct % of the opening's width (V sides) or depth (H sides);
         lined = a wall or beam runs along the side (within NODE_TOL of its line, overlapping it): it never moves.
    """
    if pct <= 0:
        return []
    holes = []
    for poly in getattr(domain, "geoms", [domain]):
        for ring in poly.interiors:
            pts = _clean_ring(list(ring.coords)[:-1])
            if len(pts) < 3:
                continue
            hp = Polygon(pts)
            if not hp.is_valid or hp.area <= 0:
                continue
            minx, miny, maxx, maxy = hp.bounds
            if maxx - minx < 1.0 or maxy - miny < 1.0:
                continue                           # a zero-width crack between two slab polygons is not an opening
            sides = []
            for k in range(len(pts)):
                a, b = pts[k], pts[(k + 1) % len(pts)]
                if abs(a[0] - b[0]) <= AXIS_TOL and abs(a[1] - b[1]) > AXIS_TOL:
                    axis, c, lo, hi = "V", (a[0] + b[0]) / 2, min(a[1], b[1]), max(a[1], b[1])
                    mid = (c + 0.05, (lo + hi) / 2)
                    sign = -1 if hp.contains(Point(*mid)) else 1
                    name, limit = ("left" if sign < 0 else "right"), pct / 100.0 * (maxx - minx)
                elif abs(a[1] - b[1]) <= AXIS_TOL and abs(a[0] - b[0]) > AXIS_TOL:
                    axis, c, lo, hi = "H", (a[1] + b[1]) / 2, min(a[0], b[0]), max(a[0], b[0])
                    mid = ((lo + hi) / 2, c + 0.05)
                    sign = -1 if hp.contains(Point(*mid)) else 1
                    name, limit = ("bottom" if sign < 0 else "top"), pct / 100.0 * (maxy - miny)
                else:
                    continue                       # a sloped side stays where it is
                lined = False
                for sg in segs:
                    sv = abs(sg["x1"] - sg["x2"]) <= AXIS_TOL
                    if sv != (axis == "V"):
                        continue
                    sc, sa, sb = (sg["x1"], sg["y1"], sg["y2"]) if sv else (sg["y1"], sg["x1"], sg["x2"])
                    if abs(sc - c) <= NODE_TOL and min(hi, max(sa, sb)) - max(lo, min(sa, sb)) > NODE_TOL:
                        lined = True
                        break
                sides.append({"k": k, "axis": axis, "c": c, "lo": lo, "hi": hi, "sign": sign, "name": name,
                              "limit": limit, "lined": lined})
            holes.append({"bbox": (minx, miny, maxx, maxy), "pts": pts, "poly": hp, "sides": sides})
    holes.sort(key=lambda h: (round(h["bbox"][0], 3), round(h["bbox"][1], 3)))
    for n, h in enumerate(holes):
        h["id"] = f"O{n + 1}"
    return holes


def _side_box(sd, a, b):
    """The strip of side sd between its own line and coordinate a / b (across), over its extent (along)."""
    lo_c, hi_c = min(a, b), max(a, b)
    return box(lo_c, sd["lo"], hi_c, sd["hi"]) if sd["axis"] == "V" else box(sd["lo"], lo_c, sd["hi"], hi_c)


def _clear_of_features(region, near_region, cols, segs):
    """No column inside near_region, no wall / beam running through the (slightly shrunk) region."""
    for c in cols:
        if near_region.intersects(Point(c["x"], c["y"])):
            return False
    shr = region.buffer(-0.02)
    if not shr.is_empty:
        for sg in segs:
            if LineString([(sg["x1"], sg["y1"]), (sg["x2"], sg["y2"])]).intersection(shr).length > NODE_TOL:
                return False
    return True


def _strip_ok(sd, g, domain, cols, segs):
    """May side sd move outward by g? The strip must be slab, hold no column (1 in margin), and no wall / beam may cross it."""
    sg = sd["sign"]
    strip = _side_box(sd, sd["c"], sd["c"] + sg * g)
    if strip.difference(domain).area > 0.01:
        return False
    near = _side_box(sd, sd["c"] - sg * GROWTH_COL_MARGIN, sd["c"] + sg * max(g - GROWTH_COL_MARGIN, 0.0))
    return _clear_of_features(strip, near, cols, segs)


def _grown_polygon(hole, grow):
    """The opening with each side k moved outward by grow[k]: new corners = intersections of the moved side lines."""
    pts = hole["pts"]
    n = len(pts)
    lines = []
    sides = {sd["k"]: sd for sd in hole["sides"]}
    for k in range(n):
        a, b = pts[k], pts[(k + 1) % n]
        g = grow.get(k, 0.0)
        sd = sides.get(k)
        if g and sd:
            off = (sd["sign"] * g, 0.0) if sd["axis"] == "V" else (0.0, sd["sign"] * g)
        else:
            off = (0.0, 0.0)
        lines.append(((a[0] + off[0], a[1] + off[1]), (b[0] - a[0], b[1] - a[1])))
    new = []
    for j in range(n):
        (p0, d0), (p1, d1) = lines[j - 1], lines[j]
        cr = d0[0] * d1[1] - d0[1] * d1[0]
        if abs(cr) <= 1e-9 * math.hypot(*d0) * math.hypot(*d1):
            new.append(pts[j])
            continue
        t = ((p1[0] - p0[0]) * d1[1] - (p1[1] - p0[1]) * d1[0]) / cr
        new.append((p0[0] + t * d0[0], p0[1] + t * d0[1]))
    return Polygon(new)


def grow_openings(domain, holes, xs, ys, cols, segs):
    """
    Decide how far each bare opening side moves out, given the grid lines xs / ys: the nearest line inside the
    side's band [edge, edge + limit] (growth 0 when a line is already on the edge). A side whose strip is not
    clear stays. Corners are rebuilt from the moved side lines and the whole grown opening is checked again
    (inside the slab, no column inside, no wall / beam through it); if it fails, the largest growth is dropped
    and it is tried again, so an opening never ends up smaller than the real one or on top of a column or wall.

    OUT: (target domain = slab minus the grown openings - `domain` itself when nothing grew, report list)
    """
    if not holes:
        return domain, []
    grown_polys = []
    report = []
    for h in holes:
        grow = {}
        for sd in h["sides"]:
            if sd["lined"] or sd["limit"] <= NODE_TOL:
                continue
            arr = xs if sd["axis"] == "V" else ys
            gs = sorted((v - sd["c"]) * sd["sign"] for v in arr)
            if any(abs(g) <= NODE_TOL for g in gs):
                continue
            for g in gs:
                if NODE_TOL < g <= sd["limit"] + 1e-9 and _strip_ok(sd, g, domain, cols, segs):
                    grow[sd["k"]] = g
                    break
        gpoly = h["poly"]
        while grow:
            gpoly = _grown_polygon(h, grow)
            added = gpoly.difference(h["poly"]) if gpoly.is_valid else None
            if (added is not None and gpoly.contains(h["poly"].buffer(-0.01)) and added.difference(domain).area <= 0.01
                    and _clear_of_features(added, added.buffer(-GROWTH_COL_MARGIN * 0.5), cols, segs)):
                break
            del grow[max(grow, key=lambda k: grow[k])]
            gpoly = h["poly"]
        sides_out = []
        for sd in h["sides"]:
            g = grow.get(sd["k"], 0.0)
            if sd["lined"] or sd["limit"] <= NODE_TOL:
                continue
            sides_out.append({"side": sd["name"], "grew_in": round(g, 3), "limit_in": round(sd["limit"], 3),
                              "pct_of_limit": round(100.0 * g / sd["limit"], 1)})
        if grow:
            grown_polys.append(gpoly)
        report.append({"id": h["id"], "bbox": [round(v, 2) for v in h["bbox"]], "sides": sides_out,
                       "grown_area": round(gpoly.area - h["poly"].area, 2) if grow else 0.0})
    if not grown_polys:
        return domain, report
    return domain.difference(unary_union(grown_polys)), report


class Grid:
    """
    The structured grid and the rules for bending it.

    node[(i, j)]  = [x, y]   current position of grid node i (along X), j (along Y)
    owner[(i, j)] = name     the feature that claimed this node (column, wall end ...)

    Topology never changes once built: node (i, j) always connects to
    (i+-1, j) and (i, j+-1). Moving a node only changes geometry. That is why
    the mesh is conforming by construction - moving a node cannot create a
    hanging node.
    """

    def __init__(self, xs, ys):
        self.xs, self.ys = xs, ys
        self.nx, self.ny = len(xs), len(ys)
        self.node = {(i, j): [xs[i], ys[j]] for i in range(self.nx) for j in range(self.ny)}
        self.owner: dict = {}
        self.x_locked: dict = {}
        self.y_locked: dict = {}
        self.seg_line: dict = {}
        # nodes on the outer ring of the floor: a column may not take one unless
        # the column really stands on the slab edge (filled in by mesh_floor)
        self.ring: set = set()
        self.col_on_edge: dict = {}
        self.final_pass = False
        self.edge_columns: list = []
        self.min_spacing = 0.0          # M3: set by mesh_floor from Params.min_node_spacing
        self.lost_ctx: dict = {}        # lost feature -> what retry_lost needs to try it again
        self.lock_warn: list = []       # warnings from lock_chains inside assign_structure
        self.chains_first = True        # lock the chain lines before the columns claim (Params.chains_first)
        self.kink_limit = 0.0           # M13: refuse a band move that turns a line more than this (0 = off)
        self.straight_last = False      # 1.8: a move may not worsen a line kink (set for the last smoothing only)
        self.active = None              # nodes of grid cells that touch the slab: only lines through them count for kinks

    # ------------------------------------------------------------------
    # M13 line kinks (grid-bend-1.7)
    # ------------------------------------------------------------------
    def _line_kink(self, nd, horiz):
        """How far the grid line through nd turns there (deg, 0 = straight); 0 at a line end or off the slab."""
        i, j = nd
        a, b = ((i - 1, j), (i + 1, j)) if horiz else ((i, j - 1), (i, j + 1))
        if a not in self.node or b not in self.node:
            return 0.0
        act = self.active
        if act is not None and (nd not in act or a not in act or b not in act):
            return 0.0
        p, pa, pb = self.node[nd], self.node[a], self.node[b]
        v1 = (pa[0] - p[0], pa[1] - p[1])
        v2 = (pb[0] - p[0], pb[1] - p[1])
        l1, l2 = math.hypot(*v1), math.hypot(*v2)
        if l1 < 1e-9 or l2 < 1e-9:
            return 180.0
        c = max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (l1 * l2)))
        return 180.0 - math.degrees(math.acos(c))

    def _kink_around(self, nd):
        """The largest kink a move of nd can change: both lines at nd, and each neighbour's line through nd."""
        i, j = nd
        return max(self._line_kink(nd, True), self._line_kink(nd, False),
                   self._line_kink((i - 1, j), True), self._line_kink((i + 1, j), True),
                   self._line_kink((i, j - 1), False), self._line_kink((i, j + 1), False))

    def fair_lines(self, sweeps=2):
        """
        M13 line fairing: walk every grid line; nodes that are pinned (an owner - column, wall end, slab corner - or
        locked on this line's perpendicular coordinate) stay. A free node between two pinned nodes moves onto the
        straight segment between them; a free node past the last pinned node takes that node's offset (the tail stays
        straight and parallel). Only the perpendicular coordinate changes, every move goes through _move_ok, and a
        refused move is tried at half the distance once. This removes the chevron a column leaves when it pulls ONE
        node off a line and the free node next to it stays on the old coordinate.
        OUT: number of nodes moved
        """
        moved = 0
        act = self.active
        for _ in range(sweeps):
            for horiz in (True, False):
                n_lines, n_along = (self.ny, self.nx) if horiz else (self.nx, self.ny)
                base_arr = self.ys if horiz else self.xs
                locked = self.y_locked if horiz else self.x_locked
                pc = 1 if horiz else 0         # perpendicular coordinate index
                ac = 0 if horiz else 1         # along coordinate index
                for k in range(n_lines):
                    seq = [((t, k) if horiz else (k, t)) for t in range(n_along)]
                    runs, cur = [], []
                    for nd in seq:
                        if act is None or nd in act:
                            cur.append(nd)
                        elif cur:
                            runs.append(cur)
                            cur = []
                    if cur:
                        runs.append(cur)
                    for run in runs:
                        pins = [t for t, nd in enumerate(run) if nd in self.owner or nd in locked]
                        if not pins:
                            continue
                        base = base_arr[k]
                        for t, nd in enumerate(run):
                            if nd in self.owner or nd in locked:
                                continue
                            left = max((q for q in pins if q < t), default=None)
                            right = min((q for q in pins if q > t), default=None)
                            if left is not None and right is not None:
                                pa, pb = self.node[run[left]], self.node[run[right]]
                                span = pb[ac] - pa[ac]
                                f = (self.node[nd][ac] - pa[ac]) / span if abs(span) > 1e-9 else 0.5
                                f = min(1.0, max(0.0, f))
                                target = pa[pc] + f * (pb[pc] - pa[pc])
                            else:
                                q = left if left is not None else right
                                target = base + (self.node[run[q]][pc] - base)
                            old = self.node[nd][pc]
                            if abs(target - old) <= NODE_TOL:
                                continue
                            for frac in (1.0, 0.5):
                                v = old + frac * (target - old)
                                xy = [self.node[nd][0], v] if horiz else [v, self.node[nd][1]]
                                if self._move_ok(nd, xy[0], xy[1]):
                                    self.node[nd] = xy
                                    moved += 1
                                    break
        return moved

    def _cell_state(self, ci, cj):
        """(folded?, signed area, min angle, max angle) of one cell as it stands now."""
        node = self.node
        p0, p1, p2, p3 = q = node[(ci, cj)], node[(ci + 1, cj)], node[(ci + 1, cj + 1)], node[(ci, cj + 1)]
        key = (p0[0], p0[1], p1[0], p1[1], p2[0], p2[1], p3[0], p3[1])
        got = _cell_cache.get(key)
        if got is None:
            mn, _, convex, mx = quad_quality(q)
            a = signed_area(q)
            if len(_cell_cache) >= CACHE_MAX:
                _cell_cache.clear()
            got = _cell_cache[key] = ((a <= 0 or not convex), a, mn, mx)
        return got

    def _move_ok(self, nd, x, y, band=True):
        """
        Would moving node nd to (x, y) be acceptable? (rules M2, M3, M12 - checked WHILE bending)

        Refused when, in any of the four cells that touch nd:
          - the cell folds, inverts or becomes concave (a 180 deg corner counts;
            a cell that is already folded may only improve), or
          - a corner drops below MIN_ANGLE_HARD or rises above MAX_ANGLE_HARD.
            Only a cell that is fine now is protected: a cell that is already
            outside the band is refused only if this move makes it worse, so one
            bad neighbour never freezes a node.
        Refused when the node would land closer than min_spacing to any other
        corner of those cells, or exactly on one (zero-length edge) - unless it
        was already that close and the move does not bring it closer.
        band=False skips the angle band (folds and spacing are still checked);
        it is only used by the last pass, so that a feature is not dropped for
        want of a few degrees - the angle then shows up as a broken rule.
        """
        i, j = nd
        old = self.node[nd]
        cells = [(ci, cj) for ci, cj in ((i - 1, j - 1), (i, j - 1), (i - 1, j), (i, j))
                 if 0 <= ci < self.nx - 1 and 0 <= cj < self.ny - 1]
        before = [self._cell_state(ci, cj) for ci, cj in cells]
        near = {(ci + a, cj + b) for ci, cj in cells for a in (0, 1) for b in (0, 1)}
        near.discard(nd)
        self.node[nd] = [x, y]
        ok = True
        for (ci, cj), (bad0, a0, mn0, mx0) in zip(cells, before):
            bad, a1, mn, mx = self._cell_state(ci, cj)
            if bad and (not bad0 or a1 < a0 - 1e-6):
                ok = False
                break
            if not band:
                # relaxed (last pass): still never a near-degenerate cell
                if (mn < RELAXED_MIN_ANGLE and mn < mn0 - 1e-6) or (mx > RELAXED_MAX_ANGLE and mx > mx0 + 1e-6):
                    ok = False
                    break
                continue
            if mn < MIN_ANGLE_HARD and (mn0 >= MIN_ANGLE_HARD or mn < mn0 - 1e-6):
                ok = False
                break
            if mx > MAX_ANGLE_HARD and (mx0 <= MAX_ANGLE_HARD or mx > mx0 + 1e-6):
                ok = False
                break
        if ok and band and self.kink_limit > 0:
            # M13: never turn a line past the limit; a move that makes nothing worse is fine
            k_new = self._kink_around(nd)
            if k_new > self.kink_limit:
                self.node[nd] = old
                k_old = self._kink_around(nd)
                self.node[nd] = [x, y]
                if k_new > k_old + 1e-6:
                    ok = False
        if ok and self.straight_last:
            k_new = self._kink_around(nd)
            self.node[nd] = old
            k_old = self._kink_around(nd)
            self.node[nd] = [x, y]
            if k_new > 10.0 and k_new > k_old + 1e-6:
                ok = False
        if ok:
            for other in near:
                ox, oy = self.node[other]
                d_new = math.hypot(ox - x, oy - y)
                if d_new <= NODE_TOL:
                    ok = False
                    break
                if d_new < self.min_spacing and d_new < math.hypot(ox - old[0], oy - old[1]) - 1e-6:
                    ok = False
                    break
        self.node[nd] = old
        return ok

    def _claim(self, x, y, name, candidates, avoid_ring=False, must=False):
        """Claim a node for a feature; must=True (columns, wall ends) may fall back to the relaxed band on the last pass."""
        got = self._claim_try(x, y, name, candidates, avoid_ring, True)
        if got is None and must and self.final_pass:
            got = self._claim_try(x, y, name, candidates, avoid_ring, False)
        return got

    def _worst_corner(self, nd):
        """How far the worst corner in the four cells around nd is from square: max(max angle, 180 - min angle)."""
        i, j = nd
        worst = 0.0
        for ci, cj in ((i - 1, j - 1), (i, j - 1), (i - 1, j), (i, j)):
            if 0 <= ci < self.nx - 1 and 0 <= cj < self.ny - 1:
                _, _, mn, mx = self._cell_state(ci, cj)
                worst = max(worst, mx, 180.0 - mn)
        return worst

    def _claim_try(self, x, y, name, candidates, avoid_ring, band):
        """
        Claim the first (nearest) free candidate node whose move is acceptable.
        Without the band (last pass only) every acceptable candidate is tried
        and the one that leaves the worst corner nearest to square wins.
        """
        best = None
        for nd in candidates:
            if avoid_ring and nd in self.ring:
                continue
            if nd in self.owner:
                if math.hypot(self.node[nd][0] - x, self.node[nd][1] - y) <= NODE_TOL:
                    return nd            # same physical point (wall end = beam end)
                continue
            if nd in self.x_locked and abs(self.node[nd][0] - x) > NODE_TOL:
                continue
            if nd in self.y_locked and abs(self.node[nd][1] - y) > NODE_TOL:
                continue
            # a node on a locked chain line keeps that coordinate EXACTLY (the claim is within NODE_TOL of it):
            # a feature 0.009 in off the line must not take the node 0.009 off the wall
            tx = self.node[nd][0] if nd in self.x_locked else x
            ty = self.node[nd][1] if nd in self.y_locked else y
            if not self._move_ok(nd, tx, ty, band):
                continue
            if band:
                best = (0.0, nd, tx, ty)
                break
            old = self.node[nd]
            self.node[nd] = [tx, ty]
            w = self._worst_corner(nd)
            self.node[nd] = old
            if best is None or w < best[0] - 1e-9:
                best = (w, nd, tx, ty)
        if best is None:
            return None
        nd = best[1]
        self.node[nd] = [best[2], best[3]]
        self.owner[nd] = name
        return nd

    def _near(self, x, y, radius, fix_i=None, fix_j=None, span=2):
        """Candidate nodes around (x, y), nearest first (by un-moved grid position)."""
        i0 = nearest_index(self.xs, x)
        j0 = nearest_index(self.ys, y)
        irange = [fix_i] if fix_i is not None else range(max(0, i0 - span), min(self.nx, i0 + span + 1))
        jrange = [fix_j] if fix_j is not None else range(max(0, j0 - span), min(self.ny, j0 + span + 1))
        cand = []
        for i in irange:
            for j in jrange:
                d = max(abs(self.xs[i] - x), abs(self.ys[j] - y))
                if d <= radius:
                    cand.append((d, i, j))
        cand.sort()
        return [(i, j) for _, i, j in cand]

    def assign_structure(self, cols, chains, radius):
        """
        Give every chain a grid line, every chain END and every column its own
        node, and pull nodes onto interior wall/beam ends where one is close.

        Chain ends go first and are held to their chain's own grid line - both
        ends of a vertical wall line must share one i, or the wall cannot lie
        along mesh edges. Columns follow and may take any nearby free node.

        OUT: lost features [(x, y, name, reason, axis_hint)]
        """
        lost = []
        claimed: dict = {}
        self.chain_line = {}
        for n, ch in enumerate(chains):
            arr = self.xs if ch["tag"] == "V" else self.ys
            chosen = None
            for k in sorted(range(len(arr)), key=lambda k: abs(arr[k] - ch["c"]))[:3]:
                if abs(arr[k] - ch["c"]) > radius:
                    break
                clash = any(abs(oc - ch["c"]) > NODE_TOL and olo < ch["hi"] - NODE_TOL and ch["lo"] < ohi - NODE_TOL
                            for (oc, olo, ohi) in claimed.get((ch["tag"], k), []))
                if not clash:
                    chosen = k
                    break
            name = f"{ch['members'][0]['kind']} {ch['members'][0]['uid']}"
            if chosen is None:
                x, y = (ch["c"], ch["lo"]) if ch["tag"] == "V" else (ch["lo"], ch["c"])
                lost.append((x, y, name, "no free grid line close enough to run along - not on mesh edges",
                             "X" if ch["tag"] == "V" else "Y"))
                continue
            claimed.setdefault((ch["tag"], chosen), []).append((ch["c"], ch["lo"], ch["hi"]))
            self.chain_line[n] = chosen

        # chain ends; a corner shared by a vertical and a horizontal chain gets both constraints
        merged: dict = {}
        for n, ch in enumerate(chains):
            if n not in self.chain_line:
                continue
            k = self.chain_line[n]
            for v in (ch["lo"], ch["hi"]):
                x, y = (ch["c"], v) if ch["tag"] == "V" else (v, ch["c"])
                mk = (round(x / NODE_TOL), round(y / NODE_TOL))
                m = merged.setdefault(mk, {"x": x, "y": y, "name": f"{ch['members'][0]['kind']} {ch['members'][0]['uid']} end", "i": None, "j": None})
                if ch["tag"] == "V":
                    m["i"] = k
                else:
                    m["j"] = k
        # a T junction: an end that stands on another chain's line is ONE node of both lines
        # (both indices fixed), and it is claimed before any free end can take that node
        for m in merged.values():
            for n2, o in enumerate(chains):
                if n2 not in self.chain_line:
                    continue
                if o["tag"] == "V" and m["i"] is None and abs(o["c"] - m["x"]) <= NODE_TOL and o["lo"] - NODE_TOL <= m["y"] <= o["hi"] + NODE_TOL:
                    m["i"] = self.chain_line[n2]
                elif o["tag"] == "H" and m["j"] is None and abs(o["c"] - m["y"]) <= NODE_TOL and o["lo"] - NODE_TOL <= m["x"] <= o["hi"] + NODE_TOL:
                    m["j"] = self.chain_line[n2]
        for m in sorted(merged.values(), key=lambda m: (m["i"] is None, m["j"] is None, m["x"], m["y"])):
            if self._claim(m["x"], m["y"], m["name"], self._near(m["x"], m["y"], radius, m["i"], m["j"]), must=True) is None:
                hint = "Y" if m["i"] is not None and m["j"] is None else "X" if m["j"] is not None and m["i"] is None else "XY"
                lost.append((m["x"], m["y"], m["name"], "no free grid node near this wall/beam line end", hint))
                self.lost_ctx[(m["x"], m["y"], m["name"])] = ("end", m["i"], m["j"], False, 0.0)

        # The chains' own nodes are reserved BEFORE the columns claim: straighten and lock every node
        # between a chain's end nodes, so a column 30 in off a wall can only take a node whose locked
        # coordinate matches it, never drag a node off the wall line (grid-bend-1.4).
        self.lock_warn = []
        if self.chains_first:
            self.lock_chains(chains, self.lock_warn)

        for c in cols:
            name = f"COLUMN {c['uid']}"
            edge = self.col_on_edge.get(c["uid"])          # (distance to slab edge, axis towards it)
            avoid = edge is not None and edge[0] > EDGE_TOL
            got = self._claim(c["x"], c["y"], name, self._near(c["x"], c["y"], radius), avoid_ring=avoid, must=True)
            if got is None and avoid and self.final_pass:
                # last pass: better on the edge ring than on no node at all
                got = self._claim(c["x"], c["y"], name, self._near(c["x"], c["y"], radius), must=True)
                if got is not None:
                    self.edge_columns.append((name, edge[0]))
                    continue
            if got is None:
                if avoid:
                    # the slab carries on past this column: it needs its own line
                    # so the outer row of elements can follow the real slab edge
                    hint = edge[1]
                else:
                    i0 = nearest_index(self.xs, c["x"])
                    j0 = nearest_index(self.ys, c["y"])
                    hint = "X" if abs(self.xs[i0] - c["x"]) >= abs(self.ys[j0] - c["y"]) else "Y"
                lost.append((c["x"], c["y"], name, "no free grid node near this column", hint))
                self.lost_ctx[(c["x"], c["y"], name)] = ("col", None, None, avoid, edge[0] if edge else 0.0)
        return lost

    def retry_lost(self, lost, radius, keep=None, boundary=None, span=3, area_target=None):
        """
        Second chance for a column or wall end that no pass could place: look
        further (the caller passes 2x the normal radius, and the index window
        is one wider). Same rules as the first try - the angle band, the node
        spacing, the locks - so nothing is let through that a normal claim
        would refuse, except the last-pass relaxed band that columns and wall
        ends always had.
        OUT: (still lost [...], True when something was claimed)
        """
        still = []
        got_any = False
        for item in lost:
            x, y, name = item[0], item[1], item[2]
            ctx = self.lost_ctx.get((x, y, name))
            if ctx is None:                      # a wall line with no grid line: a node cannot fix it
                still.append(item)
                continue
            kind, i, j, avoid, edge_d = ctx
            cand = self._near(x, y, radius, i, j, span)
            got = self._claim(x, y, name, cand, avoid_ring=avoid, must=True)
            if got is None and avoid and self.final_pass:
                got = self._claim(x, y, name, cand, must=True)
                if got is not None:
                    self.edge_columns.append((name, edge_d))
            if got is None and keep is not None:
                got = self._claim_by_repair(x, y, name, cand, keep, boundary, avoid_ring=avoid, area_target=area_target)
            if got is None:
                still.append(item)
            else:
                got_any = True
        return still, got_any

    def _claim_by_repair(self, x, y, name, candidates, keep, boundary, avoid_ring=False, area_target=None):
        """
        Last resort for a lost feature: put it on the nearest free node even though the
        move alone would break the angle band, then smooth the nodes around it. It stays
        only if every corner around the node ends up inside the hard band (20-165 deg),
        nothing folds and the node spacing holds; otherwise everything is put back.
        """
        for nd in candidates:
            if nd in self.owner or (avoid_ring and nd in self.ring):
                continue
            if nd in self.x_locked and abs(self.node[nd][0] - x) > NODE_TOL:
                continue
            if nd in self.y_locked and abs(self.node[nd][1] - y) > NODE_TOL:
                continue
            i, j = nd
            cells = [(ci, cj) for ci, cj in ((i - 1, j - 1), (i, j - 1), (i - 1, j), (i, j))
                     if 0 <= ci < self.nx - 1 and 0 <= cj < self.ny - 1]
            near = {(ci + a, cj + b) for ci, cj in cells for a in (0, 1) for b in (0, 1)}
            near.discard(nd)
            if any(math.hypot(self.node[o][0] - x, self.node[o][1] - y) < max(self.min_spacing, NODE_TOL * 2) for o in near):
                continue
            saved = dict(self.node)
            self.node[nd] = [x, y]
            self.owner[nd] = name
            area = {(ci, cj): self._cell_state(ci, cj) for ci, cj in cells}
            if any(st[0] for st in area.values()):
                self._restore(saved, nd)
                continue
            ring = {(i + a, j + b) for a in range(-2, 3) for b in range(-2, 3)} - {nd}
            self.smooth(keep, boundary, only=ring, area_target=area_target, skip_edge=True)
            ok = True
            for c in cells:
                bad, _, mn, mx = self._cell_state(*c)
                if bad or (c in keep and (mn < MIN_ANGLE_HARD or mx > MAX_ANGLE_HARD)):
                    ok = False
                    break
            if ok:
                return nd
            self._restore(saved, nd)
        return None

    def _restore(self, saved, nd):
        """Undo a tentative claim in place (mesh_floor holds references to node and owner)."""
        self.node.clear()
        self.node.update(saved)
        self.owner.pop(nd, None)

    def assign_inner_ends(self, chains, radius):
        """Optional: bend the nearest free node on the chain line onto an interior end."""
        for n, ch in enumerate(chains):
            if n not in self.chain_line:
                continue
            k = self.chain_line[n]
            for v in ch["inner"]:
                if ch["tag"] == "V":
                    j = nearest_index(self.ys, v)
                    if abs(self.ys[j] - v) <= radius / 3:
                        self._claim(ch["c"], v, "wall/beam joint", [(k, j)])
                else:
                    i = nearest_index(self.xs, v)
                    if abs(self.xs[i] - v) <= radius / 3:
                        self._claim(v, ch["c"], "wall/beam joint", [(i, k)])

    def _node_at(self, x, y, tag, k):
        rng = range(self.ny) if tag == "V" else range(self.nx)
        for t in rng:
            nd = (k, t) if tag == "V" else (t, k)
            if math.hypot(self.node[nd][0] - x, self.node[nd][1] - y) <= NODE_TOL:
                return nd
        return None

    def lock_chains(self, chains, warnings):
        """Straighten every node between a chain's two end nodes onto the chain line."""
        for n, ch in enumerate(chains):
            if n not in self.chain_line:
                continue
            k = self.chain_line[n]
            tag = ch["tag"]
            p1 = (ch["c"], ch["lo"]) if tag == "V" else (ch["lo"], ch["c"])
            p2 = (ch["c"], ch["hi"]) if tag == "V" else (ch["hi"], ch["c"])
            a = self._node_at(*p1, tag, k)
            b = self._node_at(*p2, tag, k)
            if a is None or b is None:
                continue
            idx = 1 if tag == "V" else 0
            lo, hi = sorted((a[idx], b[idx]))
            for t in range(lo, hi + 1):
                nd = (k, t) if tag == "V" else (t, k)
                (self.x_locked if tag == "V" else self.y_locked)[nd] = 1
                if nd in self.owner:
                    continue
                x, y = self.node[nd]
                tx, ty = (ch["c"], y) if tag == "V" else (x, ch["c"])
                if self._move_ok(nd, tx, ty):
                    self.node[nd] = [tx, ty]
                else:
                    m = ch["members"][0]
                    warnings.append({"kind": m["kind"], "uid": m["uid"],
                                     "reason": "straightening this wall/beam line would fold an element - left bent"})

    # ------------------------------------------------------------------
    # quality smoothing of free nodes
    # ------------------------------------------------------------------
    def smooth(self, keep, boundary=None, sweeps=SMOOTH_SWEEPS, min_gain=SMOOTH_MIN_GAIN, only=None, area_target=None, skip_edge=False):
        """
        Local repair: nudge FREE nodes so the worst corner around each one gets
        closer to square. Topology never changes.

        keep      the cells that will become elements (only their corners count)
        boundary  the slab edge (shapely line), or None before it is known. A node
                  within BOUNDARY_TOL of it may only slide ALONG it.
        only      optional set of nodes: start from those instead of every bad node
        skip_edge  leave nodes on the edge of the kept region alone (before the slab-edge
                  projection: they are about to be moved onto the edge anyway)
        area_target  the slab area. A node on the edge of the kept region (it can change the
                  mesh area) only moves if the mesh area does not get further from this.

        Which nodes move: not an owner (columns, wall ends, slab corners never
        move); a node in x_locked keeps its x (it slides along a vertical wall
        line), one in y_locked keeps its y, both -> fixed.

        Objective per node: w = the worst corner in its kept cells,
        max(max angle - 90, 90 - min angle). Candidates: the Laplacian point (area-weighted
        mean of the centres of the other three corners of each touching cell) and
        8 compass steps of 0.25 x the shortest incident edge, halved up to 3 times.
        The best candidate is taken only if it strictly lowers w AND _move_ok
        (angle band, folds, node spacing) passes.

        Only nodes touching a kept cell outside the 30-150 deg band are visited at
        first; a moved node wakes its neighbours for the next sweep (they are
        skipped again if they are inside the band). That keeps the cost proportional to the bad spots.
        OUT: number of accepted moves
        """
        cells_of: dict = {}
        for (ci, cj) in sorted(keep):
            for nd in ((ci, cj), (ci + 1, cj), (ci + 1, cj + 1), (ci, cj + 1)):
                cells_of.setdefault(nd, []).append((ci, cj))

        node = self.node

        def w_of(nd):
            w = 0.0
            for ci, cj in cells_of[nd]:
                v = _cell_dev(node[(ci, cj)], node[(ci + 1, cj)], node[(ci + 1, cj + 1)], node[(ci, cj + 1)])
                if v > w:
                    w = v
            return w

        def cells_area(nd):
            return sum(signed_area([node[(ci, cj)], node[(ci + 1, cj)], node[(ci + 1, cj + 1)], node[(ci, cj + 1)]])
                       for ci, cj in cells_of[nd])

        mesh_area = sum(cells_area_of(node, c) for c in keep) if area_target is not None else 0.0

        def around(nd):
            i, j = nd
            return [(i + a, j + b) for a in (-1, 0, 1) for b in (-1, 0, 1) if (a or b) and (i + a, j + b) in cells_of]

        active = {nd for nd in (cells_of if only is None else only) if nd in cells_of and w_of(nd) > SMOOTH_ACTIVE_W}
        moves = 0
        for _ in range(sweeps):
            gain_max = 0.0
            nxt = set()
            for nd in sorted(active):
                if nd in self.owner or (nd in self.x_locked and nd in self.y_locked):
                    continue
                if skip_edge and len(cells_of[nd]) < 4:
                    continue
                w0 = w_of(nd)
                if w0 <= SMOOTH_ACTIVE_W:          # inside 30-150 deg: good enough, leave it
                    continue
                cand = self._smooth_candidates(nd, cells_of[nd], boundary)
                edge_node = area_target is not None and (len(cells_of[nd]) < 4 or (
                    boundary is not None and boundary.distance(Point(*self.node[nd])) <= BOUNDARY_TOL))
                a0 = cells_area(nd) if edge_node else 0.0
                scored = []
                for k, (x, y) in enumerate(cand):
                    old = self.node[nd]
                    self.node[nd] = [x, y]
                    scored.append((w_of(nd), k, x, y, cells_area(nd) - a0 if edge_node else 0.0))
                    self.node[nd] = old
                scored.sort()
                for w1, _, x, y, da in scored:
                    if w1 >= w0 - 1e-9:
                        break
                    if edge_node and abs(mesh_area + da - area_target) > abs(mesh_area - area_target) + 1e-9:
                        continue
                    if self._move_ok(nd, x, y, True):
                        self.node[nd] = [x, y]
                        mesh_area += da
                        moves += 1
                        gain_max = max(gain_max, w0 - w1)
                        nxt.add(nd)
                        nxt.update(around(nd))
                        break
            if gain_max <= min_gain:
                break
            active = nxt
        return moves

    def _smooth_candidates(self, nd, cells, boundary):
        x0, y0 = self.node[nd]
        i, j = nd
        # shortest edge from nd to a grid neighbour that shares a kept cell
        nbrs = set()
        for ci, cj in cells:
            for a in ((ci, cj), (ci + 1, cj), (ci + 1, cj + 1), (ci, cj + 1)):
                if a != nd and (abs(a[0] - i) + abs(a[1] - j)) == 1:
                    nbrs.add(a)
        if not nbrs:
            return []
        shortest = min(math.hypot(self.node[a][0] - x0, self.node[a][1] - y0) for a in nbrs)
        raw = []
        # Laplacian: area-weighted mean of the centres of the other three corners of each cell
        sx = sy = sw = 0.0
        for ci, cj in cells:
            q = [self.node[(ci, cj)], self.node[(ci + 1, cj)], self.node[(ci + 1, cj + 1)], self.node[(ci, cj + 1)]]
            area = abs(signed_area(q)) or 1e-9
            others = [(ci + a, cj + b) for a in (0, 1) for b in (0, 1) if (ci + a, cj + b) != nd]
            sx += area * sum(self.node[o][0] for o in others) / 3.0
            sy += area * sum(self.node[o][1] for o in others) / 3.0
            sw += area
        if sw > 0:
            raw.append((sx / sw, sy / sw))
        r = math.sqrt(0.5)
        for k in range(4):
            step = 0.25 * shortest / (2 ** k)
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (r, r), (r, -r), (-r, r), (-r, -r)):
                raw.append((x0 + dx * step, y0 + dy * step))
        on_edge = boundary is not None and boundary.distance(Point(x0, y0)) <= BOUNDARY_TOL
        out = []
        for x, y in raw:
            if on_edge:
                q = boundary.interpolate(boundary.project(Point(x, y)))
                x, y = q.x, q.y
            # a locked coordinate never moves, not even by the projection onto a slab edge that is a
            # hundredth of an inch off the wall line (that would make the wall 99.9% on edges)
            if nd in self.x_locked:
                if abs(x - x0) > NODE_TOL and on_edge:
                    continue
                x = x0
            if nd in self.y_locked:
                if abs(y - y0) > NODE_TOL and on_edge:
                    continue
                y = y0
            if math.hypot(x - x0, y - y0) > 1e-6:
                out.append((x, y))
        return out

    def assign_corners(self, boundary_edges, outline_corners=()):
        """Slab corners: nearest node only, never a new line. Best effort.
        outline_corners (grid-bend-1.7, M16): corners of any edge direction; they may take any of the nearest
        2 x 2 nodes, since their coordinates were harvested a line sits within the snap tolerance of each."""
        corners = sorted({(round(e[0], 4), round(e[1], 4)) for e in boundary_edges} |
                         {(round(e[2], 4), round(e[3], 4)) for e in boundary_edges})
        for x, y in corners:
            self._claim(x, y, "slab corner", [(nearest_index(self.xs, x), nearest_index(self.ys, y))])
        done = set(corners)
        for x, y in outline_corners:
            if (round(x, 4), round(y, 4)) in done:
                continue
            i0, j0 = nearest_index(self.xs, x), nearest_index(self.ys, y)
            cand = sorted(((abs(self.xs[i] - x) + abs(self.ys[j] - y), i, j)
                           for i in (i0 - 1, i0, i0 + 1) for j in (j0 - 1, j0, j0 + 1)
                           if 0 <= i < self.nx and 0 <= j < self.ny))
            self._claim(x, y, "slab corner", [(i, j) for _, i, j in cand[:4]])


def mesh_floor(floor: dict, params: Params | None = None) -> dict:
    """One floor -> one mesh. With Params.line_merge (default) the R14 thin-bay merge runs first (see _merge_lines);
    line_merge=False is one plain build. Same floor and params give the same answer (result["line_merge"]["seconds"] aside)."""
    p = params or Params()
    from .slab import prepared
    ready = prepared(floor, p, lambda f, q: mesh_floor(f, q))
    if ready is not None:
        return ready
    if p.split_slabs:
        parts = slab_parts(floor, p)
        if len(parts) > 1:
            got = join_slabs(floor, p, [mesh_floor(f, q) for f, q in zip(parts, of_floor(p, parts))])
            return better_whole(got, lambda: mesh_floor(floor, replace(p, split_slabs=False)), p)
    if floor.get("openings"):               # the solid slab first, then the openings are cut into its mesh (app/cutin.py)
        from .cutin import solid_floor
        from .tune import cut_openings
        return cut_openings(floor, p, [mesh_floor(solid_floor(floor), replace(p, keep_target=True, draft=True))])[0][0]
    if not p.line_merge:
        return _mesh_once(floor, p)
    r = _merge_lines(floor, p)
    # A bay is split by its width on the grid; a line bent to a column can leave the real side longer than the limit (column to slab edge). Then the floor is built once more with bays split sooner, and that mesh is taken only when it breaks less.
    tight = SIDE_RETRY * min(p.max_side, p.edge_max_side)
    if p.post_passes and r["status"] == "SUCCEEDED" and p.fill_size > tight:
        from .tune import broken_count, broken_profile, profile_no_worse
        was = broken_profile(r["metrics"], p, True)
        if {"side_interior", "side_edge"} & set(was):
            t = _merge_lines(floor, replace(p, fill_size=tight))
            if t["status"] == "SUCCEEDED" and broken_count(t["metrics"], p, True) < broken_count(r["metrics"], p, True) \
                    and profile_no_worse(broken_profile(t["metrics"], p, True), was):
                t["params"] = r["params"]
                return t
    return r


SIDE_RETRY = 0.82            # share of the side limit the second build splits bays at
SLAB_MIN_AREA = 14400.0      # sq in; a separate scrap of slab smaller than this stays with the slab nearest to it


def slab_parts(floor, p):
    """The floor cut into its separate slabs: [floor dict], west to east; [floor] when it is one slab. A column goes to the nearest slab. A wall or
    beam goes to every slab it touches (each slab lines its own stretch), or to the nearest one. An opening goes to every slab it takes a piece of, with the outline
    it has on the whole floor (a side can move out to a column of the slab beside it: opening_snap). The input is not changed."""
    pts = {pt["uid"]: (float(pt["x"]), float(pt["y"])) for pt in floor["points"]}
    shells = []
    for sh in floor["shells"]:
        xy = [pts[u] for u in (sh.get("vertices") or sh.get("corners")) if u in pts]
        if sh.get("section") not in p.exclude_sections and len(xy) >= 3:
            shells.append((sh, Polygon(xy).buffer(0)))
    whole = unary_union([q for _, q in shells]) if shells else None
    big = sorted((g for g in getattr(whole, "geoms", [whole]) if g is not None and g.area >= SLAB_MIN_AREA), key=lambda g: g.bounds)
    if len(big) < 2:
        return [floor]

    def nearest(q):
        return min(range(len(big)), key=lambda k: (round(big[k].distance(q), 6), k))
    parts = [{**floor, "shells": [], "plan_columns": [], "plan_segments": [], "openings": []} for _ in big]
    for sh, q in shells:
        if q.area > 0:
            parts[nearest(q.representative_point())]["shells"].append(sh)
    for c in floor.get("plan_columns", []):
        parts[nearest(Point(c["x"], c["y"]))]["plan_columns"].append(c)
    for g in floor.get("plan_segments", []):
        ln = LineString([(g["x1"], g["y1"]), (g["x2"], g["y2"])])
        for k in [k for k in range(len(big)) if big[k].distance(ln) <= 1.0] or [nearest(ln)]:
            parts[k]["plan_segments"].append(g)
    if floor.get("openings"):
        from .cutin import SMALLEST
        from .openings import outlines, pieces
        _, cols, segs = _features(floor, p)
        for (uid, _, _), q in zip(outlines(floor), pieces([q for _, q in shells], floor, p, cols, segs)[1]):
            for part, g in zip(parts, big):
                if q.intersection(g).area >= SMALLEST:
                    part["openings"].append({"uid": uid, "vertices": [list(c) for c in q.exterior.coords[:-1]], "as_is": True})
    return parts


def of_floor(p, parts):
    """The settings for each of the separate slabs of a floor: its edge is measured as a share of the whole floor (Params.floor_area) and the other slabs are
    closed to its elements (Params.beside)."""
    slabs = [_slab(f, p) for f in parts]
    return [replace(p, split_slabs=False, keep_target=True, floor_area=sum(s.area for s in slabs),
                    beside=unary_union([s for i, s in enumerate(slabs) if i != k]).wkb_hex) for k in range(len(slabs))]


@functools.lru_cache(maxsize=16)
def _outline_of(text):
    from shapely import from_wkb
    return from_wkb(text)


def slab_beside(p):
    """The slabs beside the one that is being finished, or None."""
    return _outline_of(p.beside) if p.beside else None


def _slab(floor, p):
    """The solid slab of a floor: its slab objects as one shape."""
    pts = _features(floor, p)[0]
    outlines = [[pts[u] for u in (sh.get("vertices") or sh.get("corners")) if u in pts] for sh in floor["shells"] if sh.get("section") not in p.exclude_sections]
    return unary_union([Polygon(c).buffer(0) for c in outlines if len(c) >= 3])


def column_key(c):
    """Columns in the order of where they stand; the name decides only between two at one place. The same layout gives the same mesh, whatever the names are."""
    return float(c["x"]), float(c["y"]), str(c["uid"])


def segment_key(g):
    """Walls and beams in the same way, whichever end was drawn first."""
    return (str(g["kind"]), *sorted([(float(g["x1"]), float(g["y1"])), (float(g["x2"]), float(g["y2"]))]), str(g["uid"]))


def shell_key(pts):
    """Slab objects in the same way. pts = {uid: (x, y)}."""
    return lambda sh: (sorted(pts[u] for u in (sh.get("vertices") or sh.get("corners") or ()) if u in pts), str(sh["uid"]))


def _features(floor, p):
    """(points, columns, walls and beams) of a floor that count with these settings, in the fixed order."""
    ex = {str(u) for u in p.exclude_column_uids}
    cols = sorted((c for c in floor.get("plan_columns", []) if c.get("section") not in p.exclude_column_sections and str(c["uid"]) not in ex), key=column_key)
    return ({q["uid"]: (float(q["x"]), float(q["y"])) for q in floor["points"]}, cols,
            sorted(floor.get("plan_segments", []), key=segment_key))


def _clear_overlap(xy, quads, slab_of, doms, cols, segs, p):
    """Each slab is meshed on its own, so an element may reach over the joint onto the slab beside it (l01, l02, l04). Pull those edges back
    (outline.clear_neighbour): first with every slab corner held, then, where elements still overlap, with the corners free. Returns xy."""
    from . import outline, post
    from .tune import profile_no_worse
    els = [[q for q in quads if slab_of[q[0]] == k] for k in range(len(doms))]

    def area(k):
        return unary_union([shapely.make_valid(Polygon([xy[u] for u in q])) for q in els[k]])
    order = [(k, False) for k in range(len(doms))] + [(k, True) for k in reversed(range(len(doms)))]
    for k, corners in order:
        if not overlapping_pairs(xy, quads):
            break
        out = unary_union([area(i) for i in range(len(doms)) if i != k])
        near = doms[k].buffer(1.0)
        cs = [c for c in cols if near.contains(Point(c["x"], c["y"]))]
        sg = [g for g in segs if near.intersects(LineString([(g["x1"], g["y1"]), (g["x2"], g["y2"])]))]

        def judge(pts, quads_):
            a, b, _ = post.compact(pts, quads_)
            return post._score(lambda *_: measure_mesh(a, b, doms[k], cs, sg, p, [], area_domain=doms[k], keep_out=out, pairs=False)["metrics"],
                               p, pts, quads_, doms[k], None)
        own = {u: xy[u] for q in els[k] for u in q}
        got, _, _ = outline.clear_neighbour(own, els[k], [(c["x"], c["y"]) for c in cs], sg, outline._Outline(doms[k], out), out, p, judge,
                                            judge(own, els[k]), profile_no_worse, corners)
        xy = {**xy, **got}
    return xy


def better_whole(joined, build_whole, p, parts=()):
    """The joined slabs, unless they could not be joined or still break a core rule (overlap, hanging node, lost wall ...): then the floor is also
    built in one piece and the better of the two is used. parts = the meshes that were joined, when they are the best a search found: what is broken in
    them already does not come from the joint, and building the floor in one piece does not mend it."""
    from .tune import core_broken_count, finalist_rank
    if joined is not None and core_broken_count(joined["metrics"], p) <= sum(core_broken_count(r["metrics"], p) for r in parts):
        return joined
    whole = build_whole()
    if joined is None or (whole["status"] == "SUCCEEDED" and finalist_rank(whole["metrics"], p) < finalist_rank(joined["metrics"], p)):
        return whole
    return joined


def _clear_joint(xy, quads, slab_of, fixed, segs, clear=0.6):
    """Two separate slabs a fraction of an inch apart are not joined, but a node of one that stands within the hanging-node tolerance (0.5 in) of a
    side of the other reads as a hanging node (l04: 0.48 in). It moves straight away from that side, off the element behind it, until it is `clear` in off it. A
    node on a column, a wall or a wall end never moves, and a move stays only when fewer nodes hang. Changes xy."""
    own = collections.defaultdict(list)
    for q in quads:
        for k in range(len(q)):
            own[tuple(sorted((q[k - 1], q[k])))].append(q)
    rim = [k for k, qs in own.items() if len(qs) == 1]
    walls = [LineString([(g["x1"], g["y1"]), (g["x2"], g["y2"])]) for g in segs]

    def hanging():
        return _hanging_nodes([{"x": xy[u][0], "y": xy[u][1]} for u in range(1, len(xy) + 1)], rim)
    now = hanging()
    for u, (a, b) in list(now):
        x, y = xy[u]
        if slab_of[u] == slab_of[a] or any(math.dist(xy[u], q) <= NODE_TOL for q in fixed) or any(w.distance(Point(x, y)) <= 1.0 for w in walls):
            continue
        dx, dy = xy[b][0] - xy[a][0], xy[b][1] - xy[a][1]
        L = math.hypot(dx, dy)
        q = own[tuple(sorted((a, b)))][0]
        off, inside = [(dx * (v - xy[a][1]) - dy * (w - xy[a][0])) / L          # signed: left of a-b is positive
                       for w, v in ((x, y), [sum(xy[c][k] for c in q) / len(q) for k in (0, 1)])]
        step = -math.copysign(clear, inside) - off
        xy[u] = (x - dy / L * step, y + dx / L * step)
        new = hanging()
        if len(new) < len(now):
            now = new
        else:
            xy[u] = (x, y)


def join_slabs(floor, p, results):
    """The meshes of the separate slabs as ONE result, numbered 1..n and measured again as a whole. None when a slab has no mesh."""
    from shapely import from_wkb
    from . import post
    if any(r["status"] != "SUCCEEDED" or not r["elements"] for r in results):
        return None
    results = [{**r, **r.get("solid", {})} for r in results]
    pts = {pt["uid"]: (float(pt["x"]), float(pt["y"])) for pt in floor["points"]}
    xy, quads, recs, original, pre, targets, slab_of = {}, [], [], set(), [], [], {}
    by_uid = {str(sh["uid"]): sh for sh in floor["shells"]}
    for r in results:
        k = len(xy)
        xy.update({k + n["local_uid"]: (n["x"], n["y"]) for n in r["nodes"]})
        slab_of.update({k + n["local_uid"]: len(targets) for n in r["nodes"]})
        original |= {k + n["local_uid"] for n in r["nodes"] if n["is_original"]}
        quads += [[k + u for u in e["nodes"]] for e in r["elements"]]
        recs += [by_uid[str(e["parent_uid"])] for e in r["elements"]]
        t = r["target"]
        pre += [w for w in r["validation_warnings"][:t["warnings"]] if w not in pre]
        targets.append(from_wkb(t["wkb"]))
    shells = [{"rec": sh, "poly": Polygon([pts[u] for u in (sh.get("vertices") or sh.get("corners")) if u in pts]).buffer(0)}
              for sh in {id(q): q for q in recs}.values()]
    for s in shells:
        s["prep"] = prep(s["poly"])
    at = {id(s["rec"]): s for s in shells}
    domain = unary_union([from_wkb(r["target"]["slab"]) for r in results])
    ex = {str(u) for u in p.exclude_column_uids}
    cols = sorted((c for c in floor.get("plan_columns", []) if c.get("section") not in p.exclude_column_sections and str(c["uid"]) not in ex),
                  key=column_key)
    segs = sorted(floor.get("plan_segments", []), key=segment_key)
    cores = post.find_cores(segs, domain, cols)
    rim = unary_union([c["poly"] for c in cores]) if cores else None
    # two slab corners closer than the minimum node spacing (3 in across a joint on l01) share one node, as they do without the split. A node on a
    # column, a wall or a beam never moves, and a merge stays only when no rule is broken more often.
    from .tune import broken_profile, core_broken_count, profile_no_worse
    fixed = [(c["x"], c["y"]) for c in cols] + [(g[a], g[b]) for g in segs for a, b in (("x1", "y1"), ("x2", "y2"))]
    lines = [LineString([(g["x1"], g["y1"]), (g["x2"], g["y2"])]) for g in segs]
    target = unary_union(targets)

    def held(u):
        return any(math.dist(xy[u], q) <= NODE_TOL for q in fixed) or any(ln.distance(Point(xy[u])) <= 0.5 for ln in lines)

    def state(els):
        a, b, _ = post.compact(xy, els)
        m = measure_mesh(a, b, domain, cols, segs, p, [], area_domain=target, rim_cores=rim)["metrics"]
        # closing the joint covers the joint itself, so the two edge-gap rules do not judge it
        return core_broken_count(m, p), {k: n for k, n in broken_profile(m, p, True).items() if k not in ("outline_gap", "outline_over")}

    def merged(els, pairs):
        to = {gone: keep for keep, gone in pairs}
        return [[to.get(u, u) for u in q] for q in els]
    if overlapping_pairs(xy, quads):
        xy = _clear_overlap(xy, quads, slab_of, targets, cols, segs, p)
    merges, seen = [], set()
    for a, b, _ in _close_pairs([{"local_uid": u, "x": x, "y": y} for u, (x, y) in xy.items()], float(p.min_node_spacing)):
        a, b = sorted((a["local_uid"], b["local_uid"]))
        if slab_of[a] == slab_of[b] or {a, b} & seen or (held(a) and held(b)):
            continue
        merges.append((b, a) if held(b) else (a, b))
        seen |= {a, b}
    used = []
    if merges:                 # all together first: one merge alone can leave the next node hanging on a half-closed joint
        now = state(quads)
        for group in [merges] + ([[m] for m in merges] if len(merges) > 1 else []):
            if used == merges:
                break
            new = merged(quads, group)
            st = state(new)
            if st[0] < now[0] and profile_no_worse(st[1], now[1]):
                quads, now = new, st
                used += group
        original |= {keep for keep, gone in used if gone in original}
    if used:
        xy, quads, ids = post.compact(xy, quads)
        original = {ids[u] for u in original if u in ids}
        slab_of = {ids[u]: k for u, k in slab_of.items() if u in ids}
    fixed += _outline_corners(domain)
    _clear_joint(xy, quads, slab_of, fixed, segs)
    holes = None
    if floor.get("openings"):
        from .cutin import moved_note, opening_report, solid_apart
        from .openings import pieces
        solid, ops, moved = pieces([Polygon([pts[u] for u in v if u in pts]).buffer(0) for sh in floor["shells"] for v in [sh.get("vertices") or sh.get("corners")]
                                    if sh.get("section") not in p.exclude_sections and sum(u in pts for u in v) >= 3], floor, p, cols, segs, holes=False)
        pre += [w for w in map(moved_note, moved) if w not in pre]
        state_of, said = opening_report(floor, ops, solid, xy, quads, cols)
        pre += said
        holes = {**state_of, "elements_solid": sum(r["openings"]["elements_solid"] if r.get("openings") else len(r["elements"]) for r in results),
                 "steps": [s for r in results if r.get("openings") for s in r["openings"]["steps"]]}
    n_pre = len(pre)
    ms = measure_mesh(xy, quads, domain, cols, segs, p, pre, area_domain=target, parents=[at[id(q)] for q in recs],
                      original=original, rim_cores=rim)
    lead = max(results, key=lambda r: r["metrics"]["slab_area"])
    out = {k: v for k, v in lead.items() if k not in ("target", "plain", "solid", "openings")}
    elements = [{"local_uid": i + 1, "nodes": list(q), "area": pe["area"], "parent_uid": rec["uid"], "section": rec.get("section"),
                 "min_angle": pe["min_angle"], "aspect": pe["aspect"]} for i, (q, rec, pe) in enumerate(zip(quads, recs, ms["per_element"]))]
    out.update(nodes=ms["nodes"], elements=elements, metrics=ms["metrics"], validation_warnings=pre)
    out["grid"] = {k: sorted({v for r in results for v in r["grid"][k]}) for k in ("x_lines", "y_lines")}
    out["grid_lines"] = tuple(sorted({v for r in results for v in r["grid_lines"][k]}) for k in (0, 1))
    ops = [o for r in results for o in r["opening_growth"]["openings"]]
    out["opening_growth"] = {"percent": float(p.opening_growth), "openings": ops, "total_grown_area": round(sum(o["grown_area"] for o in ops), 2)}
    out["suggested_column_exclusions"] = _suggest_exclusions(floor, p, domain)
    if all("line_merge" in r for r in results):
        lm = [r["line_merge"] for r in results]
        out["line_merge"] = {"dropped": [d for m in lm for d in m["dropped"]], "rebuilds": sum(m["rebuilds"] for m in lm),
                             "seconds": round(sum(m["seconds"] for m in lm), 2), "stopped_at_limit": any(m["stopped_at_limit"] for m in lm),
                             "fell_back_to_plain": any(m["fell_back_to_plain"] for m in lm),
                             "rejected_merge": next((m["rejected_merge"] for m in lm if m["rejected_merge"]), None)}
    posts = [r["post"] for r in results if "post" in r]
    if posts:                  # counts over the whole floor, not of the largest slab
        out["post"] = {k: (any(q.get(k) for q in posts) if isinstance(v, bool) else sum(q.get(k, 0) for q in posts) if isinstance(v, (int, float))
                           else {n: sum(q.get(k, {}).get(n, 0) for q in posts) for n in v} if isinstance(v, dict) else v) for k, v in posts[0].items()}
    if p.keep_target:
        out["target"] = {"wkb": target.wkb, "slab": domain.wkb, "warnings": n_pre}
    out["slabs"] = [{"elements": len(r["elements"]), "bounds": [round(v, 1) for v in from_wkb(r["target"]["slab"]).bounds]} for r in results]
    if holes is not None:
        out["openings"] = holes
        solid_apart(out)
    return out


def _bays(arr):
    """Interior lines of arr with the two bays beside each: [(left, right, coordinate)]."""
    return [(arr[k] - arr[k - 1], arr[k + 1] - arr[k], arr[k]) for k in range(1, len(arr) - 1)]


def _merge_lines(floor, p):
    """
    R14 thin-bay merge, an ordered checked sweep (owner OK 2026-12-14). Candidates = interior grid lines beside a bay
    narrower than min_strip whose two bays together are <= fill_size (target_size when fill_size is 0). Taken in a FIXED
    order (merged width, axis, coordinate); each is added to drop_lines (cumulative) and the floor rebuilt without the
    final passes. The drop stays when tune.hard_checks is at least as good (no more broken things, no new kind of broken
    rule) AND the element count drops, or when it lowers the broken count. Rounds repeat until nothing changes (max 4).
    The dropped lines are reported in result["line_merge"], for information only - never read back.
    """
    from .tune import broken_count, broken_profile, profile_no_worse
    t0 = time.perf_counter()
    base = replace(p, line_merge=False, post_passes=False, split_opening_corners=False)    # the trial rebuilds see the plain grid; the corner split is done once, in the final build
    cur = _mesh_once(floor, base)
    dropped: list = []
    rebuilds = 0
    timed_out = False
    fell_back = False
    rejected = None
    if cur["status"] == "SUCCEEDED":
        def score(r):
            m = r["metrics"]
            return broken_count(m, p), broken_profile(m, p), m["element_count"]
        cs = score(cur)
        limit = max(p.fill_size or p.target_size, p.max_side)       # two bays merged may be as wide as the interior side limit
        for _ in range(4):
            xs, ys = cur["grid_lines"]
            cands = sorted((round(l + r, 3), axis, round(c, 4)) for axis, arr in (("X", xs), ("Y", ys))
                           for l, r, c in _bays(arr) if min(l, r) < p.min_strip and l + r <= limit + 1e-6)
            changed = False
            for _, axis, c in cands:
                now = cur["grid_lines"][0 if axis == "X" else 1]
                # the line must still be there, and its two bays still a thin pair (a neighbour's drop changes them)
                if not any(abs(c - v) <= 1.0 and min(l, r) < p.min_strip and l + r <= limit + 1e-6 for l, r, v in _bays(now)):
                    continue
                if rebuilds >= p.r14_max_rebuilds:     # counted budget, never seconds: same floor -> same mesh on any machine
                    timed_out = True
                    break
                q = replace(base, drop_lines=base.drop_lines + ((axis, c),))
                new = _mesh_once(floor, q)
                rebuilds += 1
                if new["status"] != "SUCCEEDED":
                    continue
                ns = score(new)
                if DEBUG_R14:
                    print('R14', axis, c, 'el', cs[2], '->', ns[2], 'broken', cs[0], '->', ns[0], ns[1], flush=True)
                # keep: no kind of broken rule that was not there, and either fewer broken things or fewer elements
                # with no more broken things
                # an element over an opening is never traded for a gain elsewhere, one over another opening neither
                if ns[1].get("over_openings", 0) > cs[1].get("over_openings", 0):
                    continue
                if any(a > 144.0 and a > b + 0.5 for a, b in zip(new["metrics"]["over_each_opening"], cur["metrics"]["over_each_opening"])):
                    continue
                if (profile_no_worse(ns[1], cs[1]) or (p.line_merge_trade and ns[0] < cs[0])) and (ns[0] < cs[0] or (ns[0] <= cs[0] and ns[2] < cs[2])):
                    base, cur, cs, changed = q, new, ns, True
                    dropped.append([axis, c])
            if not changed or timed_out:
                break
    final = _mesh_once(floor, replace(base, post_passes=p.post_passes, split_opening_corners=p.split_opening_corners)) if (dropped or p.post_passes or p.split_opening_corners) else cur
    if dropped and not p.draft and final["status"] == "SUCCEEDED" and broken_count(final["metrics"], p) > 0:
        # the thin-bay merge must never leave the floor worse than not merging: compare with the plain build
        plain = _mesh_once(floor, replace(p, line_merge=False))
        if plain["status"] == "SUCCEEDED" and broken_count(plain["metrics"], p) < broken_count(final["metrics"], p):
            from .tune import hard_checks
            rejected = {"elements": final["metrics"]["element_count"], "broken": hard_checks(final["metrics"], p), "dropped": dropped}
            final, fell_back = plain, True
    if final["status"] == "SUCCEEDED":
        final["line_merge"] = {"dropped": [] if fell_back else dropped, "rebuilds": rebuilds, "seconds": round(time.perf_counter() - t0, 2),
                               "stopped_at_limit": timed_out, "fell_back_to_plain": fell_back, "rejected_merge": rejected}
    return final


def _mesh_once(floor: dict, params: Params) -> dict:
    p = params
    h = float(p.target_size)
    s = float(p.snap_tol)
    sw = float(p.wall_snap_tol)
    warnings: list[dict] = []
    if h <= 0 or s < 0 or sw < 0 or p.min_node_spacing < 0:
        return _rejected("target_size must be > 0, both snap tolerances >= 0 and min_node_spacing >= 0")
    if s >= h / 2:
        return _rejected(f"snap_tol ({s:g} in) must be less than half of target_size ({h:g} in), "
                         "otherwise two neighbouring lines can both claim the same feature")

    pts = {pt["uid"]: (float(pt["x"]), float(pt["y"])) for pt in floor["points"]}

    # ---------------- slabs -> shapely polygons ----------------
    shells = []
    for sh in sorted(floor["shells"], key=shell_key(pts)):
        if sh.get("section") in p.exclude_sections:
            continue
        verts = sh.get("vertices") or sh.get("corners")
        xy = [pts[u] for u in verts if u in pts]
        if len(xy) < 3:
            continue
        poly = Polygon(xy)
        if not poly.is_valid:
            poly = poly.buffer(0)
            warnings.append({"kind": "SHELL", "uid": sh["uid"], "reason": "slab polygon self-intersects - repaired with buffer(0)"})
        if poly.area <= 0:
            continue
        shells.append({"rec": sh, "xy": xy, "poly": poly, "prep": prep(poly)})
    if not shells:
        return _rejected("no meshable slab polygons on this floor")

    cols = sorted((c for c in floor.get("plan_columns", [])
                   if c.get("section") not in p.exclude_column_sections
                   and str(c["uid"]) not in {str(u) for u in p.exclude_column_uids}),
                  key=column_key if p.outline_corners else lambda c: str(c["uid"]))          # the 1.5 mesh took them by name
    segs = sorted(floor.get("plan_segments", []), key=segment_key)
    from .cutin import moved_note
    from .openings import slab_domain
    real_domain, snapped = slab_domain([r["poly"] for r in shells], floor, p, cols, segs)
    warnings += [moved_note(o) for o in snapped]
    domain = real_domain          # the mesh target; with opening_growth it becomes the slab minus the grown openings
    domain_prep = prep(domain)
    domain_boundary = domain.boundary
    boundary_edges = []
    for r in shells:
        boundary_edges += axis_edges(r["xy"])
    if snapped:          # a hole that got larger has no slab object edge in the list above
        have = {tuple(round(v, 2) for v in e) for e in boundary_edges} | {tuple(round(v, 2) for v in e[2:] + e[:2]) for e in boundary_edges}
        for g in getattr(real_domain, "geoms", [real_domain]):
            for ring in [g.exterior, *g.interiors]:
                boundary_edges += [e for e in axis_edges(_clean_ring(list(ring.coords)[:-1])) if tuple(round(v, 2) for v in e) not in have]
    growth_report: list = []
    holes = find_openings(real_domain, segs, float(p.opening_growth))
    growable = [(sd, h) for h in holes for sd in h["sides"] if not sd["lined"] and sd["limit"] > NODE_TOL]

    def edge_tol(x1, y1, x2, y2):
        """Snap tolerance of a slab-edge coordinate: the one-sided band outward for a growable opening side, else s."""
        vert = abs(x1 - x2) <= AXIS_TOL
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        for sd, _ in growable:
            if (sd["axis"] == "V") == vert and abs(sd["c"] - (x1 if vert else y1)) <= NODE_TOL \
                    and sd["lo"] - NODE_TOL <= (my if vert else mx) <= sd["hi"] + NODE_TOL:
                return (sd["limit"], 0.0) if sd["sign"] < 0 else (0.0, sd["limit"])
        return s

    # ---------------- 1. HARVEST ----------------
    # (coordinate, priority, tolerance). Structural lines get the tight tolerance.
    fx: list[tuple[float, int, float]] = []
    fy: list[tuple[float, int, float]] = []
    chains = build_chains(segs)
    _input_warnings(cols, chains, warnings)
    feats: list = []        # point features (columns, chain ends): (index in fx, index in fy, x, y)
    for c in cols:
        feats.append((len(fx), len(fy), c["x"], c["y"]))
        fx.append((c["x"], PRI_COLUMN, s))
        fy.append((c["y"], PRI_COLUMN, s))
    for ch in chains:
        ch["ent"] = len(fx) if ch["tag"] == "V" else len(fy)     # index of its line entry in fx / fy
        if ch["tag"] == "V":                   # vertical line: its X is a whole line, its ends are Ys
            iw = len(fx)
            fx.append((ch["c"], PRI_WALL_LINE, sw))
            fy.append((ch["lo"], PRI_SEG_END, sw)); fy.append((ch["hi"], PRI_SEG_END, sw))
            feats += [(iw, len(fy) - 2, ch["c"], ch["lo"]), (iw, len(fy) - 1, ch["c"], ch["hi"])]
        else:
            iw = len(fy)
            fy.append((ch["c"], PRI_WALL_LINE, sw))
            fx.append((ch["lo"], PRI_SEG_END, sw)); fx.append((ch["hi"], PRI_SEG_END, sw))
            feats += [(len(fx) - 2, iw, ch["lo"], ch["c"]), (len(fx) - 1, iw, ch["hi"], ch["c"])]
    for x1, y1, x2, y2 in boundary_edges:
        if abs(x1 - x2) <= AXIS_TOL:
            fx.append((x1, PRI_BOUNDARY, edge_tol(x1, y1, x2, y2)))
            fy.append((y1, PRI_BOUNDARY, s)); fy.append((y2, PRI_BOUNDARY, s))
        else:
            fy.append((y1, PRI_BOUNDARY, edge_tol(x1, y1, x2, y2)))
            fx.append((x1, PRI_BOUNDARY, s)); fx.append((x2, PRI_BOUNDARY, s))
    outline_pts = _outline_corners(real_domain) if p.outline_corners else []
    for x, y in outline_pts:
        fx.append((x, PRI_BOUNDARY, s))
        fy.append((y, PRI_BOUNDARY, s))
    if p.split_leaning:          # the lines of the two stay so near their own point that each point is nearer to its own line than to the other one
        for a, b, up, level in _leaning_pairs(cols, outline_pts, max(sw, LEAN_GAP * h), 2 * s):
            for apart, arr, i, j in ((up, fx, feats[a][0], len(fx) - len(outline_pts) + b), (level, fy, feats[a][1], len(fy) - len(outline_pts) + b)):
                if apart:
                    d = arr[j][0] - arr[i][0]
                    for k, w in ((i, d), (j, -d)):
                        below, above = _tol(arr[k][2])
                        near, far = LEAN_KEEP[0] * abs(d), LEAN_KEEP[1] * abs(d)          # towards the other point, away from it
                        arr[k] = (*arr[k][:2], (min(below, far), min(above, near)) if w > 0 else (min(below, near), min(above, far)))
    minx, miny, maxx, maxy = real_domain.bounds
    # The overall extremes are exact: if one merged with a nearby wall end the
    # whole outer strip of the slab would be lost.
    fx += [(minx, PRI_EDIT, NODE_TOL), (maxx, PRI_EDIT, NODE_TOL)]
    fy += [(miny, PRI_EDIT, NODE_TOL), (maxy, PRI_EDIT, NODE_TOL)]

    # how far each column stands from the slab edge, and which way the edge is
    col_edge = {}
    edge_lines = [LineString(e) for g in getattr(domain_boundary, "geoms", [domain_boundary]) for e in zip(g.coords, g.coords[1:])]
    for c in cols:
        pt = Point(c["x"], c["y"])
        d = domain_boundary.distance(pt)
        near = [ln.interpolate(ln.project(pt)) for ln in edge_lines if ln.distance(pt) <= d + 1e-6]          # more than one: the corner the slab was drawn from must not decide
        col_edge[c["uid"]] = (d, "Y" if any(abs(q.y - c["y"]) >= abs(q.x - c["x"]) for q in near) else "X")

    removes = {"X": [], "Y": []}
    for e in sorted(p.line_edits, key=lambda e: (e["axis"], float(e["coordinate"]), e["edit_type"])):
        if e["edit_type"] == "ADD":
            (fx if e["axis"] == "X" else fy).append((float(e["coordinate"]), PRI_EDIT, NODE_TOL))
        else:
            removes[e["axis"]].append(float(e["coordinate"]))

    if p.hole_tight > 0:
        for hl in real_domain.geoms if hasattr(real_domain, 'geoms') else [real_domain]:
            for r in hl.interiors:
                cs = list(r.coords)
                for (x1, y1), (x2, y2) in zip(cs, cs[1:]):
                    if math.hypot(x2 - x1, y2 - y1) < 24:
                        continue
                    if abs(x1 - x2) <= 1.0:
                        fx.append((x1, PRI_WALL_LINE, p.hole_tight))
                    elif abs(y1 - y2) <= 1.0:
                        fy.append((y1, PRI_WALL_LINE, p.hole_tight))

    # ---------------- 2-4. STAB, FILL, ASSIGN - with a refinement pass ----------------
    # Features take the nearest FREE grid node that does not fold an element;
    # the grid line bends to reach them. Only a feature with no usable node
    # nearby causes a new grid line, and then the grid is rebuilt (at most three
    # extra passes). Whatever still has no node is reported, never hidden.
    extra_x: list[tuple[float, int, float]] = []
    extra_y: list[tuple[float, int, float]] = []
    sep_x: list = []        # (index in fx + extra_x, index of a chain line it must stay off)
    sep_y: list = []
    for attempt in range(MAX_PASSES):
        xs, ys = stab_axes(fx + extra_x, fy + extra_y, feats if p.conflict_aware else [], max(sw, CONFLICT_GAP * h), sep_x=sep_x, sep_y=sep_y)
        for axis, arr in (("X", xs), ("Y", ys)):
            for c in removes[axis]:
                if len(arr) > 2:
                    k = nearest_index(arr, c)
                    if abs(arr[k] - c) <= s:
                        arr.pop(k)
        xs = fill(xs, p.fill_size or h)
        ys = fill(ys, p.fill_size or h)
        for axis, c in p.drop_lines:
            arr = xs if axis == 'X' else ys
            k = nearest_index(arr, c)
            if len(arr) > 2 and abs(arr[k] - c) <= 1.0:
                arr.pop(k)
        if holes:
            domain, growth_report = grow_openings(real_domain, holes, xs, ys, cols, segs)
            domain_prep = prep(domain)
            domain_boundary = domain.boundary
        grid = Grid(xs, ys)
        grid.ring = _outer_ring(xs, ys, domain, domain_prep, p.min_keep_fraction)
        grid.active = _active_nodes(xs, ys, domain, domain_prep)
        grid.kink_limit = float(p.kink_limit)
        grid.straight_last = False
        grid.col_on_edge = col_edge
        grid.min_spacing = float(p.min_node_spacing)
        grid.final_pass = attempt == MAX_PASSES - 1
        grid.chains_first = p.chains_first
        grid_lines = (list(xs), list(ys))
        lost = grid.assign_structure(cols, chains, radius=max(s, sw) * 1.5)
        if not lost or attempt == MAX_PASSES - 1:
            break
        # One new line per lost feature, on the axis that frees a node, and
        # never closer than min_gap to an existing line - a line 3 in from
        # another one is a sliver element, which is worse than a bent line.
        min_gap = max(sw, 0.2 * h)
        for x, y, what, _, hint in lost:
            gap = min_gap
            axes = hint
            # a line already ON the feature on the only hinted axis cannot be improved on: the other axis
            # is where the new line goes (a column 30 in off a wall line: the line is there, it needs a ROW)
            if p.chains_first and hint in ("X", "Y"):
                arr0, v0 = (xs, x) if hint == "X" else (ys, y)
                if abs(arr0[nearest_index(arr0, v0)] - v0) < 1.0:
                    axes = "Y" if hint == "X" else "X"
            for axis, v, arr, extra, fv, sep, tag, other in (("X", x, xs, extra_x, fx, sep_x, "V", y), ("Y", y, ys, extra_y, fy, sep_y, "H", x)):
                if axis not in axes:
                    continue
                k = nearest_index(arr, v)
                d = v - arr[k]
                if abs(d) < gap:
                    # Closer than min_gap to a line. If a wall/beam line (locked straight) runs there the grid
                    # line is the wall's, and a column beside it can only be on a node of its OWN line: add one
                    # right at the feature, kept off the wall's line (a thin strip between them is what the hand
                    # mesh has). Otherwise a line this close would be a sliver, so it is pushed min_gap away.
                    wall = next((ch for ch in chains if p.chains_first and what.startswith("COLUMN") and ch["tag"] == tag and NODE_TOL < abs(ch["c"] - v) < gap
                                 and ch["lo"] - gap <= other <= ch["hi"] + gap), None)
                    if wall is not None and abs(d) >= 1.0:
                        extra.append((v, PRI_EDIT, WALL_STRIP_TOL))
                        sep.append((len(fv) + len(extra) - 1, wall["ent"]))
                        continue
                    v = arr[k] + (gap if d >= 0 else -gap)
                extra.append((v, PRI_EDIT, gap / 2))
    node, pinned = grid.node, grid.owner
    x_locked, y_locked = grid.x_locked, grid.y_locked
    nx, ny = len(xs), len(ys)
    radius = max(s, sw) * 1.5

    def quad_of(i, j):
        return [tuple(node[(i, j)]), tuple(node[(i + 1, j)]), tuple(node[(i + 1, j + 1)]), tuple(node[(i, j + 1)])]

    def clip():
        """5. CLIP: the cells that lie on the slab, judged on the nodes as they stand now."""
        kept = set()
        cache = _cells_on(domain)
        for i in range(nx - 1):
            for j in range(ny - 1):
                xy = tuple(quad_of(i, j))
                if cache.get((xy, p.min_keep_fraction)):
                    kept.add((i, j))
                    continue
                q = Polygon(xy)
                if q.area <= 0 or not q.is_valid:
                    q = Polygon([(xs[i], ys[j]), (xs[i + 1], ys[j]), (xs[i + 1], ys[j + 1]), (xs[i], ys[j + 1])])
                    xy = tuple(q.exterior.coords)[:4]
                key = (xy, p.min_keep_fraction)
                hit = cache.get(key)
                if hit is None:
                    hit = cache[key] = bool(domain_prep.intersects(q) and (
                        domain_prep.contains(q) or domain.intersection(q).area >= p.min_keep_fraction * q.area))
                if hit:
                    kept.add((i, j))
        return kept

    if p.chains_first:
        warnings += grid.lock_warn  # chains were straightened inside assign_structure, before the columns
    else:
        grid.lock_chains(chains, warnings)
    grid.assign_inner_ends(chains, radius=radius)
    grid.assign_corners(boundary_edges, outline_pts)
    if p.fair_lines:
        grid.fair_lines()

    # ---------------- 5. CLIP, then local repair ----------------
    keep = clip()
    grid.straight_last = p.straight_last
    if p.smooth:
        grid.smooth(keep, domain_boundary, area_target=domain.area, skip_edge=True)
        if lost:
            # a column or wall end that no pass could place gets a second try, further out,
            # now that the neighbouring corners have been eased
            lost, claimed = grid.retry_lost(lost, radius * 2.0, keep, domain_boundary, area_target=domain.area)
            if claimed:
                seen = {(w["kind"], w["uid"], w["reason"]) for w in warnings}
                extra: list = []
                grid.lock_chains(chains, extra)
                warnings += [w for w in extra if (w["kind"], w["uid"], w["reason"]) not in seen]
                keep = clip()
                grid.smooth(keep, domain_boundary, area_target=domain.area, skip_edge=True)
    for x, y, what, why, _ in lost:
        warnings.append({"kind": "SNAP", "uid": what, "reason": why})
    for what, d in grid.edge_columns:
        warnings.append({"kind": "SNAP", "uid": what,
                         "reason": f"placed on the outer edge of the mesh; the slab edge {d:.0f} in beyond it is not modelled"})
    for o in growth_report:
        moved = [sd for sd in o["sides"] if sd["grew_in"] > 0]
        if moved:
            warnings.append({"kind": "OPENING", "uid": f"opening {o['id']}",
                             "reason": "grown outward (opening growth " + f"{p.opening_growth:g}" + " %): " +
                                       ", ".join(f"{sd['side']} {sd['grew_in']:.1f} in ({sd['pct_of_limit']:.0f}% of its {sd['limit_in']:.1f} in limit)" for sd in moved) +
                                       " - the opening is larger than drawn"})

    # Boundary nodes of the kept region that are free to move get pulled onto the
    # slab edge, so a curved or sloped edge comes out as a chain of short straight
    # element edges instead of a staircase.
    used = {}
    for (i, j) in keep:
        for nd in ((i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)):
            used[nd] = used.get(nd, 0) + 1
    for nd, count in sorted(used.items()):
        if count == 4 or nd in pinned:
            continue
        x, y = node[nd]
        pt = Point(x, y)
        d = domain_boundary.distance(pt)
        if d <= NODE_TOL or d > h / 2:
            continue
        proj = domain_boundary.interpolate(domain_boundary.project(pt))
        nxp, nyp = proj.x, proj.y
        if nd in x_locked:
            nxp = x
        if nd in y_locked:
            nyp = y
        if grid._move_ok(nd, nxp, nyp):
            node[nd] = [nxp, nyp]
    if p.smooth:
        grid.smooth(keep, domain_boundary, area_target=domain.area)
    if p.straight_last:
        grid.fair_lines(sweeps=4)

    if p.outline_snap:
        # v4 (R12): an edge node that is no column / wall end and stands on no wall or beam goes onto the slab outline
        lines_ = [LineString([(g['x1'], g['y1']), (g['x2'], g['y2'])]) for g in segs]
        for nd, count in sorted(used.items()):
            if count == 4 or nd in pinned:
                continue
            pt = Point(*node[nd])
            d = domain_boundary.distance(pt)
            if d <= NODE_TOL or d > 60.0 or any(l.distance(pt) <= 0.5 for l in lines_):
                continue
            proj = domain_boundary.interpolate(domain_boundary.project(pt))
            grid.straight_last = False
            if grid._move_ok(nd, proj.x, proj.y):
                node[nd] = [proj.x, proj.y]

    result = _finish(floor, p, shells, real_domain, cols, segs, xs, ys, node, pinned, keep, warnings, h, s, sw, area_domain=domain)
    result["grid_lines"] = grid_lines
    result["opening_growth"] = {"percent": float(p.opening_growth), "openings": growth_report,
                                "total_grown_area": round(sum(o["grown_area"] for o in growth_report), 2)}
    result["suggested_column_exclusions"] = _suggest_exclusions(floor, p, domain)
    return result


def _opening_corners(domain, min_area=144.0):
    """(corners, ring): the vertices of the slab's openings (interior rings over min_area sq in) that turn by CORNER_TURN or more."""
    corners, rings = [], []
    for poly in getattr(domain, "geoms", [domain]):
        for r in poly.interiors:
            if Polygon(r).buffer(0).area <= min_area:
                continue
            pts = _clean_ring(list(r.coords)[:-1])
            n = len(pts)
            if n < 3:
                continue
            rings.append(LineString(list(r.coords)))
            for k in range(n):
                a, b, c = pts[k - 1], pts[k], pts[(k + 1) % n]
                v1 = (b[0] - a[0], b[1] - a[1]); v2 = (c[0] - b[0], c[1] - b[1])
                l1, l2 = math.hypot(*v1), math.hypot(*v2)
                if l1 <= 0 or l2 <= 0:
                    continue
                cosv = max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (l1 * l2)))
                if math.degrees(math.acos(cosv)) >= CORNER_TURN and cosv > -0.5:     # a spur tip (the ring doubles back) is not a corner
                    corners.append((b[0], b[1]))
    return corners, (unary_union(rings) if rings else None)


LEAN_GAP = 0.2       # of target_size: two points closer than this would leave a sliver between their lines, so the column and the corner still share one
LEAN_KEEP = 0.3, 0.65          # of the distance between the two: how far the line of one may lie off it, towards the other one and away from it


def _leaning_pairs(cols, corners, least, reach):
    """[(column number, corner number, not on one X line, not on one Y line)]: a column and a slab corner so near each other that the grid line through both would
    lean more than LEAN_MAX off its axis. Neither can move, so no later step puts such a line straight."""
    tan, out = math.tan(math.radians(sm.LEAN_MAX)), []
    for a, c in enumerate(cols):
        for b, (x, y) in enumerate(corners):
            dx, dy = abs(c["x"] - x), abs(c["y"] - y)
            if max(dx, dy) > reach:
                continue
            up, level = dx > max(least, tan * dy), dy > max(least, tan * dx)
            if up or level:
                out.append((a, b, up, level))
    return out


def _outline_corners(domain):
    """M16: vertices of the slab outline (outer rings and holes) that turn by at least CORNER_TURN deg."""
    out = []
    for poly in getattr(domain, "geoms", [domain]):
        for ring in [poly.exterior] + list(poly.interiors):
            pts = _clean_ring(list(ring.coords)[:-1])
            n = len(pts)
            if n < 3:
                continue
            for k in range(n):
                p0, p1, p2 = pts[k - 1], pts[k], pts[(k + 1) % n]
                a1 = math.atan2(p1[1] - p0[1], p1[0] - p0[0])
                a2 = math.atan2(p2[1] - p1[1], p2[0] - p1[0])
                turn = abs(math.degrees((a2 - a1 + math.pi) % (2 * math.pi) - math.pi))
                if turn >= CORNER_TURN:
                    out.append((p1[0], p1[1]))
    return sorted(set(out))


def _active_nodes(xs, ys, domain, domain_prep):
    """Nodes of the un-bent grid cells that touch the slab (lines elsewhere carry no element)."""
    out = set()
    cache = _cells_on(domain)
    for i in range(len(xs) - 1):
        for j in range(len(ys) - 1):
            key = (xs[i], ys[j], xs[i + 1], ys[j + 1])
            hit = cache.get(key)
            if hit is None:
                hit = cache[key] = domain_prep.intersects(box(*key))
            if hit:
                out.update(((i, j), (i + 1, j), (i, j + 1), (i + 1, j + 1)))
    return out


def _outer_ring(xs, ys, domain, domain_prep, keep_fraction):
    """Nodes on the boundary of the kept region of the UN-bent grid."""
    used: dict = {}
    cache = _cells_on(domain)
    for i in range(len(xs) - 1):
        for j in range(len(ys) - 1):
            key = (xs[i], ys[j], xs[i + 1], ys[j + 1], keep_fraction)
            kept = cache.get(key)
            if kept is None:
                q = Polygon([(xs[i], ys[j]), (xs[i + 1], ys[j]), (xs[i + 1], ys[j + 1]), (xs[i], ys[j + 1])])
                kept = cache[key] = bool(domain_prep.intersects(q) and (
                    domain_prep.contains(q) or domain.intersection(q).area >= keep_fraction * q.area))
            if kept:
                for nd in ((i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)):
                    used[nd] = used.get(nd, 0) + 1
    return {nd for nd, n in used.items() if n < 4}


def _snap_points(xs, ys, feats, s):
    """
    Move grid nodes onto the point features (columns, wall/beam ends, slab corners).

    IN : grid lines xs/ys, features [(priority, x, y, name)], tolerance s
    OUT: node {(i,j): [x,y]}, pinned {(i,j): (priority, name, x, y)},
         lost [(priority, x, y, name, reason)] - features that could not get a node
    """
    node = {(i, j): [xs[i], ys[j]] for i in range(len(xs)) for j in range(len(ys))}
    pinned: dict = {}
    lost = []
    for pri, px, py, what in feats:
        i = nearest_index(xs, px)
        j = nearest_index(ys, py)
        if abs(xs[i] - px) > s + 1e-6 or abs(ys[j] - py) > s + 1e-6:
            lost.append((pri, px, py, what, "further than the snap tolerance from every grid line - not on a node"))
            continue
        prev = pinned.get((i, j))
        if prev is not None:
            gap = math.hypot(prev[2] - px, prev[3] - py)
            if gap <= NODE_TOL:
                continue
            lost.append((pri, px, py, what, f"shares a grid node with {prev[1]} ({gap:.1f} in apart) - not on its own node"))
            continue
        pinned[(i, j)] = (pri, what, px, py)
        node[(i, j)] = [px, py]
    return node, pinned, lost


def _parent_of(shells, cpt):
    """The slab record an element belongs to: the one that contains its centroid, else the nearest."""
    for r in shells:
        if r["prep"].contains(cpt):
            return r
    return min(shells, key=lambda r: r["poly"].distance(cpt))


def _grid_to_mesh(shells, keep, node, pinned):
    """
    (a) grid -> mesh. Number the nodes in order of first use and list the kept cells as quads.

    IN : shells (parent slab records), keep (kept cells), node / pinned (grid node -> [x, y] / owner)
    OUT: xy {id: (x, y)} unrounded, quads [[id x4]], parents [slab record per quad], labels ["cell i,j" per quad],
         original {ids of nodes that stand on a column / wall end / slab corner}
    """
    out_nodes = {}

    def nid(nd):
        if nd not in out_nodes:
            out_nodes[nd] = len(out_nodes) + 1
        return out_nodes[nd]

    quads, parents, labels = [], [], []
    for (i, j) in sorted(keep, key=lambda t: (t[1], t[0])):
        corners = [(i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)]
        q = [tuple(node[c]) for c in corners]
        cpt = Point(sum(v[0] for v in q) / 4, sum(v[1] for v in q) / 4)
        parent = _parent_of(shells, cpt)
        quads.append([nid(c) for c in corners])
        parents.append(parent)
        labels.append(f"cell {i},{j}")
    xy = {k: tuple(node[nd]) for nd, k in sorted(out_nodes.items(), key=lambda t: t[1])}
    original = {k for nd, k in out_nodes.items() if nd in pinned}
    return xy, quads, parents, labels, original


def _hanging_nodes(nodes, boundary, tol=0.5):
    """[(node id, (a, b))]: nodes of the mesh outline within `tol` of an outline side a-b, away from its ends. Only sides used by ONE element
    can have one: a side shared by two elements joins them along its whole length."""
    if not boundary:
        return []
    ids = sorted({u for e in boundary for u in e})
    P = np.array([(nodes[u - 1]["x"], nodes[u - 1]["y"]) for u in ids])
    at = {u: k for k, u in enumerate(ids)}
    es = sorted(boundary)
    A, B = P[[at[a] for a, _ in es]], P[[at[b] for _, b in es]]
    d = B - A
    L = np.maximum(np.hypot(d[:, 0], d[:, 1]), 1e-9)
    t = d / L[:, None]
    rx, ry = P[None, :, 0] - A[:, None, 0], P[None, :, 1] - A[:, None, 1]
    along = rx * t[:, None, 0] + ry * t[:, None, 1]
    off = np.abs(rx * t[:, None, 1] - ry * t[:, None, 0])
    hit = (off <= tol) & (along > tol) & (along < L[:, None] - tol)
    return [(ids[j], es[i]) for i, j in zip(*np.nonzero(hit)) if ids[j] not in es[i]]


def measure_mesh(xy, quads, domain, cols, segs, p, warnings, area_domain=None, parents=None, labels=None, original=(), rim_cores=None, keep_out=None, pairs=True, stop=None):
    """
    (b) the one measure / report function: works on any (xy, quads) mesh, whoever made it.

    IN : xy {id: (x, y)}, quads [[id, ...]], domain (the real slab), cols, segs, p (Params), warnings (list, appended to),
         area_domain (the target slab; defaults to domain), parents (slab record per quad, for the straddle warning),
         labels (name per quad for warnings), original (ids of input-feature nodes), rim_cores (wall cores: unmeshed
         slab rims narrower than 50 in inside them are not an outline gap), keep_out (what a separate slab beside this one
         takes: no element may lie on it), pairs (False = for the trial moves: only what the hard checks need, without the element-on-element
         check), stop (a function of the metrics known before the slab edge is measured: True = the move is lost already, return those)
    OUT: {"nodes": [...], "per_element": [{area, min_angle, aspect, longest_side, boundary}], "metrics": {...}}
    """
    bad = 0
    min_angle_all = 180.0
    max_angle_all = 0.0
    out_of_band = 0
    max_ratio_all = 1.0
    straddle = 0
    per_element = []
    for k, ids in enumerate(quads):
        q = tuple(tuple(xy[u]) for u in ids)
        a, ang, ratio, convex, ang_max, longest = _quad_facts(q)
        ex, ey = round(sum(v[0] for v in q) / 4, 1), round(sum(v[1] for v in q) / 4, 1)
        label = labels[k] if labels else f"element {k + 1}"
        if a <= 0 or not convex:
            bad += 1
            warnings.append({"kind": "ELEMENT", "uid": label,
                             "reason": f"{'inverted' if a <= 0 else 'non-convex'} quad after snapping (min angle {ang:.0f} deg) - add or remove a line here",
                             "x": ex, "y": ey})
        elif ang < MIN_ANGLE_TARGET or ang_max > MAX_ANGLE_TARGET:
            out_of_band += 1
            hard = ang < MIN_ANGLE_HARD or ang_max > MAX_ANGLE_HARD
            warnings.append({"kind": "ELEMENT", "uid": label,
                             "reason": f"corner angles {ang:.0f} to {ang_max:.0f} deg are outside the "
                                       f"{MIN_ANGLE_TARGET:.0f}-{MAX_ANGLE_TARGET:.0f} deg band"
                                       + (" (beyond the hard limit)" if hard else ""),
                             "x": ex, "y": ey})
        min_angle_all = min(min_angle_all, ang)
        max_angle_all = max(max_angle_all, ang_max)
        max_ratio_all = max(max_ratio_all, ratio)
        if parents is not None and a > 0:
            qp = Polygon(q)
            if qp.is_valid and qp.area > 0 and parents[k]["poly"].intersection(qp).area / qp.area < 0.9:
                straddle += 1
        per_element.append({"area": round(abs(a), 6), "min_angle": round(ang, 2), "aspect": round(ratio, 3),
                            "longest_side": longest})
    if straddle:
        warnings.append({"kind": "INHERIT", "uid": "-",
                         "reason": f"{straddle} element(s) straddle two slab objects (less than 90% inside their parent) - section taken from the centroid"})

    nodes_out = []
    for k in sorted(xy):
        x, y = xy[k]
        nodes_out.append({"local_uid": k, "x": round(x, 6), "y": round(y, 6), "is_original": k in original})

    mesh_area = sum(e["area"] for e in per_element)
    # the area check is against the target (slab minus grown openings): any opening size between the real one and
    # the largest allowed is accepted, never a smaller one (the grown polygon always contains the real opening)
    target_area = (area_domain if area_domain is not None else domain).area
    area_error = (mesh_area - target_area) / target_area

    # ---- acceptance checks, measured on the output, never assumed ----
    grid_index = {}
    for n in nodes_out:
        grid_index.setdefault((round(n["x"]), round(n["y"])), []).append(n)

    def has_node(x, y):
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for n in grid_index.get((round(x) + dx, round(y) + dy), []):
                    if abs(n["x"] - x) <= NODE_TOL and abs(n["y"] - y) <= NODE_TOL:
                        return True
        return False

    # rule M0: a column counts only when a node is within NODE_TOL (0.01 in) of its INPUT x, y - no projection
    cols_on_node = sum(1 for c in cols if has_node(c["x"], c["y"]))
    edges = {}
    for ids in quads:
        for k in range(4):
            key = tuple(sorted((ids[k], ids[(k + 1) % 4])))
            edges[key] = edges.get(key, 0) + 1
    cols_lines = _columns_with_lines(cols, nodes_out, edges, grid_index)
    # A wall/beam counts as covered when mesh edges lie ALONG it for its whole
    # length. Its ends need not be nodes (see build_chains for why).
    seg_full = 0
    seg_report = []
    of_slab = _of_slab(domain)
    ends = [(nodes_out[a_ - 1], nodes_out[b_ - 1]) for (a_, b_) in edges]
    runs_v, runs_h = collections.defaultdict(list), collections.defaultdict(list)          # by whole inch across the line: only these can lie along a wall there
    for na, nb in ends:
        if abs(na["x"] - nb["x"]) <= 3 * NODE_TOL:
            runs_v[round(na["x"])].append((na, nb))
        if abs(na["y"] - nb["y"]) <= 3 * NODE_TOL:
            runs_h[round(na["y"])].append((na, nb))
    for sg in segs:
        vertical = abs(sg["x1"] - sg["x2"]) <= AXIS_TOL
        if not vertical and abs(sg["y1"] - sg["y2"]) > AXIS_TOL:          # the parser takes no such wall; a floor that comes another way may have one
            frac = _on_edges(sg, ends, of_slab["buf"])
            if frac >= 0.999:
                seg_full += 1
            else:
                seg_report.append((sg["kind"], sg["uid"], frac))
            continue
        c = sg["x1"] if vertical else sg["y1"]
        lo, hi = sorted((sg["y1"], sg["y2"]) if vertical else (sg["x1"], sg["x2"]))
        # rule M0: coverage is measured along the ORIGINAL drawn segment, no end tolerance
        spans = []
        for na, nb in [t for i in (-1, 0, 1) for t in (runs_v if vertical else runs_h).get(round(c) + i, ())]:
            if vertical:
                if abs(na["x"] - c) <= NODE_TOL and abs(nb["x"] - c) <= NODE_TOL:
                    spans.append(tuple(sorted((na["y"], nb["y"]))))
            else:
                if abs(na["y"] - c) <= NODE_TOL and abs(nb["y"] - c) <= NODE_TOL:
                    spans.append(tuple(sorted((na["x"], nb["x"]))))
        spans.sort()
        # only the part of the wall that lies over the slab can have mesh edges along it; a stretch over
        # a slab opening (no slab on either side) has no element to carry an edge
        need = of_slab["need"].get((vertical, c, lo, hi))
        if need is None:
            need = of_slab["need"][vertical, c, lo, hi] = _slab_intervals(of_slab["buf"], vertical, c, lo, hi)
        req = sum(b_ - a_ for a_, b_ in need)
        covered = 0.0
        for ra, rb in need:
            cur = ra
            for s0, s1 in spans:
                if s1 <= cur:
                    continue
                if s0 > cur + NODE_TOL:
                    break
                covered += min(s1, rb) - cur
                cur = min(s1, rb)
                if cur >= rb - 1e-9:
                    break
        frac = min(covered / req, 1.0) if req > 0 else 1.0
        off_slab = (hi - lo) - req
        if off_slab > 1.0 and frac >= 0.999:
            warnings.append({"kind": sg["kind"], "uid": sg["uid"],
                             "reason": f"{off_slab:.0f} in of its length lies over a slab opening - no mesh there, the rest lies on mesh edges"})
        if frac >= 0.999:
            seg_full += 1
        else:
            seg_report.append((sg["kind"], sg["uid"], frac))
    for kind, uid, frac in seg_report:
        warnings.append({"kind": kind, "uid": uid, "reason": f"only {frac*100:.0f}% of its length lies on mesh edges"})
    # M3: node pairs closer than the minimum spacing, and zero-length edges
    close_pairs = _close_pairs(nodes_out, float(p.min_node_spacing))
    for (na, nb, d) in close_pairs:
        warnings.append({"kind": "NODE", "uid": f"nodes {na['local_uid']},{nb['local_uid']}",
                         "reason": f"two nodes {d:.2f} in apart (minimum node spacing {p.min_node_spacing:g} in)",
                         "x": round((na["x"] + nb["x"]) / 2, 1), "y": round((na["y"] + nb["y"]) / 2, 1)})
    zero_edges = 0
    for (a_, b_) in sorted(edges):
        na, nb = nodes_out[a_ - 1], nodes_out[b_ - 1]
        if math.hypot(na["x"] - nb["x"], na["y"] - nb["y"]) <= NODE_TOL:
            zero_edges += 1
            warnings.append({"kind": "ELEMENT", "uid": f"edge {a_},{b_}", "reason": "zero-length element edge",
                             "x": round(na["x"], 1), "y": round(na["y"], 1)})
    # a node in the middle of an element side it does not belong to (the two elements are not connected there)
    hanging, rings, stops = _hanging_nodes(nodes_out, [k for k, v in edges.items() if v == 1]), quads, []
    if hanging and p.wall_stops and p.line_turns:           # but a mesh line may stop at a wall: there the elements are joined through the wall
        rings, stops = sm.conform(xy, quads, hanging, segs)
        if stops:
            edges = collections.Counter(tuple(sorted((r[k - 1], r[k]))) for r in rings for k in range(len(r)))
            hanging = [h for h in hanging if h not in stops]
    for u, (a_, b_) in hanging:
        nd = nodes_out[u - 1]
        warnings.append({"kind": "NODE", "uid": f"node {u}", "reason": f"hanging node: it lies on the side {a_}-{b_} of an element it does not belong to",
                         "x": round(nd["x"], 1), "y": round(nd["y"], 1)})
    # longest side per element: interior elements against max_side, elements on the mesh boundary against edge_max_side
    side_interior = 0.0
    side_edge = 0.0
    over_int = over_edge = 0       # elements over the side limits (the hard check counts elements, so a repair that fixes some is seen)
    for ids, pe in zip(rings, per_element):
        on_boundary = any(edges[tuple(sorted((ids[m], ids[(m + 1) % len(ids)])))] == 1 for m in range(len(ids)))
        pe["boundary"] = on_boundary
        if on_boundary:
            side_edge = max(side_edge, pe["longest_side"])
            over_edge += pe["longest_side"] > p.edge_max_side + 1e-6
        else:
            side_interior = max(side_interior, pe["longest_side"])
            over_int += pe["longest_side"] > p.max_side + 1e-6
    # grid-bend-1.7 M13-M16: line kinks, edge skew, rectangle share, and the outline measured both ways
    xy_out = {n["local_uid"]: (n["x"], n["y"]) for n in nodes_out}
    quads_out = [list(u) for u in quads]
    metrics = {
        "element_count": len(quads),
        "node_count": len(nodes_out),
        "slab_area": round(domain.area, 3),
        "mesh_area": round(mesh_area, 3),
        "area_error": round(area_error, 6),
        "columns_total": len(cols),
        "columns_on_node": cols_on_node,
        "columns_lines_both": cols_lines,
        "segments_total": len(segs),
        "segments_fully_on_edges": seg_full,
        "bad_elements": bad,
        "edges_shared_by_3plus": sum(1 for v in edges.values() if v > 2),
        "boundary_edges": sum(1 for v in edges.values() if v == 1),          # conformity: an edge used by one element must be on the outside boundary
        "min_angle_deg": round(min_angle_all, 2),
        "max_angle_deg": round(max_angle_all, 2),
        "elements_outside_angle_band": out_of_band,
        "close_node_pairs": len(close_pairs),
        "zero_length_edges": zero_edges,
        "hanging_nodes": len(hanging),
        "crowded_nodes": sm.crowded_nodes(quads),
        "wall_stops": len(stops),
        "max_aspect": round(max_ratio_all, 3),
        **(sm.shape_summary(xy_out, quads_out, rings) if pairs else {}),
        **sm.all_node_summary(xy_out, rings, not pairs),
        "leaning_lines": len(sm.leaning_lines(xy_out, edges, cols, of_slab["corners"])),
        "leaning_at_openings": len(sm.leaning_lines(xy_out, edges, cols, of_slab["small"])) if of_slab["small"] else 0,
        "elements_aspect_over_15": sum(1 for pe in per_element if pe["aspect"] > MAX_ASPECT),
        "longest_side_interior": round(side_interior, 1),
        "longest_side_edge": round(side_edge, 1),
        "elements_side_interior_over": over_int,
        "elements_side_edge_over": over_edge,
    }
    if stop is not None and stop(metrics):
        return {"nodes": nodes_out, "per_element": per_element, "metrics": metrics}
    target = area_domain if area_domain is not None else domain
    cells = sm.cells_of(xy_out, quads_out)
    om = sm.outline_match(target, xy_out, quads_out, rim_cores=rim_cores, cells=cells)
    for what, pieces in (("slab not meshed", om["gaps"]), ("mesh beyond the slab edge", om["overhangs"])):
        for pc in pieces:
            if pc["width"] > OUTLINE_WARN_WIDTH:
                warnings.append({"kind": "OUTLINE", "uid": f"{pc['x']:.0f},{pc['y']:.0f}",
                                 "reason": f"{what}: {pc['area']:.0f} sq in, about {pc['width']:.0f} in wide - the mesh outline does not follow the slab here",
                                 "x": round(pc["x"], 1), "y": round(pc["y"], 1)})
    # grid-bend-1.8: wall ends (the study ruler's R11) and elements over openings (R13)
    ends_ok, ends_total = _wall_ends(segs, nodes_out, edges, om["mesh"])
    over_open = _elements_over_openings(cells, of_slab["holes"])
    overlaps = overlapping_pairs(xy_out, quads_out) if pairs else []
    bays = sm.split_bays(xy_out, quads_out, cols) if pairs else None
    for i, j, a in overlaps:
        u = quads_out[i]
        warnings.append({"kind": "ELEMENT", "uid": f"element {i + 1}", "reason": f"lies on top of element {j + 1} over {a:.0f} sq in",
                         "x": round(sum(xy_out[n][0] for n in u) / len(u), 1), "y": round(sum(xy_out[n][1] for n in u) / len(u), 1)})
    keep_out = keep_out if keep_out is not None else slab_beside(p)
    on_next = over_openings(xy_out, quads_out, [keep_out], each=True)[0] if keep_out is not None and not keep_out.is_empty else []
    gap_widest = max([pc["width"] for pc in om["gaps"] if pc["area"] > 100.0] or [0.0])
    metrics.update({
        "outline_gap_pct": round(om["gap_area"] / (p.floor_area or om["slab_area"]) * 100, 3) if om["slab_area"] else 0.0,
        "outline_over_pct": round(om["overhang_area"] / (p.floor_area or om["slab_area"]) * 100, 3) if om["slab_area"] else 0.0,
        "outline_widest_in": round(max([pc["width"] for pc in om["gaps"] + om["overhangs"]] or [0.0]), 1),
        "outline_gap_widest_in": round(gap_widest, 1),
        "open_gap": round(om["open_gap"], 1),
        "wall_ends_total": ends_total,
        "wall_ends_ok": ends_ok,
        "elements_over_openings": over_open,
        "over_each_opening": [round(a, 1) for a in over_openings(xy_out, quads_out, of_slab["holes"])] if over_open else [0.0] * len(of_slab["holes"]),
        **({"split_bays": bays[0], "column_bays": bays[1], "skewed_elements": sm.skewed_elements(xy_out, quads_out), **sm.shape_costs(xy_out, quads_out)} if pairs else {}),
        "overlapping_elements": len(overlaps) + sum(1 for a in on_next if a > OVERLAP_TOL),
        "neighbour_area": round(sum(a for a in on_next if a > OVERLAP_TOL), 1),
    })
    return {"nodes": nodes_out, "per_element": per_element, "metrics": metrics}


LINE_AXIS_DEG = 20.0     # R10: an element edge within this of an axis counts as a mesh line through a column on that axis


def _columns_with_lines(cols, nodes_out, edges, grid_index):
    """R10 (study ruler col_line_both): columns standing on a node that has an element edge within LINE_AXIS_DEG of vertical AND one within
    LINE_AXIS_DEG of horizontal. A column off a node is not counted here (it is already broken as 'not on a node')."""
    inc = {}
    for a_, b_ in edges:
        inc.setdefault(a_, []).append(b_)
        inc.setdefault(b_, []).append(a_)
    tanv = math.sin(math.radians(LINE_AXIS_DEG))
    n_ok = 0
    for c in cols:
        node = None
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for n in grid_index.get((round(c["x"]) + dx, round(c["y"]) + dy), []):
                    if abs(n["x"] - c["x"]) <= NODE_TOL and abs(n["y"] - c["y"]) <= NODE_TOL:
                        node = n
        if node is None:
            continue
        vert = horiz = False
        for o in inc.get(node["local_uid"], []):
            ex, ey = nodes_out[o - 1]["x"] - node["x"], nodes_out[o - 1]["y"] - node["y"]
            L = math.hypot(ex, ey)
            if L < 1e-9:
                continue
            vert = vert or abs(ex) < L * tanv
            horiz = horiz or abs(ey) < L * tanv
        n_ok += vert and horiz
    return n_ok


def _wall_ends(segs, nodes_out, edges, mesh):
    """The study ruler's R11 wall ends: both ends of every WALL (12 in or longer, touching the mesh) must lie on a node or
    on an element edge, each within 1 in; an end over a void (more than 1 in from the mesh) is fine. -> (ok, total)"""
    walls = [sg for sg in segs if sg["kind"] == "WALL" and math.hypot(sg["x2"] - sg["x1"], sg["y2"] - sg["y1"]) >= 12]
    if not walls:
        return 0, 0
    at = np.array([(n["x"], n["y"]) for n in nodes_out], dtype=float).reshape(-1, 2)
    tip = np.array([[(sg["x1"], sg["y1"]), (sg["x2"], sg["y2"])] for sg in walls], dtype=float).reshape(-1, 2)
    near = np.hypot(at[None, :, 0] - tip[:, None, 0], at[None, :, 1] - tip[:, None, 1]).min(axis=1, initial=np.inf).reshape(-1, 2).tolist()
    ub = side = None

    def on_side(x, y):          # within 1 in of an element edge
        a, d, n = side
        t = np.clip(((x - a[:, 0]) * d[:, 0] + (y - a[:, 1]) * d[:, 1]) / n, 0.0, 1.0)
        return bool((np.hypot(a[:, 0] + t * d[:, 0] - x, a[:, 1] + t * d[:, 1] - y) <= 1.0).any())
    ok = total = 0
    for sg, d in zip(walls, near):
        if max(d) <= 0.9:                    # both ends on a node: the wall touches the mesh and is fine
            ok, total = ok + 2, total + 2
            continue
        if ub is None:
            ub = mesh.buffer(1.0)
            shapely.prepare(ub)
            e = np.array(list(edges), dtype=int).reshape(-1, 2) - 1
            side = at[e[:, 0]], at[e[:, 1]] - at[e[:, 0]], np.maximum(((at[e[:, 1]] - at[e[:, 0]]) ** 2).sum(axis=1), 1e-12)
        if not ub.intersects(LineString([(sg["x1"], sg["y1"]), (sg["x2"], sg["y2"])])):
            continue
        total += 2
        for x, y, dn in ((sg["x1"], sg["y1"], d[0]), (sg["x2"], sg["y2"], d[1])):
            ok += dn <= 1.0 or on_side(x, y) or not ub.contains(Point(x, y))
    return ok, total


def real_openings(domain):
    """The openings of the slab (interior rings over 144 sq in, zero-width spurs removed, as in the study ruler). A slab that lies in the hole of another one is no opening."""
    out = []
    for poly in getattr(domain, "geoms", [domain]):
        for r in poly.interiors:
            h = Polygon(r).buffer(0)
            inside = [g for g in getattr(domain, "geoms", ()) if g is not poly and h.intersects(g)]
            if inside:
                h = h.difference(unary_union(inside))
            if h.area > 144.0:
                out.append(h.buffer(-1.0, join_style=2).buffer(1.0, join_style=2))
    return out


# what the measure needs of the slab alone: its outline a little wider, its openings, and the stretches of every wall that lie on it
_of_slab = sm.Kept(lambda domain: {"buf": domain.buffer(OPENING_BUF), "holes": real_openings(domain), "corners": sm.slab_corners(domain), "small": sm.slab_corners(domain, small=True), "need": {}})


def over_opening(poly, holes):
    """An element covers an opening when the overlap is over 1 % of the element AND over 144 sq in (the study ruler's R13)."""
    if not poly.is_valid:
        poly = poly.buffer(0)
    for h in holes:
        if poly.intersects(h):
            a = poly.intersection(h).area
            if a > 0.01 * poly.area and a > 144.0:
                return True
    return False


OVERLAP_TOL = 1.0         # sq in


def over_openings(xy, quads, holes, each=False):
    """Area of the mesh over each of these polygons: [sq in], one number per polygon (each=True: one list per polygon with every element's area)."""
    if not holes:
        return []
    if not len(quads):                                   # a trial with no element left covers nothing
        return [[] if each else 0.0 for _ in holes]
    polys = shapely.make_valid(shapely.polygons([[xy[u] for u in q] for q in quads]))          # a trial move can twist an element
    out = []
    for h in holes:
        a = np.zeros(len(polys))
        near = shapely.intersects(polys, h)
        if near.any():
            a[near] = shapely.area(shapely.intersection(polys[near], h))
        out.append(a.tolist() if each else float(a.sum()))
    return out


def overlapping_pairs(xy, quads):
    """Elements that lie on top of each other over more than OVERLAP_TOL: [(index, index, sq in)]. Neighbours only share sides."""
    if len(quads) < 2:
        return []
    polys = shapely.make_valid(shapely.polygons([[xy[u] for u in q] for q in quads]))
    i, j = shapely.STRtree(polys).query(polys, predicate="intersects")
    keep = i < j
    i, j = i[keep], j[keep]
    a = shapely.area(shapely.intersection(polys[i], polys[j]))
    return sorted((int(x), int(y), float(z)) for x, y, z in zip(i, j, a) if z > OVERLAP_TOL)


def _elements_over_openings(cells, holes):
    look = ~shapely.is_valid(cells)
    for h in holes:
        look[~look] = shapely.intersects(cells[~look], h)
    return sum(1 for g in cells[look] if over_opening(g, holes)) if holes else 0


def _split_opening_corners(xy, quads, parents, labels, original, domain, tol=0.5, reach=60.0):
    """
    Opening corners that no node stands on (dev 3). For such a corner C: an element A that overlaps the opening has an edge P-Q
    passing within reach of C; V is the end of that edge on the opening side. A takes a NEW node on C in place of V; the element B
    on the other side of P-Q is split into two quads by the line from C along the opening edge's direction (the edge V-X of A
    that bridges the opening runs along it), cut at the far edge of B; if that edge is shared the next element is split the same
    way (at most 4 elements). V stays as B's upper corner. Nothing else moves, so the mesh stays all quads and conforming.
    Returns (xy, quads, parents, labels, original) or None when no corner could be done; the caller keeps it only if the hard checks are no worse.
    """
    holes = real_openings(domain)
    if not holes:
        return None
    xy = dict(xy); quads = [list(q) for q in quads]; parents = list(parents); labels = list(labels) if labels is not None else None; original = set(original)
    rings = []
    for poly in getattr(domain, "geoms", [domain]):
        for r in poly.interiors:
            if Polygon(r).buffer(0).area > 144.0:
                rings.append(_clean_ring(list(r.coords)[:-1]))
    changed = False
    for ring in rings:
        n = len(ring)
        for k in range(n):
            a, c, b = ring[k - 1], ring[k], ring[(k + 1) % n]
            v1 = (c[0] - a[0], c[1] - a[1]); v2 = (b[0] - c[0], b[1] - c[1])
            l1, l2 = math.hypot(*v1), math.hypot(*v2)
            if l1 <= 0 or l2 <= 0:
                continue
            if math.degrees(math.acos(max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (l1 * l2))))) < CORNER_TURN:
                continue
            if (v1[0] * v2[0] + v1[1] * v2[1]) / (l1 * l2) < -0.5:
                continue                           # a spur tip (the ring doubles back), not a corner
            if any(math.hypot(x - c[0], y - c[1]) <= tol for x, y in xy.values()):
                continue
            if _split_one_corner(xy, quads, parents, labels, original, c, [(v1[0] / l1, v1[1] / l1), (-v2[0] / l2, -v2[1] / l2)], holes, reach):
                changed = True
    return (xy, quads, parents, labels, original) if changed else None


def _split_one_corner(xy, quads, parents, labels, original, C, dirs, holes, reach):
    edge_els = {}
    for qi, q in enumerate(quads):
        for k in range(4):
            edge_els.setdefault(frozenset((q[k], q[(k + 1) % 4])), []).append(qi)
    cands = []
    for e, els in edge_els.items():
        if len(els) != 2:
            continue
        P, Q = tuple(e)
        d = LineString([xy[P], xy[Q]]).distance(Point(*C))
        if d <= reach:
            cands.append((round(d, 6), sorted((P, Q)), els))
    cands.sort(key=lambda t: (t[0], t[1]))
    for _, (P, Q), els in cands:
        for ai, bi in ((els[0], els[1]), (els[1], els[0])):
            A = quads[ai]
            if not over_opening(Polygon([xy[u] for u in A]), holes):
                continue
            for V, W in ((P, Q), (Q, P)):
                kv = A.index(V)
                X = A[(kv + 1) % 4] if A[(kv + 1) % 4] != W else A[kv - 1]
                if frozenset((V, X)) in edge_els and len(edge_els[frozenset((V, X))]) != 1:
                    continue                       # the edge that bridges the opening must be the mesh's own boundary
                ux, uy = C[0] - xy[X][0], C[1] - xy[X][1]
                ul = math.hypot(ux, uy)
                if ul <= 1e-9:
                    continue
                for d in dirs:
                    if (ux * d[0] + uy * d[1]) / ul < 0.866:
                        continue                   # the ray must carry on the line from X through C
                    done = _apply_split(xy, quads, parents, labels, original, ai, bi, V, W, X, C, d, edge_els)
                    if done:
                        return True
    return False


def _apply_split(xy, quads, parents, labels, original, ai, bi, V, W, X, C, d, edge_els, max_chain=4):
    _dbg = globals().get('DEBUG_SPLIT')
    nid = max(xy) + 1
    c_id = nid
    new_xy = {c_id: (C[0], C[1])}
    # chain of splits: (element index, entry edge ends, entry node id)
    plan = []
    cur, entry, node_id = bi, (W, V), c_id
    for _ in range(max_chain):
        E = quads[cur]
        a, b = entry
        k = next((i for i in range(4) if E[i] == a and E[(i + 1) % 4] == b), None)
        if k is None:
            k = next((i for i in range(4) if E[i] == b and E[(i + 1) % 4] == a), None)
            if k is None:
                return False
            a, b = b, a
        p_, q_ = E[(k + 2) % 4], E[(k + 3) % 4]
        # where the ray cuts the opposite edge p_-q_
        (x1, y1), (x2, y2) = xy[p_], xy[q_]
        ex, ey = x2 - x1, y2 - y1
        den = d[0] * ey - d[1] * ex
        if abs(den) < 1e-9:
            return False
        t = ((C[0] - x1) * d[1] - (C[1] - y1) * d[0]) / (-den)
        el = math.hypot(ex, ey)
        if not (-1.0 / el < t < 1.0 + 1.0 / el):
            return False
        pt = (x1 + t * ex, y1 + t * ey)
        if (pt[0] - C[0]) * d[0] + (pt[1] - C[1]) * d[1] <= 1.0:
            return False
        end = p_ if t * el <= 1.0 else (q_ if (1.0 - t) * el <= 1.0 else None)
        if end is not None:                        # the line runs into a node that is already there: it ends on it
            plan.append((cur, k, a, b, p_, q_, node_id, end))
            break
        nid += 1
        new_xy[nid] = pt
        plan.append((cur, k, a, b, p_, q_, node_id, nid))
        others = [i for i in edge_els.get(frozenset((p_, q_)), []) if i != cur]
        if not others:
            break
        cur, entry, node_id = others[0], (p_, q_), nid
    else:
        return False
    # build the new quads and check them before touching anything
    A = list(quads[ai]); A[A.index(V)] = c_id
    repl = {ai: A}
    adds = []
    for cur, k, a, b, p_, q_, nin, nout in plan:
        E = quads[cur]
        e0, e1, e2, e3 = E[k], E[(k + 1) % 4], E[(k + 2) % 4], E[(k + 3) % 4]
        q1 = [e0, nin, nout, e3]
        q2 = [nin, e1, e2, nout]
        repl[cur] = q1
        adds.append((cur, q2))
    pts = dict(xy); pts.update(new_xy)
    sign = None
    for qi, q in list(repl.items()) + [(c, q2) for c, q2 in adds]:
        poly = [pts[u] for u in q]
        ar = signed_area(poly)
        if ar == 0 or (sign is not None and (ar > 0) != sign):
            return False
        sign = ar > 0 if sign is None else sign
        _, _, convex, _ = quad_quality(poly)
        if not convex:
            return False
    old_sign = signed_area([xy[u] for u in quads[ai]]) > 0
    if sign != old_sign:
        return False
    xy.update(new_xy)
    for qi, q in repl.items():
        quads[qi] = q
    for cur, q2 in adds:
        quads.append(q2)
        parents.append(parents[cur])
        if labels is not None:
            labels.append(str(labels[cur]) + " split")
    original.add(c_id)
    return True



def _finish(floor, p, shells, domain, cols, segs, xs, ys, node, pinned, keep, warnings, h, s, sw, area_domain=None):
    """Grid -> mesh (a), the final passes (app/post.py, Params.post_passes), then the one measure / report (b), then the result dict."""
    xy, quads, parents, labels, original = _grid_to_mesh(shells, keep, node, pinned)
    post_info = None
    from . import post
    cores = post.find_cores(segs, domain, cols)
    rim = unary_union([c["poly"] for c in cores]) if cores else None     # unmeshed rims inside cores are not an outline gap (owner 12-14)
    if p.post_passes:

        def measure(pxy, pquads, target, rim_cores, pairs=False, stop=None):
            cxy, cq, _ = post.compact(pxy, pquads)
            return measure_mesh(cxy, cq, domain, cols, segs, p, [], area_domain=target, rim_cores=rim_cores, pairs=pairs, stop=stop)["metrics"]

        n_before = len(quads)
        xy, quads, original, area_domain, post_info = post.run(xy, quads, original, p, domain, area_domain, cols, segs, measure, warnings)
        # ids are renumbered 1..n; slab parents by centroid as before; the cell labels no longer apply
        parents = [_parent_of(shells, Point(sum(xy[u][0] for u in q) / 4, sum(xy[u][1] for u in q) / 4)) for q in quads]
        labels = None
        post_info["elements_before"] = n_before
        plain = post_info.pop("plain", None)
    w_base = list(warnings)
    n_pre = len(w_base)
    ms = measure_mesh(xy, quads, domain, cols, segs, p, w_base, area_domain=area_domain,
                      parents=parents, labels=labels, original=original, rim_cores=rim)
    if p.split_opening_corners:
        # an opening corner with no node gets one (dev 3); kept only if it removes an element over an opening and the shared hard checks are no worse
        fixed = _split_opening_corners(xy, quads, parents, labels, original, area_domain if area_domain is not None else domain)
        if fixed is not None:
            from .tune import broken_count, broken_profile, profile_no_worse
            w_alt = list(warnings)
            ms2 = measure_mesh(fixed[0], fixed[1], domain, cols, segs, p, w_alt, area_domain=area_domain,
                               parents=fixed[2], labels=fixed[3], original=fixed[4], rim_cores=rim)
            if ms2["metrics"].get("elements_over_openings", 0) < ms["metrics"].get("elements_over_openings", 0) \
                    and ms2["metrics"].get("kink_max_deg", 0.0) <= max(ms["metrics"].get("kink_max_deg", 0.0), 45.0) + 1e-6 \
                    and broken_count(ms2["metrics"], p, True) <= broken_count(ms["metrics"], p, True) \
                    and profile_no_worse(broken_profile(ms2["metrics"], p, True), broken_profile(ms["metrics"], p, True)):
                (xy, quads, parents, labels, original), ms, w_base = fixed, ms2, w_alt
    warnings[:] = w_base
    elements = []
    for ids, parent, pe in zip(quads, parents, ms["per_element"]):
        elements.append({
            "local_uid": len(elements) + 1,
            "nodes": list(ids),
            "area": pe["area"],
            "parent_uid": parent["rec"]["uid"],
            "section": parent["rec"].get("section"),
            "min_angle": pe["min_angle"],
            "aspect": pe["aspect"],
        })
    return {
        "status": "SUCCEEDED",
        "engine_version": ENGINE_VERSION,
        "rejection_reason": None,
        "params": {"target_size": h, "snap_tol": s, "wall_snap_tol": sw, "min_node_spacing": p.min_node_spacing, "min_keep_fraction": p.min_keep_fraction,
                   "line_edits": p.line_edits, "exclude_sections": p.exclude_sections,
                   "exclude_column_sections": p.exclude_column_sections, "exclude_column_uids": p.exclude_column_uids,
                   "opening_growth": p.opening_growth, "opening_snap": p.opening_snap, "exclude_slab_uids": p.exclude_slab_uids, "edge_tol": p.edge_tol},
        "grid": {"x_lines": [round(v, 4) for v in xs], "y_lines": [round(v, 4) for v in ys]},
        "nodes": ms["nodes"],
        "elements": elements,
        "metrics": ms["metrics"],
        "validation_warnings": warnings,
        **({"post": post_info} if post_info is not None else {}),
        **({"plain": plain} if post_info is not None and plain is not None and p.keep_target else {}),
        **({"target": {"wkb": (area_domain if area_domain is not None else domain).wkb, "slab": domain.wkb, "warnings": n_pre}} if p.keep_target else {}),
    }


def _on_edges(sg, ends, domain_buf):
    """The share of a sloped wall over the slab that mesh edges run along."""
    (ax, ay), (bx, by) = (sg["x1"], sg["y1"]), (sg["x2"], sg["y2"])
    n = math.hypot(bx - ax, by - ay)
    ux, uy = (bx - ax) / n, (by - ay) / n
    on = []
    for na, nb in ends:
        if all(abs((q["x"] - ax) * uy - (q["y"] - ay) * ux) <= NODE_TOL for q in (na, nb)):
            a, b = sorted((q["x"] - ax) * ux + (q["y"] - ay) * uy for q in (na, nb))
            if b > 0.0 and a < n:
                on.append(LineString([(max(a, 0.0), 0.0), (min(b, n), 0.0)]))
    need = LineString([(ax, ay), (bx, by)]).intersection(domain_buf).length
    return min((unary_union(on).length if on else 0.0) / need, 1.0) if need > 2 * OPENING_BUF else 1.0


def _slab_intervals(domain_buf, vertical, c, lo, hi):
    """The parts of the wall line (coordinate c, from lo to hi along it) that lie on the slab, as [(a, b)].
    A stretch shorter than 2 x OPENING_BUF (a wall end that only grazes a slab corner) is not counted."""
    line = LineString([(c, lo), (c, hi)] if vertical else [(lo, c), (hi, c)])
    if hi - lo <= NODE_TOL:
        return []
    inter = line.intersection(domain_buf)
    if inter.is_empty:
        return []
    out = []
    for g in getattr(inter, "geoms", [inter]):
        if g.geom_type != "LineString":
            continue
        k = 1 if vertical else 0
        a, b = sorted((g.coords[0][k], g.coords[-1][k]))
        # an end that is not the wall's own end is where the slab edge turns away: the buffer reaches
        # OPENING_BUF past the real corner, so pull it back in (a mesh node sits on the corner itself)
        a = lo if a <= lo + 1e-9 else a + OPENING_BUF
        b = hi if b >= hi - 1e-9 else b - OPENING_BUF
        if b > a + NODE_TOL:
            out.append((a, b))
    out.sort()
    merged = []
    for a, b in out:
        if merged and a <= merged[-1][1] + 1e-9:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    return merged


def _close_pairs(nodes_out, spacing):
    """
    Every pair of output nodes closer than spacing: [(node a, node b, distance)].
    Sorted by x and swept: a node is only compared with the ones whose x is
    within spacing of it, so the cost is about n log n, not n squared.
    """
    if spacing <= 0:
        return []
    pts = sorted(nodes_out, key=lambda n: (n["x"], n["y"], n["local_uid"]))
    out = []
    for k, a in enumerate(pts):
        for b in pts[k + 1:]:
            if b["x"] - a["x"] >= spacing:
                break
            d = math.hypot(b["x"] - a["x"], b["y"] - a["y"])
            if d < spacing:
                out.append((a, b, d))
    return out


def suggest_column_exclusions(floor: dict, params: Params | None = None) -> list[dict]:
    """
    M5 on its own: the columns suggested for exclusion on this floor, without
    meshing it. Same list that mesh_floor returns as suggested_column_exclusions.
    """
    p = params or Params()
    pts = {pt["uid"]: (float(pt["x"]), float(pt["y"])) for pt in floor["points"]}
    polys = []
    for sh in sorted(floor["shells"], key=shell_key(pts)):
        if sh.get("section") in p.exclude_sections:
            continue
        xy = [pts[u] for u in (sh.get("vertices") or sh.get("corners")) if u in pts]
        if len(xy) >= 3:
            poly = Polygon(xy)
            polys.append(poly if poly.is_valid else poly.buffer(0))
    if not polys:
        return []
    from .openings import slab_domain
    return _suggest_exclusions(floor, p, slab_domain(polys, floor)[0])


def _suggest_exclusions(floor, p, domain):
    """
    M5: columns the engineer will probably leave out of the P3D model. A
    SUGGESTION only - the mesher still meshes them unless the user switches
    them off (exclude_column_uids).

      - frames in an excluded column section (DriftRecorder): never real columns
      - columns 60 to 200 in from a perimeter wall: the hand-made meshes drop
        84% of these. A perimeter wall is a WALL whose midpoint is within 6 in of
        the slab boundary.

    OUT: [{uid, label, section, reason, distance}] sorted by uid; distance is in
    from the perimeter wall (0 for a recorder frame).
    """
    boundary = domain.boundary
    walls = []
    for sg in sorted(floor.get("plan_segments", []), key=segment_key):
        if sg["kind"] != "WALL":
            continue
        mid = Point((sg["x1"] + sg["x2"]) / 2, (sg["y1"] + sg["y2"]) / 2)
        if boundary.distance(mid) <= 6.0:
            walls.append(LineString([(sg["x1"], sg["y1"]), (sg["x2"], sg["y2"])]))
    already = {str(u) for u in p.exclude_column_uids}
    out = []
    for c in sorted(floor.get("plan_columns", []), key=column_key):
        if str(c["uid"]) in already:
            continue
        base = {"uid": c["uid"], "label": c.get("label"), "section": c.get("section")}
        if c.get("section") in p.exclude_column_sections:
            out.append({**base, "reason": f"{c.get('section')} frame - not a real column", "distance": 0.0})
            continue
        pt = Point(c["x"], c["y"])
        d = min((w.distance(pt) for w in walls), default=None)
        if d is not None and 60.0 <= d <= 200.0:
            out.append({**base, "reason": f"{d:.0f} in from a perimeter wall (hand-made meshes drop most of these)",
                        "distance": round(d, 1)})
    return out


def _rejected(reason: str) -> dict:
    return {"status": "REJECTED", "engine_version": ENGINE_VERSION, "rejection_reason": reason,
            "nodes": [], "elements": [], "metrics": None, "validation_warnings": [],
            "suggested_column_exclusions": []}
