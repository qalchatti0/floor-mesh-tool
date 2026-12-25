# What the engine needs (for the person who keeps mesh-service)

The local tool imports `mesh-service/app` as it is, at commit de6156e.

1. **Slab edge tolerance.** `Params` has no field for it, so the setting (default 12 in) is kept and not sent. The tool
   sends it once `Params` has one of: `slab_edge_tol`, `slab_edge_tolerance`, `edge_tol`, `edge_tolerance`.
2. **Lines that stop on a wall.** Without `Params.wall_stops` the measure counts a node on a wall as hanging, so a split
   that should stop on a wall is refused. The test for it is skipped until the field is there.
