"""The one project file and the recovery folder (Plan L53, Block 0B part B)."""
import json
import os
import threading
import urllib.request

import pytest

import projectfile
import service
from project import Project, Refused, recovery_info
from test_edit_service import project_with_mesh


def content(p: Project) -> dict:
    """Everything a project holds, read back through project.py."""
    floors = {f: p.floor(f) for f in p.floor_ids()}
    return {"meta": p.meta(), "floors": floors, "runs": {f: {r: p.run(r, f) for r in p.run_ids(f)} for f in floors},
            "lists": {k: p.list_of(k) for k in ("columns", "openings")}}


def opened(tmp_path):
    """An old folder project opened in the tool: (old project, the recovery copy, run id, recovery root)."""
    old, fid, rid = project_with_mesh(tmp_path)
    old.add_list("columns", "c.accdb", "abc", {"L1": [[0.0, 0.0]]})
    root = str(tmp_path / "data")
    return old, projectfile.open_path(root, old.folder), rid, root


def tree(folder):
    out = {}
    for base, _, files in os.walk(folder):
        for f in files:
            with open(os.path.join(base, f), "rb") as h:
                out[os.path.relpath(os.path.join(base, f), folder)] = h.read()
    return out


def test_save_and_open_give_back_every_field(tmp_path):
    old, p, rid, root = opened(tmp_path)
    before_old = tree(old.folder)
    path = str(tmp_path / "out" / "Tower_FloorMesh.json")
    assert projectfile.info(p.folder) == {"file": None, "work": False, "dirty": True}
    service.set_settings(p, {"target_size": 321})
    assert projectfile.info(p.folder)["work"]
    assert projectfile.save(p, path)["written"]
    assert projectfile.info(p.folder) == {"file": path, "work": False, "dirty": False}
    q = projectfile.open_path(root, path)
    assert q.folder != p.folder and content(q) == content(p)
    assert q.run(rid) == p.run(rid) and q.meta()["next"] == p.meta()["next"]
    assert tree(old.folder) == before_old                                   # the old folder is never written
    assert [n for n in os.listdir(tmp_path / "out")] == ["Tower_FloorMesh.json"]


def test_history_copy_and_nothing_twice(tmp_path):
    _, p, _, _ = opened(tmp_path)
    path = tmp_path / "A_FloorMesh.json"
    projectfile.save(p, str(path))
    first = path.read_bytes()
    stamp = os.stat(path).st_mtime_ns
    assert not projectfile.save(p)["written"]                               # nothing changed
    assert os.stat(path).st_mtime_ns == stamp and not (tmp_path / "_history").exists()
    service.set_settings(p, {"target_size": 222})
    assert projectfile.save(p)["written"]
    kept = list((tmp_path / "_history").glob("A_FloorMesh_*.json"))
    assert len(kept) == 1 and kept[0].read_bytes() == first and path.read_bytes() != first
    service.set_settings(p, {"target_size": 222})                           # the same value again is no change
    assert not projectfile.info(p.folder)["work"]


def test_first_save_names_the_project(tmp_path):
    p = projectfile.new(str(tmp_path / "data"))
    assert p.meta()["name"] == "Untitled" and projectfile.info(p.folder)["dirty"]
    with pytest.raises(Refused):
        projectfile.save(p)
    projectfile.save(p, str(tmp_path / "Block C_FloorMesh.json"))
    assert p.meta()["name"] == "Block C"


def test_not_a_project_file(tmp_path):
    for name, text in (("a.json", "{}"), ("b.json", "nonsense"), ("c.json", json.dumps(
            {"tool": "floor-mesh-tool", "kind": "project-file", "files": {"project.json": {"tool": "floor-mesh-tool"}, "../x.json": {}}}))):
        (tmp_path / name).write_text(text)
        with pytest.raises(Refused):
            projectfile.open_path(str(tmp_path / "data"), str(tmp_path / name))
    assert not (tmp_path / "x.json").exists() and not (tmp_path / "data" / "x.json").exists()
    with pytest.raises(Refused) as e:
        projectfile.open_path(str(tmp_path / "data"), str(tmp_path))       # a folder without project.json
    assert e.value.status == 404


def test_a_large_project_saves(tmp_path):
    p = projectfile.new(str(tmp_path / "data"))
    for k in range(4):
        p.add_floor({"story_label": f"L{k}", "story_elev_z": 0, "pad": "x" * 10_000_000})
    path = tmp_path / "big.json"
    projectfile.save(p, str(path))
    assert path.stat().st_size > 40_000_000
    assert content(projectfile.open_path(str(tmp_path / "data"), str(path)))["floors"] == content(p)["floors"]


@pytest.fixture()
def server(tmp_path, monkeypatch):
    import mt_server
    monkeypatch.setattr(mt_server, "PROJECTS", str(tmp_path / "Projects"))
    monkeypatch.setenv("MT_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("WDT_NO_EXPLORER", "1")
    srv = mt_server.make_server(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}/api/"

    def call(route, **body):
        req = urllib.request.Request(url + route, json.dumps(body).encode(), {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    yield call, mt_server
    srv.shutdown()


def test_comes_back_after_a_crash(server, tmp_path):
    """Unsaved work survives: the next start shows the recovery copy and says so."""
    call, mt_server = server
    first = call("state")
    assert not first["restored"]
    folder = first["last"]
    assert call("project/view", project=folder)["name"] == "Untitled"
    r = call("settings/set", project=folder, changes={"target_size": 123})
    assert r["_file"] == {"file": None, "work": True, "dirty": True}
    again = call("state")                                                   # as a new window after the old one was closed
    assert again["last"] == folder and again["restored"]
    saved = call("project/save", project=folder, path=str(tmp_path / "A_FloorMesh.json"))
    assert saved["name"] == "A" and saved["_file"]["dirty"] is False
    assert call("state")["restored"] is False


def test_new_and_open_keep_what_is_not_saved(server, tmp_path):
    call, _ = server
    folder = call("state")["last"]
    call("settings/set", project=folder, changes={"target_size": 123})
    call("project/new")
    assert recovery_info(folder) is not None                                # discarded work stays on disk
    clean = call("state")["last"]
    call("project/new")
    assert not os.path.exists(clean)                                        # nothing lost: removed


def test_the_folder_of_the_version_before_comes_back(server, tmp_path):
    call, mt_server = server
    old, _, _ = project_with_mesh(tmp_path)
    os.makedirs(mt_server.PROJECTS)
    with open(os.path.join(mt_server.PROJECTS, "last.json"), "w") as f:
        json.dump({"folder": old.folder}, f)
    s = call("state")
    assert s["last"] != old.folder and call("project/view", project=s["last"])["_file"]["file"] is None


def test_save_asks_in_the_command_line(tmp_path, monkeypatch):
    pw = pytest.importorskip("playwright.sync_api")
    import mt_server
    if not os.path.isdir(mt_server.KIT):
        pytest.skip("the shared kit (_ToolKit) is not beside the repository")
    from test_layout import Page, browser_of
    monkeypatch.setattr(mt_server, "PROJECTS", str(tmp_path / "Projects"))
    monkeypatch.setenv("MT_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("WDT_NO_EXPLORER", "1")
    old, _, _ = project_with_mesh(tmp_path)
    monkeypatch.setenv("WDT_PICK", old.folder)
    srv = mt_server.make_server(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    with pw.sync_playwright() as p:
        b = browser_of(p)
        s = Page(b, f"http://127.0.0.1:{srv.server_address[1]}/")
        page = s.page
        stat = lambda: page.inner_text("#mtStat")
        assert stat() == "Not saved"                                        # an old folder: the first Save asks for the file
        page.evaluate("setSetting({target_size: 111}).then(() => 1)")
        s.press("F4")
        s.said("Save first?")
        s.press("Escape")                                                   # stays
        assert page.evaluate("MT.project.name") != "Untitled"
        os.environ["WDT_PICK"] = str(tmp_path / "Kept_FloorMesh.json")
        s.press("F4")
        s.said("Save first?")
        s.press("y")                                                        # saves, then New
        page.wait_for_function("MT.project.name === 'Untitled'")
        assert (tmp_path / "Kept_FloorMesh.json").is_file()
        s.press("Control+o")                                                # nothing unsaved: no question
        page.wait_for_function("MT.file.file && MT.run")
        assert stat() == "Saved"
        page.evaluate("setSetting({target_size: 99}).then(() => 1)")
        page.wait_for_function("document.getElementById('mtStat').textContent === 'Not saved'")
        s.press("Control+s")
        page.wait_for_function("document.getElementById('mtStat').textContent === 'Saved'")
        assert len(list((tmp_path / "_history").glob("*.json"))) == 1
        page.reload()
        page.wait_for_selector("body[data-ready]")
        page.wait_for_function("MT.file.file && MT.run")
        assert page.evaluate("MT.project.name") == "p"                     # an old folder keeps its name
        assert stat() == "Saved" and s.errors == []
        b.close()
    srv.shutdown()
