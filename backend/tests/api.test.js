import fs from 'node:fs'
import request from 'supertest'
import ExcelJS from 'exceljs'
import { setupDb, makeTestApp, loggedInAgent, hasGravity, GRAVITY_ACCDB } from './helpers.js'
import { readAccessTables } from '../src/parser/accessReader.js'
import { buildFloors } from '../src/parser/buildFloors.js'

let db
let app
beforeAll(async () => { db = await setupDb(); app = makeTestApp(db) })
afterAll(async () => { await db.end() })

describe('auth', () => {
  test('register sets an httpOnly cookie and /me answers', async () => {
    const agent = request.agent(app)
    const r = await agent.post('/api/auth/register').send({ email: 'Qusay@Example.com', password: 'correct-horse-9' })
    expect(r.status).toBe(201)
    expect(r.headers['set-cookie'][0]).toMatch(/jwt=.*HttpOnly/)
    const me = await agent.get('/api/auth/me')
    expect(me.body.user.email).toBe('Qusay@Example.com')
  })
  test('email is case-insensitive: the same address in lower case is a duplicate (409)', async () => {
    const r = await request(app).post('/api/auth/register').send({ email: 'qusay@example.com', password: 'correct-horse-9' })
    expect(r.status).toBe(409)
  })
  test('wrong password and unknown email get the SAME message', async () => {
    const a = await request(app).post('/api/auth/login').send({ email: 'qusay@example.com', password: 'nope-nope-nope' })
    const b = await request(app).post('/api/auth/login').send({ email: 'nobody@example.com', password: 'nope-nope-nope' })
    expect(a.status).toBe(401); expect(b.status).toBe(401)
    expect(a.body.error).toBe(b.body.error)
  })
  test('a protected route without a cookie is 401', async () => {
    expect((await request(app).get('/api/projects')).status).toBe(401)
  })
  test('logout overwrites the cookie with an expired one', async () => {
    const r = await request(app).post('/api/auth/logout')
    expect(r.headers['set-cookie'][0]).toMatch(/jwt=;/)
  })
})

describe('projects, upload, runs', () => {
  let owner
  let other
  let projectId
  let floorId
  let runId

  beforeAll(async () => {
    owner = await loggedInAgent(request, app, 'owner@example.com')
    other = await loggedInAgent(request, app, 'other@example.com')
  })

  test('create and list a project', async () => {
    const r = await owner.post('/api/projects').send({ name: 'Bellevue 218243' })
    expect(r.status).toBe(201)
    projectId = r.body.project.id
    const list = await owner.get('/api/projects')
    expect(list.body.projects.map((p) => p.name)).toContain('Bellevue 218243')
  })

  test('another user gets 404, not 403, for my project', async () => {
    expect((await other.get(`/api/projects/${projectId}`)).status).toBe(404)
  })

  test('a non-numeric id is a 404, not a 500', async () => {
    expect((await owner.get('/api/projects/abc')).status).toBe(404)
  })

  test('compare with a missing or non-numeric run id is a 400, not a 500', async () => {
    expect((await owner.get('/api/mesh-runs/compare?a=abc&b=1')).status).toBe(400)
    expect((await owner.get('/api/mesh-runs/compare?a=1')).status).toBe(400)
  })

  ;(hasGravity ? test : test.skip)('upload the real Gravity export (one story) and read it back unchanged', async () => {
    const r = await owner.post(`/api/projects/${projectId}/uploads`)
      .field('stories', 'L06 (T3)')
      .attach('file', GRAVITY_ACCDB)
    expect(r.status).toBe(201)
    expect(r.body.floors).toHaveLength(1)
    floorId = r.body.floors[0].id

    // Roadmap acceptance 5: persist -> re-read -> re-serialize = the parser's own output
    const back = (await owner.get(`/api/floors/${floorId}`)).body.floor
    const direct = buildFloors(readAccessTables(fs.readFileSync(GRAVITY_ACCDB)),
      { source_filename: back.source_filename, source_sha256: back.source_sha256 }, { stories: ['L06 (T3)'] }).stories[0]
    const strip = (f) => { const { id, project_id, run_count, ...rest } = f; return JSON.parse(JSON.stringify(rest)) }
    const sortBy = (k) => (a, b) => String(a[k]).localeCompare(String(b[k]))
    for (const f of [back, direct]) {
      f.points.sort(sortBy('uid')); f.shells.sort(sortBy('uid')); f.plan_columns.sort(sortBy('uid'))
      f.plan_segments.sort(sortBy('uid')); f.slab_props.sort(sortBy('section'))
    }
    expect(strip(back)).toEqual(strip(direct))
  })

  ;(hasGravity ? test : test.skip)('run, history, compare, export, explain', async () => {
    const a = await owner.post(`/api/floors/${floorId}/mesh-runs`).send({ params: { target_size: 400, snap_tol: 150 } })
    expect(a.status).toBe(201)
    runId = a.body.run.id
    const b = await owner.post(`/api/floors/${floorId}/mesh-runs`).send({
      params: { target_size: 350, snap_tol: 120, line_edits: [{ axis: 'X', coordinate: 100, edit_type: 'ADD' }] },
      parent_run_id: runId,
    })
    expect(b.body.run.parent_run_id).toBe(runId)
    expect(b.body.run.line_edits).toEqual([{ axis: 'X', coordinate: 100, edit_type: 'ADD' }])

    const hist = await owner.get(`/api/floors/${floorId}/mesh-runs`)
    expect(hist.body.runs.map((r) => r.id)).toEqual([b.body.run.id, runId])   // newest first

    const cmp = await owner.get(`/api/mesh-runs/compare?a=${runId}&b=${b.body.run.id}`)
    expect(cmp.body.a.params.target_size).toBe(400)

    const x = await owner.get(`/api/mesh-runs/${runId}/export.xlsx`).buffer(true).parse((res, cb) => {
      const chunks = []; res.on('data', (c) => chunks.push(c)); res.on('end', () => cb(null, Buffer.concat(chunks)))
    })
    expect(x.status).toBe(200)
    const wb = new ExcelJS.Workbook()
    await wb.xlsx.load(x.body)
    expect(wb.worksheets.map((w) => w.name)).toEqual(expect.arrayContaining(['Floor Object Connectivity', 'Point Object Connectivity']))
    expect(wb.getWorksheet('Floor Object Connectivity').getRow(1).getCell(1).value).toBe('TABLE:  Floor Object Connectivity')

    const ex = await owner.post(`/api/mesh-runs/${runId}/explain`)
    expect(ex.body.provider).toBe('none')         // no key in tests -> graceful fallback, not an error

    expect((await other.get(`/api/mesh-runs/${runId}`)).status).toBe(404)

    // opening growth (grid-bend-1.6): 0-20 % passes through to the engine, anything else is refused
    const g = await owner.post(`/api/floors/${floorId}/mesh-runs`).send({ params: { target_size: 400, snap_tol: 150, opening_growth: 10 } })
    expect(g.status).toBe(201)
    expect(g.body.run.params.opening_growth).toBe(10)
    for (const bad of [-1, 20.5, 'abc']) {
      const r = await owner.post(`/api/floors/${floorId}/mesh-runs`).send({ params: { opening_growth: bad } })
      expect(r.status).toBe(400)
    }
  })

  ;(hasGravity ? test : test.skip)('deleting the floor removes its runs (cascade)', async () => {
    expect((await owner.delete(`/api/floors/${floorId}`)).status).toBe(204)
    expect((await owner.get(`/api/mesh-runs/${runId}`)).status).toBe(404)
  })
})
