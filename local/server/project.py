"""project.py - a project is a folder of files the user picks.

    project.json                 name, settings, the current column / opening list, the id counters
    floors/floor_0001.json       one parsed level (never rewritten)
    lists/columns_1.json         P3D column lists;  lists/openings_1.json  ETABS text model openings (never rewritten)
    runs/floor_0001/run_0001.json  one mesh run or edited version (never rewritten; ids are never reused)

Every write is a temp file renamed over the target, so a stopped program leaves no half file.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from datetime import datetime, timezone

TOOL = "floor-mesh-tool"
FORMAT = 1


class Refused(ValueError):
    """A request the tool cannot do; the message is shown to the user as it is."""

    def __init__(self, message, status=400, extra=None):
        super().__init__(message)
        self.status, self.extra = status, extra or {}


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def read(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write(path, value):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp{os.getpid()}"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(value, f, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    for k in range(20):                    # Windows: a reader (virus scanner, sync) can hold the target for a moment
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if k == 19:
                raise
            time.sleep(0.1)


# ---- the recovery folder's change counter (projectfile.py): every write of the store counts --------------------
_count = threading.Lock()


def recovery_info(folder: str) -> dict | None:
    try:
        return read(os.path.join(folder, "recovery.json"))
    except (OSError, ValueError):
        return None


def set_recovery(folder: str, value: dict):
    with _count:
        write(os.path.join(folder, "recovery.json"), value)


def touch(folder: str):
    with _count:
        q = recovery_info(folder)
        if q is not None:
            write(os.path.join(folder, "recovery.json"), {**q, "changes": q["changes"] + 1})


def four_nodes(run: dict):
    """Every element the engine makes has 4 nodes: no run is stored otherwise. A mesh the user draws (ringed) may hold any ring of 3 or more."""
    if run.get("ringed"):
        for e in run.get("elements") or []:
            if len(set(e["nodes"])) < 3:
                raise Refused(f"element {e.get('local_uid')} has under 3 nodes; the mesh was not stored", 500)
        return
    for mesh in (run, *run.get("steps", [])):
        for e in mesh.get("elements") or []:
            if len(e["nodes"]) != 4 or len(set(e["nodes"])) != 4:
                raise Refused(f"element {e.get('local_uid')} does not have 4 nodes; the mesh was not stored", 500)


class Project:
    def __init__(self, folder: str):
        self.folder = os.path.abspath(folder)
        self.file = os.path.join(self.folder, "project.json")

    # ---- the folder ----------------------------------------------------------------------------------------------
    @classmethod
    def create(cls, folder: str, name: str | None = None) -> "Project":
        if not folder:
            raise Refused("pick a folder for the project")
        p = cls(folder)
        if os.path.exists(p.file):
            raise Refused("that folder already holds a project: open it instead", 409)
        for sub in ("floors", "runs", "lists"):
            d = os.path.join(p.folder, sub)
            if os.path.isdir(d) and os.listdir(d):
                raise Refused(f"that folder already has files in {sub}\\ and no project.json: pick another folder", 409)
        os.makedirs(p.folder, exist_ok=True)
        p.save({"tool": TOOL, "format": FORMAT, "name": name or os.path.basename(p.folder.rstrip("\\/")), "created_at": now(),
                "settings": {}, "next": {"floor": 1, "run": 1, "columns": 1, "openings": 1}, "current": {"columns": None, "openings": None}})
        return p

    @classmethod
    def open(cls, folder: str) -> "Project":
        if not folder:
            raise Refused("no project is open")
        p = cls(folder[: -len("project.json")] if folder.endswith("project.json") else folder)
        if not os.path.isfile(p.file):
            raise Refused(f"there is no project.json in {p.folder}", 404)
        if p.meta().get("tool") != TOOL:
            raise Refused("that project.json is not a Floor Mesh Tool project")
        return p

    def meta(self) -> dict:
        return read(self.file)

    def save(self, meta: dict):
        if os.path.isfile(self.file) and read(self.file) == meta:
            return
        write(self.file, meta)
        touch(self.folder)

    def take_id(self, kind: str) -> int:
        m = self.meta()
        n = m["next"][kind]
        m["next"][kind] = n + 1
        self.save(m)
        return n

    # ---- levels ---------------------------------------------------------------------------------------------------
    def _floor_file(self, floor_id: int) -> str:
        return os.path.join(self.folder, "floors", f"floor_{int(floor_id):04d}.json")

    def floor_ids(self) -> list[int]:
        d = os.path.join(self.folder, "floors")
        if not os.path.isdir(d):
            return []
        return sorted(int(m[1]) for f in os.listdir(d) if (m := re.fullmatch(r"floor_(\d+)\.json", f)))

    def floor(self, floor_id) -> dict:
        path = self._floor_file(floor_id)
        if not os.path.isfile(path):
            raise Refused("level not found", 404)
        return read(path)

    def add_floor(self, floor: dict) -> int:
        fid = self.take_id("floor")
        write(self._floor_file(fid), floor)
        touch(self.folder)
        return fid

    def delete_floor(self, floor_id):
        self.floor(floor_id)
        for rid in self.run_ids(floor_id):
            os.remove(self._run_file(floor_id, rid))
        os.remove(self._floor_file(floor_id))
        touch(self.folder)

    # ---- lists ----------------------------------------------------------------------------------------------------
    def list_of(self, kind: str, list_id=None):
        """The list `list_id` of kind columns|openings, or the current one; None when there is none."""
        if list_id is None:
            list_id = self.meta()["current"].get(kind)
        if list_id is None:
            return None
        path = os.path.join(self.folder, "lists", f"{kind}_{int(list_id)}.json")
        return read(path) if os.path.isfile(path) else None

    def add_list(self, kind: str, source_filename: str, sha: str, stories: dict) -> dict:
        """A file loaded before is the current list again; its old id stays, so old runs keep it."""
        d = os.path.join(self.folder, "lists")
        found = None
        if os.path.isdir(d):
            for f in os.listdir(d):
                if f.startswith(kind + "_") and f.endswith(".json"):
                    q = read(os.path.join(d, f))
                    if q["source_sha256"] == sha and q["stories"] == stories:
                        found = q
        lst = found or {"id": self.take_id(kind), "source_sha256": sha, "stories": stories}
        lst.update(source_filename=source_filename, uploaded_at=now())
        write(os.path.join(d, f"{kind}_{lst['id']}.json"), lst)
        touch(self.folder)
        m = self.meta()
        m["current"][kind] = lst["id"]
        self.save(m)
        return lst

    # ---- runs -----------------------------------------------------------------------------------------------------
    def _run_file(self, floor_id, run_id) -> str:
        return os.path.join(self.folder, "runs", f"floor_{int(floor_id):04d}", f"run_{int(run_id):04d}.json")

    def run_ids(self, floor_id) -> list[int]:
        d = os.path.dirname(self._run_file(floor_id, 0))
        if not os.path.isdir(d):
            return []
        return sorted(int(m[1]) for f in os.listdir(d) if (m := re.fullmatch(r"run_(\d+)\.json", f)))

    def floor_of_run(self, run_id) -> int:
        for fid in self.floor_ids():
            if os.path.isfile(self._run_file(fid, run_id)):
                return fid
        raise Refused("mesh run not found", 404)

    def run(self, run_id, floor_id=None) -> dict:
        floor_id = floor_id or self.floor_of_run(run_id)
        path = self._run_file(floor_id, run_id)
        if not os.path.isfile(path):
            raise Refused("mesh run not found", 404)
        return read(path)

    def add_run(self, floor_id: int, run: dict) -> int:
        four_nodes(run)
        rid = self.take_id("run")
        path = self._run_file(floor_id, rid)
        if os.path.exists(path):
            raise Refused(f"run file {path} is already there; nothing was written over", 500)
        write(path, {**run, "id": rid, "floor_id": floor_id, "created_at": now()})
        touch(self.folder)
        return rid

    def save_edit(self, run: dict):
        """An edited mesh keeps its own steps in its own file. No other kind of run is ever written again."""
        path = self._run_file(run["floor_id"], run["id"])
        if run.get("kind") != "EDIT" or read(path).get("kind") != "EDIT":
            raise Refused("only an edited mesh may be saved again", 500)
        four_nodes(run)
        write(path, run)
        touch(self.folder)

    def delete_run(self, run_id):
        os.remove(self._run_file(self.floor_of_run(run_id), run_id))
        touch(self.folder)
