// ---------------------------------------------------------------------------
// meshRunModel.js - the run layer. Append-only: a run is written once and
// never edited, except for attaching the AI explanation afterwards.
// A mesh run NEVER writes into the as-parsed tables (Step 4 invariant).
// ---------------------------------------------------------------------------
import ExpressError from '../utils/ExpressError.js'

export async function assertRunOwner(db, userId, runId) {
  const { rows } = await db.query(
    `SELECT r.id, r.floor_id FROM mesh_runs r
       JOIN floors f ON f.id = r.floor_id
       JOIN projects p ON p.id = f.project_id
      WHERE r.id = $1 AND p.user_id = $2`, [runId, userId])
  if (!rows[0]) throw new ExpressError('mesh run not found', 404)
  return { runId: Number(rows[0].id), floorId: Number(rows[0].floor_id) }
}

/**
 * Store one engine result.
 * IN : client (inside a transaction), floorId, request {params, auto_tune, parent_run_id},
 *      result (the mesh service's JSON)
 * OUT: new run id
 */
export async function insertRun(client, floorId, request, result) {
  const p = result.params || request.params || {}
  const m = result.metrics || null
  const status = result.status || 'FAILED'
  const { rows: [run] } = await client.query(
    `INSERT INTO mesh_runs (floor_id, parent_run_id, tolerance_t, target_size_in, params, auto_tuned, status,
                            rejection_reason, element_count, area_error, metrics, tuning, validation_warnings, engine_version)
     VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14) RETURNING id`,
    [floorId, request.parent_run_id || null, Number(p.snap_tol ?? 0), Number(p.target_size ?? 1),
      JSON.stringify(p), !!request.auto_tune, status, result.rejection_reason || null,
      m ? m.element_count : null, m ? m.area_error : null, m ? JSON.stringify(m) : null,
      result.tuning ? JSON.stringify(result.tuning) : null,
      JSON.stringify(result.validation_warnings || []), result.engine_version || 'unknown'])
  const runId = run.id

  for (const e of p.line_edits || []) {
    await client.query(
      `INSERT INTO mesh_run_line_edits (mesh_run_id, axis, coordinate, edit_type) VALUES ($1,$2,$3,$4)
       ON CONFLICT DO NOTHING`, [runId, e.axis, e.coordinate, e.edit_type])
  }
  if (status !== 'SUCCEEDED') return Number(runId)

  const N = result.nodes
  await client.query(
    `INSERT INTO mesh_points (mesh_run_id, local_uid, x, y, is_original)
     SELECT $1, * FROM unnest($2::int[], $3::float8[], $4::float8[], $5::bool[])`,
    [runId, N.map((n) => n.local_uid), N.map((n) => n.x), N.map((n) => n.y), N.map((n) => !!n.is_original)])

  // parent shell uid -> shells.id, and section -> thickness: the property-inheritance
  // lookup, done once per run with two small maps.
  const { rows: shells } = await client.query('SELECT id, etabs_uid FROM shells WHERE floor_id = $1', [floorId])
  const shellId = new Map(shells.map((s) => [s.etabs_uid, s.id]))
  const { rows: props } = await client.query('SELECT section_name, thickness_in FROM slab_props WHERE floor_id = $1', [floorId])
  const thick = new Map(props.map((s) => [s.section_name, s.thickness_in]))
  const E = result.elements
  await client.query(
    `INSERT INTO mesh_shells (mesh_run_id, local_uid, p1, p2, p3, p4, area, section_name, thickness_in, parent_shell_id)
     SELECT $1, * FROM unnest($2::int[], $3::int[], $4::int[], $5::int[], $6::int[], $7::float8[], $8::text[], $9::float8[], $10::bigint[])`,
    [runId, E.map((e) => e.local_uid), E.map((e) => e.nodes[0]), E.map((e) => e.nodes[1]), E.map((e) => e.nodes[2]),
      E.map((e) => e.nodes[3]), E.map((e) => e.area), E.map((e) => e.section),
      E.map((e) => (thick.has(e.section) ? thick.get(e.section) : null)),
      E.map((e) => shellId.get(String(e.parent_uid)) || null)])
  return Number(runId)
}

// Run History - newest first, paginated (the 19.8 skip/limit idea, in SQL).
export async function listRuns(db, floorId, page = 0, perPage = 20) {
  const { rows } = await db.query(
    `SELECT id, parent_run_id, status, rejection_reason, element_count, area_error, target_size_in,
            tolerance_t, auto_tuned, engine_version, created_at, metrics, params,
            jsonb_array_length(validation_warnings) AS warning_count,
            explanation IS NOT NULL AS has_explanation
       FROM mesh_runs WHERE floor_id = $1
      ORDER BY created_at DESC, id DESC
      LIMIT $2 OFFSET $3`, [floorId, perPage, page * perPage])
  return rows
}

// Level mapping: for every OTHER floor of the same project, its newest successful run.
export async function listMapSources(db, floorId) {
  const { rows } = await db.query(
    `SELECT DISTINCT ON (f.id) f.id AS floor_id, f.story_label, r.id AS run_id, r.element_count, r.created_at
       FROM floors f JOIN mesh_runs r ON r.floor_id = f.id AND r.status = 'SUCCEEDED'
      WHERE f.project_id = (SELECT project_id FROM floors WHERE id = $1) AND f.id <> $1
      ORDER BY f.id, r.created_at DESC, r.id DESC`, [floorId])
  return rows.map((r) => ({ ...r, floor_id: Number(r.floor_id), run_id: Number(r.run_id) }))
}

// How long the last run of this floor took, for the progress line (null = never timed).
export async function lastRunSeconds(db, floorId, autoTune) {
  const { rows } = await db.query(
    `SELECT (params->>'run_seconds')::float8 AS s FROM mesh_runs
      WHERE floor_id = $1 AND auto_tuned = $2 AND status = 'SUCCEEDED' AND params ? 'run_seconds'
      ORDER BY id DESC LIMIT 1`, [floorId, !!autoTune])
  return rows[0]?.s ?? null
}

export async function getRun(db, runId) {
  const { rows: [r] } = await db.query('SELECT * FROM mesh_runs WHERE id = $1', [runId])
  if (!r) throw new ExpressError('mesh run not found', 404)
  const [nodes, shells, edits] = await Promise.all([
    db.query('SELECT local_uid, x, y, is_original FROM mesh_points WHERE mesh_run_id = $1 ORDER BY local_uid', [runId]),
    db.query(`SELECT ms.local_uid, ms.p1, ms.p2, ms.p3, ms.p4, ms.area, ms.section_name, ms.thickness_in,
                     s.etabs_uid AS parent_uid
                FROM mesh_shells ms LEFT JOIN shells s ON s.id = ms.parent_shell_id
               WHERE ms.mesh_run_id = $1 ORDER BY ms.local_uid`, [runId]),
    db.query('SELECT axis, coordinate, edit_type FROM mesh_run_line_edits WHERE mesh_run_id = $1 ORDER BY id', [runId]),
  ])
  return {
    ...r,
    id: Number(r.id),
    floor_id: Number(r.floor_id),
    parent_run_id: r.parent_run_id ? Number(r.parent_run_id) : null,
    line_edits: edits.rows,
    nodes: nodes.rows,
    elements: shells.rows.map((s) => ({
      local_uid: s.local_uid, nodes: [s.p1, s.p2, s.p3, s.p4], area: s.area,
      section: s.section_name, thickness_in: s.thickness_in, parent_uid: s.parent_uid,
    })),
  }
}

export async function saveExplanation(db, runId, text, provider) {
  await db.query('UPDATE mesh_runs SET explanation = $2, explanation_provider = $3 WHERE id = $1', [runId, text, provider])
}

export async function deleteRun(db, runId) {
  await db.query('DELETE FROM mesh_runs WHERE id = $1', [runId])
}
