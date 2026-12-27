# Feedback ledger

| ID | Date | Request words | Fix | Guard | Kind | Area | Status |
|---|---|---|---|---|---|---|---|
| FB001 | 2026-12-24 | "Never remove one silently" (DriftRecorder / Dummy columns) | 5ab0e02 | tests/test_guards.py | auto | run | active |
| FB002 | 2026-12-24 | "Send them only when the engine knows them" (slab types, edge tolerance) | 5ab0e02 | tests/test_guards.py | auto | settings | active |
| FB003 | 2026-12-24 | "Local server in Python on 127.0.0.1" | 5ab0e02 | tests/test_guards.py | auto | server | active |
| FB004 | 2026-12-24 | "A new run never writes over it" | 5ab0e02 | tests/test_guards.py | auto | project | active |
| FB005 | 2026-12-25 | "skip rows that break a rule but move rest" | 6cc77a6 | tests/test_edits.py | auto | edits | superseded 2026-12-27 by FB012: his word of 12-27, a manual edit is never refused |
| FB006 | 2026-12-25 | "almost never dummy slab to be meshed" / "remove dummy slab from floor plan before meshing" | 6cc77a6 | tests/test_guards.py | auto | settings | active |
| FB007 | 2026-12-25 | "fixed 4 node per mesh element. strict rule" | 6cc77a6 | tests/test_guards.py | auto | mesh | active |
| FB008 | 2026-12-25 | "Leave columns out too" (columns that stand only on a dummy slab) | 7019141 | tests/test_guards.py | auto | settings | active |
| FB009 | 2026-12-27 | Plan L53 page layout: title row with tabs, one command row, one plan, command line, Panel | 6fb758f | tests/test_layout.py | auto | layout | active |
| FB010 | 2026-12-27 | Plan L53: the project is one file, saved with history, worked on in a recovery copy | 4e02283 | tests/test_projectfile.py | auto | project | active |
| FB011 | 2026-12-27 | Plan L53: "Undo Auto Mesh: back to the input state before that run, edits after it go with it, Redo brings them back; works after a reopen" | 26b1235 | tests/test_ui.py | auto | mesh | active |
| FB012 | 2026-12-27 | Plan L53: "Manual tools, not the auto mesh: they do what I draw, at once, and are never refused for a mesh rule. Nothing I did not touch is bent, extended or moved." The old tests that expected a refusal (test_edits.py, test_edit_service.py) went with the old edits, on his word of 12-27 | 26b1235 | tests/test_draw.py | auto | edits | active |
| FB013 | 2026-12-27 | Plan L53: "Two thicknesses or two loads are never joined" and "2,000 random edits, fixed seed: slab area kept, undo to the start gives the first mesh exactly" | 26b1235 | tests/test_draw.py | auto | edits | active |
| FB014 | 2026-12-27 | Plan L53: "A lost or late save is noticed by its number and sent again"; the save is never waited for | 26b1235 | tests/test_draw.py | auto | project | active |
| FB015 | 2026-12-27 | Plan L53: "Speed: the limits in L53_interaction.md section 4 are tests, on L00, P04 and a made-up floor of 1,200 elements" | 26b1235 | tests/speed.py | auto | speed | active |
| FB016 | 2026-12-27 | Plan L53: "Edge tolerance: send Params.edge_tol, my input, default 12 in, shown in the run settings." | ec4afda | tests/test_leftout.py | auto | settings | active |
| FB017 | 2026-12-27 | Plan L53: "Lines that stop on a wall: Params.wall_stops, default on. Take the skip off its test." The skipped test went with the old edits (26b1235); this is its new guard | ec4afda | tests/test_leftout.py | auto | settings | active |
| FB018 | 2026-12-27 | Plan L53: "Slab types and single slab parts left out: list with ticks". A slab type unticked is now drawn white and dashed like a part left out (before: not drawn); a Dummy type stays off the plan (FB006) | ec4afda | tests/test_leftout.py | auto | settings | active |
| FB019 | 2026-12-27 | Plan L53: "Run report: settings line, columns and walls that went with left-out slab, columns near it not reached. Drop no engine note." (the list of warnings is no longer cut at 40) | ec4afda | tests/test_leftout.py | auto | run | active |
| FB020 | 2026-12-27 | Plan L53: "Three faults of the web app that must not be here, a test for each: a stored run still shades its left-out parts after a reload; columns only on left-out slab do not count as used; a run over 300 s is not cut off, and a time limit above 300 s really works." | ec4afda | tests/test_leftout.py | auto | run | active |
| FB021 | 2026-12-27 | Plan L53: "Fill = slab thickness, hatch = area load by its values, most common load without hatch, legend for both. Same thickness = same colour and same load = same hatch on ALL floors of a project." | e49f478 | tests/test_colours.py | auto | drawing | active |
| FB022 | 2026-12-27 | Plan L53, Draw Line {L}: click the start, then the end; the line is cut in from the first mesh line it meets to the last, and nothing beyond bends. Ortho {F8} wins over snap; a typed number is the length | (this commit) | tests/test_commands.py | auto | commands | active |
| FB023 | 2026-12-27 | Plan L53, Delete {D}: columns, walls, slab parts or elements, in this tool only, never in the source model. What is deleted is stored with the floor; deleted elements: "Stays an opening in later auto meshes", default on | (this commit) | tests/test_commands.py | auto | commands | active |
| FB024 | 2026-12-27 | Plan L53, Unfinished {U}, Next {N}: rings on the plan, a list in the Panel, a click goes there | (this commit) | tests/test_commands.py | auto | commands | active |
| FB025 | 2026-12-27 | Plan L53: a typed length beside the pointer, for Draw Line and Move | (this commit) | tests/test_commands.py | auto | commands | active |
| FB026 | 2026-12-27 | Plan L53, Even Out {O}: "Shades first, Enter does it"; everything outside the picked area, held nodes, nodes between two thicknesses and nodes of unfinished elements stay | (this commit) | tests/test_commands.py | auto | commands | active |
| FB027 | 2026-12-27 | Plan L53, Copy To Floors {C}: thickness and loads checked before the layout; tick "Also delete the same columns and walls there", default off; the copy takes unfinished meshes too | (this commit) | tests/test_commands.py | auto | commands | active |
| FB028 | 2026-12-27 | Plan L53, Optimize: "a button on a finished mesh, never automatic"; one try after another in the background, can be stopped; a click shows that mesh, Use takes it. A try cuts the same ticked openings as a mesh run | (this commit) | tests/test_commands.py | auto | run | active |
