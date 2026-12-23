"""
runjob.py - one mesh run in its own process, so it can be cancelled.

A run cannot be stopped from outside while it works inside the web server, and auto_tune starts worker processes of
its own. So a run that has a job id is built by a child process, and cancel() stops that process and its workers.
The engine is called exactly as in main.py; the answer is the same.

    run(job_id, floor, params, auto) -> the engine's result, or {"status": "CANCELLED"}
    cancel(job_id)                   -> True when a run was stopped
    python -m app.runjob             -> the child: pickle (floor, params, auto) on stdin, pickled result on stdout
"""
from __future__ import annotations

import os
import pickle
import signal
import subprocess
import sys
import threading

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
CANCELLED = {"status": "CANCELLED", "rejection_reason": "the run was cancelled"}

_lock = threading.Lock()
_running: dict[str, subprocess.Popen] = {}
_cancelled: set[str] = set()         # also holds a cancel that arrives before its run has started


def _stop_tree(proc: subprocess.Popen) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, check=False)
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)      # start_new_session made it the leader of its own group
        except ProcessLookupError:
            pass


def run(job_id: str, floor: dict, params: dict, auto: bool) -> dict:
    env = {"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", **os.environ}          # as in tune.py: memory, not speed
    env["PYTHONPATH"] = ROOT + os.pathsep + env.get("PYTHONPATH", "")
    with _lock:
        if job_id in _cancelled:
            _cancelled.discard(job_id)
            return dict(CANCELLED)
        if job_id in _running:
            return {"status": "FAILED", "rejection_reason": f"job {job_id} is already running"}
        proc = subprocess.Popen([sys.executable, "-m", "app.runjob"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, cwd=ROOT, env=env,
                                start_new_session=os.name != "nt")
        _running[job_id] = proc
    out = b""
    try:
        out, _ = proc.communicate(pickle.dumps((floor, params, auto), protocol=pickle.HIGHEST_PROTOCOL))
    except OSError:                                  # the pipe closed: the child was stopped before it read its input
        proc.wait()
    finally:
        with _lock:
            _running.pop(job_id, None)
            was_cancelled = job_id in _cancelled
            _cancelled.discard(job_id)
    if was_cancelled:
        return dict(CANCELLED)
    if proc.returncode != 0 or not out:
        return {"status": "FAILED", "rejection_reason": f"the mesh process stopped (exit code {proc.returncode}); see the Mesh service window"}
    return pickle.loads(out)


def cancel(job_id: str) -> bool:
    with _lock:
        _cancelled.add(job_id)
        proc = _running.get(job_id)
    if proc is None:
        return False
    _stop_tree(proc)
    return True


def main() -> None:
    real_out = sys.stdout.buffer
    sys.stdout = sys.stderr                          # anything the engine prints must not corrupt the result
    from .main import build
    floor, params, auto = pickle.loads(sys.stdin.buffer.read())
    real_out.write(pickle.dumps(build(floor, params, auto), protocol=pickle.HIGHEST_PROTOCOL))
    real_out.flush()


if __name__ == "__main__":
    main()
