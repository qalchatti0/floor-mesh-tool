from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health():
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["ok"] is True


def test_mesh_round_trip(rect_floor):
    r = client.post("/mesh", json={"floor": rect_floor, "params": {"target_size": 300, "snap_tol": 100}})
    assert r.status_code == 200
    assert r.json()["metrics"]["element_count"] > 0


def test_malformed_floor_gets_422_naming_the_field(rect_floor):
    rect_floor["shells"][0]["vertices"] = ["1", "2"]          # a two-point "polygon"
    r = client.post("/mesh", json={"floor": rect_floor})
    assert r.status_code == 422
    assert "vertices" in r.text
