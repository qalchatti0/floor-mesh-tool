// The P3D column list and the background runs, against a test database and a fake mesh service.
import fs from 'node:fs'
import path from 'node:path'
import request from 'supertest'
import ExcelJS from 'exceljs'
import { setupDb, loggedInAgent, GRAVITY_ACCDB } from './helpers.js'
import { buildApp } from '../src/app.js'
import { insertFloor } from '../src/models/floorModel.js'
import { insertColumnList } from '../src/models/columnListModel.js'
import { compareColumns } from '../src/services/columnList.js'
import { withTransaction } from '../src/db.js'
import { client, floorJson } from './mapHelpers.js'

const P3D_ACCDB = path.join(path.dirname(GRAVITY_ACCDB), '218243_20260915_Model_P3D Main_QA.accdb')
const col = (uid, x, y, section = 'COL') => ({ uid, label: uid, section, x, y, pt_i_uid: null, pt_j_uid: null })

// a mesh service whose runs wait until the test lets them end
const gate = { hold: false, release: null, cancelled: [], floors: [] }
const slow = {
  ...client,
  async mesh(floor, params, auto, jobId) {
    gate.floors.push(floor)
    if (gate.hold && jobId) await new Promise((r) => { gate.release = r })
    return client.mesh(floor, params, auto)
  },
  async cancel(id) { gate.cancelled.push(id); gate.release?.(); return true },
}

let db, app, owner, other, project, f1, f2
beforeAll(async () => {
  db = await setupDb()
  app = buildApp({ db, meshClient: slow })
  owner = await loggedInAgent(request, app, 'owner@example.com')
  other = await loggedInAgent(request, app, 'other@example.com')
  project = (await owner.post('/api/projects').send({ name: 'A' })).body.project.id
  const add = (label) => withTransaction(db, (c) => insertFloor(c, project, floorJson(label), 0))
  f1 = await add('P02'); f2 = await add('P03')
})
afterAll(async () => { await db.end() })

async function ended(id) {
  for (let k = 0; k < 100; k++) {
    const { job } = (await owner.get(`/api/mesh-jobs/${id}`)).body
    if (job.state !== 'RUNNING') return job
    await new Promise((r) => setTimeout(r, 20))
  }
  throw new Error('the job did not end')
}

describe('comparing the two column lists', () => {
  test('same place, moved, only in one model: every Gravity column is accounted for', () => {
    const g = [col('a', 0, 0), col('b', 500, 0), col('c', 900, 0), col('d', 0, 0, 'DriftRecorder')]
    const p = [col('1', 1, 0), col('2', 525, 0), col('3', 2000, 0)]
    const c = compareColumns(g, p)
    expect(c.same).toBe(1)
    expect(c.moved).toEqual([{ uid: '2', gravity_uid: 'b', distance_in: 25 }])
    expect(c.added).toEqual(['3'])
    expect(c.left_out.map((x) => [x.uid, x.moved])).toEqual([['b', true], ['c', false], ['d', false]])
    expect(c.same + c.left_out.length).toBe(g.length)
  })
})

describe('runs with the P3D columns', () => {
  test('refused while no list is loaded, and for an unknown source', async () => {
    const url = `/api/floors/${f1}/mesh-runs`
    expect((await owner.post(url).send({ column_source: 'P3D' })).status).toBe(400)
    expect((await owner.post(url).send({ column_source: 'OTHER' })).status).toBe(400)
    expect((await owner.get(`/api/floors/${f1}`)).body.column_list).toBeNull()
  })

  test('the engine gets the P3D columns, and the run keeps them after a newer list is loaded', async () => {
    const put = (sha, x) => insertColumnList(db, project, { source_filename: `${sha}.accdb`, source_sha256: sha,
      stories: { P02: { columns: [col('9', x, 400), col('far', 5000, 400)], unread: [] } } })
    await put('one', 620)
    const r = await owner.post(`/api/floors/${f1}/mesh-runs`).send({ column_source: 'P3D', params: {} })
    expect(r.status).toBe(201)
    expect(gate.floors.at(-1).plan_columns.map((c) => c.uid)).toEqual(['9'])
    expect(r.body.run.params.columns).toMatchObject({ source: 'P3D', source_filename: 'one.accdb', count: 1 })
    expect(r.body.run.column_compare.left_out[0]).toMatchObject({ uid: 'C1', moved: true })
    // on the slab of THIS level or not: the one outside is named, not dropped silently
    const shown = (await owner.get(`/api/floors/${f1}`)).body.column_list
    expect(shown.columns.map((c) => c.uid)).toEqual(['9'])
    expect(shown.rejected).toMatchObject([{ uid: 'far', x: 5000 }])
    await put('two', 640)
    expect((await owner.get(`/api/floors/${f1}`)).body.column_list.columns[0].x).toBe(640)
    expect((await owner.get(`/api/mesh-runs/${r.body.run.id}`)).body.run.plan_columns[0].x).toBe(620)
  })

  test('export and copy use the columns of the run', async () => {
    const run = (await owner.post(`/api/floors/${f1}/mesh-runs`).send({ column_source: 'P3D', params: {} })).body.run
    const x = await owner.get(`/api/mesh-runs/${run.id}/export.xlsx`).buffer(true).parse((res, cb) => {
      const parts = []; res.on('data', (c) => parts.push(c)); res.on('end', () => cb(null, Buffer.concat(parts)))
    })
    const wb = new ExcelJS.Workbook()
    await wb.xlsx.load(x.body)
    const notes = {}
    wb.getWorksheet('README').eachRow((r) => { notes[r.getCell(1).value] = String(r.getCell(2).value) })
    expect(notes.Columns).toMatch(/1 columns of the P3D model two.accdb/)
    expect(notes['Import into']).toMatch(/Gravity/)
    expect(notes.CHECK).toMatch(/^1 of these columns/)
    // P03 is not in the P3D file: the copy and its check are refused, not done with the Gravity columns
    expect((await owner.post(`/api/floors/${f2}/runs/map`).send({ source_run_id: run.id })).status).toBe(400)
    expect((await owner.get(`/api/floors/${f2}/layout-check?source_floor_id=${f1}&source_run_id=${run.id}`)).status).toBe(400)
  })

  test('a level the P3D file does not hold is refused, not meshed with other columns', async () => {
    const r = await owner.post(`/api/floors/${f2}/mesh-runs`).send({ column_source: 'P3D' })
    expect(r.status).toBe(400)
    expect(r.body.error).toMatch(/no columns on P03/)
  })

  test('without a source the Gravity columns are used', async () => {
    const r = await owner.post(`/api/floors/${f1}/mesh-runs`).send({})
    expect(gate.floors.at(-1).plan_columns.map((c) => c.uid)).toEqual(['C1'])
    expect(r.body.run.params.columns.source).toBe('GRAVITY')
  })

  const both = fs.existsSync(P3D_ACCDB) ? test : test.skip
  both('the real exports: P3D columns are tested against the Gravity slab (L03 85, not the 71 on the P3D slab)', async () => {
    await owner.post(`/api/projects/${project}/uploads`).field('stories', 'P02,L03').attach('file', GRAVITY_ACCDB)
    const r = await owner.post(`/api/projects/${project}/column-list`).attach('file', P3D_ACCDB)
    expect(r.status).toBe(201)
    const { floors } = (await owner.get(`/api/projects/${project}`)).body
    const real = (s) => floors.find((f) => f.story_label === s && f.column_count > 1)
    expect([real('P02').p3d_column_count, real('L03').p3d_column_count]).toEqual([139, 85])
    // no left-out column may be called missing when the P3D file has one there
    const l03 = (await owner.get(`/api/floors/${real('L03').id}`)).body.column_list
    for (const c of l03.compare.left_out.filter((x) => !x.moved)) {
      expect(l03.rejected.some((q) => q.x !== undefined && Math.hypot(q.x - c.x, q.y - c.y) < 3)).toBe(false)
    }
    expect((await other.post(`/api/projects/${project}/column-list`).attach('file', P3D_ACCDB)).status).toBe(404)
  })
})

describe('background runs', () => {
  test('a job reports itself, blocks a second one, and stores its run', async () => {
    gate.hold = true
    const s = await owner.post(`/api/floors/${f1}/mesh-jobs`).send({})
    expect(s.status).toBe(202)
    expect(s.body.job).toMatchObject({ state: 'RUNNING', story_label: 'P02', floor_id: f1 })
    expect((await owner.get('/api/mesh-jobs/active')).body.job.id).toBe(s.body.job.id)
    expect((await other.get('/api/mesh-jobs/active')).body.job).toBeNull()
    expect((await other.get(`/api/mesh-jobs/${s.body.job.id}`)).status).toBe(404)
    expect((await other.delete(`/api/mesh-jobs/${s.body.job.id}`)).status).toBe(404)
    const second = await owner.post(`/api/floors/${f2}/mesh-jobs`).send({})
    expect(second.status).toBe(409)
    expect(second.body.error).toMatch(/P02 is still being meshed/)
    gate.release()
    const j = await ended(s.body.job.id)
    expect(j.state).toBe('DONE')
    expect((await owner.get(`/api/mesh-runs/${j.run_id}`)).body.run.params.run_seconds).toBeGreaterThanOrEqual(0)
    expect((await owner.get('/api/mesh-jobs/active')).body.job).toBeNull()
  })

  test('a cancelled run stops the engine and stores nothing', async () => {
    gate.hold = true
    const count = async () => (await owner.get(`/api/floors/${f2}/mesh-runs`)).body.runs.length
    const before = await count()
    const id = (await owner.post(`/api/floors/${f2}/mesh-jobs`).send({})).body.job.id
    expect((await owner.delete(`/api/mesh-jobs/${id}`)).body.job.state).toBe('CANCELLED')
    expect(gate.cancelled).toContain(id)
    expect((await ended(id)).state).toBe('CANCELLED')
    expect(await count()).toBe(before)
    gate.hold = false
    const again = await owner.post(`/api/floors/${f2}/mesh-jobs`).send({})      // the next run can start at once
    expect(again.status).toBe(202)
    expect((await ended(again.body.job.id)).state).toBe('DONE')
  })
})
