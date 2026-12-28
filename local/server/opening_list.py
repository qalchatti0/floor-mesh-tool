"""opening_list.py - which openings of the ETABS text model belong to a floor? Port of backend/src/services/
openingList.js and openingInfo.js. Pure functions; nothing is dropped silently.
"""
from __future__ import annotations

import functools
import math

from jsnum import jsround

DEFAULT_ON_MIN_AREA = 25000      # an opening starts ticked when this large and this many times as long as wide
DEFAULT_ON_MIN_RATIO = 2
CORE_COUNT_MIN_AREA = 20000      # openings from this size count towards the open share of a wall core
CORE_OPEN_MAX = 1 / 3            # a wall core more than this share open starts unticked
CORE_WALL_GAP = 150              # in: walls this close stand around the same core
CORE_CLOSED_MIN = 0.7            # the part of a core's outline that walls and coupling beams stand on
MIN_ON_SLAB = 0.5                # the part of an opening that must lie on this floor's slab
MATCH_TOL = 1                    # in, per corner: the same opening on two levels
RECORDER = "DriftRecorder"
COLUMN_ON_EDGE = 0.01


def polygon_area(v) -> float:
    a = 0.0
    for i in range(len(v)):
        p, q = v[i], v[(i + 1) % len(v)]
        a += p[0] * q[1] - q[0] * p[1]
    return abs(a) / 2


def _edges(v):
    return [(p, v[(i + 1) % len(v)]) for i, p in enumerate(v)]


def _crossing_y(e1, e2):
    (a, b), (c, d) = e1, e2
    rx, ry, sx, sy = b[0] - a[0], b[1] - a[1], d[0] - c[0], d[1] - c[1]
    den = rx * sy - ry * sx
    if abs(den) < 1e-12:
        return None
    t = ((c[0] - a[0]) * sy - (c[1] - a[1]) * sx) / den
    u = ((c[0] - a[0]) * ry - (c[1] - a[1]) * rx) / den
    return a[1] + t * ry if 0 < t < 1 and 0 < u < 1 else None


def _intervals(edges, y):
    xs = sorted(a[0] + ((b[0] - a[0]) * (y - a[1])) / (b[1] - a[1]) for a, b in edges if (a[1] > y) != (b[1] > y))
    return [(xs[i], xs[i + 1]) for i in range(0, len(xs) - 1, 2)]


def area_on_slab(vertices, slabs) -> float:
    """The area of an opening on the slabs (their union). Cut into horizontal bands at every corner and crossing."""
    ys0, xs0 = [p[1] for p in vertices], [p[0] for p in vertices]
    lo, hi, left, right = min(ys0), max(ys0), min(xs0), max(xs0)
    near = [s for s in slabs if min(p[0] for p in s) < right and max(p[0] for p in s) > left
            and min(p[1] for p in s) < hi and max(p[1] for p in s) > lo]
    own = _edges(vertices)
    others = [_edges(s) for s in near]
    alle = [(a, b) for a, b in [*own, *[e for o in others for e in o]] if max(a[1], b[1]) >= lo and min(a[1], b[1]) <= hi]
    cuts = list(ys0)
    for i in range(len(alle)):
        cuts += [alle[i][0][1], alle[i][1][1]]
        for k in range(i + 1, len(alle)):
            y = _crossing_y(alle[i], alle[k])
            if y is not None:
                cuts.append(y)
    ys = sorted(set(y for y in cuts if lo <= y <= hi))
    total = 0.0
    for i in range(len(ys) - 1):
        h = ys[i + 1] - ys[i]
        if h < 1e-9:
            continue
        mid = ys[i] + h / 2
        merged = []
        for a, b in sorted((iv for e in others for iv in _intervals(e, mid)), key=lambda iv: iv[0]):
            if merged and a <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])
        for a, b in _intervals(own, mid):
            for c, d in merged:
                total += max(0, min(b, d) - max(a, c)) * h
    return total


def _to_segment(p, a, b) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    n = dx * dx + dy * dy
    t = max(0, min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / n)) if n > 0 else 0
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def _walls_apart(w1, w2) -> float:
    (a, b), (c, d) = w1, w2
    if _crossing_y(w1, w2) is not None:
        return 0
    return min(_to_segment(a, c, d), _to_segment(b, c, d), _to_segment(c, a, b), _to_segment(d, a, b))


def _hull(points):
    pts = sorted(points, key=lambda p: (p[0], p[1]))

    def half(lst):
        out = []
        for p in lst:
            while len(out) > 1:
                a, b = out[-2], out[-1]
                if (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0]) > 0:
                    break
                out.pop()
            out.append(p)
        return out[:-1]
    return half(pts) + half(pts[::-1])


def _length(e) -> float:
    a, b = e
    return math.hypot(b[0] - a[0], b[1] - a[1])


def sides_of(vertices):
    """[length, width] of the smallest rectangle around an opening, at any angle."""
    h = _hull(vertices)
    best, area = [0, 0], math.inf
    for a, b in _edges(h):
        n = _length((a, b))
        if n == 0:
            continue
        ux, uy = (b[0] - a[0]) / n, (b[1] - a[1]) / n
        along = [p[0] * ux + p[1] * uy for p in h]
        across = [p[1] * ux - p[0] * uy for p in h]
        l, w = max(along) - min(along), max(across) - min(across)
        if l * w < area:
            area, best = l * w, [max(l, w), min(l, w)]
    return best


def _starts_ticked(vertices) -> bool:
    length, width = sides_of(vertices)
    return polygon_area(vertices) >= DEFAULT_ON_MIN_AREA and length >= DEFAULT_ON_MIN_RATIO * width * (1 - 1e-6)


def _closed_share(outline, lines) -> float:
    on = total = 0.0
    for a, b in _edges(outline):
        n = max(1, math.ceil(_length((a, b)) / 6))
        step = _length((a, b)) / n
        for k in range(n):
            p = [a[i] + ((b[i] - a[i]) * (k + 0.5)) / n for i in (0, 1)]
            total += step
            if any(_to_segment(p, c, d) <= 12 for c, d in lines):
                on += step
    return on / total if total else 0


def _wall_lines(walls):
    """Walls drawn in pieces, one behind the other, are one line."""
    def in_line(w, v):
        (a, b) = w
        n = _length(w)
        return n > 0 and all(abs((b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])) / n <= 1 for p in v)
    left = sorted(walls, key=_length, reverse=True)
    out = []
    while left:
        own = [left[0]]
        left = left[1:]
        k = 0
        while k < len(own):
            own += [w for w in left if in_line(own[0], w) and _walls_apart(w, own[k]) <= CORE_WALL_GAP]
            left = [w for w in left if not any(w is q for q in own)]
            k += 1
        ends = [p for w in own for p in w]
        out.append({"walls": own, "length": max(_length((p, q)) for p in ends for q in ends)})
    return out


def wall_cores(segments):
    """The outlines of the wall cores of a floor."""
    lines = [{"wall": g["kind"] == "WALL", "at": ((g["x1"], g["y1"]), (g["x2"], g["y2"]))} for g in segments]
    every = [l["at"] for l in lines]
    out = []

    def group(walls):
        left = list(walls)
        while left:
            own = [left[0]]
            left = left[1:]
            k = 0
            while k < len(own):
                own += [w for w in left if _walls_apart(w, own[k]) <= CORE_WALL_GAP]
                left = [w for w in left if not any(w is q for q in own)]
                k += 1
            h = _hull([p for w in own for p in w])
            if len(h) < 3 or polygon_area(h) <= 1:
                continue
            if _closed_share(h, every) >= CORE_CLOSED_MIN:
                out.append(h)
                continue
            ls = _wall_lines(own)
            longest = max(l["length"] for l in ls)
            group([w for l in ls if l["length"] < longest - 1 for w in l["walls"]])
    group([l["at"] for l in lines if l["wall"]])
    return out


def _in_hull(p, h) -> bool:
    return all((h[(i + 1) % len(h)][0] - a[0]) * (p[1] - a[1]) - (h[(i + 1) % len(h)][1] - a[1]) * (p[0] - a[0]) >= 0
               for i, a in enumerate(h))


def _centroid(v):
    a = x = y = 0.0
    for i in range(len(v)):
        p, q = v[i], v[(i + 1) % len(v)]
        c = p[0] * q[1] - q[0] * p[1]
        a += c
        x += (p[0] + q[0]) * c
        y += (p[1] + q[1]) * c
    return (x / (3 * a), y / (3 * a))


def _in_open_cores(openings, segments) -> set:
    large = [o for o in openings if polygon_area(o["vertices"]) >= CORE_COUNT_MIN_AREA]
    out = set()
    if not large:
        return out
    for h in wall_cores(segments):
        mine = [o for o in large if _in_hull(_centroid(o["vertices"]), h)]
        if sum(polygon_area(o["vertices"]) for o in mine) > CORE_OPEN_MAX * polygon_area(h):
            out.update(o["uid"] for o in mine)
    return out


def _columns_inside(vertices, columns):
    edges = _edges(vertices)

    def inside(c):
        return (any(a < c["x"] < b for a, b in _intervals(edges, c["y"]))
                and all(_to_segment((c["x"], c["y"]), a, b) > COLUMN_ON_EDGE for a, b in edges))
    return [str(c["label"] if c.get("label") is not None else c["uid"]) for c in columns if c.get("section") != RECORDER and inside(c)]


def entry_for_floor(entry, floor) -> dict:
    """{openings: offered, not_used: [{uid, reason}]}"""
    at = {p["uid"]: (p["x"], p["y"]) for p in floor["points"]}
    slabs = [[at[u] for u in s["vertices"]] for s in floor["shells"]]
    openings, not_used = [], list(entry["unread"])
    for o in entry["openings"]:
        own = polygon_area(o["vertices"])
        share = min(1, area_on_slab(o["vertices"], slabs) / own)
        if share < MIN_ON_SLAB - 1e-9:
            not_used.append({"uid": o["uid"], "reason": "no slab of this level under it" if share < 0.005
                             else f"only {int(jsround(share * 100))} % of it lies on the slab of this level"})
            continue
        openings.append({"uid": o["uid"], "vertices": o["vertices"], "area": int(jsround(own)),
                         "on_slab": jsround(share * 1000) / 1000, "default_on": _starts_ticked(o["vertices"])})
    core = _in_open_cores(openings, floor.get("plan_segments") or [])
    for o in openings:
        if o["uid"] in core:
            o.update(default_on=False, in_open_core=True)
        inside = _columns_inside(o["vertices"], floor.get("plan_columns") or [])
        if inside:
            o.update(default_on=False, columns_inside=inside)
    return {"openings": openings, "not_used": not_used}


def same_outline(a, b) -> bool:
    n = len(a)
    if len(b) != n:
        return False
    for way in (1, -1):
        for start in range(n):
            if all(math.hypot(p[0] - b[(start + way * i) % n][0], p[1] - b[(start + way * i) % n][1]) <= MATCH_TOL
                   for i, p in enumerate(a)):
                return True
    return False


def match_openings(chosen, on_target) -> list:
    free, out = list(on_target), []
    for s in chosen:
        k = next((i for i, t in enumerate(free) if same_outline(s["vertices"], t["vertices"])), -1)
        if k >= 0:
            out.append(free.pop(k))
    return out


def with_openings(floor, openings=()) -> dict:
    return {**floor, "openings": [{"uid": o["uid"], "vertices": o["vertices"]} for o in openings]}


def list_info(lst, floor_labels):
    """The project's view of the current opening list."""
    if not lst:
        return None
    with_o = [(s, e) for s, e in lst["stories"].items() if e["openings"] or e["unread"]]
    in_project = dict.fromkeys(floor_labels)
    return {"id": lst["id"], "source_filename": lst["source_filename"], "uploaded_at": lst["uploaded_at"],
            "levels": len(with_o), "openings": sum(len(e["openings"]) for _, e in with_o),
            "unread": [{"story": s, **u} for s, e in with_o for u in e["unread"]],
            "wall_openings": sum(len(e.get("wall") or []) for e in lst["stories"].values()),
            "floors_not_in_file": [s for s in in_project if s not in lst["stories"]],
            "file_levels_not_in_project": [s for s, _ in with_o if s not in in_project]}
