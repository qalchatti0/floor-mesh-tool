"""helpers.py - a fake engine and a small floor, ported from backend/tests/mapHelpers.js."""
import threading

import engine_bridge as eng
import service
from project import Project


class Fake:
    """Stands in for engine_bridge.mesh / layout / copy_mesh, and records what it was given."""

    def __init__(self):
        self.same_layout, self.map_status, self.openings = True, "SUCCEEDED", None
        self.floors, self.params, self.maps, self.layouts, self.cancelled = [], [], [], [], []
        self.hold, self.answer = None, {}

    def mesh(self, job_id, floor, params, auto):
        self.floors.append(floor)
        self.params.append(params)
        if self.hold:
            self.hold.wait(10)
            if job_id in self.cancelled:
                return {"status": "CANCELLED"}
        xy = [(0, 0), (10, 0), (10, 10), (0, 10)]
        return {"status": "SUCCEEDED", "engine_version": "fake-1", "rejection_reason": None, "params": dict(params),
                "nodes": [{"local_uid": i + 1, "x": x, "y": y} for i, (x, y) in enumerate(xy)],
                "elements": [{"local_uid": 1, "nodes": [1, 2, 3, 4], "section": "SLAB", "parent_uid": "S1", "area": 100}],
                "metrics": {"element_count": 1, "area_error": 0, "broken_rules": []}, "validation_warnings": [], **self.answer}

    def cancel(self, job_id):
        self.cancelled.append(job_id)
        if self.hold:
            self.hold.set()
        return True

    def layout(self, a, b):
        self.layouts.append((a, b))
        if self.same_layout:
            return {"same": True, "differences": [], "max_shift_in": 0.1}
        return {"same": False, "max_shift_in": 0.1,
                "differences": [f"column C1 at (1.0, 1.0) on {a['story_label']} has no match within 0.5 in on {b['story_label']}"]}

    def copy_mesh(self, a, mesh_a, b, params):
        self.maps.append((a, b, params))
        layout = self.layout(a, b)
        self.layouts.pop()
        mapping = {"source_story": a["story_label"], "max_node_move_in": 0.1, "nodes_moved": 2, "layout": layout}
        if not layout["same"] or self.map_status != "SUCCEEDED":
            return {"status": "REJECTED", "rejection_reason": "the copied mesh breaks a rule" if layout["same"] else "the layout differs",
                    "mapping": mapping, "nodes": [], "elements": []}
        return {"status": "SUCCEEDED", "engine_version": "fake-1", "rejection_reason": None, "params": dict(params),
                "nodes": [{**n, "x": n["x"] + 0.1} for n in mesh_a["nodes"]], "elements": mesh_a["elements"],
                "metrics": {"element_count": len(mesh_a["elements"]), "area_error": 0}, "validation_warnings": [], "mapping": mapping,
                **({"openings": self.openings} if self.openings else {})}

    def install(self, monkeypatch):
        for name in ("mesh", "cancel", "layout", "copy_mesh"):
            monkeypatch.setattr(eng, name, getattr(self, name))
        return self


def floor_json(label, offset=0.0):
    pts = [{"uid": f"p{k}", "label": str(k), "x": x + offset, "y": y, "z": 0} for k, (x, y) in enumerate([(0, 0), (1200, 0), (1200, 800), (0, 800)])]
    return {
        "story_label": label, "story_elev_z": 0, "source_filename": "t.accdb", "source_sha256": "x", "parse_engine_version": "test",
        "schema_version": "2.0", "bbox": {"x_min": offset, "x_max": 1200 + offset, "y_min": 0, "y_max": 800}, "points": pts,
        "shells": [{"uid": "S1", "label": "1", "section": "SLAB", "diaphragm": None, "area": 960000, "computed_area": 960000,
                    "perimeter": 4000, "vertices": [p["uid"] for p in pts]}],
        "shell_loads": [], "slab_props": [{"section": "SLAB", "thickness_in": 10, "material": "C", "modeling_type": None}],
        "plan_columns": [{"uid": "C1", "label": "1", "section": "COL", "x": 600 + offset, "y": 400, "pt_i_uid": None, "pt_j_uid": None}],
        "plan_segments": [], "rejections": [], "validation_warnings": [],
    }


def new_project(tmp_path, *floors, name="p"):
    p = Project.create(str(tmp_path / name))
    ids = [f["id"] for f in service.add_floors(p, list(floors))["floors"]] if floors else []
    return (p, *ids)


def project_with_mesh(tmp_path, w=1000, h=750, n=4, m=3, **more):
    """A level with a made-up grid mesh of n x m elements, 12 as it is."""
    import grid as g
    xs, ys = [w * i / n for i in range(n + 1)], [h * i / m for i in range(m + 1)]
    f = {**g.floor(w=w, h=h, **{k: more.pop(k) for k in ("cols", "walls") if k in more}), "slab_props": [], "shell_loads": [], "rejections": [], "validation_warnings": [],
         "bbox": {"x_min": 0, "x_max": w, "y_min": 0, "y_max": h}, "story_elev_z": 0, "source_filename": "t", "source_sha256": "x", **more}
    p, fid = new_project(tmp_path, f)
    q = g.grid(xs, ys)
    run_ = {"status": "SUCCEEDED", "kind": "RUN", "params": {}, "line_edits": [], "validation_warnings": [], "metrics": {},
            "nodes": [{"local_uid": u, "x": x, "y": y, "is_original": False} for u, (x, y) in q.xy.items()],
            "elements": [{"local_uid": i + 1, "nodes": r, "parent_uid": "S1", "section": "SLAB"} for i, r in enumerate(q.quads)]}
    return p, fid, p.add_run(fid, run_)


def run(p, floor_id, **req):
    """A run as the page asks for one; returns the stored run."""
    q = service.prepare(p, floor_id, req)
    return service.full_run(p, service.mesh_and_store(p, q))


def held(fake):
    fake.hold = threading.Event()
    return fake.hold
