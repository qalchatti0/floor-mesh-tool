# Floor Mesh Tool, local

The floor mesh tool on one computer: no login, no database server, no Node. A project is one file, `{Project}_FloorMesh.json`.
It meshes with `../mesh-service/app`, imported as it is.

## Start (Windows)

1. Clone `qalchatti0/ToolKit` beside this repository as `_ToolKit` (or set `MT_KIT` to its folder).
2. Once, in this folder: `python -m venv .venv`, then `.venv\Scripts\python.exe -m pip install -r requirements.txt`
   (the .bat uses `.venv` when it is there).
3. Double-click `Floor Mesh Tool.bat`. The page opens on 127.0.0.1; close the window to stop.

The tests were run on Windows on 2026-12-27.

## The page

Title row: tool, project, the tabs Auto Mesh {Alt+A} and Drawing {Alt+D}, Saved / Not saved. Import and Export open as
tabs with an x. Command row: File, Edit, floor, then the commands of the tab, each with its key. One plan for both tabs.
Under it the command line: every message and question (Y / N / Esc). On the right the Panel {P}. No floating boxes.

## Use

New {F4} > Import {Ctrl+Shift+I}: the model export (.accdb), the P3D export for columns, the ETABS text (.$et) for
openings > pick a floor > Run Mesh {R}. Columns that look like recorders or dummies are asked about in the command
line before a run; none is removed without your answer. Every run is kept in the project.

Undo Auto Mesh goes back to the slab as it was before the run; the edits after it go with it, and Redo {Ctrl+Y} brings
them back.

## Export {Ctrl+Shift+E}

Check Before Export lists the folded elements and those with no area, the unfinished places, the rules the mesh breaks and
what the model file would get wrong (over an opening, off the slab, a column or wall end without a node, a newer upload of the
level ...). A click goes to the place; red rings mark them until the next edit or Esc. It never blocks an export.

- Excel Tables For ETABS: the five tables, a sheet "Check" with the same list, and a README sheet. Unfinished meshes are written too.
- ETABS Model File: `{Level}_run{n}.json` (csi-model/1) for the CSI bridge. **Not tried in ETABS.** A port of the web app's
  export (branch `build/etabs-model-export`); what that one refuses is a line of the check here. An element with no area is
  not written.

A drawn element is written with the nodes of mesh lines that stop on a wall on its sides, so its neighbours stay connected.
A mesh of the engine is written as the engine stores it, 4 corners each.

## ETABS tables

How `Floor Object Connectivity` takes other than 4 corners.

Proven, from what ETABS itself exported (108 Access exports with 1,063 floor objects of 5 to 71 corners, and one Excel export of
all tables):
- 4 corners a row. The next row repeats `Unique Name`, has `Order` 2, 3 ... and the next corners; `Story`, `FloorBay`,
  `Perimeter`, `Area` and `GUID` are blank there, and unused `UniquePt` cells too.
- The area assignment tables have one row per floor object, however many corners it has.
- The text model (.$et) holds floors with 3, 5, 6 and 9 points.

Assumed:
- ETABS imports these rows as it exports them. No import was tried.
- A triangle is one row with `UniquePt4` blank: no exported table with a triangle was found.
- `Order` 1 on a one-row floor is accepted (ETABS exports it blank).

## Project file

Save {Ctrl+S} writes the one project file and keeps the version before it in `_history\` beside it; nothing is written
when nothing changed. Save As {Ctrl+Shift+S} and Open {Ctrl+O} are file dialogs. While you work the tool keeps a copy
in `Projects\_recovery\` (or the folder `MT_DATA`); after a closed window or a crash it comes back to that copy.
A folder project of the earlier version (a folder with `project.json`) opens too: it is copied, the folder is never
written, and the first Save asks for the file.

## Drawing

The commands work in the page (`page/mesh.js`), at once, and are never refused for a mesh rule. Elements are rings of 3 or
more nodes; one that has not 4, a column with no corner on it and more than 4 elements at a node are "unfinished places"
and get an amber ring. Two thicknesses or two loads are never joined. No command moves a column or a wall.

The first edit makes a version of its own; a run is never written over. Every edit goes to the server behind the drawing,
numbered, 0.4 s after the last one (`drawn/` in the project), and the undo steps are in the project file. Python measures
the finished elements when things are quiet.

Keys: Select `V`, Align `A`, Delete Line `E`, Draw Line `L`, Move `M`, Split `X`, Merge `J`, Delete `D`, Even Out `O`, Copy To
Floors `C`, Unfinished `U`, Next `N`, Ortho `F8`. A number typed during Draw Line or Move is the length. Delete takes columns, walls,
slab parts or elements out of this floor, in this tool only. Even Out and Copy work on the server and show first; Enter does it.

Optimize (Panel, Auto Mesh): the ticked settings are tried one after another behind the page, on the columns and openings a mesh run
would use, without the drawn edits. A click on a row shows that mesh, Use This Mesh takes it.

Mesh Settings: the slab edge tolerance (default 12 in, typed units work) and "Lines may stop at a wall" (on). Slab Types: a tick
= meshed; under a type with several parts each part has a tick of its own (leaving one out is an edit of the floor: Ctrl+Z takes it
back). Slab left out is white and dashed; a mesh on the plan shades what its own run left out. Columns that stand only on left-out
slab are not used, not counted and not asked about; the run report names the columns and walls that went with the slab and the
columns beside it that the mesh did not reach.

The plan is filled by slab thickness (10 in and 12 in always the same colours) and hatched by area load, named in psf
("SDL 35 + LL 100 psf"); the load most of the project's slab area has is not hatched. Colour and hatch are the same on every floor.
Thickness and Loads in the plan head switch them; the Legend (Panel, both tabs) lists what the floor has and the marks of the plan.

A Dummy slab is not meshed and not drawn unless ticked in (Panel, Slab Types). Columns that stand only on such a slab are
left out too, and the run lists them in its warnings.

## Tests

    .venv\Scripts\python.exe -m pytest tests -n 6     # engine, server and browser runs
    node tests/mesh_test.js [run.json ...]  # 2,000 random edits on the mesh module
    python tests/speed.py                  # the speed limits, alone, in Chrome
    python tests/proof.py --jobs 4         # node for node against mesh-service on every floor in fixtures/

The .accdb reader test needs `tests/data/demo.accdb`, which is not committed (model files stay out).

## Files

`server/` parsers, export, project store and project file, local server. `page/` the page (`mesh.js` the mesh,
`draw.js` the drawing, `cmds.js` the commands, `doc.js` the level and its save). `tests/`. `requests/`, `FEEDBACK_LEDGER.md`.
