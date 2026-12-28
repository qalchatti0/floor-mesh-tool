"""projectfile.py - the ONE project file and the recovery folder the tool works in.

    <root>/<id>/              the working store: the folder layout of project.py
    <root>/<id>/recovery.json {"file": the project file or null, "changes": n, "saved": n at the last save}
    <root>/last.json          {"id": the recovery folder open now}
    {Project}_FloorMesh.json  everything the folder holds; _history/ beside it keeps the versions written over

root = env MT_DATA, else local/Projects/_recovery. Callers of save() hold service.lock.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import time
import uuid

from project import FORMAT, TOOL, Project, Refused, now, read, recovery_info, set_recovery, write

KEY = re.compile(r"project\.json|floors/floor_\d+\.json|lists/(columns|openings)_\d+\.json|runs/floor_\d+/run_\d+\.json|drawn/floor_\d+\.json")
FILE_FORMAT = 2


def _keys(folder: str) -> list[str]:
    out = []
    for base, _, files in os.walk(folder):
        for f in files:
            key = os.path.relpath(os.path.join(base, f), folder).replace(os.sep, "/")
            if KEY.fullmatch(key):
                out.append(key)
    return sorted(out, key=lambda k: (k != "project.json", k))


def _new_folder(root: str) -> str:
    return os.path.join(root, time.strftime("%Y%m%d_%H%M%S_") + uuid.uuid4().hex[:6])


def info(folder: str) -> dict | None:
    """For the dot: dirty = not saved to a file; work = changes that would be lost if the project were left."""
    q = recovery_info(folder)
    if q is None:
        return None
    work = q["changes"] != q["saved"]
    return {"file": q["file"], "work": work, "dirty": work or not q["file"]}


def _start(folder: str, file: str | None) -> Project:
    set_recovery(folder, {"file": file, "changes": 0, "saved": 0})
    return Project(folder)


def new(root: str) -> Project:
    p = Project.create(_new_folder(root), "Untitled")
    return _start(p.folder, None)


def open_path(root: str, path: str) -> Project:
    """A project file is unpacked into a new recovery folder; an old folder project is copied there and never written."""
    if not path:
        raise Refused("no project picked")
    path = os.path.abspath(path)
    if os.path.isdir(path) or os.path.basename(path) == "project.json":
        old = Project.open(path)
        folder = _new_folder(root)
        for key in _keys(old.folder):
            to = os.path.join(folder, *key.split("/"))
            os.makedirs(os.path.dirname(to), exist_ok=True)
            shutil.copyfile(os.path.join(old.folder, *key.split("/")), to)
        return _start(folder, None)
    if not os.path.isfile(path):
        raise Refused(f"there is no project.json and no project file at {path}", 404)
    try:
        doc = read(path)
        files = doc["files"]
        good = doc["tool"] == TOOL and doc["kind"] == "project-file" and files["project.json"]["tool"] == TOOL and all(KEY.fullmatch(k) for k in files)
    except (ValueError, KeyError, TypeError, AttributeError):
        good = False
    if not good:
        raise Refused(f"{os.path.basename(path)} is not a Floor Mesh Tool project file")
    folder = _new_folder(root)
    for key, value in files.items():
        write(os.path.join(folder, *key.split("/")), value)
    return _start(folder, path)


def pack(folder: str) -> bytes:
    """The files of the folder, their text as it is, in one JSON."""
    parts = []
    for key in _keys(folder):
        with open(os.path.join(folder, *key.split("/")), encoding="utf-8") as f:
            parts.append(json.dumps(key) + ":" + f.read())
    head = json.dumps({"tool": TOOL, "format": FILE_FORMAT, "kind": "project-file"}, separators=(",", ":"))
    return (head[:-1] + ',"files":{' + ",".join(parts) + "}}").encode("utf-8")


def _atomic(path: str, data: bytes):
    tmp = f"{path}.tmp{os.getpid()}"
    with open(tmp, "wb") as f:
        f.write(data)
    for k in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if k == 19:
                raise
            time.sleep(0.1)


def save(p: Project, path: str | None = None) -> dict:
    """Write the project file. Nothing is written when it already holds exactly this; else the version before goes to _history."""
    q = recovery_info(p.folder)
    if q is None:
        raise Refused("this project is not open in the tool")
    path = path or q["file"]
    if not path:
        raise Refused("pick the project file first (Save As)")
    if not os.path.isabs(path) or not path.lower().endswith(".json") or os.path.basename(path).lower() == "project.json":
        raise Refused("the project file needs a full path ending in .json")
    meta = p.meta()
    if not q["file"] and meta["name"] == "Untitled":           # the first Save names the project after its file
        meta["name"] = re.sub(r"_FloorMesh$", "", os.path.splitext(os.path.basename(path))[0]) or "Untitled"
        p.save(meta)
    changes = recovery_info(p.folder)["changes"]
    data = pack(p.folder)
    old = None
    if os.path.isfile(path):
        with open(path, "rb") as f:
            old = f.read()
    written = old != data
    if written:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if old is not None:
            d = os.path.join(os.path.dirname(path), "_history")
            os.makedirs(d, exist_ok=True)
            stem = os.path.splitext(os.path.basename(path))[0] + "_" + time.strftime("%Y%m%d_%H%M%S")
            to, n = os.path.join(d, stem + ".json"), 1
            while os.path.exists(to):
                n += 1
                to = os.path.join(d, f"{stem}_{n}.json")
            shutil.copyfile(path, to)
        _atomic(path, data)
    set_recovery(p.folder, {**recovery_info(p.folder), "file": os.path.abspath(path), "saved": changes, "saved_at": now()})
    return {"file": os.path.abspath(path), "written": written}


# ---- which recovery folder is open --------------------------------------------------------------------------------
def current(root: str) -> str | None:
    try:
        folder = os.path.join(root, os.path.basename(read(os.path.join(root, "last.json"))["id"]))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return folder if os.path.isfile(os.path.join(folder, "project.json")) and recovery_info(folder) else None


def switch(root: str, p: Project):
    """p is the open project now. The one before is removed when nothing in it would be lost; else it stays on disk."""
    before = current(root)
    write(os.path.join(root, "last.json"), {"id": os.path.basename(p.folder)})
    if before and os.path.abspath(before) != p.folder and not info(before)["work"]:
        shutil.rmtree(before, ignore_errors=True)
