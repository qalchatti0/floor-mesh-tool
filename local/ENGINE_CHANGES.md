# What the engine needs (for the person who keeps mesh-service)

The local tool imports `mesh-service/app` as it is.

Done on 2026-12-27 (branch `l55/engine`), no mesh changes with the default settings:

1. `MeshParams` has `wall_stops`: `POST /mesh`, `/map` and a copy to another level use it, and the run echoes it.
2. A column or wall on left-out slab that the mesh edge could have gone out to and did not has a reason of its own ("close to the slab that
   stays, but the mesh edge did not reach it"). It still starts with "stands on slab that is left out".
3. A trial with no element left covers no opening (`engine.over_openings`). Before, it stopped the engine: target floor "base" with its
   smallest slab type and one single slab part left out.
4. The web app shades what the last run left out after a reload (`slabTypes.offOfRun`).

Stays as it is: the tool reads `slab.REACH` for the columns a run may still use. It is a constant, not a setting.
