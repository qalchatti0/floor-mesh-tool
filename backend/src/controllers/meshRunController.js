import { assertFloorOwner, getFloorJson, getFloorProjectId } from '../models/floorModel.js'
import * as Runs from '../models/meshRunModel.js'
import { withTransaction } from '../db.js'
import { buildWorkbook } from '../export/etabsTables.js'
import { complete, buildExplainPrompt } from '../ai/provider.js'
import ExpressError from '../utils/ExpressError.js'

const NUM_KEYS = ['target_size', 'snap_tol', 'wall_snap_tol', 'min_keep_fraction']

// Accept only known parameters, as numbers. Anything else in the body is ignored.
function cleanParams(body) {
  const p = {}
  for (const k of NUM_KEYS) {
    if (body?.params?.[k] !== undefined && body.params[k] !== '') {
      const v = Number(body.params[k])
      if (!Number.isFinite(v)) throw new ExpressError(`${k} must be a number`, 400)
      p[k] = v
    }
  }
  // grid-bend-1.6: how far a slab opening's bare sides may move outward, % of its width / depth (engine default 0)
  if (body?.params?.opening_growth !== undefined && body.params.opening_growth !== '') {
    const g = Number(body.params.opening_growth)
    if (!Number.isFinite(g) || g < 0 || g > 20) throw new ExpressError('opening_growth must be a number from 0 to 20 (percent)', 400)
    p.opening_growth = g
  }
  // step 8: user settings. mesh_core_slab is a yes / no; the two sizes are in inches with the ranges the engine API enforces too
  if (body?.params?.mesh_core_slab !== undefined) {
    if (typeof body.params.mesh_core_slab !== 'boolean') throw new ExpressError('mesh_core_slab must be true or false', 400)
    p.mesh_core_slab = body.params.mesh_core_slab
  }
  for (const [k, lo, hi] of [['edge_max_side', 300, 1000], ['min_strip', 50, 400]]) {
    if (body?.params?.[k] !== undefined && body.params[k] !== '') {
      const v = Number(body.params[k])
      if (!Number.isFinite(v) || v < lo || v > hi) throw new ExpressError(`${k} must be a number from ${lo} to ${hi} (inches)`, 400)
      p[k] = v
    }
  }
  for (const k of ['exclude_sections', 'exclude_column_sections', 'exclude_column_uids']) {
    if (Array.isArray(body?.params?.[k])) p[k] = body.params[k].map(String)
  }
  const edits = body?.params?.line_edits || []
  if (!Array.isArray(edits)) throw new ExpressError('line_edits must be a list', 400)
  p.line_edits = edits.map((e) => {
    if (!['X', 'Y'].includes(e.axis) || !['ADD', 'REMOVE'].includes(e.edit_type) || !Number.isFinite(Number(e.coordinate))) {
      throw new ExpressError('each line edit needs axis X|Y, edit_type ADD|REMOVE and a numeric coordinate', 400)
    }
    return { axis: e.axis, edit_type: e.edit_type, coordinate: Number(e.coordinate) }
  })
  return p
}

// Level mapping: both floors must be the user's and in one project. Returns the two floor JSONs (target first).
async function mapFloors(db, userId, targetId, sourceFloorId) {
  await assertFloorOwner(db, userId, targetId)
  await assertFloorOwner(db, userId, sourceFloorId)
  if (Number(sourceFloorId) === targetId) throw new ExpressError('pick another level to copy from', 400)
  if ((await getFloorProjectId(db, sourceFloorId)) !== (await getFloorProjectId(db, targetId))) {
    throw new ExpressError('both levels must be in the same project', 400)
  }
  return Promise.all([getFloorJson(db, targetId), getFloorJson(db, sourceFloorId)])
}

export function makeMeshRunController(db, meshClient) {
  return {
    async create(req, res) {
      const floorId = Number(req.params.floorId)
      await assertFloorOwner(db, req.user.id, floorId)
      const params = cleanParams(req.body)
      const parentId = req.body?.parent_run_id ? Number(req.body.parent_run_id) : null
      if (parentId) {
        const parent = await Runs.assertRunOwner(db, req.user.id, parentId)
        if (parent.floorId !== floorId) throw new ExpressError('parent run belongs to another floor', 400)
      }
      const floor = await getFloorJson(db, floorId)
      const result = await meshClient.mesh(floor, params, !!req.body?.auto_tune)
      const runId = await withTransaction(db, (client) =>
        Runs.insertRun(client, floorId, { params, auto_tune: !!req.body?.auto_tune, parent_run_id: parentId }, result))
      const run = await Runs.getRun(db, runId)
      res.status(201).json({ run })
    },
    // Copy the mesh of a run on another level of this project onto this floor (same layout only).
    async mapFrom(req, res) {
      const floorId = Number(req.params.floorId)
      await assertFloorOwner(db, req.user.id, floorId)
      const sourceId = req.body?.source_run_id
      if (!/^\d+$/.test(String(sourceId ?? ''))) throw new ExpressError('source_run_id must be a mesh run id', 400)
      const src = await Runs.assertRunOwner(db, req.user.id, sourceId)     // someone else's run: 404
      const [floorB, floorA] = await mapFloors(db, req.user.id, floorId, src.floorId)
      const source = await Runs.getRun(db, src.runId)
      if (source.status !== 'SUCCEEDED') throw new ExpressError('only a succeeded run can be copied', 400)
      const result = await meshClient.map(floorA, { nodes: source.nodes, elements: source.elements }, floorB, source.params || {})
      if (result.status === 'FAILED') throw new ExpressError(result.rejection_reason, 502)
      if (result.status !== 'SUCCEEDED') {      // layout differs, or the copy would break a rule: nothing is stored
        return res.status(409).json({ error: result.rejection_reason, mapping: result.mapping || null })
      }
      // the new run records where it came from inside its params (no schema change)
      result.params = { ...result.params, mapping: { source_run_id: src.runId, source_floor_id: src.floorId, ...result.mapping } }
      const runId = await withTransaction(db, (client) => Runs.insertRun(client, floorId, { params: result.params, auto_tune: false, parent_run_id: null }, result))
      res.status(201).json({ run: await Runs.getRun(db, runId) })
    },
    // Read-only: can the mesh of another level be copied here? Which of its items differ?
    async layoutCheck(req, res) {
      const sourceFloorId = req.query.source_floor_id
      if (!/^\d+$/.test(String(sourceFloorId ?? ''))) throw new ExpressError('query source_floor_id must be a floor id', 400)
      const [floorB, floorA] = await mapFloors(db, req.user.id, Number(req.params.floorId), sourceFloorId)
      const out = await meshClient.layout(floorA, floorB)
      if (out.status === 'FAILED') throw new ExpressError(out.rejection_reason, 502)
      res.json({ source_floor_id: Number(sourceFloorId), source_story: floorA.story_label, ...out })
    },
    // The levels of this project that have a successful run to copy from.
    async mapSources(req, res) {
      await assertFloorOwner(db, req.user.id, req.params.floorId)
      res.json({ sources: await Runs.listMapSources(db, req.params.floorId) })
    },
    async index(req, res) {
      await assertFloorOwner(db, req.user.id, req.params.floorId)
      const page = Math.max(0, parseInt(req.query.page, 10) || 0)    // query values are strings
      res.json({ runs: await Runs.listRuns(db, req.params.floorId, page), page })
    },
    async show(req, res) {
      await Runs.assertRunOwner(db, req.user.id, req.params.runId)
      res.json({ run: await Runs.getRun(db, req.params.runId) })
    },
    async destroy(req, res) {
      await Runs.assertRunOwner(db, req.user.id, req.params.runId)
      await Runs.deleteRun(db, req.params.runId)
      res.status(204).end()
    },
    // Compare two runs of the SAME floor, metric by metric.
    async compare(req, res) {
      // Query values skip the router's idParam check, so test them here:
      // "?a=abc" would otherwise reach Postgres and come back as a 500.
      for (const k of ['a', 'b']) {
        if (!/^\d+$/.test(String(req.query[k] ?? ''))) throw new ExpressError(`query ${k} must be a mesh run id`, 400)
      }
      const a = await Runs.assertRunOwner(db, req.user.id, req.query.a)
      const b = await Runs.assertRunOwner(db, req.user.id, req.query.b)
      if (a.floorId !== b.floorId) throw new ExpressError('both runs must be on the same floor', 400)
      const [ra, rb] = await Promise.all([Runs.getRun(db, a.runId), Runs.getRun(db, b.runId)])
      const pick = (r) => ({ id: r.id, created_at: r.created_at, status: r.status, params: r.params, metrics: r.metrics,
        warning_count: (r.validation_warnings || []).length, auto_tuned: r.auto_tuned })
      res.json({ a: pick(ra), b: pick(rb) })
    },
    async exportXlsx(req, res) {
      const { runId, floorId } = await Runs.assertRunOwner(db, req.user.id, req.params.runId)
      const run = await Runs.getRun(db, runId)
      if (run.status !== 'SUCCEEDED') throw new ExpressError('only a succeeded run can be exported', 400)
      const floor = await getFloorJson(db, floorId)
      const buf = await buildWorkbook(floor, run)
      const safe = floor.story_label.replace(/[^A-Za-z0-9]+/g, '_')
      res.setHeader('Content-Type', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
      res.setHeader('Content-Disposition', `attachment; filename="mesh_${safe}_run${runId}.xlsx"`)
      res.send(Buffer.from(buf))
    },
    async explain(req, res) {
      const { runId, floorId } = await Runs.assertRunOwner(db, req.user.id, req.params.runId)
      const run = await Runs.getRun(db, runId)
      const floor = await getFloorJson(db, floorId)
      const { system, prompt } = buildExplainPrompt(floor, run)
      const out = await complete({ system, prompt, maxTokens: 400 })
      if (out.text) await Runs.saveExplanation(db, runId, out.text, out.provider)
      // provider 'none' = no key or the provider failed; the UI shows the raw warnings instead
      res.json({ explanation: out.text, provider: out.provider, model: out.model })
    },
  }
}
