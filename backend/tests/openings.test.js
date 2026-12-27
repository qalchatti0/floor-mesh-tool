// Slab openings from the ETABS text model: parser, upload, which floor gets which, runs, copy, old runs.
import fs from 'node:fs'
import request from 'supertest'
import ExcelJS from 'exceljs'
import { setupDb, loggedInAgent, GRAVITY_ACCDB } from './helpers.js'
import { buildApp } from '../src/app.js'
import { insertFloor, getFloorJson } from '../src/models/floorModel.js'
import { parseEtabsText } from '../src/parser/etabsText.js'
import { readAccessTables } from '../src/parser/accessReader.js'
import { buildFloors } from '../src/parser/buildFloors.js'
import { areaOnSlab, entryForFloor, matchOpenings, polygonArea, sameOutline, wallCores, sidesOf,
  CORE_COUNT_MIN_AREA, DEFAULT_ON_MIN_AREA, DEFAULT_ON_MIN_RATIO } from '../src/services/openingList.js'
import { withTransaction } from '../src/db.js'
import { client, fake, floorJson } from './mapHelpers.js'

const ET = GRAVITY_ACCDB.replace(/\.accdb$/, '.$et')

const rect = (x, y, w, h) => [[x, y], [x + w, y], [x + w, y + h], [x, y + h]]

// A text model: each opening is { story: [ids] } over named rectangles.
function etabs(shapes, assigns, unit = 'IN') {
  const out = [`$ CONTROLS`, `  UNITS  "KIP"  "${unit}"  "F"  `, '$ STORIES - IN SEQUENCE FROM TOP',
    '  STORY "P02"  HEIGHT 100 ', '  STORY "P03"  HEIGHT 100 ', '  STORY "Base"  ELEV 0 ', '$ POINT COORDINATES']
  const areas = ['$ AREA CONNECTIVITIES']
  let n = 0
  for (const [id, v] of Object.entries(shapes)) {
    const ids = v.map((p) => { n++; out.push(`  POINT "${n}"  ${p[0]} ${p[1]} `); return `"${n}"` })
    areas.push(`  AREA "${id}"  FLOOR  ${v.length}  ${ids.join('  ')}  ${v.map(() => 0).join('  ')}  `)
  }
  const lines = ['$ AREA ASSIGNS', ...assigns.map(([id, story, words = 'OPENING "Yes"']) => `  AREAASSIGN  "${id}"  "${story}"  ${words}  `)]
  return [...out, ...areas, ...lines, '$ END OF MODEL FILE'].join('\r\n')
}

const SHAPES = { A1: rect(100, 100, 100, 100), A2: rect(300, 100, 40, 40), A3: rect(1150, 100, 200, 100), A4: rect(2000, 0, 100, 100) }
const MODEL = etabs(SHAPES, [['A1', 'P02'], ['A2', 'P02'], ['A3', 'P02'], ['A4', 'P02'], ['A9', 'P02'],
  ['A1', 'P03'], ['A2', 'P02', 'CARDINALPT "MIDDLE"'], ['A1', 'L09']])

describe('reading the text model', () => {
  test('openings by story, over several assign lines; unreadable ones are named', () => {
    const { stories, fileErrors } = parseEtabsText(MODEL)
    expect(fileErrors).toEqual([])
    expect(stories.P02.openings.map((o) => o.uid)).toEqual(['A1', 'A2', 'A3', 'A4'])
    expect(stories.P02.openings[0].vertices).toEqual(rect(100, 100, 100, 100))
    expect(stories.P02.unread).toEqual([{ uid: 'A9', reason: 'the file has no AREA line for it' }])
    expect(stories.P03.openings.map((o) => o.uid)).toEqual(['A1'])
    expect(stories.Base).toEqual({ openings: [], unread: [], wall: [] })
    const panel = parseEtabsText(etabs({ W1: rect(0, 0, 10, 10) }, [['W1', 'P02']]).replace('"W1"  FLOOR', '"W1"  PANEL'))
    expect(panel.stories.P02).toEqual({ openings: [], unread: [], wall: ['W1'] })
    const split = parseEtabsText(etabs({ A1: rect(0, 0, 10, 10) }, [['A1', 'P02', 'CARDINALPT "TOP"'], ['A1', 'P02']]))
    expect(split.stories.P02.openings).toHaveLength(1)
  })
  test('other length units and other files are refused', () => {
    expect(parseEtabsText(etabs(SHAPES, [['A1', 'P02']], 'FT')).fileErrors[0]).toMatch(/FT length units/)
    expect(parseEtabsText('hello').fileErrors[0]).toMatch(/not an ETABS text model/)
  })
  const real = fs.existsSync(ET) ? test : test.skip
  real('the real Gravity model and its export agree on the openings per level', () => {
    const { stories } = parseEtabsText(fs.readFileSync(ET, 'utf8'))
    expect([stories.P02.openings.length, stories.L03.openings.length]).toEqual([17, 31])
    const { stories: floors } = buildFloors(readAccessTables(fs.readFileSync(GRAVITY_ACCDB)), {}, { stories: ['P02', 'L03'] })
    expect(Object.fromEntries(floors.map((f) => [f.story_label, f.unshaped_openings]))).toEqual({ P02: 17, L03: 31 })
  })
})

describe('which openings belong to a floor', () => {
  test('the area on the slab counts overlapping slab objects once and follows a notch', () => {
    const o = rect(0, 0, 100, 100)
    expect(areaOnSlab(o, [rect(0, 0, 60, 100), rect(40, 0, 60, 100)])).toBeCloseTo(10000, 6)
    expect(areaOnSlab(o, [[[0, 0], [100, 0], [0, 100]]])).toBeCloseTo(5000, 6)
    expect(areaOnSlab(o, [[[-50, -50], [150, -50], [150, 150], [50, 0], [-50, 150]]])).toBeCloseTo(3750, 6)    // a V notch down to y = 0, full width from y = 75 up
  })
  test('half on the slab is enough, less is listed with the reason, small ones start unticked', () => {
    const entry = parseEtabsText(MODEL).stories.P02
    const out = entryForFloor(entry, floorJson('P02'))
    expect(out.openings.map((o) => [o.uid, o.area, o.default_on])).toEqual([['A1', 10000, false], ['A2', 1600, false]])
    expect([DEFAULT_ON_MIN_AREA, DEFAULT_ON_MIN_RATIO, CORE_COUNT_MIN_AREA]).toEqual([25000, 2, 20000])
    const at = (w) => entryForFloor({ openings: [{ uid: 'L', vertices: rect(100, 100, w, 100) }], unread: [] }, floorJson('P02')).openings[0].default_on
    expect([at(249), at(250)]).toEqual([false, true])
    expect(out.not_used.map((r) => r.uid)).toEqual(['A9', 'A3', 'A4'])
    expect(out.not_used[1].reason).toBe('only 25 % of it lies on the slab of this level')
    expect(out.not_used[2].reason).toBe('no slab of this level under it')
    const half = entryForFloor({ openings: [{ uid: 'H', vertices: rect(1150, 0, 100, 100) }], unread: [] }, floorJson('P02'))
    expect(half.openings[0].on_slab).toBe(0.5)
  })
  test('a wall core that is more than a third open starts unticked, one that is less open stays ticked', () => {
    const wall = (x1, y1, x2, y2) => ({ kind: 'WALL', x1, y1, x2, y2 })
    // a core of 600 x 400 with a 100 in door in its lower wall, and a wall 300 in away that belongs to no core
    const walls = [wall(200, 200, 400, 200), wall(500, 200, 800, 200), wall(800, 200, 800, 600), wall(800, 600, 200, 600), wall(200, 600, 200, 200), wall(1100, 200, 1100, 600)]
    const floor = {
      points: [[0, 0], [2000, 0], [2000, 900], [0, 900]].map(([x, y], i) => ({ uid: `p${i}`, x, y })),
      shells: [{ uid: 's', vertices: ['p0', 'p1', 'p2', 'p3'] }], plan_segments: [...walls, { kind: 'BEAM', x1: 0, y1: 0, x2: 2000, y2: 0 }],
    }
    expect(wallCores(walls)).toEqual([[[200, 200], [800, 200], [800, 600], [200, 600]]])
    const ticks = (...v) => entryForFloor({ openings: v.map((r, i) => ({ uid: `o${i}`, vertices: r })), unread: [] }, floor).openings.map((o) => [o.default_on, !!o.in_open_core])
    const out = rect(1300, 200, 200, 400)
    expect(ticks(rect(250, 220, 400, 150), out)).toEqual([[true, false], [true, false]])                                   // 60,000 of 240,000 sq in: a quarter
    expect(ticks(rect(250, 220, 400, 150), rect(250, 400, 400, 150), out)).toEqual([[false, true], [false, true], [true, false]])   // half of it
    expect(ticks(rect(250, 250, 532, 150))).toEqual([[true, false]])                                                       // 79,800: just under a third
    expect(ticks(rect(250, 250, 534, 150))).toEqual([[false, true]])                                                       // 80,100: just over
    expect(entryForFloor({ openings: [{ uid: 'o', vertices: out }], unread: [] }, { ...floor, plan_segments: undefined }).openings[0].default_on).toBe(true)
    // 21,000 sq in does not start ticked itself, but still counts towards the open share: 60,000 + 21,000 is over a third
    expect(ticks(rect(250, 400, 210, 100))).toEqual([[false, false]])
    expect(ticks(rect(250, 220, 400, 150), rect(250, 400, 210, 100))).toEqual([[false, true], [false, true]])
  })
  test('two walls in an L are no core, and a long outer wall beside a core does not hide it', () => {
    const wall = (x1, y1, x2, y2) => ({ kind: 'WALL', x1, y1, x2, y2 })
    const box = (x, y, w, h) => [wall(x, y, x + w, y), wall(x + w, y, x + w, y + h), wall(x + w, y + h, x, y + h), wall(x, y + h, x, y)]
    expect(wallCores([wall(0, 0, 300, 0), wall(0, 0, 0, 300)])).toEqual([])
    const cores = wallCores([wall(-3000, 0, 3000, 0), ...box(0, 140, 400, 600)])
    expect(cores.map(polygonArea)).toEqual([400 * 600])
    for (const n of [5, 10, 20]) {                       // the same outer wall drawn in pieces
      const pieces = Array.from({ length: n }, (_, i) => wall(-3000 + (6000 * i) / n, 0, -3000 + (6000 * (i + 1)) / n, 0))
      expect(wallCores([...pieces, ...box(0, 140, 400, 600)]).map(polygonArea)).toEqual([400 * 600])
    }
  })
  test('an opening with a column in it starts unticked and names the column; a drift recorder is no column', () => {
    const f = { ...floorJson('P02'), plan_columns: [{ uid: '7', label: 'C226', section: 'COL', x: 600, y: 400 }, { uid: '8', label: 'D1', section: 'DriftRecorder', x: 200, y: 200 }] }
    const vertices = rect(500, 300, 400, 200), free = rect(100, 100, 200, 400)
    const [a, b] = entryForFloor({ openings: [{ uid: 'A134', vertices }, { uid: 'A1', vertices: free }], unread: [] }, f).openings
    expect([a.default_on, a.columns_inside]).toEqual([false, ['C226']])
    expect([b.default_on, b.columns_inside]).toEqual([true, undefined])
  })
  test('a column on any side or corner of an opening does not stand in it, one strictly inside does', () => {
    const inside = (vertices, x, y) => entryForFloor({ openings: [{ uid: 'o', vertices }], unread: [] },
      { ...floorJson('P02'), plan_columns: [{ uid: '7', label: 'C1', section: 'COL', x, y }] }).openings[0]
    const box = rect(500, 300, 400, 200)
    // bottom, top, left, right, a corner, and 0.005 in inside the outline
    for (const [x, y] of [[700, 300], [700, 500], [500, 400], [900, 400], [500, 300], [700, 300.005], [500.005, 400]]) {
      expect([x, y, inside(box, x, y).default_on, inside(box, x, y).columns_inside]).toEqual([x, y, true, undefined])
    }
    for (const [x, y] of [[700, 400], [700, 300.02]]) expect([inside(box, x, y).default_on, inside(box, x, y).columns_inside]).toEqual([false, ['C1']])
  })
  test('the same in an opening that is not a rectangle', () => {
    const shape = [[200, 100], [300, 100], [300, 300], [600, 300], [600, 400], [200, 400]]   // an L
    const inside = (x, y) => entryForFloor({ openings: [{ uid: 'o', vertices: shape }], unread: [] },
      { ...floorJson('P02'), plan_columns: [{ uid: '7', label: 'C1', section: 'COL', x, y }] }).openings[0].columns_inside
    expect([inside(250, 200), inside(500, 350), inside(250, 350)]).toEqual([['C1'], ['C1'], ['C1']])
    // the notch, the bottom of the long leg, the inner sides, the inner corner
    expect([inside(450, 200), inside(450, 300), inside(300, 200), inside(300, 300)]).toEqual([undefined, undefined, undefined, undefined])
  })
  const ticked = (vertices) => entryForFloor({ openings: [{ uid: 'o', vertices }], unread: [] }, floorJson('P02')).openings[0].default_on
  test('a long opening below 25,000 sq in starts unticked', () => {
    const v = rect(100, 100, 224, 91.6875)                           // 20,538 sq in, 2.44 times as long as wide
    expect(Math.round(polygonArea(v))).toBe(20538)
    expect(ticked(v)).toBe(false)
  })
  test('25,000 sq in at exactly twice as long as wide starts ticked, 24,999 does not', () => {
    const v = [[300, 300], [350, 400], [550, 300], [500, 200]]       // turned, on whole numbers: 25,000 sq in, 2 to 1
    expect(polygonArea(v)).toBe(25000)
    expect(sidesOf(v)[0] / sidesOf(v)[1]).toBeCloseTo(2, 9)
    expect(ticked(v)).toBe(true)
    const w = Math.sqrt(24999 / 2)
    expect(ticked(rect(100, 100, 2 * w, w))).toBe(false)
  })
  test('a large opening less than twice as long as wide starts unticked', () => {
    const w = Math.sqrt(60000 / 1.9)
    expect(ticked(rect(100, 100, 1.9 * w, w))).toBe(false)
  })
  test('a rotated opening gets the same answer as a straight one', () => {
    const turn = (v) => { const c = Math.cos(Math.PI / 6), s = Math.sin(Math.PI / 6); return v.map(([x, y]) => [200 + c * x - s * y, 200 + s * x + c * y]) }
    for (const [ratio, on] of [[2.5, true], [1.9, false]]) {
      const w = Math.sqrt(60000 / ratio), v = rect(0, 0, ratio * w, w)
      expect([ticked(v.map(([x, y]) => [x + 100, y + 100])), ticked(turn(v))]).toEqual([on, on])
      expect(sidesOf(turn(v))[0]).toBeCloseTo(ratio * w, 6)
    }
  })
  test('the same outline from any corner, either way round, within 1 in', () => {
    const a = rect(0, 0, 50, 80)
    expect(sameOutline(a, [a[2], a[1], a[0], a[3]])).toBe(true)
    expect(sameOutline(a, a.map(([x, y]) => [x + 0.9, y]))).toBe(true)
    expect(sameOutline(a, a.map(([x, y]) => [x + 1.1, y]))).toBe(false)
    expect(matchOpenings([{ vertices: a }, { vertices: a }], [{ uid: 't', vertices: a }]).map((o) => o.uid)).toEqual(['t'])
  })
})

// records every floor the mesh service is given
const sent = { mesh: [], map: [], layout: [] }
const spy = {
  ...client,
  async mesh(floor, params, auto) { sent.mesh.push(floor); return { ...(await client.mesh(floor, params, auto)), ...sent.answer } },
  async map(a, m, b, params) { sent.map.push([a, b]); return client.map.call(this, a, m, b, params) },
  async layout(a, b) { sent.layout.push([a, b]); return client.layout(a, b) },
}

let db, app, owner, other, project, f1, f2
beforeAll(async () => {
  db = await setupDb()
  app = buildApp({ db, meshClient: spy })
  owner = await loggedInAgent(request, app, 'owner@example.com')
  other = await loggedInAgent(request, app, 'other@example.com')
  project = (await owner.post('/api/projects').send({ name: 'A' })).body.project.id
  const add = (label) => withTransaction(db, (c) => insertFloor(c, project, floorJson(label), 0))
  f1 = await add('P02'); f2 = await add('P03')
})
afterAll(async () => { await db.end() })

const load = (agent, text, name = 'model.$et') => agent.post(`/api/projects/${project}/openings`).attach('file', Buffer.from(text), name)
const runOn = (floorId, body) => owner.post(`/api/floors/${floorId}/mesh-runs`).send(body)
const readme = async (runId) => {
  const x = await owner.get(`/api/mesh-runs/${runId}/export.xlsx`).buffer(true).parse((res, cb) => {
    const parts = []; res.on('data', (c) => parts.push(c)); res.on('end', () => cb(null, Buffer.concat(parts)))
  })
  const wb = new ExcelJS.Workbook()
  await wb.xlsx.load(x.body)
  const notes = {}
  wb.getWorksheet('README').eachRow((r) => { notes[r.getCell(1).value] = String(r.getCell(2).value) })
  return notes
}

// P02 has A1 and A2. P03 has A1's outline under another name, listed from another corner and the other way round.
const A1 = SHAPES.A1
const TWO = etabs({ A1, A2: SHAPES.A2, B7: [A1[2], A1[1], A1[0], A1[3]] }, [['A1', 'P02'], ['A2', 'P02'], ['B7', 'P03'], ['A1', 'L09']])
let oldRun, holed

describe('runs with openings', () => {
  test('before a list: none offered, the run sends an empty list, a uid is refused', async () => {
    expect((await owner.get(`/api/floors/${f1}`)).body.opening_list).toBeNull()
    const r = await runOn(f1, {})
    oldRun = r.body.run
    expect(sent.mesh.at(-1).openings).toEqual([])
    expect(oldRun.params.openings).toBeUndefined()
    expect((await runOn(f1, { openings: ['A1'] })).status).toBe(400)
  })

  test('upload: owner only, text models only, levels that match nothing are reported', async () => {
    expect((await load(other, TWO)).status).toBe(404)
    expect((await load(owner, TWO, 'model.accdb')).status).toBe(400)
    expect((await load(owner, etabs(SHAPES, [['A1', 'P02']], 'MM'))).body.details[0]).toMatch(/MM length units/)
    const r = await load(owner, TWO, 'model.e2k')
    expect(r.status).toBe(201)
    expect(r.body.opening_list).toMatchObject({ source_filename: 'model.e2k', levels: 3, openings: 4, floors_not_in_file: [], file_levels_not_in_project: ['L09'] })
    const p = (await owner.get(`/api/projects/${project}`)).body
    expect(p.opening_list.id).toBe(r.body.opening_list.id)
    expect(p.floors.map((f) => [f.story_label, f.opening_count]).sort()).toEqual([['P02', 2], ['P03', 1]])
    const shown = (await owner.get(`/api/floors/${f1}`)).body.opening_list
    expect(shown.openings.map((o) => [o.uid, o.default_on])).toEqual([['A1', false], ['A2', false]])
  })

  test('the ticked openings go to the engine and into the run; unknown ones are refused', async () => {
    for (const bad of [['A1', 'ZZ'], 'A1']) expect((await runOn(f1, { openings: bad })).status).toBe(400)
    expect((await runOn(f1, { params: { opening_snap: 61 } })).status).toBe(400)
    expect((await runOn(f1, { params: { opening_snap: -1 } })).status).toBe(400)
    const r = await runOn(f1, { openings: ['A1'], params: { opening_snap: 24 } })
    expect(r.status).toBe(201)
    holed = r.body.run
    expect(sent.mesh.at(-1).openings).toEqual([{ uid: 'A1', vertices: A1 }])
    expect(holed.params).toMatchObject({ opening_snap: 24, openings: { source_filename: 'model.e2k', uids: ['A1'] } })
    expect((await readme(holed.id))['Openings cut out']).toBe('A1 (1 from model.e2k)')
    expect((await readme(oldRun.id))['Openings cut out']).toBe('none')
  })

  test('what the engine could not cut is kept with the run and named in the export', async () => {
    sent.answer = { openings: { cut: ['A1'], partly: [], not_cut: ['A2'] } }
    const run = (await runOn(f1, { openings: ['A1', 'A2'] })).body.run
    sent.answer = {}
    expect(run.params.openings).toMatchObject({ uids: ['A1', 'A2'], not_cut: ['A2'], partly: [] })
    const notes = await readme(run.id)
    expect(notes['Openings cut out']).toBe('A1 (1 from model.e2k)')
    expect(notes.CHECK).toMatch(/stayed solid: A2/)
  })

  test('ticks made on an older list are refused', async () => {
    const id = (await owner.get(`/api/floors/${f1}`)).body.opening_list.id
    expect((await runOn(f1, { openings: ['A1'], opening_list_id: id })).status).toBe(201)
    expect((await runOn(f1, { openings: ['A1'], opening_list_id: Number(id) + 1 })).status).toBe(409)
  })

  test('a stored run keeps its openings after a newer list is loaded', async () => {
    await load(owner, etabs({ A1: rect(500, 500, 100, 100), B7: A1 }, [['A1', 'P02'], ['B7', 'P03']]), 'newer.$et')
    expect((await owner.get(`/api/floors/${f1}`)).body.opening_list.openings[0].vertices[0]).toEqual([500, 500])
    sent.layout = []
    await owner.get(`/api/floors/${f2}/layout-check?source_floor_id=${f1}&source_run_id=${holed.id}`)
    const [a, b] = sent.layout[0]
    expect(a.openings).toEqual([{ uid: 'A1', vertices: A1 }])
    expect(b.openings).toEqual([{ uid: 'B7', vertices: A1 }])
  })

  test('copy: the target gets its own matching openings', async () => {
    await load(owner, TWO, 'model.e2k')
    const r = await owner.post(`/api/floors/${f2}/runs/map`).send({ source_run_id: holed.id })
    expect(r.status).toBe(201)
    const [a, b] = sent.map.at(-1)
    expect(a.openings.map((o) => o.uid)).toEqual(['A1'])
    expect(b.openings.map((o) => o.uid)).toEqual(['B7'])
    expect(r.body.run.params.openings).toMatchObject({ uids: ['B7'], partly: [], not_cut: [] })
  })

  test('copy: an opening the copy leaves solid is recorded, so the export does not call it cut out', async () => {
    const map = fake.openings
    fake.openings = { cut: [], partly: [], not_cut: ['B7'] }
    const r = await owner.post(`/api/floors/${f2}/runs/map`).send({ source_run_id: holed.id })
    fake.openings = map
    expect(r.body.run.params.openings.not_cut).toEqual(['B7'])
  })

  test('copy: no match on the target sends what matches, and the engine decides', async () => {
    const both = (await runOn(f1, { openings: ['A1', 'A2'] })).body.run
    fake.mapStatus = 'REJECTED'
    const r = await owner.post(`/api/floors/${f2}/runs/map`).send({ source_run_id: both.id })
    fake.mapStatus = 'SUCCEEDED'
    expect(r.status).toBe(409)
    expect(sent.map.at(-1)[1].openings.map((o) => o.uid)).toEqual(['B7'])
  })

  test('an old run and a run without openings send none, also after a list is loaded', async () => {
    const r = await owner.post(`/api/floors/${f2}/runs/map`).send({ source_run_id: oldRun.id })
    expect(r.status).toBe(201)
    const [a, b] = sent.map.at(-1)
    expect([a.openings, b.openings]).toEqual([[], []])
    expect(r.body.run.params.openings).toBeUndefined()
    expect(r.body.run.validation_warnings.some((w) => w.kind === 'OPENING' && w.uid === 'B7' && /solid there/.test(w.reason))).toBe(true)
    sent.layout = []
    await owner.get(`/api/floors/${f2}/layout-check?source_floor_id=${f1}`)
    expect(sent.layout[0].map((f) => f.openings)).toEqual([[], []])
  })

  test('the count of openings without a shape is kept; a floor stored before has none', async () => {
    expect((await getFloorJson(db, f1)).unshaped_openings).toBeNull()
    const id = await withTransaction(db, (c) => insertFloor(c, project, { ...floorJson('P04'), unshaped_openings: 3 }, 0))
    expect((await getFloorJson(db, id)).unshaped_openings).toBe(3)
  })
})
