"""A run with a job id is built in its own process: same answer as without one, and it can be cancelled."""
import json
import pathlib
import threading
import time

from fastapi.testclient import TestClient

from app import runjob
from app.main import app

client = TestClient(app)
FIX = pathlib.Path(__file__).resolve().parents[2] / "fixtures" / "gravity"


def test_same_answer_with_a_job_id(rect_floor):
    body = {"floor": rect_floor, "params": {"target_size": 300, "snap_tol": 100}}
    plain = client.post("/mesh", json=body).json()
    job = client.post("/mesh", json={**body, "job_id": "j1"}).json()
    for r in (plain, job):                           # the time the merge took is a clock reading, not part of the mesh
        r["line_merge"].pop("seconds")
    assert job == plain
    assert isinstance(plain["metrics"]["broken_rules"], list)
    assert not runjob._running and not runjob._cancelled


def test_cancel_stops_a_working_run():
    floor = json.loads((FIX / "floor_p02.json").read_text())
    got = {}
    t = threading.Thread(target=lambda: got.update(client.post("/mesh", json={"floor": floor, "auto_tune": True, "job_id": "j2"}).json()))
    t.start()
    end = time.time() + 20
    while "j2" not in runjob._running and time.time() < end:
        time.sleep(0.05)
    proc = runjob._running["j2"]
    time.sleep(3)                                    # let it start its own workers
    assert client.post("/cancel/j2").json() == {"cancelled": True}
    t.join(20)
    assert not t.is_alive() and got["status"] == "CANCELLED"
    assert proc.poll() is not None
    assert not runjob._running and not runjob._cancelled


def test_a_cancel_that_comes_first_is_kept(rect_floor):
    assert client.post("/cancel/j3").json() == {"cancelled": False}
    assert client.post("/mesh", json={"floor": rect_floor, "job_id": "j3"}).json()["status"] == "CANCELLED"
