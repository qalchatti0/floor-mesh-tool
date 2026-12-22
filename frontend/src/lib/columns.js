// ---------------------------------------------------------------------------
// columns.js - which columns are used and which are left out, for the plan and
// the Columns panel. Pure functions, tested without a browser.
// ---------------------------------------------------------------------------
const NOTHING = { left_out: [], moved: [], added: [], same: 0 }

// IN : columns     the columns the mesh is made with
//      compare     what the P3D list leaves out (null when the Gravity columns are used)
//      excluded    section names the engine ignores
//      floor       for the Gravity columns' own rejections
// OUT: { used: [column], leftOut: [{ uid, label, section, x, y, reason, recorder }] }
export function columnView(columns, compare, excluded) {
  const skip = new Set(excluded)
  const used = columns.filter((c) => !skip.has(c.section))
  const ignored = columns.filter((c) => skip.has(c.section)).map((c) => ({ ...c, reason: `section ${c.section} is ignored`, recorder: true }))
  const out = (compare || NOTHING).left_out.map((c) => ({ ...c, recorder: c.section === 'DriftRecorder' }))
  return { used, leftOut: [...ignored, ...out] }
}

// What the plan shows: the selected run's columns, or those the next run would use.
export function shownColumns({ floor, list, source, excludeDrift, run }) {
  if (run && run.status === 'SUCCEEDED') {
    const excluded = run.params?.exclude_column_sections ?? ['DriftRecorder']
    return { ...columnView(run.plan_columns || floor.plan_columns, run.column_compare || null, excluded),
      source: run.params?.columns?.source || 'GRAVITY', runId: run.id }
  }
  const p3d = source === 'P3D' && list?.has_story
  return { ...columnView(p3d ? list.columns : floor.plan_columns, p3d ? list.compare : null, excludeDrift ? ['DriftRecorder'] : []),
    source: p3d ? 'P3D' : 'GRAVITY', runId: null }
}

// [[section, count], ...], most first
export function countBySection(cols) {
  const m = new Map()
  for (const c of cols) m.set(c.section || 'no section', (m.get(c.section || 'no section') || 0) + 1)
  return [...m].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
}

// 78 -> "1:18"
export function clock(seconds) {
  const s = Math.max(0, Math.round(seconds))
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}
