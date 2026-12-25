"""align.py - a row of nodes to one y ('y'), or nodes above each other to one x ('x'), within a tolerance."""
from __future__ import annotations

import math

from .core import Floor, Mesh, Refused, judge, on_segment


def mesh_lines(mesh: Mesh, axis):
    """The mesh lines that run across the moved axis (axis 'y': lines along x), each a list of node ids."""
    other = 0 if axis == "y" else 1
    nb = mesh.neighbours()

    def step(u, sign, seen):
        best = None
        for v in nb[u]:
            d = (mesh.xy[v][0] - mesh.xy[u][0], mesh.xy[v][1] - mesh.xy[u][1])
            length = math.hypot(*d)
            if length and v not in seen and sign * d[other] / length > math.cos(math.radians(45)):
                if best is None or sign * d[other] / length > best[0]:
                    best = (sign * d[other] / length, v)
        return None if best is None else best[1]

    done, lines = set(), []
    for u in sorted(mesh.xy, key=lambda u: (mesh.xy[u][other], mesh.xy[u][1 - other], u)):
        if u in done:
            continue
        line = [u]
        for sign in (-1, 1):
            while (v := step(line[0] if sign < 0 else line[-1], sign, done | set(line))) is not None:
                line.insert(0, v) if sign < 0 else line.append(v)
        done |= set(line)
        lines.append(line)
    return lines


def fixed(fl: Floor, pt, k):
    """May the node at pt not change its coordinate k? A column, a slab corner, or a wall / slab edge it would leave."""
    if fl.column_at(pt) or fl.corner_at(pt) or fl.wall_end_at(pt):
        return True
    return any(abs(a[k] - b[k]) <= 0.05 for a, b in fl.walls_at(pt) + [e for e in fl.edges if on_segment(pt, *e)])


def plan(fl: Floor, mesh: Mesh, **how):
    """Every move asked for, row by row together, without making them: [(id, (x, y) from, (x, y) to)]."""
    return [m for row in rows_of(fl, mesh, **how) for m in row]


def rows_of(fl: Floor, mesh: Mesh, axis, tol, node=None, window=None, target="auto", at=None, value=None):
    """The moves of each row that has something to move: [[(id, from, to)]].

    Which nodes: node (its mesh line), window (x0, y0, x1, y1), or neither (the whole floor).
    Where to: 'auto' a fixed node of the row, else the average; 'node' the node `at`; 'value' the typed value.
    """
    if axis not in ("x", "y"):
        raise Refused("align to one x or to one y")
    if not tol > 0:
        raise Refused("give a tolerance over 0 in")
    k = 0 if axis == "x" else 1
    goal = None
    if target == "node":
        if at not in mesh.xy:
            raise Refused("click the node to align to")
        goal = mesh.xy[at][k]
    elif target == "value":
        if value is None:
            raise Refused(f"type the {axis} to align to")
        goal = float(value)
    lines = mesh_lines(mesh, axis)
    if node is not None:
        lines = [ln for ln in lines if node in ln]
    elif window is not None:
        x0, y0, x1, y1 = window
        x0, x1, y0, y1 = min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1)
        lines = [[u for u in ln if x0 <= mesh.xy[u][0] <= x1 and y0 <= mesh.xy[u][1] <= y1] for ln in lines]
    found = [_moves(fl, mesh, group, k, goal) for line in lines for group in _rows(mesh, line, k, tol, goal, node)]
    return [moves for moves in found if moves]


def _rows(mesh, line, k, tol, goal, node):
    """The parts of a mesh line that are within tol of each other (or of the goal)."""
    if goal is not None:
        near = [u for u in line if abs(mesh.xy[u][k] - goal) <= tol]
        return [near] if near else []
    if node is not None:
        near = [u for u in line if abs(mesh.xy[u][k] - mesh.xy[node][k]) <= tol]
        return [near] if len(near) > 1 else []
    groups = []
    for u in sorted(line, key=lambda u: mesh.xy[u][k]):
        if groups and mesh.xy[u][k] - mesh.xy[groups[-1][0]][k] <= tol:
            groups[-1].append(u)
        else:
            groups.append([u])
    return [g for g in groups if len(g) > 1]


def _moves(fl, mesh, group, k, goal):
    pinned = [u for u in group if fixed(fl, mesh.xy[u], k)]
    along = 1 - k
    ends = sorted((mesh.xy[u][along], mesh.xy[u][k]) for u in pinned)

    def where(u):
        if goal is not None:
            return goal
        if not ends:
            return sum(mesh.xy[v][k] for v in group) / len(group)
        t = mesh.xy[u][along]
        if t <= ends[0][0]:
            return ends[0][1]
        for (s0, c0), (s1, c1) in zip(ends, ends[1:]):         # two fixed nodes: straight between them
            if t <= s1:
                return c0 + (c1 - c0) * ((t - s0) / (s1 - s0) if s1 > s0 else 0)
        return ends[-1][1]

    moves = []
    for u in group:
        if u in pinned:
            continue
        new = list(mesh.xy[u])
        new[k] = where(u)
        if abs(new[k] - mesh.xy[u][k]) > 0.005:
            moves.append((u, mesh.xy[u], tuple(new)))
    return moves


def apply(fl: Floor, mesh: Mesh, was=None, **how):
    """Move every row that breaks no rule; a row that would is left where it is.

    -> (mesh, its measure, the measure before, the moves made, [(where the row is, why it was left)]). Refused if no row can move.
    """
    k = 0 if how["axis"] == "x" else 1
    left = rows_of(fl, mesh, **how)
    if not left:
        raise Refused("nothing to move within that tolerance")

    def moved(rows):
        out = mesh.copy()
        for u, _, to in (m for row in rows for m in row):
            out.xy[u] = to
        return out
    try:                                    # all of them at once: the usual case, one measure
        after, now, was = judge(fl, mesh, [moved(left)], was)
        return after, now, was, [m for row in left for m in row], []
    except Refused:
        pass
    taken, why, got = [], {}, None
    again = True
    while again:                            # a row refused alone may pass once its neighbour has moved
        again = False
        for row in list(left):
            try:
                got = judge(fl, mesh, [moved(taken + [row])], was)
            except Refused as e:
                why[row[0][0]] = str(e)
                continue
            taken.append(row)
            left.remove(row)
            was = got[2]
            again = True
    skipped = [(f"{how['axis']} {row[0][1][k]:.0f}", why[row[0][0]]) for row in left]
    if got is None:
        raise Refused("; ".join(sorted(set(why.values()))))
    return got[0], got[1], got[2], [m for row in taken for m in row], skipped
