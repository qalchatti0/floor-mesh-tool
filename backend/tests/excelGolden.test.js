// The Excel export is pinned cell by cell: a refactor of the code it shares with
// the model export must not change one value. The golden file was written by the
// exporter as it was BEFORE that refactor (commit history shows the order).
import fs from 'node:fs'
import { fileURLToPath } from 'node:url'
import ExcelJS from 'exceljs'
import { buildWorkbook } from '../src/export/etabsTables.js'

const GOLDEN = fileURLToPath(new URL('./golden/excel_cells.json', import.meta.url))

const floor = {
  story_label: 'L02', story_elev_z: 100, source_filename: 'sample.accdb',
  // 'far' is 0.008 off a node (reused), 'out' 0.02 off (not reused), 'low' is on another level
  points: [{ uid: '77', x: 0, y: 0, z: 100 }, { uid: 'far', x: 120.008, y: 0, z: 100 }, { uid: 'out', x: 240.02, y: 0, z: 100 }, { uid: 'low', x: 0, y: 120, z: 0 }],
  shells: [{ uid: 'S1', diaphragm: 'D1' }, { uid: 'S2', diaphragm: null }],
  shell_loads: [
    { shell_uid: 'S1', pattern: 'LIVE', direction: 'Gravity', load_ksi: 0.0003 },
    { shell_uid: 'S1', pattern: 'SDL', direction: 'Gravity', load_ksi: 0.0002 },
    { shell_uid: 'S2', pattern: 'LIVE', direction: 'Gravity', load_ksi: 0.0007 },
  ],
  plan_columns: [{ uid: 'C1', x: 0, y: 0 }, { uid: 'C2', x: 500, y: 500 }],
}
const run = {
  id: 9, engine_version: 'x',
  params: { columns: { source: 'P3D', count: 2, source_filename: 'p3d.accdb' },
    openings: { uids: ['O1', 'O2'], not_cut: ['O2'], partly: ['O1'], source_filename: 'model.$et' } },
  nodes: [[1, 0, 0], [2, 120, 0], [3, 240, 0], [4, 0, 120], [5, 120, 120], [6, 240, 120]].map(([local_uid, x, y]) => ({ local_uid, x, y })),
  elements: [
    { local_uid: 1, nodes: [1, 2, 5, 4], section: 'SLAB8', parent_uid: 'S1' },
    { local_uid: 2, nodes: [2, 3, 6, 5], section: 'SLAB10', parent_uid: 'S2' },
  ],
}

test('every cell of the Excel export is the same as before', async () => {
  const wb = new ExcelJS.Workbook()
  await wb.xlsx.load(await buildWorkbook(floor, run))
  const cells = wb.worksheets.map((ws) => {
    const rows = []
    ws.eachRow({ includeEmpty: true }, (r) => rows.push(r.values.slice(1).map((v) => v ?? null)))
    return { sheet: ws.name, header_bold: !!ws.getRow(2).font?.bold, rows }
  })
  if (process.env.WRITE_GOLDEN) fs.writeFileSync(GOLDEN, JSON.stringify(cells, null, 1) + '\n')
  expect(cells).toEqual(JSON.parse(fs.readFileSync(GOLDEN, 'utf8')))
})
