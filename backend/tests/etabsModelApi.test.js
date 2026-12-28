// The download route, on a real Postgres with the fake mesh service.
import request from 'supertest'
import { setupDb, makeTestApp, loggedInAgent } from './helpers.js'
import { insertFloor } from '../src/models/floorModel.js'
import { withTransaction } from '../src/db.js'

let db, app, agent, projectId

const floor = (sha) => ({
  schema_version: '2.0', parse_engine_version: 't', source_filename: `${sha}.accdb`, source_sha256: sha,
  story_label: 'L02', story_elev_z: 100, bbox: { x_min: 0, x_max: 120, y_min: 0, y_max: 120 },
  points: [[1, 0, 0], [2, 120, 0], [3, 120, 120], [4, 0, 120]].map(([u, x, y]) => ({ uid: String(u), label: null, x, y, z: 100 })),
  shells: [{ uid: 'S1', label: 'F1', section: 'SLAB8', diaphragm: 'D1', vertices: ['1', '2', '3', '4'], area: 14400, computed_area: 14400, perimeter: 480 }],
  shell_loads: [], slab_props: [{ section: 'SLAB8', thickness_in: 8, material: 'C5' }],
  plan_columns: [], plan_segments: [], rejections: [], validation_warnings: [],
})
const store = (f) => withTransaction(db, (c) => insertFloor(c, projectId, f, 0))
const meshed = async (floorId) => (await agent.post(`/api/floors/${floorId}/mesh-runs`).send({})).body.run.id

beforeAll(async () => {
  db = await setupDb()
  app = makeTestApp(db)
  agent = await loggedInAgent(request, app, 'model@example.com')
  projectId = (await agent.post('/api/projects').send({ name: 'model export' })).body.project.id
})
afterAll(() => db.end())

test('download, then refused once a newer upload of the level exists; other users get 404', async () => {
  const first = await store(floor('aaa'))
  const runId = await meshed(first)

  const ok = await agent.get(`/api/mesh-runs/${runId}/export.etabs.json`)
  expect(ok.status).toBe(200)
  expect(ok.headers['content-disposition']).toBe(`attachment; filename="mesh_L02_run${runId}.csi.json"`)
  expect(ok.body.format).toBe('csi-model/1')
  expect(ok.body.areas).toEqual([expect.objectContaining({ replaces: 'S1', nodes: expect.any(Array) })])

  await store(floor('bbb'))
  const old = await agent.get(`/api/mesh-runs/${runId}/export.etabs.json`)
  expect(old.status).toBe(409)
  expect(old.body.details).toEqual([expect.stringMatching(/older version of L02: bbb\.accdb/)])

  const other = await loggedInAgent(request, app, 'other@example.com')
  expect((await other.get(`/api/mesh-runs/${runId}/export.etabs.json`)).status).toBe(404)
})
