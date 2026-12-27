"""drawn.py - what the page draws, kept as it is drawn: one history per level, step by step.

    drawn/floor_0001.json    {no, pos, ver, drawn, out, holes, steps, versions {key: run id}} and the drawn mesh shown
    drawn/floor_0001.log     the events since that file was written, one per line: nothing is lost when the program stops

The page numbers its events 1, 2, 3 ... (do, undo, redo). Only the next number is taken; anything else is answered with the number
the server has, and the page sends from there again. So a lost, late or double save changes nothing.

A drawn mesh is a version of its own, a run file of kind EDIT. It is written when things are quiet, or before somebody reads it
(settle). A run of the engine is never written over.
"""
from __future__ import annotations

import json
import os
import threading
import time

import rings
import service
from project import Refused, read, touch, write

QUIET = 1.5                   # s without an event: then the run file is written and the mesh is measured
EMPTY = {"col": [], "wall": [], "slab": []}
_open: dict[tuple, "Level"] = {}


class Level:
    """The history of one level, in memory, with its files."""

    def __init__(self, p, floor_id):
        self.p, self.fid = p, int(floor_id)
        d = os.path.join(p.folder, "drawn")
        self.file, self.log = os.path.join(d, f"floor_{self.fid:04d}.json"), os.path.join(d, f"floor_{self.fid:04d}.log")
        self.lock, self.timer, self.dirty, self.mesh = threading.RLock(), None, False, None
        self.changed = False          # the mesh is newer than its run file
        s = read(self.file) if os.path.isfile(self.file) else {}
        self.no, self.pos, self.ver, self.drawn = s.get("no", 0), s.get("pos", 0), s.get("ver"), s.get("drawn", False)
        self.out, self.holes = s.get("out") or dict(EMPTY), s.get("holes") or []
        self.steps, self.versions = s.get("steps") or [], s.get("versions") or {}
        if not s:                                # a level from before: its newest finished run is the mesh shown
            self.ver = next((r for r in reversed(p.run_ids(self.fid)) if p.run(r, self.fid)["status"] == "SUCCEEDED"), None)
        self._replay()

    def _replay(self):
        if not os.path.isfile(self.log):
            return
        with open(self.log, encoding="utf-8") as f:
            for line in f:
                try:
                    e = json.loads(line)
                except ValueError:               # the program stopped in the middle of this line: the page never got an answer for it
                    break
                if e["no"] == self.no + 1:
                    self._apply(e)
                    self.dirty = True

    # ---- the meshes ----
    def run_id(self, ver):
        return ver if ver is None or isinstance(ver, int) else self.versions.get(ver)

    def _mesh(self):
        """The drawn mesh shown, as rings."""
        if self.mesh is None and self.drawn:
            run = self.p.run(self.run_id(self.ver), self.fid)
            self.mesh = rings.make([(n["local_uid"], n["x"], n["y"]) for n in run["nodes"]],
                                   [{"id": e["local_uid"], "r": e.get("ring") or e["nodes"], "par": e.get("parent_uid"), "sec": e.get("section")} for e in run["elements"]],
                                   run.get("rim") or ())
        return self.mesh

    # ---- one event ----
    def _apply(self, e):
        op, s = e["op"], e.get("step")
        if op == "do":
            if s.get("fork"):
                self._write_run()                # a drawn mesh that is left stays as it is
                key = s["fork"]["to"]
                self.versions[key] = self._have(key) or self.p.add_run(self.fid, self._fork(s))
                self.mesh = rings.make(s["base"]["nodes"], s["base"]["faces"], s["base"].get("rim") or ())
                self.ver, self.drawn, self.changed = key, True, True
            for gone in self.steps[self.pos:]:   # undone work that a new edit ends: its version goes with it, as in any drawing program
                if gone.get("fork") and gone["fork"]["to"] in self.versions:
                    self.p.delete_run(self.versions.pop(gone["fork"]["to"]))
            self.steps = self.steps[:self.pos] + [{k: v for k, v in s.items() if k != "base"}]
            self.pos += 1
            self._go(self.steps[-1], 1)
        elif op == "undo" and self.pos > 0:
            self.pos -= 1
            self._go(self.steps[self.pos], 0)
        elif op == "redo" and self.pos < len(self.steps):
            self.pos += 1
            self._go(self.steps[self.pos - 1], 1)
        else:
            raise Refused(f"there is nothing to {op}", 409)
        self.no = e["no"]

    def _go(self, s, k):
        if "run" in s:                           # another mesh on the plan
            self._write_run()
            self.ver, self.drawn, self.mesh = s["run"][k], s["drawn"][k], None
            self.out = s["out"][k] if "out" in s else self.out
            return
        d = s["d"]
        fork = s.get("fork")
        if fork and k == 1 and self.ver != fork["to"]:          # redo of the first edit
            self.ver, self.drawn, self.mesh = fork["to"], True, None
        if (d.get("n") or d.get("f")) and self._mesh() is None:
            raise Refused("this level shows no drawn mesh to change", 409)
        if self.mesh is not None:
            rings.put(self.mesh, d, k)
            self.changed = True
        self.out, self.holes = (d["s"]["out"][k] if "out" in d["s"] else self.out), (d["s"]["holes"][k] if "holes" in d["s"] else self.holes)
        if fork and k == 0:
            self._write_run()                    # the version stays for Redo, as its first mesh
            self.ver, self.drawn, self.mesh = fork["from"], False, None

    def _have(self, key):
        """After a stop: the version this event made is already there."""
        return next((r for r in self.p.run_ids(self.fid) if self.p.run(r, self.fid).get("ver") == key), None)

    def _fork(self, s):
        src = self.run_id(s["fork"]["from"])
        run = self.p.run(src, self.fid)
        new = {k: v for k, v in run.items() if k not in ("id", "floor_id", "created_at", "steps", "at", "edits", "tuning", "rim", "unfinished")}
        return {**new, "kind": "EDIT", "ringed": True, "source_run_id": src, "ver": s["fork"]["to"]}

    # ---- the run file of the drawn mesh ----
    def _write_run(self):
        if not self.drawn or self.mesh is None or not self.changed:
            return
        rid = self.run_id(self.ver)
        run, m, measured = self.p.run(rid, self.fid), self.mesh, self._measure()
        floor = self.p.floor(self.fid)
        thick = {x["section"]: x["thickness_in"] for x in floor.get("slab_props", [])}
        orig = {n["local_uid"] for n in run["nodes"] if n.get("is_original")}
        cores = rings.cores(m, floor_out(floor, self.out))
        run["nodes"] = [{"local_uid": u, "x": p[0], "y": p[1], "is_original": u in orig} for u, p in sorted(m["xy"].items())]
        run["elements"] = [{"local_uid": k, "nodes": cores[k], **({"ring": f["r"]} if cores[k] != f["r"] else {}), "area": rings.area([m["xy"][u] for u in f["r"]]),
                            "section": f["sec"], "thickness_in": thick.get(f["sec"]), "parent_uid": f["par"]} for k, f in sorted(m["faces"].items())]
        run["rim"], run["edits"] = m["rim"], [{"op": s["what"], "summary": s["what"]} for s in self.steps[:self.pos] if s.get("ver") == self.ver and (s["d"]["n"] or s["d"]["f"])]
        measured = measured or {"metrics": None, "warnings": [], "unfinished": []}
        run.update(metrics=measured["metrics"], validation_warnings=measured["warnings"], unfinished=measured["unfinished"])
        self.p.save_edit(run)
        self.changed = False

    def settle(self):
        """Everything on disk, the drawn mesh measured. Before anybody reads the level or the project file is packed."""
        with self.lock:
            if self.timer:
                self.timer.cancel()
                self.timer = None
            if not self.dirty:
                return
            self._write_run()
            write(self.file, {"no": self.no, "pos": self.pos, "ver": self.ver, "drawn": self.drawn, "out": self.out, "holes": self.holes,
                              "steps": self.steps, "versions": self.versions})
            if os.path.isfile(self.log):
                os.remove(self.log)
            self.dirty = False

    def _measure(self):
        run = self.p.run(self.run_id(self.ver), self.fid)
        try:
            return rings.measure(self.mesh, self.measured_floor(run), run.get("params"), self.out["col"])
        except Exception as e:                   # the measure never stands in the way of a drawing
            print(f"level {self.fid}: the drawn mesh could not be measured: {type(e).__name__}: {e}", flush=True)
            return None

    def measured_floor(self, run):
        """The level as this mesh is meant to cover it: without what was deleted, and open where elements were deleted."""
        floor = floor_out(service.floor_of_run(self.p, self.fid, run), self.out)
        m = self.mesh or {"xy": {}, "faces": {}}
        faces = [[m["xy"][u] for u in f["r"]] for f in m["faces"].values()]
        holes = [h for h in self.holes if not any(rings.inside([sum(q[0] for q in h["ring"]) / len(h["ring"]), sum(q[1] for q in h["ring"]) / len(h["ring"])], r) for r in faces)]
        return service.with_cut_openings(floor, floor.get("openings") or [], {"holes": [h["ring"] for h in holes]}) if holes else floor

    def take(self, events):
        with self.lock:
            lines = []
            for e in events:
                if e.get("no") != self.no + 1:
                    continue
                self._apply(e)
                lines.append(json.dumps(e, separators=(",", ":"), allow_nan=False))
            if lines:
                self.dirty = True
                touch(self.p.folder)             # work that is not in the project file yet
                os.makedirs(os.path.dirname(self.log), exist_ok=True)
                with open(self.log, "a", encoding="utf-8", newline="\n") as f:
                    f.write("\n".join(lines) + "\n")
                if self.timer:
                    self.timer.cancel()
                self.timer = threading.Timer(QUIET, self._later)
                self.timer.daemon = True
                self.timer.start()
            return {"have": self.no, "versions": self.versions}

    def put_copy(self, what, run, mesh, gone=None):
        """A mesh copied from another level: a version of its own and one step, so one Undo on this level takes it back."""
        with self.lock:
            self.settle()
            key = f"v{self.no + 1}"
            rid = self.versions[key] = self.p.add_run(self.fid, {**run, "kind": "EDIT", "ringed": True, "ver": key, "metrics": None, "validation_warnings": [], "nodes": [], "elements": []})
            step = {"what": what, "run": [self.ver, key], "drawn": [self.drawn, True]}
            if gone and (gone["col"] or gone["wall"]):
                step["out"] = [self.out, {**self.out, **{k: sorted({*self.out[k], *gone[k]}) for k in ("col", "wall")}}]
            self._apply({"no": self.no + 1, "op": "do", "step": step})
            self.mesh, self.changed, self.dirty = mesh, True, True
            self.settle()
            return rid

    def _later(self):
        try:
            self.settle()
        except Exception as e:                   # the log still holds every event
            print(f"level {self.fid}: the drawn mesh was not written yet: {type(e).__name__}: {e}", flush=True)

    def drop(self, run_id):
        """This run is deleted: the undo steps end where they would need it. True = steps were taken out."""
        with self.lock:
            self.settle()
            if self.run_id(self.ver) == run_id:
                raise Refused(f"mesh #{run_id} is the one on the plan: show another one first", 409)
            use = [i for i, s in enumerate(self.steps) if run_id in {self.run_id(k) for k in [*(s.get("run") or []), *(s.get("fork") or {}).values()]}]
            if not use:
                return False
            end = min([i for i in use if i >= self.pos], default=len(self.steps))
            start = max([i for i in use if i < self.pos], default=-1) + 1
            self.steps, self.pos = self.steps[start:end], self.pos - start
            self.versions = {k: v for k, v in self.versions.items() if v != run_id}
            self.dirty = True
            self.settle()
            return True

    def view(self):
        """What the page needs to go on: the state, the steps, the number."""
        with self.lock:
            return {"no": self.no, "pos": self.pos, "ver": self.ver, "drawn": self.drawn, "out": self.out, "holes": self.holes, "steps": self.steps,
                    "versions": self.versions, "run_id": self.run_id(self.ver)}


# ---- for the server ---------------------------------------------------------------------------------------------------
def level(p, floor_id) -> Level:
    k = (os.path.normcase(p.folder), int(floor_id))
    with service.lock:
        if k not in _open:
            p.floor(floor_id)
            _open[k] = Level(p, floor_id)
        return _open[k]


def settle_all(p):
    for k, lv in list(_open.items()):
        if k[0] == os.path.normcase(p.folder):
            lv.settle()


def forget(folder):
    """The project is closed or its files were changed from outside: read them again next time."""
    for k in [k for k in _open if k[0] == os.path.normcase(os.path.abspath(folder))]:
        lv = _open.pop(k)
        if lv.timer:
            lv.timer.cancel()


floor_out = service.without
