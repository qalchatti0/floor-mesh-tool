// ---------------------------------------------------------------------------
// etabsTables.js - turn a stored mesh run into ETABS import tables.
//
// WHAT COMES OUT
//   An .xlsx workbook with one sheet per ETABS table, in the same table and
//   column names the Access export uses, so the refined floor can be brought
//   back into the model with ETABS's table import:
//
//     Point Object Connectivity            the mesh nodes
//     Floor Object Connectivity            the refined quads (4 corners each)
//     Area Assignments - Section Properties  slab section per quad (inherited)
//     Area Assignments - Summary           section + diaphragm per quad
//     Area Load Assignments - Uniform      loads per quad (inherited from the parent)
//
// NAMING
//   A mesh node that coincides with an existing joint at this story (a column
//   top, a wall corner, a slab vertex) REUSES that joint's ETABS unique name -
//   otherwise ETABS would get two coincident joints and the column would not
//   connect to the slab. New nodes and quads get names that cannot clash with
//   the model's numeric names: "FM<run>-P<n>" and "FM<run>-F<n>".
//
// SHEET LAYOUT (ETABS's own Excel table format)
//   row 1  "TABLE:  <table name>"
//   row 2  field names
//   row 3  units
//   row 4+ data
//   This matches what ETABS writes when it exports tables to Excel.
//   STATUS: written to that format, NOT yet imported into ETABS - see the handoff.
// ---------------------------------------------------------------------------
import ExcelJS from 'exceljs'

const MATCH_TOL = 0.01

function polygonArea(pts) {
  let a = 0
  for (let i = 0; i < pts.length; i++) {
    const p = pts[i]
    const q = pts[(i + 1) % pts.length]
    a += p.x * q.y - q.x * p.y
  }
  return Math.abs(a) / 2
}

function perimeter(pts) {
  let s = 0
  for (let i = 0; i < pts.length; i++) {
    const p = pts[i]
    const q = pts[(i + 1) % pts.length]
    s += Math.hypot(q.x - p.x, q.y - p.y)
  }
  return s
}

/**
 * Build the table rows (pure - unit tested without Excel).
 * IN : floor JSON (getFloorJson), run (getRun)
 * OUT: { tables: { name: { fields, units, rows } }, reusedJoints, newJoints }
 */
export function buildEtabsTables(floor, run) {
  const story = floor.story_label
  const z = floor.story_elev_z
  const prefix = `FM${run.id}-`

  // grid lookup for "is there an existing joint here"
  const bucket = new Map()
  const key = (x, y) => `${Math.round(x)},${Math.round(y)}`
  for (const p of floor.points) {
    if (Math.abs(p.z - z) > 1e-6) continue
    const k = key(p.x, p.y)
    if (!bucket.has(k)) bucket.set(k, [])
    bucket.get(k).push(p)
  }
  const findJoint = (x, y) => {
    const rx = Math.round(x)
    const ry = Math.round(y)
    for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) {
      for (const p of bucket.get(`${rx + dx},${ry + dy}`) || []) {
        if (Math.abs(p.x - x) <= MATCH_TOL && Math.abs(p.y - y) <= MATCH_TOL) return p
      }
    }
    return null
  }

  const nodeName = new Map()
  const pointRows = []
  let reused = 0
  for (const n of run.nodes) {
    const j = findJoint(n.x, n.y)
    if (j) {
      nodeName.set(n.local_uid, j.uid)   // existing joint: already in the model, not re-written
      reused++
      continue
    }
    const name = `${prefix}P${n.local_uid}`
    nodeName.set(n.local_uid, name)
    pointRows.push([name, 'No', story, `MP${n.local_uid}`, 'No', n.x, n.y, z])
  }

  const nodeXY = new Map(run.nodes.map((n) => [n.local_uid, n]))
  const loadsByParent = new Map()
  for (const l of floor.shell_loads) {
    if (!loadsByParent.has(l.shell_uid)) loadsByParent.set(l.shell_uid, [])
    loadsByParent.get(l.shell_uid).push(l)
  }
  const diaphragm = new Map(floor.shells.map((s) => [s.uid, s.diaphragm]))

  const floorRows = []
  const sectionRows = []
  const summaryRows = []
  const loadRows = []
  for (const e of run.elements) {
    const name = `${prefix}F${e.local_uid}`
    const label = `MF${e.local_uid}`
    const pts = e.nodes.map((k) => nodeXY.get(k))
    floorRows.push([name, story, label, ...e.nodes.map((k) => nodeName.get(k)), perimeter(pts), polygonArea(pts), 1])
    sectionRows.push([story, label, name, e.section, 'Slab'])
    summaryRows.push([story, label, name, e.section, 'Slab', diaphragm.get(e.parent_uid) || null, null])
    for (const l of loadsByParent.get(e.parent_uid) || []) {
      loadRows.push([story, label, name, l.pattern, l.direction, l.load_ksi])
    }
  }

  return {
    reusedJoints: reused,
    newJoints: pointRows.length,
    tables: {
      'Point Object Connectivity': {
        fields: ['UniqueName', 'Is Auto Point', 'Story', 'PointBay', 'IsSpecial', 'X', 'Y', 'Z'],
        units: ['', '', '', '', '', 'in', 'in', 'in'],
        rows: pointRows,
      },
      'Floor Object Connectivity': {
        fields: ['Unique Name', 'Story', 'FloorBay', 'UniquePt1', 'UniquePt2', 'UniquePt3', 'UniquePt4', 'Perimeter', 'Area', 'Order'],
        units: ['', '', '', '', '', '', '', 'in', 'in²', ''],
        rows: floorRows,
      },
      'Area Assignments - Section Properties': {
        fields: ['Story', 'Label', 'UniqueName', 'Section Property', 'Property Type'],
        units: ['', '', '', '', ''],
        rows: sectionRows,
      },
      'Area Assignments - Summary': {
        fields: ['Story', 'Label', 'UniqueName', 'Section Property', 'Property Type', 'Diaphragm', 'Pier'],
        units: ['', '', '', '', '', '', ''],
        rows: summaryRows,
      },
      'Area Load Assignments - Uniform': {
        fields: ['Story', 'Label', 'UniqueName', 'Load Pattern', 'Direction', 'Load'],
        units: ['', '', '', '', '', 'kip/in²'],
        rows: loadRows,
      },
    },
  }
}

export async function buildWorkbook(floor, run) {
  const { tables, reusedJoints, newJoints } = buildEtabsTables(floor, run)
  const wb = new ExcelJS.Workbook()
  wb.creator = 'Floor Mesh Tool'
  for (const [name, t] of Object.entries(tables)) {
    // Excel sheet names are capped at 31 characters
    const ws = wb.addWorksheet(name.slice(0, 31))
    ws.addRow([`TABLE:  ${name}`])
    ws.addRow(t.fields)
    ws.addRow(t.units)
    for (const r of t.rows) ws.addRow(r)
    ws.getRow(2).font = { bold: true }
  }
  const info = wb.addWorksheet('README')
  info.addRow(['Floor Mesh Tool export'])
  info.addRow(['Story', floor.story_label])
  info.addRow(['Mesh run', run.id])
  info.addRow(['Engine', run.engine_version])
  info.addRow(['Elements', run.elements.length])
  info.addRow(['Existing joints reused', reusedJoints])
  info.addRow(['New joints', newJoints])
  const c = run.params?.columns
  info.addRow(['Import into', `the Gravity model this level came from: ${floor.source_filename || 'the ETABS export'}. Not into the P3D model, whose joint names differ.`])
  info.addRow(['Columns', c?.source === 'P3D' ? `${c.count} columns of the P3D model ${c.source_filename}` : 'the columns of the Gravity model'])
  const o = run.params?.openings
  const cut = (o?.uids || []).filter((u) => !o.not_cut?.includes(u))
  info.addRow(['Openings cut out', cut.length ? `${cut.join(', ')} (${cut.length} from ${o.source_filename})` : 'none'])
  if (o?.partly?.length) info.addRow(['CHECK', `Openings only partly open in this mesh: ${o.partly.join(', ')}`])
  if (o?.not_cut?.length) info.addRow(['CHECK', `Openings that stayed solid: ${o.not_cut.join(', ')}. The reasons are in the run's warnings.`])
  if (c?.source === 'P3D') {
    const off = floor.plan_columns.filter((q) => !floor.points.some((p) => Math.hypot(p.x - q.x, p.y - q.y) <= MATCH_TOL)).length
    info.addRow(['CHECK', `${off} of these columns do not stand on a joint of the Gravity model: the slab gets a new joint there and is not connected to a Gravity column.`])
  }
  info.addRow(['Before importing', 'delete the coarse floor objects of this story from the ETABS model; the refined quads replace them.'])
  return wb.xlsx.writeBuffer()
}
