# Feedback ledger

| ID | Date | Request words | Fix | Guard | Kind | Area | Status |
|---|---|---|---|---|---|---|---|
| FB001 | 2026-12-24 | "Never remove one silently" (DriftRecorder / Dummy columns) | 5ab0e02 | tests/test_guards.py | auto | run | active |
| FB002 | 2026-12-24 | "Send them only when the engine knows them" (slab types, edge tolerance) | 5ab0e02 | tests/test_guards.py | auto | settings | active |
| FB003 | 2026-12-24 | "Local server in Python on 127.0.0.1" | 5ab0e02 | tests/test_guards.py | auto | server | active |
| FB004 | 2026-12-24 | "A new run never writes over it" | 5ab0e02 | tests/test_guards.py | auto | project | active |
| FB005 | 2026-12-25 | "skip rows that break a rule but move rest" | 6cc77a6 | tests/test_edits.py | auto | edits | active |
| FB006 | 2026-12-25 | "almost never dummy slab to be meshed" / "remove dummy slab from floor plan before meshing" | 6cc77a6 | tests/test_guards.py | auto | settings | active |
| FB007 | 2026-12-25 | "fixed 4 node per mesh element. strict rule" | 6cc77a6 | tests/test_guards.py | auto | mesh | active |
| FB008 | 2026-12-25 | "Leave columns out too" (columns that stand only on a dummy slab) | 7019141 | tests/test_guards.py | auto | settings | active |
| FB009 | 2026-12-27 | Plan L53 page layout: title row with tabs, one command row, one plan, command line, Panel | 6fb758f | tests/test_layout.py | auto | layout | active |
| FB010 | 2026-12-27 | Plan L53: the project is one file, saved with history, worked on in a recovery copy | 4e02283 | tests/test_projectfile.py | auto | project | active |
| FB011 | 2026-12-27 | Plan L53: Undo Auto Mesh goes back to the state before the run | - | - | - | mesh | open |
