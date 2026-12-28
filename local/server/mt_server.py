"""mt_server.py - the Floor Mesh Tool local server. Binds 127.0.0.1 only; no login, no database.

    python local/server/mt_server.py [project file or folder] [--port 8871] [--no-browser]

GET /            the page, assembled from local/page and the shared kit (../_ToolKit, read in place)
POST /api/...    JSON. Kit routes (/api/pick, /api/open) come from the kit's tk_server.py.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
LOCAL = os.path.dirname(HERE)
PAGE = os.path.join(LOCAL, "page")
PROJECTS = os.path.join(LOCAL, "Projects")
KIT = os.environ.get("MT_KIT") or os.path.abspath(os.path.join(LOCAL, "..", "..", "_ToolKit"))
sys.path.insert(0, HERE)

import draw_service                             # noqa: E402
import drawn
import optimize
import projectfile
import service                                  # noqa: E402
from project import Project, Refused, read          # noqa: E402

try:
    sys.path.append(KIT)
    import tk_server                            # noqa: E402
except ImportError:
    tk_server = None

INCLUDE = re.compile(r"<!--#(include|kit) ([^>]+?)-->")


def page() -> str:
    """shell.html with its includes; the kit is read in place, never copied."""
    def part(m):
        base = PAGE if m[1] == "include" else KIT
        with open(os.path.join(base, *m[2].strip().split("/")), encoding="utf-8") as f:
            return f.read()
    with open(os.path.join(PAGE, "shell.html"), encoding="utf-8") as f:
        return INCLUDE.sub(part, f.read())


def data_root() -> str:
    """Where the recovery folders are."""
    return os.environ.get("MT_DATA") or os.path.join(PROJECTS, "_recovery")


def state(body) -> dict:
    """The project to show: the recovery copy of the last one (with its unsaved work), else a new one.
    A project named on the command line is opened once."""
    root, note = data_root(), None
    start, state.start = state.start, None
    with service.lock:
        folder = projectfile.current(root)
        if start:
            have = folder and projectfile.info(folder)
            if not (have and have["work"] and have["file"] and os.path.normcase(have["file"]) == os.path.normcase(start)):
                try:
                    p = projectfile.open_path(root, start)
                    projectfile.switch(root, p)
                    folder = p.folder
                except Refused as e:
                    note = str(e)
        if not folder:
            p = None
            try:                                                    # the folder project of the version before
                p = projectfile.open_path(root, read(os.path.join(PROJECTS, "last.json"))["folder"])
            except (OSError, ValueError, KeyError, TypeError):
                pass
            p = p or projectfile.new(root)
            projectfile.switch(root, p)
            folder = p.folder
        have = projectfile.info(folder)
    return {"last": folder, "note": note, "restored": have["work"], "projects_dir": PROJECTS, "defaults": service.DEFAULTS, "job": _job_of_active(), "tries": _tries()}


state.start = None


def _job_of_active():
    j = service.active_job()
    return j and j.get("kind") != "TRIES" and service.job_view(j) or None


def _tries():
    j = service.active_job()
    return optimize.view(j["id"]) if j and j.get("kind") == "TRIES" else None


def _p(body) -> Project:
    return Project.open(body.get("project"))


def _take(make) -> dict:
    """New / Open: refused while a level is meshed, so the job never loses its folder."""
    now = projectfile.current(data_root())
    if now:                                      # what was drawn last is on disk before the project is left
        drawn.settle_all(Project(now))
        drawn.forget(now)
    if service.active_job():
        raise Refused("a level is still being meshed: wait for it or cancel it first", 409)
    with service.lock:
        p = make()
        projectfile.switch(data_root(), p)
        return service.project_view(p)


def _save(body) -> dict:
    with service.lock:
        p = _p(body)
        drawn.settle_all(p)
        done = projectfile.save(p, body.get("path"))
        return {**done, "name": p.meta()["name"]}


ROUTES = {
    "state": state,
    "project/new": lambda b: _take(lambda: projectfile.new(data_root())),
    "project/open": lambda b: _take(lambda: projectfile.open_path(data_root(), b.get("path") or b.get("folder"))),
    "project/save": _save,
    "project/view": lambda b: service.project_view(_p(b)),
    "project/rename": lambda b: service.rename(_p(b), b.get("name")) or service.project_view(_p(b)),
    "load/model": lambda b: service.load_model(_p(b), b.get("path")),
    "load/openings": lambda b: service.load_openings(_p(b), b.get("path")),
    "load/columns": lambda b: service.load_columns(_p(b), b.get("path")),
    "floor/delete": lambda b: service.delete_floor(_p(b), b["floor_id"]) or {"ok": True},
    "settings/set": lambda b: {"settings": service.set_settings(_p(b), b.get("changes") or {})},
    "columns/check": lambda b: service.check_columns(_p(b), b["floor_id"], b.get("source")),
    **{k: (lambda b, f=f: f(_p(b), b)) for k, f in draw_service.ROUTES.items()},
    "run/job": lambda b: {"job": service.job(b["id"])},
    "run/cancel": lambda b: {"job": service.cancel_job(b["id"])},
    "run/compare": lambda b: service.compare(_p(b), b["a"], b["b"]),
    "copy/check": lambda b: service.layout_check(_p(b), b["floor_id"], b.get("source_floor_id"), b.get("source_run_id")),
    "copy/run": lambda b: {"run": service.copy_from(_p(b), b["floor_id"], b["source_run_id"])},
    "export": lambda b: service.export_xlsx(_p(b), b["run_id"], b.get("path")),
    "export/model": lambda b: service.export_model(_p(b), b["run_id"], b.get("path")),
}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "FloorMeshTool"

    def log_message(self, fmt, *args):
        pass

    def _send(self, status, data: bytes, kind="application/json; charset=utf-8"):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def _json(self, status, value):
        self._send(status, json.dumps(value, allow_nan=False).encode("utf-8"))

    def _local(self) -> bool:
        """Only this tool's own page may talk to the server: it reads and writes files of this PC."""
        port = self.server.server_address[1]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        origin = self.headers.get("Origin")
        return self.headers.get("Host") in hosts and (origin is None or origin in {"http://" + h for h in hosts})

    def do_GET(self):
        if not self._local():
            return self._json(403, {"error": "refused"})
        if self.path.split("?")[0].split("#")[0] not in ("/", "/index.html"):
            return self._json(404, {"error": "not found"})
        try:
            self._send(200, page().encode("utf-8"), "text/html; charset=utf-8")
        except OSError as e:
            self._send(500, f"The page cannot be built: {e}. The shared kit must sit beside the repository as the folder _ToolKit.".encode(),
                       "text/plain; charset=utf-8")

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if 0 <= n <= 20_000_000 else b""
        if not self._local() or not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self._json(403, {"error": "refused"})
        try:
            body = json.loads(raw or b"{}")
            if os.environ.get("WDT_NO_EXPLORER") and self.path == "/api/pick":     # tests: never a real Windows dialog
                return self._json(200, {"path": os.environ.get("WDT_PICK", "")})
            if os.environ.get("WDT_NO_EXPLORER") and self.path == "/api/open":
                return self._json(200, {"ok": True, "made": ""})
            if tk_server and self.path in ("/api/pick", "/api/open"):
                return self._json(200, tk_server.kit_api(self.path, body, PROJECTS))
            route = ROUTES.get(self.path[len("/api/"):]) if self.path.startswith("/api/") else None
            if not route:
                return self._json(404, {"error": "not found"})
            done = route(body)
            folder = done.get("folder") or body.get("project") if isinstance(done, dict) else None
            if folder and projectfile.info(folder):                # the saved / not saved dot
                done["_file"] = projectfile.info(folder)
            self._json(200, done)
        except Refused as e:
            self._json(e.status, {"error": str(e), **e.extra})
        except KeyError as e:
            self._json(400, {"error": f"the request has no {e}"})
        except Exception as e:                       # shown on the page; the trace goes to this window
            traceback.print_exc()
            self._json(500, {"error": f"{type(e).__name__}: {e}"})


def make_server(port: int) -> ThreadingHTTPServer:
    class Server(ThreadingHTTPServer):
        daemon_threads = True
        allow_reuse_address = os.name != "nt"        # on Windows it would let two servers share one port
    return Server(("127.0.0.1", port), Handler)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("project", nargs="?")
    ap.add_argument("--port", type=int, default=8871)
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    if not os.path.isdir(KIT):
        print(f"The shared kit is missing: {KIT}\nClone it beside the repository as the folder _ToolKit.")
        return 1
    state.start = os.path.abspath(a.project) if a.project else None
    os.makedirs(PROJECTS, exist_ok=True)
    for port in range(a.port, a.port + 40):
        try:
            server = make_server(port)
            break
        except OSError:
            continue
    else:
        print(f"no free port from {a.port}")
        return 1
    url = f"http://127.0.0.1:{port}/"
    print(f"Floor Mesh Tool: {url}\nClose this window to stop the tool.", flush=True)
    if not a.no_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
