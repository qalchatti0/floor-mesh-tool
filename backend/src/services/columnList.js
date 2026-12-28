// ---------------------------------------------------------------------------
// columnList.js - which columns does a level mesh with?
//
// The Gravity model holds columns the P3D model does not have. When the P3D
// export is loaded into the project, its columns can be used instead. Nothing
// is dropped silently: every Gravity column that is not used is listed, and so
// is every P3D column the parser could not use.
//
// A P3D column counts when it stands on the slab that is meshed, the GRAVITY slab.
// The P3D file's own slab does not matter: on some levels it is smaller.
//
// Pure functions: floor JSON in, plain objects out.
// ---------------------------------------------------------------------------
import { onAnySlab } from '../parser/buildFloors.js'

export const SAME_TOL = 3      // in: the two models agree on the column (their largest drafting difference is 2 in)
export const MOVED_TOL = 36    // in: the same column, at another place in the P3D model (largest seen: 27 in)

// The part of a P3D story (parsed with allColumns) that is kept: every column, on a slab or not.
export function listEntry(story) {
  return { columns: story.plan_columns, unread: story.rejections.filter((r) => r.kind === 'COLUMN').map((r) => ({ uid: r.uid, reason: r.reason })) }
}

// The entry for one floor: { columns: on this floor's slab, rejected: the others, with the reason }.
// A list stored before 12-21 evening was filtered by the P3D slab already; its runs keep exactly the columns they had.
export function entryForFloor(entry, floor) {
  if (entry.rejected) return entry
  const at = new Map(floor.points.map((p) => [p.uid, p]))
  const slabs = floor.shells.map((s) => s.vertices.map((u) => at.get(u)))
  const columns = []
  const rejected = [...entry.unread]
  for (const c of entry.columns) {
    if (onAnySlab(c.x, c.y, slabs)) columns.push(c)
    else rejected.push({ uid: c.uid, x: c.x, y: c.y, section: c.section, reason: 'no slab under it on this level' })
  }
  return { columns, rejected }
}

/**
 * Pair the columns of the two models, nearest pair first, each column once.
 * IN : gravity columns, P3D columns
 * OUT: { left_out: [gravity column + reason + moved], moved: [...], added: [uid], same: n }
 */
export function compareColumns(gravity, p3d) {
  const pairs = []
  p3d.forEach((c, i) => gravity.forEach((g, k) => {
    const d = Math.hypot(c.x - g.x, c.y - g.y)
    if (d <= MOVED_TOL) pairs.push({ d, i, k })
  }))
  // a recorder frame can sit on a real column: at the same distance the pair with the same section wins
  const other = (p) => (p3d[p.i].section === gravity[p.k].section ? 0 : 1)
  pairs.sort((a, b) => a.d - b.d || other(a) - other(b) || a.i - b.i || a.k - b.k)
  const ofP3d = new Map()
  const ofGravity = new Map()
  for (const p of pairs) {
    if (ofP3d.has(p.i) || ofGravity.has(p.k)) continue
    ofP3d.set(p.i, p); ofGravity.set(p.k, p)
  }
  const moved = [...ofP3d.values()].filter((p) => p.d > SAME_TOL)
    .map((p) => ({ uid: p3d[p.i].uid, gravity_uid: gravity[p.k].uid, distance_in: Math.round(p.d * 10) / 10 }))
  const left_out = []
  gravity.forEach((g, k) => {
    const p = ofGravity.get(k)
    if (p && p.d <= SAME_TOL) return
    left_out.push({ uid: g.uid, label: g.label, section: g.section, x: g.x, y: g.y, moved: !!p,
      reason: p ? `the P3D model has it ${p.d.toFixed(1)} in away` : 'not in the P3D model' })
  })
  return {
    same: ofP3d.size - moved.length,
    moved,
    added: p3d.filter((_, i) => !ofP3d.has(i)).map((c) => c.uid),
    left_out,
  }
}

// The floor as the engine gets it. entry = null keeps the floor's own (Gravity) columns.
export function withColumns(floor, entry) {
  return entry ? { ...floor, plan_columns: entry.columns } : floor
}
