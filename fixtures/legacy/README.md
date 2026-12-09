# legacy/ - the August 2026 Python fixture generators

Superseded on 2026-10-16 by `backend/scripts/make_fixtures.js`, which runs the
real upload parser on the ETABS Access export. Kept, not deleted, for one reason:

`make_fixture.py` holds `BLOCK_OFFSETS` - the fixed column offsets the downstream
Mesh_QA.xlsm / API_SectionCuts VBA reads from the `Inputs` sheet (Shell Loads
+10, Point Object +22, Extracted Shell Data +33, Wall Connectivity +53, ...).
The Inputs-sheet export is not built yet; when it is, these offsets are its spec.

Not runnable as-is: the CSV inputs they read were moved out with the old fixtures.
