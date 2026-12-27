// ---------------------------------------------------------------------------
// meshParams.js - the mesh settings the form edits: defaults, ranges, and the
// request body. Pure functions, so they are tested without a browser.
// The ranges are the same ones the backend (cleanParams) and the mesh service
// (pydantic MeshParams) enforce; the form only warns early.
// ---------------------------------------------------------------------------
export const DEFAULT_PARAMS = {
  target_size: 400, snap_tol: 150, wall_snap_tol: 40, opening_growth: 0, opening_snap: 60, exclude_drift: true,
  mesh_core_slab: true, edge_max_side: 565, min_strip: 200, edge_tol: 12,
}

// [min, max] of each numeric user setting
export const LIMITS = { opening_growth: [0, 20], opening_snap: [0, 60], edge_max_side: [300, 1000], min_strip: [50, 400], edge_tol: [0, 120] }

// true when the field holds a number inside its range (an empty field is not)
export function inRange(value, key) {
  if (value === '' || value === null || value === undefined) return false
  const v = Number(value)
  const [lo, hi] = LIMITS[key]
  return Number.isFinite(v) && v >= lo && v <= hi
}

// the params part of the "Run mesh" request
// leftOut = { sections, slabUids, columns: { sections, uids } }: the slab and columns not meshed
export function runParams(params, lineEdits, leftOut = {}) {
  const columns = leftOut.columns || { sections: params.exclude_drift ? ['DriftRecorder'] : [], uids: [] }
  return {
    target_size: Number(params.target_size),
    snap_tol: Number(params.snap_tol),
    wall_snap_tol: Number(params.wall_snap_tol),
    opening_growth: Number(params.opening_growth) || 0,
    opening_snap: Number(params.opening_snap) || 0,
    mesh_core_slab: !!params.mesh_core_slab,
    edge_max_side: Number(params.edge_max_side),
    min_strip: Number(params.min_strip),
    // an empty box is left out, so the engine default applies instead of 0
    ...(params.edge_tol !== '' && { edge_tol: Number(params.edge_tol) }),
    exclude_sections: leftOut.sections || [],
    exclude_slab_uids: leftOut.slabUids || [],
    exclude_column_sections: columns.sections,
    exclude_column_uids: columns.uids,
    line_edits: lineEdits,
  }
}

// the settings line of a stored run; a run made before the tolerance existed shows none
export function settingsText(p) {
  const tol = p.edge_tol ?? null
  return `h ${p.target_size} in · s ${p.snap_tol} in · wall ${p.wall_snap_tol} in` + (tol === null ? '' : ` · slab edge ${tol} in`)
}
