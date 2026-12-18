"""Step 8: the three user settings (mesh_core_slab, edge_max_side, min_strip) in the mesh service API."""
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_user_settings_defaults_and_ranges(rect_floor):
    r = client.post("/mesh", json={"floor": rect_floor, "params": {"target_size": 300, "snap_tol": 100}})
    pr = r.json()["params"]
    assert (pr["mesh_core_slab"], pr["edge_max_side"], pr["min_strip"]) == (True, 520.0, 200.0)
    r = client.post("/mesh", json={"floor": rect_floor, "params": {"target_size": 300, "snap_tol": 100, "mesh_core_slab": False,
                                                                    "edge_max_side": 300, "min_strip": 50}})
    pr = r.json()["params"]
    assert (pr["mesh_core_slab"], pr["edge_max_side"], pr["min_strip"]) == (False, 300, 50)
    for bad in ({"edge_max_side": 299}, {"edge_max_side": 1001}, {"min_strip": 49}, {"min_strip": 401}, {"mesh_core_slab": "maybe"}):
        r = client.post("/mesh", json={"floor": rect_floor, "params": bad})
        assert r.status_code == 422, bad
    for good in ({"edge_max_side": 1000}, {"min_strip": 400}):
        assert client.post("/mesh", json={"floor": rect_floor, "params": {"target_size": 300, "snap_tol": 100, **good}}).status_code == 200
