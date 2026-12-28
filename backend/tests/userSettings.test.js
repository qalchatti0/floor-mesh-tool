// Step 8: the three user settings through the run route (validation and pass-through), fake mesh service.
import request from 'supertest'
import { setupDb, loggedInAgent } from './helpers.js'
import { buildApp } from '../src/app.js'
import { insertFloor } from '../src/models/floorModel.js'
import { withTransaction } from '../src/db.js'
import { fake, client, floorJson } from './mapHelpers.js'

let db, app, owner, f1
beforeAll(async () => {
  db = await setupDb()
  app = buildApp({ db, meshClient: client })
  owner = await loggedInAgent(request, app, 'owner@example.com')
  const projectId = (await owner.post('/api/projects').send({ name: 'A' })).body.project.id
  f1 = await withTransaction(db, (c) => insertFloor(c, projectId, floorJson('P02', 0), 0))
})
afterAll(async () => { await db.end() })

describe('user settings (step 8)', () => {
  const run = (p) => owner.post(`/api/floors/${f1}/mesh-runs`).send({ params: { target_size: 300, snap_tol: 100, ...p } })

  test('valid values pass through to the engine', async () => {
    const r = await run({ mesh_core_slab: false, edge_max_side: 300, min_strip: 50 })
    expect(r.status).toBe(201)
    expect(fake.meshCalls.at(-1)).toMatchObject({ mesh_core_slab: false, edge_max_side: 300, min_strip: 50 })
    await run({ edge_max_side: 1000, min_strip: 400, mesh_core_slab: true })
    expect(fake.meshCalls.at(-1)).toMatchObject({ mesh_core_slab: true, edge_max_side: 1000, min_strip: 400 })
  })

  test('left out, they are not sent (the engine default applies)', async () => {
    await run({})
    const p = fake.meshCalls.at(-1)
    expect(p).not.toHaveProperty('mesh_core_slab')
    expect(p).not.toHaveProperty('edge_max_side')
    expect(p).not.toHaveProperty('min_strip')
  })

  test('out of range or the wrong type is a 400', async () => {
    for (const bad of [{ edge_max_side: 299 }, { edge_max_side: 1001 }, { edge_max_side: 'abc' }, { min_strip: 49 },
      { min_strip: 401 }, { min_strip: 'x' }, { mesh_core_slab: 'yes' }, { mesh_core_slab: 1 }]) {
      const r = await run(bad)
      expect(r.status).toBe(400)
    }
  })
})

describe('slab edge tolerance and left-out slab parts', () => {
  const url = () => `/api/floors/${f1}/mesh-runs`

  test('they reach the engine and come back with the run, even when the engine does not echo them', async () => {
    const r = await owner.post(url()).send({ params: { edge_tol: 0, exclude_slab_uids: ['S9', 7] } })
    expect(r.status).toBe(201)
    expect(fake.meshCalls.at(-1)).toMatchObject({ edge_tol: 0, exclude_slab_uids: ['S9', '7'] })
    const shown = (await owner.get(`/api/mesh-runs/${r.body.run.id}`)).body.run
    expect(shown.params).toMatchObject({ edge_tol: 0, exclude_slab_uids: ['S9', '7'] })
  })

  test('edge_tol accepts 0 to 120 only; left out it is not sent', async () => {
    expect((await owner.post(url()).send({ params: { edge_tol: 120 } })).status).toBe(201)
    for (const bad of [-1, 121, 'x']) {
      const r = await owner.post(url()).send({ params: { edge_tol: bad } })
      expect(r.status).toBe(400)
      expect(r.body.error).toMatch(/Slab edge tolerance must be between 0 and 120 in/)
    }
    await owner.post(url()).send({ params: { edge_tol: '' } })
    expect(fake.meshCalls.at(-1)).not.toHaveProperty('edge_tol')
  })

  test('a copy to another level passes them on, with the parts and columns of that level in the same place', async () => {
    const projectId = (await owner.post('/api/projects').send({ name: 'B' })).body.project.id
    // two slabs per level, side by side; the second is left out. Uids differ from level to level.
    const level = (label, tag) => {
      const f = floorJson(label)
      const more = [[1200, 0], [1500, 0], [1500, 800], [1200, 800]].map(([x, y], k) => ({ uid: `${tag}q${k}`, label: `q${k}`, x, y, z: 0 }))
      f.points.push(...more)
      f.shells.push({ ...f.shells[0], uid: `${tag}S2`, vertices: more.map((p) => p.uid) })
      f.plan_columns[0].uid = `${tag}C1`
      return f
    }
    const add = (f) => withTransaction(db, (c) => insertFloor(c, projectId, f, 0))
    const a = await add(level('P02', 'a'))
    const b = await add(level('P03', 'b'))
    const run = (await owner.post(`/api/floors/${a}/mesh-runs`)
      .send({ params: { edge_tol: 6, exclude_slab_uids: ['aS2'], exclude_column_uids: ['aC1'] } })).body.run
    const r = await owner.post(`/api/floors/${b}/runs/map`).send({ source_run_id: run.id })
    expect(r.status).toBe(201)
    expect(fake.mapCalls.at(-1).params).toMatchObject({ edge_tol: 6, exclude_slab_uids: ['aS2', 'bS2'], exclude_column_uids: ['aC1', 'bC1'] })
    expect(r.body.run.params).toMatchObject({ edge_tol: 6, exclude_slab_uids: ['bS2'], exclude_column_uids: ['bC1'] })
  })
})
