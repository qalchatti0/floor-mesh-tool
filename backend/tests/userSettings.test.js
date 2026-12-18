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
