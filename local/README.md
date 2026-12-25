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

## Tests

    python -m pytest tests                 # fake engine plus one real browser run
    python tests/proof.py --jobs 4         # node for node against mesh-service on every floor in fixtures/

The .accdb reader test needs `tests/data/demo.accdb`, which is not committed (model files stay out).

## Files

`server/` parsers, export, project folder, local server. `page/` the page. `tests/`. `requests/`, `FEEDBACK_LEDGER.md`.
