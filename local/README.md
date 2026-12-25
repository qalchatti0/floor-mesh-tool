# Floor Mesh Tool, local

The floor mesh tool on one computer: no login, no database server, no Node. A project is a folder you pick.
It meshes with `../mesh-service/app`, imported as it is.

## Start (Windows)

1. Clone `qalchatti0/ToolKit` beside this repository as `_ToolKit` (or set `MT_KIT` to its folder).
2. Once: `python -m pip install -r requirements.txt`
3. Double-click `Floor Mesh Tool.bat`. The page opens on 127.0.0.1; close the window to stop.

Not tested on Windows yet.

## Use

New Project {F4} > Import {Ctrl+Shift+I}: the model export (.accdb), the P3D export for columns, the ETABS text
(.$et) for openings > pick a Level > Run Mesh {R}. Recorder and Dummy columns are listed before a run; none is
removed without your tick. Every run is kept in the project folder; Export Tables writes the Excel tables.

## Mesh edits

Align {A}, Split {S}, Merge {M}, Undo {Ctrl+Z}, Redo {Ctrl+Y}, on a finished mesh. Prompts and options are in the command
line. The first edit makes a new version of the run; a new run never writes over it. An edit is refused, and nothing
moves, when the engine's own measure finds something broken that was not before.

Every element has 4 nodes, always. A row of nodes that would break a rule is left where it is and named; the other rows
move. A Dummy slab is not meshed and not drawn unless ticked in (Run Settings, Slab Types Meshed).
Columns that stand only on such a slab are left out too, and the run lists them in its warnings.

Two limits of 4-node elements:

- a split can stop in the next element only where that element has a side on the slab edge or an opening;
- joining only the picked elements works only where the elements behind them need no re-shaping, or can be re-shaped
  without bending a line over 45 deg. Elsewhere take the whole line out.

On a real floor most mesh lines run through a column or along a wall, so a merge is often refused: a line can only come
out if it can leave from one edge of the slab to another.

`edits/` holds the edits as plain Python functions.

## Tests

    python -m pytest tests                 # fake engine plus one real browser run
    python tests/proof.py --jobs 4         # node for node against mesh-service on every floor in fixtures/

The .accdb reader test needs `tests/data/demo.accdb`, which is not committed (model files stay out).

## Files

`server/` parsers, export, project folder, local server. `edits/` the mesh edits. `page/` the page. `tests/`. `requests/`, `FEEDBACK_LEDGER.md`.
