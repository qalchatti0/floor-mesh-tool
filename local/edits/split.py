"""split.py - a new line across an element: through the neighbours, or stopping in the next one.

An element is picked with one of its sides: the new line crosses that side and the one facing it.
"""
from __future__ import annotations

from .core import Floor, Mesh, Refused


def wall_stops(fl: Floor):
    """Does the engine let a line stop on a wall (a newer engine than the first one)?"""
    return bool(getattr(fl.p, "wall_stops", False))


def _side(q, a, b):
    """k with side (q[k], q[k+1]) = {a, b}."""
    return next(k for k in range(4) if {q[k], q[(k + 1) % 4]} == {a, b})


def _mid(mesh, a, b, t=0.5):
    (ax, ay), (bx, by) = mesh.xy[a], mesh.xy[b]
    return ax + (bx - ax) * t, ay + (by - ay) * t


def _facing(q, a, b):
    """The side facing (a, b), as (end joined to a, end joined to b)."""
    k = _side(q, a, b)
    c, d = q[(k + 2) % 4], q[(k + 3) % 4]
    return (d, c) if q[k] == a else (c, d)


def _strip(fl, mesh, use, start, side):
    """[(element, entry, exit)] from `start` outward through `side`."""
    out, here, (a, b), seen = [], start, side, {start}
    while True:
        other = [i for i in use[tuple(sorted((a, b)))] if i != here]
        if not other or (wall_stops(fl) and fl.on_wall(mesh.xy[a], mesh.xy[b])):
            return out
        here = other[0]
        if here in seen:
            raise Refused("the new line would cross an element twice")
        seen.add(here)
        leave = _facing(mesh.quads[here], a, b)
        out.append((here, (a, b), leave))
        a, b = leave


def _halves(mesh, q, a, b, c, d, m, n):
    """Element q cut from m on side (a, b) to n on the facing side (c, d), where a-c and b-d are sides."""
    ring = q[:]
    k = _side(ring, a, b)
    ring = ring[k:] + ring[:k]                      # ring[0], ring[1] = {a, b}
    p0, p1, p2, p3 = ring
    return [[p0, m, n, p3], [m, p1, p2, n]]


def _turn(mesh, q, a, b, m, e, f, n):
    """The line stops in element q: in through m on side (a, b), out through n on the neighbouring side (e, f): 3 elements."""
    k = _side(q, a, b)
    ring = q[k:] + q[:k]                            # in side = ring0-ring1
    if _side(ring, e, f) == 3:                      # out on the other hand: mirror it, turn back at the end
        ring = [ring[1], ring[0], ring[3], ring[2]]
        flip = True
    else:
        flip = False
    p0, p1, p2, p3 = ring
    centre = mesh.add_node([sum(mesh.xy[u][i] for u in ring) / 4 for i in (0, 1)])
    three = [[p0, m, centre, p3], [m, p1, n, centre], [centre, n, p2, p3]]
    return [t[::-1] for t in three] if flip else three


def candidates(fl: Floor, mesh: Mesh, element, side, mode="through", t=0.5):
    """element = index in mesh.quads, side = (node, node) crossed by the new line, mode 'through' or 'stop'."""
    q = mesh.quads[element]
    a, b = side
    if {a, b} not in [{q[k], q[(k + 1) % 4]} for k in range(4)]:
        raise Refused("click an element near the side the new line is to cross")
    ts = [t] + _column_places(fl, mesh, q, a, b)
    built, why = [], None
    for at in ts:
        try:
            built += _build(fl, mesh, element, (a, b), mode, at)
        except Refused as e:
            why = e
    if not built:
        raise why
    return built


def _column_places(fl, mesh, q, a, b):
    """Places along side a-b (0..1) that put the new line in line with a column."""
    (ax, ay), (bx, by) = mesh.xy[a], mesh.xy[b]
    k = 0 if abs(bx - ax) >= abs(by - ay) else 1
    lo, span = (ax, bx - ax) if k == 0 else (ay, by - ay)
    if not span:
        return []
    out = {round((c["x" if k == 0 else "y"] - lo) / span, 4) for c in fl.cols}
    return sorted((u for u in out if 0.15 <= u <= 0.85), key=lambda u: abs(u - 0.5))[:4]


def _build(fl, mesh, element, side, mode, t):
    use = mesh.edge_use()
    q = mesh.quads[element]
    a, b = side
    c, d = _facing(q, a, b)                          # a-c and b-d are sides
    ways = [_strip(fl, mesh, use, element, (a, b)), _strip(fl, mesh, use, element, (c, d))]
    out = mesh.copy()
    mids = {}

    def mid(u, v):
        key = tuple(sorted((u, v)))
        if key not in mids:
            mids[key] = out.add_node(_mid(out, u, v, t))
        return mids[key]

    new = {element: _halves(out, q, a, b, c, d, mid(a, b), mid(c, d))}
    crossed = set()
    for way in ways:
        for n, (i, entry, leave) in enumerate(way):
            if i in new or i in crossed:
                raise Refused("the new line would cross an element twice")
            crossed.add(i)
            if mode == "stop":
                return _stops(fl, mesh, use, out, new, ways, mid)
            new[i] = _halves(out, mesh.quads[i], *entry, *leave, mid(*entry), mid(*leave))
    out.quads = [piece for i, old in enumerate(out.quads) for piece in new.get(i, [old])]
    return [out]


def _stops(fl, mesh, use, out, new, ways, mid):
    """Mode 'stop': in the next element the line turns to a side with no element beyond (slab edge, opening)."""
    turns = []
    for way in ways:
        if not way:
            continue
        i, entry, leave = way[0]
        q = mesh.quads[i]
        free = []
        for k in range(4):
            e, f = q[k], q[(k + 1) % 4]
            if {e, f} in (set(entry), set(leave)):
                if {e, f} == set(leave) and len(use[tuple(sorted((e, f)))]) == 1:
                    free.append(("straight", e, f))
                continue
            if len(use[tuple(sorted((e, f)))]) == 1 or (wall_stops(fl) and fl.on_wall(mesh.xy[e], mesh.xy[f])):
                free.append(("turn", e, f))
        if not free:
            raise Refused("the line cannot stop in the next element: with 4-sided elements only, that needs a slab edge or an opening beside it")
        turns.append((i, entry, leave, free))
    found = [out]
    for i, entry, leave, free in turns:
        nxt = []
        for base in found:
            for how, e, f in free:
                cand = base.copy()
                m = mid(*entry)
                n = cand.new_id()
                cand.xy[n] = _mid(cand, e, f)
                pieces = (_halves(cand, mesh.quads[i], *entry, *leave, m, n) if how == "straight"
                          else _turn(cand, mesh.quads[i], *entry, m, e, f, n))
                cand.pieces = {**getattr(base, "pieces", {}), i: pieces}
                nxt.append(cand)
        found = nxt
    for cand in found:
        pieces = {**new, **getattr(cand, "pieces", {})}
        cand.quads = [piece for i, old in enumerate(mesh.quads) for piece in pieces.get(i, [old])]
    return found
