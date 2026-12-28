// The csi-model/1 export: what the file holds, and every reason it is refused.
// Synthetic floor, 240 x 120 in, two slabs side by side. No database.
import { buildEtabsModel, checkEtabsModel } from '../src/export/etabsModel.js'

const rect = (x1, y1, x2, y2) => [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]
const pt = (uid, x, y, z = 100) => ({ uid, x, y, z })

function sample() {
  const floor = {
    story_label: 'L02', story_elev_z: 100, source_filename: 'sample.accdb', source_sha256: 'abc',
    points: [pt('1', 0, 0), pt('2', 120, 0), pt('3', 240, 0), pt('4', 240, 120), pt('5', 120, 120), pt('6', 0, 120)],
    shells: [
      { uid: 'S1', diaphragm: 'D1', vertices: ['1', '2', '5', '6'] },
      { uid: 'S2', diaphragm: null, vertices: ['2', '3', '4', '5'] },
    ],
    shell_loads: [{ shell_uid: 'S1', pattern: 'LIVE', direction: 'Gravity', load_ksi: 0.0003 }],
    slab_props: [{ section: 'SLAB8', thickness_in: 8, material: 'C5' }, { section: 'SLAB10', thickness_in: 10, material: 'C5' }],
    plan_columns: [{ uid: 'C1', label: 'C1', x: 0, y: 0, pt_i_uid: '900', pt_j_uid: '1' }],
    plan_segments: [{ uid: 'W1', kind: 'WALL', label: 'W1', x1: 240, y1: 0, x2: 240, y2: 120 }],
    openings: [],
  }
  const run = {
    id: 9, engine_version: 'x', params: {},
    nodes: [[1, 0, 0], [2, 120, 0], [3, 240, 0], [4, 0, 120], [5, 120, 120], [6, 240, 120]].map(([local_uid, x, y]) => ({ local_uid, x, y })),
    elements: [
      { local_uid: 1, nodes: [1, 2, 5, 4], section: 'SLAB8', parent_uid: 'S1' },
      { local_uid: 2, nodes: [2, 5, 6, 3], section: 'SLAB10', parent_uid: 'S2' },      // clockwise
    ],
  }
  return { floor, run }
}

const signed = (model, area) => {
  const at = new Map(model.nodes.map((n) => [n.id, n]))
  const p = area.nodes.map((id) => at.get(id))
  return p.reduce((s, a, i) => s + a.x * p[(i + 1) % p.length].y - p[(i + 1) % p.length].x * a.y, 0) / 2
}

test('a clean run has no problem and writes the whole file', () => {
  const { floor, run } = sample()
  expect(checkEtabsModel(floor, run)).toEqual([])
  const m = buildEtabsModel(floor, run)
  expect(m).toMatchObject({ format: 'csi-model/1', target: 'etabs', units: 'kip_in_F', frames: [], patterns: [], run: false })
  expect(m.nodes).toHaveLength(6)
  expect(m.nodes.map((n) => n.existing)).toEqual(expect.arrayContaining(['1', '2', '3', '4', '5', '6']))
  expect(m.nodes[0]).not.toHaveProperty('restraint')                  // an existing joint keeps its own
  expect(m.areas.map((a) => a.replaces)).toEqual(['S1', 'S2'])
  expect(m.areas.map((a) => a.id)).toEqual(['FM9-F1', 'FM9-F2'])
  expect(m.areas.map((a) => signed(m, a))).toEqual([14400, 14400])    // both counter-clockwise
  expect(m.areas[0]).toMatchObject({ section: 'SLAB8', diaphragm: 'D1', story: 'L02', opening: false })
  expect(m.areas[1].diaphragm).toBe('')
  expect(m.areaSections).toEqual([{ name: 'SLAB8', material: 'C5', kind: 'existing', t: 8 }, { name: 'SLAB10', material: 'C5', kind: 'existing', t: 10 }])
  expect(m.loads.area).toEqual([{ area: 'FM9-F1', pattern: 'LIVE', dir: 'gravity', v: 0.0003 }])
})

test('a new node gets a safe name and the story elevation', () => {
  const { floor, run } = sample()
  floor.points = floor.points.map((p) => (p.uid === '6' ? pt('6', 0, 120.5) : p))   // no joint within 0.01 in of node 4
  floor.shells[0].vertices = ['1', '2', '5', '6']
  const node = buildEtabsModel(floor, run).nodes.find((n) => n.id === 'FM9-P4')
  expect(node).toEqual({ id: 'FM9-P4', x: 0, y: 120, z: 100 })
})

test('a triangle is written with 3 nodes, whether the 4th corner repeats in the middle or at the end', () => {
  for (const nodes of [[1, 2, 2, 4], [1, 2, 4, 1]]) {
    const { floor, run } = sample()
    floor.plan_segments = []
    run.elements = [{ local_uid: 1, nodes, section: 'SLAB8', parent_uid: 'S1' }]
    expect(checkEtabsModel(floor, run)).toEqual([])
    expect(buildEtabsModel(floor, run).areas[0].nodes).toHaveLength(3)
  }
})

test('a slab that no element comes from is not replaced', () => {
  const { floor, run } = sample()
  run.elements = [run.elements[0]]
  floor.plan_segments = []
  expect(checkEtabsModel(floor, run)).toEqual([])
  expect(buildEtabsModel(floor, run).areas.map((a) => a.replaces)).toEqual(['S1'])
})

// S1 and a strip S3 cut out of its right end, 5 in wide, both under element 1
const strip = (change = () => {}) => {
  const { floor, run } = sample()
  floor.points.push(pt('7', 115, 0), pt('8', 115, 120), pt('9', 60, 0), pt('10', 60, 120))
  floor.shells = [
    { uid: 'S1', section: 'SLAB8', diaphragm: 'D1', vertices: ['1', '7', '8', '6'] },
    { uid: 'S2', section: 'SLAB10', diaphragm: null, vertices: ['2', '3', '4', '5'] },
    { uid: 'S3', section: 'SLAB8', diaphragm: 'D1', vertices: ['7', '2', '5', '8'] },
  ]
  floor.shell_loads.push({ ...floor.shell_loads[0], shell_uid: 'S3' })
  run.nodes.push({ local_uid: 7, x: 60, y: 0 }, { local_uid: 8, x: 60, y: 120 })
  run.elements = [
    { local_uid: 1, nodes: [7, 2, 5, 8], section: 'SLAB8', parent_uid: 'S1' },
    { local_uid: 2, nodes: [2, 5, 6, 3], section: 'SLAB10', parent_uid: 'S2' },
    { local_uid: 3, nodes: [1, 7, 8, 4], section: 'SLAB8', parent_uid: 'S1' },
  ]
  change(floor, run)
  return [checkEtabsModel(floor, run).join(' '), buildEtabsModel(floor, run).areas.map((a) => a.replaces)]
}

test('a small slab covered by like elements of the slab beside it is replaced by one of them', () => {
  expect(strip()).toEqual(['', ['S3', 'S2', 'S1']])
})

test('it is not replaced with another load, section or diaphragm, or when it is covered only in part', () => {
  for (const change of [
    (f) => { f.shell_loads[1] = { ...f.shell_loads[1], load_ksi: 0.0004 } },
    (f) => { f.shells[2].section = 'SLAB10' },
    (f) => { f.shells[2].diaphragm = 'D2' },
    (f) => { f.points.find((p) => p.uid === '2').y = -30 },
  ]) {
    const [text, replaces] = strip(change)
    expect(text).toMatch(/lies over slab S3, which no element replaces/)
    expect(replaces).toEqual(['S1', 'S2', 'S1'])
  }
})

test('the last element that names a slab keeps naming it', () => {
  const [text, replaces] = strip((f, r) => { r.elements.pop() })
  expect(text).toMatch(/slab S3, which no element replaces/)
  expect(replaces).toEqual(['S1', 'S2'])
})

const blocked = (change, options) => {
  const { floor, run } = sample()
  change(floor, run)
  return checkEtabsModel(floor, run, options).join('\n')
}

test('blocked: a column without a node, but not one the run left out', () => {
  const add = (section) => (f) => f.plan_columns.push({ uid: 'C9', label: 'C9', section, x: 60, y: 60 })
  expect(blocked(add('COL'))).toMatch(/column C9 at \(60, 60\) has no mesh node/)
  expect(blocked(add('DriftRecorder'))).toBe('')
  expect(blocked((f, r) => { add('COL')(f); r.params.exclude_column_uids = ['C9'] })).toBe('')
})

test('a wall end without a node passes on an element side and is blocked inside an element', () => {
  expect(blocked((f) => { f.plan_segments[0].y2 = 80 })).toBe('')                       // on the side x = 240
  expect(blocked((f) => { Object.assign(f.plan_segments[0], { x1: 200, x2: 200, y2: 80 }) })).toMatch(/wall W1 end 2 at \(200, 80\) has no mesh node/)
  expect(blocked((f) => { f.plan_segments[0].x2 = 239.98; f.plan_segments[0].y2 = 80 })).toMatch(/wall W1 end 2/)   // 0.02 in off the side
})

test('a column on an element side without a node is still blocked', () => {
  expect(blocked((f) => f.plan_columns.push({ uid: 'C9', label: 'C9', section: 'COL', x: 240, y: 80 }))).toMatch(/column C9/)
})

test('blocked: a column whose joint is at another elevation than the story', () => {
  expect(blocked((f) => { f.points[0] = pt('1', 0, 0, 99) })).toMatch(/joint 1 is at another elevation/)
  expect(blocked((f, r) => { f.points[0] = pt('1', 0, 0, 99); r.params.columns = { source: 'P3D' } })).toBe('')
})

test('blocked: an element over an opening', () => {
  expect(blocked((f) => { f.openings = [{ uid: 'O1', vertices: rect(40, 40, 80, 80) }] })).toMatch(/FM9-F1 lies over opening O1/)
  expect(blocked((f) => { f.openings = [{ uid: 'O1', vertices: rect(115, 40, 116, 50) }] })).toBe('')   // under 144 sq in
})

test('blocked: an element over a hole between slabs, and over a slab nothing replaces', () => {
  expect(blocked((f, r) => { f.shells = [f.shells[0]]; r.elements[1].parent_uid = 'S1' })).toMatch(/FM9-F2 at \(180, 60\) lies over a hole or off the slab/)
  expect(blocked((f, r) => { r.elements[1].parent_uid = 'S1' })).toMatch(/FM9-F2 lies over slab S2, which no element replaces/)
})

test('blocked: an element with no area, and a bow-tie', () => {
  expect(blocked((f, r) => { r.elements[0].nodes = [1, 2, 3, 3] })).toMatch(/FM9-F1 has no area/)
  expect(blocked((f, r) => { r.elements[0].nodes = [1, 2, 4, 5] })).toMatch(/FM9-F1 is a bow-tie/)
})

test('blocked: two nodes at one place', () => {
  expect(blocked((f, r) => { r.nodes.push({ local_uid: 7, x: 120.005, y: 0 }); r.elements[1].nodes = [7, 5, 6, 3] })).toMatch(/Two nodes at one place/)
})

test('blocked: an older floor version, a missing section, a load in another direction', () => {
  expect(blocked(() => {}, { newerUpload: 'later.accdb' })).toMatch(/older version of L02: later\.accdb/)
  expect(blocked((f, r) => { r.elements[0].section = null })).toMatch(/FM9-F1 has no slab section/)
  expect(blocked((f) => { f.shell_loads[0].direction = 'Global-X' })).toMatch(/only Gravity and Z/)
})

test('no opening area is written: the model already has its opening objects', () => {
  const { floor, run } = sample()
  floor.openings = [{ uid: 'O1', vertices: rect(160, 40, 200, 80) }]
  run.elements = [run.elements[0]]                        // the slab under the hole stays in the model
  expect(checkEtabsModel({ ...floor, plan_segments: [] }, run)).toEqual([])
  const m = buildEtabsModel(floor, run)
  expect(m.areas.map((a) => [a.id, a.opening])).toEqual([['FM9-F1', false]])
  expect(m.nodes).toHaveLength(4)
})
