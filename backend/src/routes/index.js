// ---------------------------------------------------------------------------
// routes/index.js - every URL in one place (19.5 Router pattern).
//
//   PUBLIC
//   GET    /api/health
//   POST   /api/auth/register            {email, password}  -> sets the jwt cookie
//   POST   /api/auth/login               {email, password}  -> sets the jwt cookie
//   POST   /api/auth/logout
//
//   PROTECTED (requireAuth runs first)
//   GET    /api/auth/me
//   GET    /api/projects                 POST /api/projects
//   GET    /api/projects/:projectId      PATCH / DELETE same URL
//   POST   /api/projects/:projectId/uploads     multipart "file" = the .accdb
//   POST   /api/projects/:projectId/column-list multipart "file" = the P3D model .accdb, only its columns are kept
//   POST   /api/projects/:projectId/openings    multipart "file" = the ETABS text model .$et / .e2k, only its slab openings are kept
//   GET    /api/floors/:floorId          DELETE same URL
//   GET    /api/floors/:floorId/mesh-runs?page=0
//   POST   /api/floors/:floorId/mesh-runs       {params, auto_tune, parent_run_id, column_source: GRAVITY | P3D, openings: [uid]}
//   POST   /api/floors/:floorId/mesh-jobs       same body, answers at once; the run works in the background
//   GET    /api/mesh-jobs/active         the user's run that is working now, or null
//   GET    /api/mesh-jobs/:jobId         DELETE same URL = cancel
//   POST   /api/floors/:floorId/runs/map       {source_run_id}  copy a mesh from another level (same layout only)
//   GET    /api/floors/:floorId/layout-check?source_floor_id=&source_run_id=    read-only: same layout?
//   GET    /api/floors/:floorId/map-sources     levels with a successful run to copy from
//   GET    /api/mesh-runs/compare?a=&b=
//   GET    /api/mesh-runs/:runId         DELETE same URL
//   GET    /api/mesh-runs/:runId/export.xlsx
//   GET    /api/mesh-runs/:runId/export.etabs.json   csi-model/1 file, or 409 with the reasons
//   POST   /api/mesh-runs/:runId/explain
// ---------------------------------------------------------------------------
import { Router } from 'express'
import multer from 'multer'
import asyncHandler from '../middleware/asyncHandler.js'
import requireAuth from '../middleware/requireAuth.js'
import { makeAuthController } from '../controllers/authController.js'
import { makeProjectController } from '../controllers/projectController.js'
import { makeFloorController } from '../controllers/floorController.js'
import { makeMeshRunController } from '../controllers/meshRunController.js'

// The upload stays in memory: the parser needs a Buffer, and nothing should
// be written to the server's disk (Render's disk is wiped on every deploy).
const upload = multer({ storage: multer.memoryStorage(), limits: { fileSize: 60 * 1024 * 1024 } })

// :id must be a positive integer - "abc" would otherwise reach Postgres and
// come back as a 500 instead of a 404.
function idParam(router, name) {
  router.param(name, (req, res, next, value) => {
    if (!/^\d+$/.test(value)) return res.status(404).json({ error: `${name} not found` })
    next()
  })
}

export function buildRouter({ db, meshClient }) {
  const r = Router()
  const a = asyncHandler
  const auth = makeAuthController(db)
  const projects = makeProjectController(db)
  const floors = makeFloorController(db)
  const runs = makeMeshRunController(db, meshClient)
  idParam(r, 'projectId'); idParam(r, 'floorId'); idParam(r, 'runId')

  r.get('/health', a(async (req, res) => {
    let dbOk = false
    try { await db.query('SELECT 1'); dbOk = true } catch { dbOk = false }
    const mesh = await meshClient.health()
    res.status(dbOk ? 200 : 503).json({ ok: dbOk, db: dbOk, mesh_service: !!mesh.ok, engine_version: mesh.engine_version || null })
  }))

  r.post('/auth/register', a(auth.register))
  r.post('/auth/login', a(auth.login))
  r.post('/auth/logout', auth.logout)

  // everything below needs a logged-in user
  r.use(requireAuth)
  r.get('/auth/me', a(auth.me))

  r.get('/projects', a(projects.index))
  r.post('/projects', a(projects.create))
  r.get('/projects/:projectId', a(projects.show))
  r.patch('/projects/:projectId', a(projects.update))
  r.delete('/projects/:projectId', a(projects.destroy))
  r.post('/projects/:projectId/uploads', upload.single('file'), a(floors.upload))

  r.post('/projects/:projectId/column-list', upload.single('file'), a(floors.uploadColumns))

  r.post('/projects/:projectId/openings', upload.single('file'), a(floors.uploadOpenings))

  r.get('/floors/:floorId', a(floors.show))
  r.delete('/floors/:floorId', a(floors.destroy))
  r.get('/floors/:floorId/mesh-runs', a(runs.index))
  r.post('/floors/:floorId/mesh-runs', a(runs.create))
  r.post('/floors/:floorId/mesh-jobs', a(runs.startJob))
  r.get('/mesh-jobs/active', a(runs.activeJob))
  r.get('/mesh-jobs/:jobId', a(runs.showJob))
  r.delete('/mesh-jobs/:jobId', a(runs.cancelJob))

  r.post('/floors/:floorId/runs/map', a(runs.mapFrom))
  r.get('/floors/:floorId/layout-check', a(runs.layoutCheck))
  r.get('/floors/:floorId/map-sources', a(runs.mapSources))

  r.get('/mesh-runs/compare', a(runs.compare))      // before /:runId so "compare" is not read as an id
  r.get('/mesh-runs/:runId', a(runs.show))
  r.delete('/mesh-runs/:runId', a(runs.destroy))
  r.get('/mesh-runs/:runId/export.xlsx', a(runs.exportXlsx))
  r.get('/mesh-runs/:runId/export.etabs.json', a(runs.exportModel))
  r.post('/mesh-runs/:runId/explain', a(runs.explain))
  return r
}
