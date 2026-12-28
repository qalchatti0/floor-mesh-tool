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
// NAMING, joint reuse and load inheritance: meshExport.js (shared with the
//   model export, etabsModel.js).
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
import { MATCH_TOL, prepareMesh } from './meshExport.js'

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
  const { nodes, elements } = prepareMesh(floor, run)

  const pointRows = []
  let reused = 0
  for (const { node: n, name, joint } of nodes.values()) {
    if (joint) { reused++; continue }                     // existing joint: already in the model, not re-written
    pointRows.push([name, 'No', story, `MP${n.local_uid}`, 'No', n.x, n.y, z])
  }

  const floorRows = []
  const sectionRows = []
  const summaryRows = []
  const loadRows = []
  for (const { element: e, name, label, loads, diaphragm } of elements) {
    const pts = e.nodes.map((k) => nodes.get(k).node)
    floorRows.push([name, story, label, ...e.nodes.map((k) => nodes.get(k).name), perimeter(pts), polygonArea(pts), 1])
    sectionRows.push([story, label, name, e.section, 'Slab'])
    summaryRows.push([story, label, name, e.section, 'Slab', diaphragm, null])
    for (const l of loads) loadRows.push([story, label, name, l.pattern, l.direction, l.load_ksi])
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
