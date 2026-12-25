"""grid.py - a made-up rectangular floor and its grid mesh, for the edit tests."""
from edits.core import Floor, Mesh


def floor(w=1200, h=900, cols=(), walls=(), hole=None):
    pts = [{"uid": f"p{k}", "x": x, "y": y, "z": 0} for k, (x, y) in enumerate([(0, 0), (w, 0), (w, h), (0, h)])]
    f = {"story_label": "T", "points": pts, "shells": [{"uid": "S1", "section": "SLAB", "vertices": [p["uid"] for p in pts]}],
         "plan_columns": [{"uid": f"c{i}", "label": str(i), "section": "COL", "x": x, "y": y} for i, (x, y) in enumerate(cols)],
         "plan_segments": [{"uid": f"w{i}", "kind": "WALL", "x1": a, "y1": b, "x2": c, "y2": d} for i, (a, b, c, d) in enumerate(walls)]}
    if hole:
        f["openings"] = [{"uid": "O1", "vertices": [list(p) for p in hole]}]
    return f


def grid(xs, ys, skip=()):
    """Nodes at xs x ys, numbered along x then y; skip = (i, j) cells left out."""
    n = len(xs)
    xy = {j * n + i + 1: (float(x), float(y)) for j, y in enumerate(ys) for i, x in enumerate(xs)}
    quads = [[j * n + i + 1, j * n + i + 2, (j + 1) * n + i + 2, (j + 1) * n + i + 1]
             for j in range(len(ys) - 1) for i in range(n - 1) if (i, j) not in skip]
    return Mesh(xy, quads).tidy()


def on(f, **params):
    return Floor(f, params)


def node(mesh, x, y):
    return next(u for u, p in mesh.xy.items() if abs(p[0] - x) < 0.01 and abs(p[1] - y) < 0.01)


def element(mesh, x, y):
    """The element whose centre is nearest to x, y."""
    def d(i):
        q = mesh.quads[i]
        return (sum(mesh.xy[u][0] for u in q) / 4 - x) ** 2 + (sum(mesh.xy[u][1] for u in q) / 4 - y) ** 2
    return min(range(len(mesh.quads)), key=d)
