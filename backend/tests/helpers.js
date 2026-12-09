// Shared test setup: a real Postgres test database, wiped before each file,
// and a FAKE mesh service so these tests do not need Python running.
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { makePool } from '../src/db.js'
import { migrate } from '../scripts/migrate.js'
import { buildApp } from '../src/app.js'

const here = path.dirname(fileURLToPath(import.meta.url))
export const GRAVITY_ACCDB = path.resolve(here, '..', '..', '..', 'ETABS', '218243_20260515_Model_Main_{Gravity}_QA.accdb')
export const hasGravity = fs.existsSync(GRAVITY_ACCDB)

process.env.JWT_SECRET = process.env.JWT_SECRET || 'test-secret-not-for-production'
process.env.NODE_ENV = 'test'
delete process.env.ANTHROPIC_API_KEY
delete process.env.OPENAI_API_KEY

export async function setupDb() {
  const url = process.env.TEST_DATABASE_URL || 'postgres://fmt:fmt@localhost:5432/floor_mesh_tool_test'
  const db = makePool(url)
  await migrate(db)
  await db.query('TRUNCATE users, projects, floors, mesh_runs RESTART IDENTITY CASCADE')
  return db
}

// One element per slab: the slab polygon's bounding box as a quad. Enough to
// exercise storage, history, export and compare without the real engine.
export const fakeMeshClient = {
  async health() { return { ok: true, engine_version: 'fake' } },
  async mesh(floor, params) {
    const b = floor.bbox
    return {
      status: 'SUCCEEDED', engine_version: 'fake-1', rejection_reason: null,
      params: { target_size: params.target_size ?? 400, snap_tol: params.snap_tol ?? 150, ...params },
      nodes: [
        { local_uid: 1, x: b.x_min, y: b.y_min, is_original: false },
        { local_uid: 2, x: b.x_max, y: b.y_min, is_original: false },
        { local_uid: 3, x: b.x_max, y: b.y_max, is_original: false },
        { local_uid: 4, x: b.x_min, y: b.y_max, is_original: false },
      ],
      elements: [{ local_uid: 1, nodes: [1, 2, 3, 4], area: (b.x_max - b.x_min) * (b.y_max - b.y_min),
        parent_uid: floor.shells[0].uid, section: floor.shells[0].section }],
      metrics: { element_count: 1, area_error: 0.01, columns_total: floor.plan_columns.length, columns_on_node: 0,
        segments_total: floor.plan_segments.length, segments_fully_on_edges: 0, bad_elements: 0, min_angle_deg: 90 },
      validation_warnings: [{ kind: 'SNAP', uid: 'COLUMN 1', reason: 'fake warning' }],
    }
  },
}

export function makeTestApp(db) {
  return buildApp({ db, meshClient: fakeMeshClient })
}

// register a user and return a supertest agent that keeps its cookie
export async function loggedInAgent(request, app, email) {
  const agent = request.agent(app)
  const r = await agent.post('/api/auth/register').send({ email, password: 'correct-horse-9' })
  if (r.status !== 201) throw new Error('register failed: ' + JSON.stringify(r.body))
  return agent
}
