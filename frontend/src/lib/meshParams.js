// ---------------------------------------------------------------------------
// meshParams.js - the mesh settings the form edits: defaults, ranges, and the
// request body. Pure functions, so they are tested without a browser.
// The ranges are the same ones the backend (cleanParams) and the mesh service
// (pydantic MeshParams) enforce; the form only warns early.
// ---------------------------------------------------------------------------
export const DEFAULT_PARAMS = {
  target_size: 400, snap_tol: 150, wall_snap_tol: 40, opening_growth: 0, opening_snap: 0, exclude_drift: true,
  mesh_core_slab: true, edge_max_side: 565, min_strip: 200,
}

// [min, max] of each numeric user setting
export const LIMITS = { opening_growth: [0, 20], opening_snap: [0, 60], edge_max_side: [300, 1000], min_strip: [50, 400] }

// true when the field holds a number inside its range (an empty field is not)
export function inRange(value, key) {
  if (value === '' || value === null || value === undefined) return false
  const v = Number(value)
  const [lo, hi] = LIMITS[key]
  return Number.isFinite(v) && v >= lo && v <= hi
}

// the params part of the "Run mesh" request
export function runParams(params, lineEdits) {
  return {
    target_size: Number(params.target_size),
    snap_tol: Number(params.snap_tol),
    wall_snap_tol: Number(params.wall_snap_tol),
    opening_growth: Number(params.opening_growth) || 0,
    opening_snap: Number(params.opening_snap) || 0,
    mesh_core_slab: !!params.mesh_core_slab,
    edge_max_side: Number(params.edge_max_side),
    min_strip: Number(params.min_strip),
    exclude_column_sections: params.exclude_drift ? ['DriftRecorder'] : [],
    line_edits: lineEdits,
  }
}
