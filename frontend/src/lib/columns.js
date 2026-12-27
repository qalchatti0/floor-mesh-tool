// ---------------------------------------------------------------------------
// columns.js - which columns are used and which are left out, for the plan and
// the Columns panel. Pure functions, tested without a browser.
// ---------------------------------------------------------------------------
const NOTHING = { left_out: [], moved: [], added: [], same: 0 }

// IN : columns     the columns the mesh is made with
//      compare     what the P3D list leaves out (null when the Gravity columns are used)
//      excluded    section names the engine ignores
//      uids        single columns it ignores
//      floor       for the Gravity columns' own rejections
// OUT: { used: [column], leftOut: [{ uid, label, section, x, y, reason, recorder }] }
export function columnView(columns, compare, excluded, uids = []) {
  const skip = new Set(excluded)
  const one = new Set(uids.map(String))
  const off = (c) => skip.has(c.section) || one.has(String(c.uid))
  const used = columns.filter((c) => !off(c))
  const ignored = columns.filter(off).map((c) => ({ ...c, recorder: c.section === 'DriftRecorder',
    reason: skip.has(c.section) ? `section ${c.section} is ignored` : 'left out as a dummy column' }))
  const out = (compare || NOTHING).left_out.map((c) => ({ ...c, recorder: c.section === 'DriftRecorder' }))
  return { used, leftOut: [...ignored, ...out] }
}

// What the plan shows: the selected run's columns, or those the next run would use.
export function shownColumns({ floor, list, source, excludeDrift, kept = [], run }) {
  if (run && run.status === 'SUCCEEDED') {
    const excluded = run.params?.exclude_column_sections ?? ['DriftRecorder']
    return { ...columnView(run.plan_columns || floor.plan_columns, run.column_compare || null, excluded, run.params?.exclude_column_uids),
      source: run.params?.columns?.source || 'GRAVITY', runId: run.id }
  }
  const p3d = source === 'P3D' && list?.has_story
  const columns = p3d ? list.columns : floor.plan_columns
  const ex = columnExclusions(columns, { excludeDrift, kept })
  return { ...columnView(columns, p3d ? list.compare : null, ex.sections, ex.uids),
    source: p3d ? 'P3D' : 'GRAVITY', runId: null }
}

const DRIFT = 'DriftRecorder'
const dummy = (text) => /dummy/i.test(text || '')

// The columns that look like no real column, by section: DriftRecorder frames, and "dummy" in the section or label.
// whole = the section name says it, so all of it goes; otherwise only the columns whose label says it.
export function suspectColumns(columns) {
  const m = new Map()
  for (const c of columns) {
    const drift = c.section === DRIFT
    const whole = drift || dummy(c.section)
    if (!whole && !dummy(c.label)) continue
    const section = c.section || 'no section'
    const g = m.get(section) || { section, drift, whole, count: 0, uids: [], labels: [] }
    g.count += 1; g.uids.push(String(c.uid)); g.labels.push(c.label || String(c.uid))
    m.set(section, g)
  }
  return [...m.values()].sort((a, b) => b.count - a.count || a.section.localeCompare(b.section))
}

// What the run is told to ignore. Every suspect starts ticked; kept = dummy sections he unticked.
// DriftRecorder follows its own setting, also on a floor that has none.
export function columnExclusions(columns, { excludeDrift, kept = [] }) {
  const on = suspectColumns(columns).filter((g) => !g.drift && !kept.includes(g.section))
  return {
    sections: [...(excludeDrift ? [DRIFT] : []), ...on.filter((g) => g.whole).map((g) => g.section)],
    uids: on.filter((g) => !g.whole).flatMap((g) => g.uids),
  }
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
