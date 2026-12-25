"""merge.py - elements side by side become one: the line between them comes out ('line'), or only those picked join ('picked')."""
from __future__ import annotations

import math

from .core import Floor, Mesh, Refused
from .split import wall_stops

MAX_BOUNDARY = 10      # nodes round a region that is filled again


def shared_sides(mesh: Mesh, picked):
    use = mesh.edge_use()
    out = [e for e, els in use.items() if len(els) == 2 and set(els) <= set(picked)]
    if len(picked) < 2 or not out:
        raise Refused("pick two or more elements side by side")
    return out


def loop_of(mesh: Mesh, members):
    """The node ring round a set of elements (one piece, no hole), turning the same way as the elements."""
    sides = {}
    for i in members:
        q = mesh.quads[i]
        for k in range(4):
            u, v = q[k], q[(k + 1) % 4]
            if (v, u) in sides:
                del sides[v, u]
            else:
                sides[u, v] = True
    nxt = dict(sides.keys())
    if len(nxt) != len(sides):
        raise Refused("the picked elements touch at a corner only")
    start = min(nxt)
    ring = [start]
    while nxt[ring[-1]] != start:
        ring.append(nxt[ring[-1]])
    if len(ring) != len(nxt):
        raise Refused("the picked elements are not one piece")
    return ring


def _turning(mesh, ring):
    """Degrees the ring turns at each node."""
    out = []
    for i, u in enumerate(ring):
        a, b, c = mesh.xy[ring[i - 1]], mesh.xy[u], mesh.xy[ring[(i + 1) % len(ring)]]
        w = math.degrees(math.atan2(c[1] - b[1], c[0] - b[0]) - math.atan2(b[1] - a[1], b[0] - a[0]))
        out.append((w + 180) % 360 - 180)
    return out


def _held(fl, mesh, u):
    pt = mesh.xy[u]
    return fl.column_at(pt) or fl.wall_end_at(pt) or fl.corner_at(pt)


# ------------------------------------------------------------------ the whole line
def _line(fl: Floor, mesh: Mesh, use, side):
    """The mesh line through `side`, as far as it goes straight on: its sides."""
    out, (a, b) = [side], side
    nb = mesh.neighbours()
    for u, v in ((a, b), (b, a)):
        prev, here = u, v
        while True:
            faces = {i for e, els in use.items() if here in e for i in els}
            if len(faces) != 4:                      # the slab edge (2), or an irregular node: the line ends here
                break
            if wall_stops(fl) and any(fl.on_wall(mesh.xy[here], mesh.xy[w]) for w in nb[here]):
                break
            beside = {w for i in use[tuple(sorted((prev, here)))] for w in mesh.quads[i]}
            onward = [w for w in nb[here] if w not in beside]
            if len(onward) != 1 or tuple(sorted((here, onward[0]))) in out:
                break
            prev, here = here, onward[0]
            out.append(tuple(sorted((prev, here))))
    return out


def _without_lines(fl: Floor, mesh: Mesh, sides):
    """Every side of the lines comes out; the elements on both sides join; the nodes left mid-side go."""
    use = mesh.edge_use()
    gone = set()
    for s in sides:
        gone |= set(_line(fl, mesh, use, s))
    for a, b in gone:
        if len(use[a, b]) != 2:
            raise Refused("the line runs on the slab edge")
        if fl.on_wall(mesh.xy[a], mesh.xy[b]):
            raise Refused("a wall runs along the line between them")
    group = list(range(len(mesh.quads)))

    def root(i):
        while group[i] != i:
            i = group[i]
        return i
    for e in gone:
        i, j = use[e]
        group[root(i)] = root(j)
    sets = {}
    for i in range(len(mesh.quads)):
        sets.setdefault(root(i), []).append(i)
    on_line = {u for e in gone for u in e}
    out = mesh.copy()
    quads = []
    for members in sorted(sets.values(), key=min):
        if len(members) == 1:
            quads.append(mesh.quads[members[0]])
            continue
        ring = loop_of(mesh, members)
        turns = _turning(mesh, ring)
        corners = [u for u, t in zip(ring, turns) if not (u in on_line and abs(t) < 45)]
        for u in ring:
            if u not in corners and _held(fl, mesh, u):
                raise Refused(f"the line stands on a column, wall end or slab corner at {mesh.xy[u][0]:.0f}, {mesh.xy[u][1]:.0f}")
        if len(corners) != 4:
            raise Refused("taking the line out would not leave 4-sided elements")
        quads.append(corners)
    out.quads = quads
    return out


# ------------------------------------------------------------------ only the picked ones
def _fill(mesh: Mesh, ring, inner):
    """Every way to fill the ring with 4-sided elements: no inner node, or (inner) one node in the middle."""
    def inside(p, poly):
        hit = False
        for a, b in zip(poly, poly[1:] + poly[:1]):
            if (a[1] > p[1]) != (b[1] > p[1]) and p[0] < a[0] + (p[1] - a[1]) * (b[0] - a[0]) / (b[1] - a[1]):
                hit = not hit
        return hit

    def quads_of(chain):
        """chain: a ring (tuple) -> the lists of quads that fill it without new nodes."""
        n = len(chain)
        if n == 4:
            yield [list(chain)]
            return
        if n < 4 or n % 2:
            return
        # the element on side chain[0]-chain[1]
        for i in range(2, n):
            for j in range(i + 1, n):
                parts = [chain[1:i + 1], chain[i:j + 1], chain[j:] + chain[:1]]
                if any(len(p) > 2 and len(p) % 2 for p in parts):
                    continue
                subs = [[[]] if len(p) == 2 else list(quads_of(p)) for p in parts]
                for x in subs[0]:
                    for y in subs[1]:
                        for z in subs[2]:
                            yield [[chain[0], chain[1], chain[i], chain[j]], *x, *y, *z]

    if len(ring) % 2 or len(ring) > MAX_BOUNDARY:
        return
    for quads in quads_of(tuple(ring)):
        yield mesh, quads
    if inner and len(ring) > 4:
        base = mesh.copy()
        centre = base.add_node([sum(base.xy[u][i] for u in ring) / len(ring) for i in (0, 1)])
        if inside(base.xy[centre], [base.xy[u] for u in ring]):
            for first in (0, 1):
                turned = ring[first:] + ring[:first]
                yield base, [[turned[k], turned[k + 1], turned[(k + 2) % len(turned)], centre] for k in range(0, len(turned), 2)]


def _convex_enough(mesh, q):
    pts = [mesh.xy[u] for u in q]
    for i in range(4):
        a, b, c = pts[i - 1], pts[i], pts[(i + 1) % 4]
        if (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0]) <= 1e-6:
            return False
    return True


def _join_picked(fl: Floor, mesh: Mesh, picked):
    ring = loop_of(mesh, picked)
    turns = _turning(mesh, ring)
    corners = [u for u, t in zip(ring, turns) if abs(t) >= 45 or _held(fl, mesh, u)]
    if len(corners) != 4:
        raise Refused("the picked elements do not make one 4-sided element: pick elements in a row or a block")
    dropped = [u for u in ring if u not in corners]
    for e in shared_sides(mesh, picked):
        if fl.on_wall(mesh.xy[e[0]], mesh.xy[e[1]]):
            raise Refused("a wall runs along the line between them")
    rest = [i for i in range(len(mesh.quads)) if i not in picked]
    base = mesh.copy()
    base.quads = [mesh.quads[i] for i in rest] + [corners]
    found = [base]
    # each side of the new element that lost nodes: the elements behind it are filled again without them
    for k in range(4):
        i, j = ring.index(corners[k]), ring.index(corners[(k + 1) % 4])
        side = (ring + ring)[i:(j if j > i else j + len(ring)) + 1]
        lost = [u for u in side[1:-1] if u in dropped]
        if not lost:
            continue
        behind = [n for n in rest if set(mesh.quads[n]) & set(lost)]
        if not behind:
            continue                                  # the slab edge or an opening: the nodes just go
        here = loop_of(mesh, behind)
        nxt = []
        for cand in found:
            keep = [q for q in cand.quads if not set(q) & set(lost) or q == corners]
            for filled, quads in _refill(fl, mesh, cand, here, set(lost), behind):
                if all(_convex_enough(filled, q) for q in quads):
                    new = filled.copy()
                    new.quads = keep + quads
                    nxt.append(new)
        if not nxt:
            raise Refused("the elements beside cannot be re-shaped with 4-sided elements: that needs a slab edge or an opening beside them; "
                          "take the whole line out instead")
        found = nxt[:40]
    return found


def _refill(fl, mesh, cand, ring, lost, behind):
    """The region behind the new element, filled again without the lost nodes; a node on a free side may make the count even."""
    ring = [u for u in ring if u not in lost]
    base = cand
    if len(ring) % 2:
        use = mesh.edge_use()
        for k, a in enumerate(ring):
            b = ring[(k + 1) % len(ring)]
            key = tuple(sorted((a, b)))
            if key in use and len(use[key]) == 1:
                more = base.copy()
                m = more.add_node([(more.xy[a][i] + more.xy[b][i]) / 2 for i in (0, 1)])
                yield from _fill(more, ring[:k + 1] + [m] + ring[k + 1:], True)
        return
    yield from _fill(base, ring, True)


def candidates(fl: Floor, mesh: Mesh, picked, mode="line"):
    """picked = element indexes; mode 'line' (default) or 'picked'."""
    picked = sorted(set(picked))
    if any(i < 0 or i >= len(mesh.quads) for i in picked):
        raise Refused("no such element")
    sides = shared_sides(mesh, picked)
    if mode == "line":
        return [_without_lines(fl, mesh, sides)]
    return _join_picked(fl, mesh, picked)
