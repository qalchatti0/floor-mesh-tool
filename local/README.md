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
line before a run; none is removed without your answer. Every run is kept in the project. Export {Ctrl+Shift+E}
writes the Excel tables.

Undo Auto Mesh is not built yet.

## Project file

Save {Ctrl+S} writes the one project file and keeps the version before it in `_history\` beside it; nothing is written
when nothing changed. Save As {Ctrl+Shift+S} and Open {Ctrl+O} are file dialogs. While you work the tool keeps a copy
in `Projects\_recovery\` (or the folder `MT_DATA`); after a closed window or a crash it comes back to that copy.
A folder project of the earlier version (a folder with `project.json`) opens too: it is copied, the folder is never
written, and the first Save asks for the file.

## Mesh edits

Align {A}, Split {X}, Merge {J}, Undo {Ctrl+Z}, Redo {Ctrl+Y}, on a finished mesh, on the Drawing tab. The prompt is in
the command line, the options in the Panel. The first edit makes a new version of the run; a new run never writes over it. An edit is refused, and nothing
moves, when the engine's own measure finds something broken that was not before.

Every element has 4 nodes, always. A row of nodes that would break a rule is left where it is and named; the other rows
move. A Dummy slab is not meshed and not drawn unless ticked in (Panel, Slab Types).
Columns that stand only on such a slab are left out too, and the run lists them in its warnings.

Two limits of 4-node elements:

- a split can stop in the next element only where that element has a side on the slab edge or an opening;
- joining only the picked elements works only where the elements behind them need no re-shaping, or can be re-shaped
  without bending a line over 45 deg. Elsewhere take the whole line out.

On a real floor most mesh lines run through a column or along a wall, so a merge is often refused: a line can only come
out if it can leave from one edge of the slab to another.

`edits/` holds the edits as plain Python functions.

## Tests

    .venv\Scripts\python.exe -m pytest tests -n 6     # engine, server and browser runs
    python tests/proof.py --jobs 4         # node for node against mesh-service on every floor in fixtures/

The .accdb reader test needs `tests/data/demo.accdb`, which is not committed (model files stay out).

## Files

`server/` parsers, export, project store and project file, local server. `edits/` the mesh edits. `page/` the page. `tests/`. `requests/`, `FEEDBACK_LEDGER.md`.
