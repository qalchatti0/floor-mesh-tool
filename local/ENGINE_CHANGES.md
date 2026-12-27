# What the engine needs (for the person who keeps mesh-service)

The local tool imports `mesh-service/app` as it is (engine 9e19058). Nothing there was changed by the tool.

1. **`MeshParams` has no `wall_stops`.** `engine.Params` has it. For a run the local tool passes it past the model to `main.build`
   (`server/engine_bridge.ENGINE_ONLY`). `POST /mesh`, `/map` and so the web app cannot switch it off; a mesh copied to another level
   is made and measured with it on. Wanted: the field in `MeshParams`.
2. **One note for two cases.** A column that goes with left-out slab and one beside it that the mesh edge could not reach both read
   "stands on slab that is left out: no node for it" (`app/slab.py`). The tool tells them apart by the distance from the slab that stays
   (`service.left_out_report`, up to `slab.REACH` = not reached). Wanted: a reason of its own for "not reached".
3. **The reach is not exported as a setting.** The tool uses `slab.REACH` to know which columns a run may still use (`service.on_left_out`).
