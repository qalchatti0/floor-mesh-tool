"""grid.py - a made-up rectangular floor and its grid mesh, for the tests."""
from types import SimpleNamespace


def floor(w=1200, h=900, cols=(), walls=(), hole=None):
    pts = [{"uid": f"p{k}", "x": x, "y": y, "z": 0} for k, (x, y) in enumerate([(0, 0), (w, 0), (w, h), (0, h)])]
    f = {"story_label": "T", "points": pts, "shells": [{"uid": "S1", "section": "SLAB", "vertices": [p["uid"] for p in pts]}],
         "plan_columns": [{"uid": f"c{i}", "label": str(i), "section": "COL", "x": x, "y": y} for i, (x, y) in enumerate(cols)],
         "plan_segments": [{"uid": f"w{i}", "kind": "WALL", "x1": a, "y1": b, "x2": c, "y2": d} for i, (a, b, c, d) in enumerate(walls)]}
    if hole:
        f["openings"] = [{"uid": "O1", "vertices": [list(p) for p in hole]}]
    return f


def grid(xs, ys):
    """Nodes at xs x ys, numbered along x then y: xy {id: (x, y)} and quads."""
    n = len(xs)
    xy = {j * n + i + 1: (float(x), float(y)) for j, y in enumerate(ys) for i, x in enumerate(xs)}
    return SimpleNamespace(xy=xy, quads=[[j * n + i + 1, j * n + i + 2, (j + 1) * n + i + 2, (j + 1) * n + i + 1] for j in range(len(ys) - 1) for i in range(n - 1)])
