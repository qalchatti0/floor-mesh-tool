import { assertFloorOwner, getFloorJson, getFloorProjectId } from '../models/floorModel.js'
import * as Runs from '../models/meshRunModel.js'
import * as Lists from '../models/columnListModel.js'
import { compareColumns, entryForFloor, withColumns } from '../services/columnList.js'
import { matchColumns, matchShells } from '../services/leftOut.js'
import * as OpeningLists from '../models/openingListModel.js'
import { entryForFloor as openingsForFloor, matchOpenings, withOpenings } from '../services/openingList.js'
import { makeMeshJobs } from '../services/meshJobs.js'
import { withTransaction } from '../db.js'
import { buildWorkbook } from '../export/etabsTables.js'
import { buildEtabsModel, checkEtabsModel } from '../export/etabsModel.js'
import { complete, buildExplainPrompt } from '../ai/provider.js'
import ExpressError from '../utils/ExpressError.js'

// settings the engine's answer may not repeat; the run stores them all the same
const KEPT = ['edge_tol', 'exclude_slab_uids']
const kept = (params) => Object.fromEntries(KEPT.filter((k) => params?.[k] !== undefined).map((k) => [k, params[k]]))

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
  // how far an opening's sides may move out to a column or wall line, in inches (0 = off, openings as modelled)
  if (body?.params?.opening_snap !== undefined && body.params.opening_snap !== '') {
    const g = Number(body.params.opening_snap)
    if (!Number.isFinite(g) || g < 0 || g > 60) throw new ExpressError('opening_snap must be a number from 0 to 60 (inches)', 400)
    p.opening_snap = g
  }
  // how far the mesh edge may stop short of the slab edge or go past it, in inches
  if (body?.params?.edge_tol !== undefined && body.params.edge_tol !== '') {
    const g = Number(body.params.edge_tol)
    if (!Number.isFinite(g) || g < 0 || g > 120) throw new ExpressError('Slab edge tolerance must be between 0 and 120 in.', 400)
    p.edge_tol = g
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
  for (const k of ['exclude_sections', 'exclude_column_sections', 'exclude_column_uids', 'exclude_slab_uids']) {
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

// The columns a new run meshes with: the floor's own, or those of the project's P3D export.
async function chooseColumns(db, floor, source) {
  if (source !== 'P3D') return { floor, columns: { source: 'GRAVITY', count: floor.plan_columns.length } }
  const list = await Lists.currentEntry(db, floor.project_id, floor.story_label)
  if (!list) throw new ExpressError('no P3D model export is loaded in this project', 400)
  if (!list.entry) throw new ExpressError(`the P3D export ${list.source_filename} has no columns on ${floor.story_label}`, 400)
  const entry = entryForFloor(list.entry, floor)
  return { floor: withColumns(floor, entry),
    columns: { source: 'P3D', list_id: list.id, source_filename: list.source_filename, count: entry.columns.length } }
}

// The openings a new run cuts out: the ticked ones of the current list. No uids = none.
async function chooseOpenings(db, floor, uids, listId) {
  if (uids === undefined || uids === null) return { openings: [], record: null }
  if (!Array.isArray(uids)) throw new ExpressError('openings must be a list of opening names', 400)
  const wanted = [...new Set(uids.map(String))]
  if (!wanted.length) return { openings: [], record: null }
  const list = await OpeningLists.currentEntry(db, floor.project_id, floor.story_label)
  if (!list) throw new ExpressError('no ETABS text model is loaded in this project, so there is no opening to cut out', 400)
  if (listId !== undefined && listId !== null && String(listId) !== String(list.id)) throw new ExpressError('another ETABS text model was loaded meanwhile: reload the page and check the ticked openings', 409)
  const offered = new Map(list.entry ? openingsForFloor(list.entry, floor).openings.map((o) => [o.uid, o]) : [])
  const unknown = wanted.filter((u) => !offered.has(u))
  if (unknown.length) throw new ExpressError(`not an opening of ${floor.story_label} in ${list.source_filename}: ${unknown.join(', ')}`, 400)
  return { openings: wanted.map((u) => offered.get(u)), record: { list_id: list.id, source_filename: list.source_filename, uids: wanted } }
}

// The openings a stored run was made with. A run without the field had none.
async function openingsOfRun(db, floor, run) {
  const o = run.params?.openings
  if (!o?.uids?.length) return []
  const entry = await OpeningLists.entryOfList(db, floor.project_id, o.list_id, floor.story_label)
  const by = new Map((entry?.openings || []).map((q) => [q.uid, q]))
  if (!o.uids.every((u) => by.has(u))) throw new ExpressError('the opening list of this run is gone', 409)
  return o.uids.map((u) => by.get(u))
}

// For a copy: this level's openings that are the source run's openings, from the current list.
async function matchingOpenings(db, floor, sourceOpenings) {
  const list = await OpeningLists.currentEntry(db, floor.project_id, floor.story_label)
  const openings = matchOpenings(sourceOpenings, list?.entry?.openings || [])
  const used = new Set(openings.map((o) => o.uid))
  const solid = list?.entry ? openingsForFloor(list.entry, floor).openings.filter((o) => !used.has(o.uid)).map((o) => o.uid) : []
  return { openings, solid, record: openings.length ? { list_id: list.id, source_filename: list.source_filename, uids: openings.map((o) => o.uid) } : null }
}

// the run's params with the openings it was made with, and which of them the mesh left solid (none = no field)
function recordOpenings(params, record, result) {
  const { openings, ...rest } = params
  return record ? { ...rest, openings: { ...record, partly: result.openings?.partly || [], not_cut: result.openings?.not_cut || [] } } : rest
}

// The floor with the columns and the openings a stored run was made with.
async function floorOfRun(db, floorId, run) {
  const stored = await getFloorJson(db, floorId)
  const floor = withOpenings(stored, await openingsOfRun(db, stored, run))
  const c = run.params?.columns
  if (c?.source !== 'P3D') return floor
  const entry = await Lists.entryOfList(db, floor.project_id, c.list_id, floor.story_label)
  if (!entry) throw new ExpressError('the P3D column list of this run is gone', 409)
  return withColumns(floor, entryForFloor(entry, floor))
}

// A later upload of the same level in the same project makes this floor's meshes old.
async function newerUploadOf(db, floorId) {
  const { rows } = await db.query(
    `SELECT n.source_filename FROM floors f JOIN floors n
        ON n.project_id = f.project_id AND n.story_label = f.story_label AND n.id > f.id
      WHERE f.id = $1 ORDER BY n.id DESC LIMIT 1`, [floorId])
  return rows[0]?.source_filename ?? null
}

export function makeMeshRunController(db, meshClient) {
  const jobs = makeMeshJobs(meshClient)

  // a stored run, plus the P3D columns it was made with and what they leave out (the plan draws both)
  async function fullRun(runId) {
    const run = await Runs.getRun(db, runId)
    if (run.params?.columns?.source === 'P3D') {
      run.plan_columns = (await floorOfRun(db, run.floor_id, run)).plan_columns
      run.column_compare = compareColumns((await getFloorJson(db, run.floor_id)).plan_columns, run.plan_columns)
    }
    return run
  }

  // everything about a requested run that can be refused, checked before any work starts
  async function prepare(req) {
    const floorId = Number(req.params.floorId)
    await assertFloorOwner(db, req.user.id, floorId)
    const params = cleanParams(req.body)
    const source = req.body?.column_source ?? 'GRAVITY'
    if (!['GRAVITY', 'P3D'].includes(source)) throw new ExpressError('column_source must be GRAVITY or P3D', 400)
    const parentId = req.body?.parent_run_id ? Number(req.body.parent_run_id) : null
    if (parentId) {
      const parent = await Runs.assertRunOwner(db, req.user.id, parentId)
      if (parent.floorId !== floorId) throw new ExpressError('parent run belongs to another floor', 400)
    }
    const stored = await getFloorJson(db, floorId)
    const { openings, record } = await chooseOpenings(db, stored, req.body?.openings, req.body?.opening_list_id)
    const { floor, columns } = await chooseColumns(db, stored, source)
    return { floorId, floor: withOpenings(floor, openings), columns, openings: record, params, parentId, autoTune: !!req.body?.auto_tune }
  }

  // mesh and store; job = null for the plain request. Returns the run id, or null when the job was cancelled.
  async function meshAndStore(p, job = null) {
    const t0 = Date.now()
    const result = await meshClient.mesh(p.floor, p.params, p.autoTune, job ? job.id : null)
    if (job) {
      if (job.state !== 'RUNNING') return null         // cancelled: nothing is stored
      job.storing = true
    }
    // the run records its columns, openings and time inside its params (no schema change)
    result.params = recordOpenings({ ...kept(p.params), ...(result.params || p.params), columns: p.columns, run_seconds: Math.round((Date.now() - t0) / 100) / 10 }, p.openings, result)
    return withTransaction(db, (client) =>
      Runs.insertRun(client, p.floorId, { params: p.params, auto_tune: p.autoTune, parent_run_id: p.parentId }, result))
  }

  return {
    async startJob(req, res) {
      const p = await prepare(req)
      const lastSeconds = await Runs.lastRunSeconds(db, p.floorId, p.autoTune)
      const job = jobs.start({ userId: req.user.id, floorId: p.floorId, story: p.floor.story_label, autoTune: p.autoTune, lastSeconds },
        (j) => meshAndStore(p, j))
      res.status(202).json({ job })
    },
    async activeJob(req, res) {
      res.json({ job: jobs.activeOf(req.user.id) })
    },
    async showJob(req, res) {
      res.json({ job: jobs.get(req.user.id, req.params.jobId) })
    },
    async cancelJob(req, res) {
      res.json({ job: await jobs.cancel(req.user.id, req.params.jobId) })
    },
    async create(req, res) {
      const runId = await meshAndStore(await prepare(req))
      res.status(201).json({ run: await fullRun(runId) })
    },
    // Copy the mesh of a run on another level of this project onto this floor (same layout only).
    async mapFrom(req, res) {
      const floorId = Number(req.params.floorId)
      await assertFloorOwner(db, req.user.id, floorId)
      const sourceId = req.body?.source_run_id
      if (!/^\d+$/.test(String(sourceId ?? ''))) throw new ExpressError('source_run_id must be a mesh run id', 400)
      const src = await Runs.assertRunOwner(db, req.user.id, sourceId)     // someone else's run: 404
      const [ownB] = await mapFloors(db, req.user.id, floorId, src.floorId)
      const source = await Runs.getRun(db, src.runId)
      const floorA = await floorOfRun(db, src.floorId, source)
      const { floor: withCols, columns } = await chooseColumns(db, ownB, source.params?.columns?.source)     // the same kind of column list as the source run
      const { openings, record, solid } = await matchingOpenings(db, ownB, floorA.openings)
      const floorB = withOpenings(withCols, openings)
      if (source.status !== 'SUCCEEDED') throw new ExpressError('only a succeeded run can be copied', 400)
      // uids are unique in the model, so both levels' left-out items go to the engine in one list
      const slabs = matchShells(floorA, source.params?.exclude_slab_uids, ownB)
      const cols = matchColumns(floorA.plan_columns, source.params?.exclude_column_uids, floorB.plan_columns)
      const sent = { ...source.params }
      if (slabs.uids.length) sent.exclude_slab_uids = [...new Set([...source.params.exclude_slab_uids, ...slabs.uids])]
      if (cols.length) sent.exclude_column_uids = [...new Set([...source.params.exclude_column_uids, ...cols])]
      const result = await meshClient.map(floorA, { nodes: source.nodes, elements: source.elements }, floorB, sent)
      if (result.status === 'FAILED') throw new ExpressError(result.rejection_reason, 502)
      if (result.status !== 'SUCCEEDED') {      // layout differs, or the copy would break a rule: nothing is stored
        return res.status(409).json({ error: result.rejection_reason, mapping: result.mapping || null })
      }
      if (solid.length) {
        result.validation_warnings = [...(result.validation_warnings || []), { kind: 'OPENING', uid: solid.join(', '), reason: 'opening(s) of this level that the copied run does not cut out: the slab is solid there' }]
      }
      if (slabs.missing.length) {
        result.validation_warnings = [...(result.validation_warnings || []), { kind: 'SHELL', uid: slabs.missing.join(', '), reason: 'slab part(s) left out on the copied level with no matching part here: nothing was left out for them' }]
      }
      // this level's own uids are stored, so the plan shades the right parts
      const own = { ...kept(source.params), ...(source.params?.exclude_slab_uids && { exclude_slab_uids: slabs.uids }) }
      // the new run records where it came from inside its params (no schema change)
      result.params = { ...recordOpenings({ ...result.params, ...own, ...(source.params?.exclude_column_uids && { exclude_column_uids: cols }) }, record, result), columns, mapping: { source_run_id: src.runId, source_floor_id: src.floorId, ...result.mapping } }
      const runId = await withTransaction(db, (client) => Runs.insertRun(client, floorId, { params: result.params, auto_tune: false, parent_run_id: null }, result))
      res.status(201).json({ run: await fullRun(runId) })
    },
    // Read-only: can the mesh of another level be copied here? Which of its items differ?
    async layoutCheck(req, res) {
      const sourceFloorId = req.query.source_floor_id
      if (!/^\d+$/.test(String(sourceFloorId ?? ''))) throw new ExpressError('query source_floor_id must be a floor id', 400)
      let [floorB, floorA] = await mapFloors(db, req.user.id, Number(req.params.floorId), sourceFloorId)
      // with a run id: compare the columns that run used, as the copy will
      const sourceRunId = req.query.source_run_id
      if (sourceRunId !== undefined) {
        if (!/^\d+$/.test(String(sourceRunId))) throw new ExpressError('query source_run_id must be a mesh run id', 400)
        const src = await Runs.assertRunOwner(db, req.user.id, sourceRunId)
        if (src.floorId !== Number(sourceFloorId)) throw new ExpressError('that run belongs to another level', 400)
        const run = await Runs.getRun(db, src.runId)
        floorA = await floorOfRun(db, src.floorId, run)
        const { openings } = await matchingOpenings(db, floorB, floorA.openings)
        floorB = withOpenings((await chooseColumns(db, floorB, run.params?.columns?.source)).floor, openings)
      } else {
        floorA = withOpenings(floorA)
        floorB = withOpenings(floorB)
      }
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
      res.json({ run: await fullRun(req.params.runId) })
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
      const floor = await floorOfRun(db, floorId, run)
      const buf = await buildWorkbook(floor, run)
      const safe = floor.story_label.replace(/[^A-Za-z0-9]+/g, '_')
      res.setHeader('Content-Type', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
      res.setHeader('Content-Disposition', `attachment; filename="mesh_${safe}_run${runId}.xlsx"`)
      res.send(Buffer.from(buf))
    },
    // The csi-model/1 file for the CSI bridge, or 409 with every reason it cannot be written.
    async exportModel(req, res) {
      const { runId, floorId } = await Runs.assertRunOwner(db, req.user.id, req.params.runId)
      const run = await Runs.getRun(db, runId)
      if (run.status !== 'SUCCEEDED') throw new ExpressError('only a succeeded run can be exported', 400)
      const floor = await floorOfRun(db, floorId, run)
      const problems = checkEtabsModel(floor, run, { newerUpload: await newerUploadOf(db, floorId) })
      if (problems.length) throw new ExpressError('this run cannot be exported as an ETABS model', 409, problems)
      const safe = floor.story_label.replace(/[^A-Za-z0-9]+/g, '_')
      res.setHeader('Content-Disposition', `attachment; filename="mesh_${safe}_run${runId}.csi.json"`)
      res.json(buildEtabsModel(floor, run))
    },
    async explain(req, res) {
      const { runId, floorId } = await Runs.assertRunOwner(db, req.user.id, req.params.runId)
      const run = await Runs.getRun(db, runId)
      const floor = await floorOfRun(db, floorId, run)
      const { system, prompt } = buildExplainPrompt(floor, run)
      const out = await complete({ system, prompt, maxTokens: 400 })
      if (out.text) await Runs.saveExplanation(db, runId, out.text, out.provider)
      // provider 'none' = no key or the provider failed; the UI shows the raw warnings instead
      res.json({ explanation: out.text, provider: out.provider, model: out.model })
    },
  }
}
