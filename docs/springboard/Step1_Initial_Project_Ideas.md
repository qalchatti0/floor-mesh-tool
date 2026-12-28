# Step 1 — Initial Project Idea

## Floor Mesh Tool (chosen)

**Problem.** Structural engineers who check high-rise buildings with nonlinear
(performance-based) seismic analysis move each building from ETABS into Perform3D.
ETABS meshes floor slabs by itself; Perform3D does not, so every floor has to be cut by
hand into four-sided elements that land on every column and run along every wall and
beam. On a 50-storey tower this takes up to two weeks, and an over-meshed floor makes
each multi-week Perform3D run longer still.

**Data.** The building model's own export tables: points, slab outlines, columns, walls,
beams, slab sections and loads, one set per storey. The site reads them, meshes each
floor, keeps every run as history so runs can be compared, and writes the meshed floor
back out in the same table format.

**Why this one.** It is the one step of a real engineering pipeline I have not
automated yet, and it has a measurable answer: the hand-made meshes of a real building
are the test.
