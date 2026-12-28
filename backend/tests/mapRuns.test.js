// Step 7: the level mapping routes against a real test database and a FAKE mesh service (mapHelpers.js).
import request from 'supertest'
import { setupDb, loggedInAgent } from './helpers.js'
import { buildApp } from '../src/app.js'
import { insertFloor } from '../src/models/floorModel.js'
import { withTransaction } from '../src/db.js'
import { fake, client, floorJson } from './mapHelpers.js'

let db, app, owner, other, projectA, projectB, f1, f2, f3, fOther
beforeAll(async () => {
  db = await setupDb()
  app = buildApp({ db, meshClient: client })
  owner = await loggedInAgent(request, app, 'owner@example.com')
  other = await loggedInAgent(request, app, 'other@example.com')
  projectA = (await owner.post('/api/projects').send({ name: 'A' })).body.project.id
  projectB = (await owner.post('/api/projects').send({ name: 'B' })).body.project.id
  const otherProject = (await other.post('/api/projects').send({ name: 'theirs' })).body.project.id
  const add = (projectId, label, off) => withTransaction(db, (c) => insertFloor(c, projectId, floorJson(label, off), 0))
  f1 = await add(projectA, 'P02', 0)
  f2 = await add(projectA, 'P03', 0.1)
  f3 = await add(projectB, 'X01', 0)            // the same user, another project
  fOther = await add(otherProject, 'P02', 0)    // another user
})
afterAll(async () => { await db.end() })

describe('level mapping', () => {
  let sourceRunId

  test('nothing to copy from until another level has a successful run', async () => {
    expect((await owner.get(`/api/floors/${f2}/map-sources`)).body.sources).toEqual([])
    const r = await owner.post(`/api/floors/${f1}/mesh-runs`).send({ params: { target_size: 300, snap_tol: 100 } })
    expect(r.status).toBe(201)
    sourceRunId = r.body.run.id
    const s = (await owner.get(`/api/floors/${f2}/map-sources`)).body.sources
    expect(s).toHaveLength(1)
    expect(s[0]).toMatchObject({ floor_id: f1, story_label: 'P02', run_id: sourceRunId })
    expect((await owner.get(`/api/floors/${f1}/map-sources`)).body.sources).toEqual([])   // never lists itself
  })

  test('layout check says same / differs and names the difference', async () => {
    fake.sameLayout = true
    let r = await owner.get(`/api/floors/${f2}/layout-check?source_floor_id=${f1}`)
    expect(r.status).toBe(200)
    expect(r.body).toMatchObject({ same: true, differences: [], source_story: 'P02' })
    fake.sameLayout = false
    r = await owner.get(`/api/floors/${f2}/layout-check?source_floor_id=${f1}`)
    expect(r.body.same).toBe(false)
    expect(r.body.differences[0]).toMatch(/column C1/)
    fake.sameLayout = true
  })

  test('layout check refuses a bad id, itself, another project and another user', async () => {
    expect((await owner.get(`/api/floors/${f2}/layout-check`)).status).toBe(400)
    expect((await owner.get(`/api/floors/${f2}/layout-check?source_floor_id=abc`)).status).toBe(400)
    expect((await owner.get(`/api/floors/${f2}/layout-check?source_floor_id=${f2}`)).status).toBe(400)
    expect((await owner.get(`/api/floors/${f2}/layout-check?source_floor_id=${f3}`)).status).toBe(400)
    expect((await owner.get(`/api/floors/${f2}/layout-check?source_floor_id=${fOther}`)).status).toBe(404)
    expect((await other.get(`/api/floors/${f2}/layout-check?source_floor_id=${f1}`)).status).toBe(404)
  })

  test('copying stores a normal run that remembers where it came from', async () => {
    const r = await owner.post(`/api/floors/${f2}/runs/map`).send({ source_run_id: sourceRunId })
    expect(r.status).toBe(201)
    const run = r.body.run
    expect(run.status).toBe('SUCCEEDED')
    expect(run.floor_id).toBe(f2)
    expect(run.params.mapping).toMatchObject({ source_run_id: sourceRunId, source_floor_id: f1, source_story: 'P02', max_node_move_in: 0.1, nodes_moved: 2 })
    expect(run.nodes).toHaveLength(4)
    expect(run.elements.map((e) => e.nodes)).toEqual([[1, 2, 3, 4]])           // same topology
    expect(run.nodes[0].x).toBeCloseTo(0.1 + 0 - 0, 5)                          // the fake moved every node by 0.1
    const call = fake.mapCalls.at(-1)
    expect(call).toMatchObject({ a: 'P02', b: 'P03' })
    expect(call.params.target_size).toBe(300)                                   // the source run's settings travel with it
    const hist = await owner.get(`/api/floors/${f2}/mesh-runs`)
    expect(hist.body.runs.map((x) => x.id)).toContain(run.id)
    expect((await owner.get(`/api/floors/${f1}/mesh-runs`)).body.runs).toHaveLength(1)   // the source floor is untouched
  })

  test('a different layout is a 409 with the reason, and nothing is stored', async () => {
    fake.sameLayout = false
    const before = (await owner.get(`/api/floors/${f2}/mesh-runs`)).body.runs.length
    const r = await owner.post(`/api/floors/${f2}/runs/map`).send({ source_run_id: sourceRunId })
    expect(r.status).toBe(409)
    expect(r.body.error).toMatch(/layout differs/)
    expect(r.body.mapping.layout.same).toBe(false)
    expect((await owner.get(`/api/floors/${f2}/mesh-runs`)).body.runs).toHaveLength(before)
    fake.sameLayout = true
  })

  test('a copy that would break a rule is a 409 too', async () => {
    fake.mapStatus = 'REJECTED'
    const r = await owner.post(`/api/floors/${f2}/runs/map`).send({ source_run_id: sourceRunId })
    expect(r.status).toBe(409)
    fake.mapStatus = 'SUCCEEDED'
  })

  test('ownership: another user, another project, the same floor, a bad id', async () => {
    const url = (f) => `/api/floors/${f}/runs/map`
    expect((await other.post(url(f2)).send({ source_run_id: sourceRunId })).status).toBe(404)      // not their floor
    const theirs = (await other.post(`/api/floors/${fOther}/mesh-runs`).send({ params: {} })).body.run.id
    expect((await owner.post(url(f2)).send({ source_run_id: theirs })).status).toBe(404)           // not their run
    expect((await owner.post(url(f1)).send({ source_run_id: sourceRunId })).status).toBe(400)      // a floor onto itself
    const inB = (await owner.post(`/api/floors/${f3}/mesh-runs`).send({ params: {} })).body.run.id
    expect((await owner.post(url(f2)).send({ source_run_id: inB })).status).toBe(400)              // another project
    for (const bad of [undefined, 'abc', -1]) {
      expect((await owner.post(url(f2)).send({ source_run_id: bad })).status).toBe(400)
    }
  })
})
