// ---------------------------------------------------------------------------
// floorModel.js - write a parsed floor into the as-parsed tables, and read it
// back into EXACTLY the JSON shape the parser produced.
//
// That round trip is Roadmap acceptance criterion 5: persist -> re-read ->
// re-serialize gives identical JSON. tests/floorRoundTrip.test.js checks it.
//
// Bulk inserts use unnest(): one statement inserts every point of a floor.
// Row-by-row would be ~6,000 round trips for the 13-story upload.
// ---------------------------------------------------------------------------
import ExpressError from '../utils/ExpressError.js'

export async function insertFloor(client, projectId, floor, storyOrder) {
  const b = floor.bbox
  const { rows: [f] } = await client.query(
    `INSERT INTO floors (project_id, story_label, story_elev_z, story_order, source_filename, source_sha256,
                         parse_engine_version, schema_version, bbox_x_min, bbox_x_max, bbox_y_min, bbox_y_max, unshaped_openings)
     VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13) RETURNING id`,
    [projectId, floor.story_label, floor.story_elev_z, storyOrder, floor.source_filename, floor.source_sha256,
      floor.parse_engine_version, floor.schema_version, b.x_min, b.x_max, b.y_min, b.y_max, floor.unshaped_openings ?? null])
  const floorId = f.id

  // points -> map etabs uid to new row id (needed for the vertex FKs)
  const P = floor.points
  const { rows: pRows } = await client.query(
    `INSERT INTO points (floor_id, etabs_uid, label, x, y, z)
     SELECT $1, * FROM unnest($2::text[], $3::text[], $4::float8[], $5::float8[], $6::float8[])
     RETURNING id, etabs_uid`,
    [floorId, P.map((p) => p.uid), P.map((p) => p.label), P.map((p) => p.x), P.map((p) => p.y), P.map((p) => p.z)])
  const pointId = new Map(pRows.map((r) => [r.etabs_uid, r.id]))

  const S = floor.shells
  const { rows: sRows } = await client.query(
    `INSERT INTO shells (floor_id, etabs_uid, label, section_name, diaphragm, area, computed_area, perimeter)
     SELECT $1, * FROM unnest($2::text[], $3::text[], $4::text[], $5::text[], $6::float8[], $7::float8[], $8::float8[])
     RETURNING id, etabs_uid`,
    [floorId, S.map((s) => s.uid), S.map((s) => s.label), S.map((s) => s.section), S.map((s) => s.diaphragm),
      S.map((s) => s.area), S.map((s) => s.computed_area), S.map((s) => s.perimeter)])
  const shellId = new Map(sRows.map((r) => [r.etabs_uid, r.id]))

  const vs = { shell: [], seq: [], point: [] }
  for (const s of S) {
    s.vertices.forEach((u, k) => {
      const pid = pointId.get(u)
      if (!pid) throw new ExpressError(`shell ${s.uid} cites point ${u} which is not on this floor`, 400)
      vs.shell.push(shellId.get(s.uid)); vs.seq.push(k + 1); vs.point.push(pid)
    })
  }
  await client.query(
    `INSERT INTO shell_vertices (shell_id, seq, point_id)
     SELECT * FROM unnest($1::bigint[], $2::int[], $3::bigint[])`, [vs.shell, vs.seq, vs.point])

  const L = floor.shell_loads
  if (L.length) {
    await client.query(
      `INSERT INTO shell_loads (shell_id, load_pattern, direction, load_ksi)
       SELECT * FROM unnest($1::bigint[], $2::text[], $3::text[], $4::float8[])`,
      [L.map((l) => shellId.get(l.shell_uid)), L.map((l) => l.pattern), L.map((l) => l.direction), L.map((l) => l.load_ksi)])
  }
  const SP = floor.slab_props
  if (SP.length) {
    await client.query(
      `INSERT INTO slab_props (floor_id, section_name, thickness_in, material, modeling_type)
       SELECT $1, * FROM unnest($2::text[], $3::float8[], $4::text[], $5::text[])`,
      [floorId, SP.map((s) => s.section), SP.map((s) => s.thickness_in), SP.map((s) => s.material), SP.map((s) => s.modeling_type ?? null)])
  }
  const C = floor.plan_columns
  if (C.length) {
    await client.query(
      `INSERT INTO plan_columns (floor_id, etabs_uid, label, section, x, y, pt_i_uid, pt_j_uid)
       SELECT $1, * FROM unnest($2::text[], $3::text[], $4::text[], $5::float8[], $6::float8[], $7::text[], $8::text[])`,
      [floorId, C.map((c) => c.uid), C.map((c) => c.label), C.map((c) => c.section), C.map((c) => c.x), C.map((c) => c.y),
        C.map((c) => c.pt_i_uid), C.map((c) => c.pt_j_uid)])
  }
  // pt_uids is an array per row; unnest cannot take a 2-D ragged array, so
  // these go one statement per segment (fewer than 200 per floor).
  for (const g of floor.plan_segments) {
    await client.query(
      `INSERT INTO plan_segments (floor_id, kind, etabs_uid, label, x1, y1, x2, y2, pt_uids)
       VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9)`,
      [floorId, g.kind, g.uid, g.label, g.x1, g.y1, g.x2, g.y2, g.pt_uids || []])
  }
  const issues = [
    ...floor.rejections.map((r) => ['REJECTION', r]),
    ...floor.validation_warnings.map((r) => ['WARNING', r]),
  ]
  if (issues.length) {
    await client.query(
      `INSERT INTO floor_issues (floor_id, severity, kind, etabs_uid, reason)
       SELECT $1, * FROM unnest($2::text[], $3::text[], $4::text[], $5::text[])`,
      [floorId, issues.map((i) => i[0]), issues.map((i) => i[1].kind), issues.map((i) => i[1].uid), issues.map((i) => i[1].reason)])
  }
  return Number(floorId)
}

// The authorization guard for every floor route: one row only if this user
// owns the floor (3-hop join, Step 4 §4.3). Zero rows -> 404.
export async function assertFloorOwner(db, userId, floorId) {
  const { rows } = await db.query(
    `SELECT f.id FROM floors f JOIN projects p ON p.id = f.project_id
      WHERE f.id = $1 AND p.user_id = $2`, [floorId, userId])
  if (!rows[0]) throw new ExpressError('floor not found', 404)
}

// Which project a floor belongs to (level mapping only works between floors of one project).
export async function getFloorProjectId(db, floorId) {
  const { rows } = await db.query('SELECT project_id FROM floors WHERE id = $1', [floorId])
  if (!rows[0]) throw new ExpressError('floor not found', 404)
  return Number(rows[0].project_id)
}

export async function listFloors(db, projectId) {
  const { rows } = await db.query(
    `SELECT f.id, f.story_label, f.story_elev_z, f.source_filename, f.uploaded_at,
            (SELECT COUNT(*)::int FROM shells s WHERE s.floor_id = f.id)       AS shell_count,
            (SELECT COUNT(*)::int FROM plan_columns c WHERE c.floor_id = f.id) AS column_count,
            (SELECT COUNT(*)::int FROM plan_segments g WHERE g.floor_id = f.id) AS segment_count,
            (SELECT COUNT(*)::int FROM floor_issues i WHERE i.floor_id = f.id AND i.severity = 'REJECTION') AS rejection_count,
            (SELECT COUNT(*)::int FROM mesh_runs r WHERE r.floor_id = f.id)    AS run_count
       FROM floors f WHERE f.project_id = $1
      ORDER BY f.uploaded_at DESC, f.story_order ASC`, [projectId])
  return rows
}

// Re-assemble the canonical floor JSON from the tables.
export async function getFloorJson(db, floorId) {
  const { rows: [f] } = await db.query('SELECT * FROM floors WHERE id = $1', [floorId])
  if (!f) throw new ExpressError('floor not found', 404)
  const q = (sql) => db.query(sql, [floorId]).then((r) => r.rows)
  const [points, shells, verts, loads, props, cols, segs, groups, issues, runCount] = await Promise.all([
    q('SELECT id, etabs_uid, label, x, y, z FROM points WHERE floor_id = $1 ORDER BY id'),
    q('SELECT * FROM shells WHERE floor_id = $1 ORDER BY id'),
    q(`SELECT v.shell_id, v.seq, p.etabs_uid FROM shell_vertices v JOIN points p ON p.id = v.point_id
        JOIN shells s ON s.id = v.shell_id WHERE s.floor_id = $1 ORDER BY v.shell_id, v.seq`),
    q(`SELECT l.*, s.etabs_uid AS shell_uid FROM shell_loads l JOIN shells s ON s.id = l.shell_id
        WHERE s.floor_id = $1 ORDER BY l.id`),
    q('SELECT * FROM slab_props WHERE floor_id = $1 ORDER BY id'),
    q('SELECT * FROM plan_columns WHERE floor_id = $1 ORDER BY id'),
    q('SELECT * FROM plan_segments WHERE floor_id = $1 ORDER BY id'),
    q('SELECT * FROM p3d_groups WHERE floor_id = $1 ORDER BY group_index'),
    q('SELECT * FROM floor_issues WHERE floor_id = $1 ORDER BY id'),
    q('SELECT COUNT(*)::int AS n FROM mesh_runs WHERE floor_id = $1'),
  ])
  const vByShell = new Map()
  for (const v of verts) {
    if (!vByShell.has(v.shell_id)) vByShell.set(v.shell_id, [])
    vByShell.get(v.shell_id).push(v.etabs_uid)
  }
  return {
    id: Number(f.id),
    project_id: Number(f.project_id),
    run_count: runCount[0].n,
    schema_version: f.schema_version,
    source_filename: f.source_filename,
    source_sha256: f.source_sha256,
    parse_engine_version: f.parse_engine_version,
    story_label: f.story_label,
    story_elev_z: f.story_elev_z,
    st_col: null,
    unshaped_openings: f.unshaped_openings,
    bbox: { x_min: f.bbox_x_min, x_max: f.bbox_x_max, y_min: f.bbox_y_min, y_max: f.bbox_y_max },
    points: points.map((p) => ({ uid: p.etabs_uid, label: p.label, x: p.x, y: p.y, z: p.z })),
    shells: shells.map((s) => ({
      uid: s.etabs_uid, label: s.label, vertices: vByShell.get(s.id) || [], section: s.section_name,
      diaphragm: s.diaphragm, area: s.area, computed_area: s.computed_area, perimeter: s.perimeter,
    })),
    shell_loads: loads.map((l) => ({ shell_uid: l.shell_uid, pattern: l.load_pattern, direction: l.direction, load_ksi: l.load_ksi })),
    slab_props: props.map((p) => ({ section: p.section_name, thickness_in: p.thickness_in, material: p.material, modeling_type: p.modeling_type })),
    plan_columns: cols.map((c) => ({ uid: c.etabs_uid, label: c.label, section: c.section, x: c.x, y: c.y, pt_i_uid: c.pt_i_uid, pt_j_uid: c.pt_j_uid })),
    plan_segments: segs.map((g) => ({ uid: g.etabs_uid, kind: g.kind, label: g.label, x1: g.x1, y1: g.y1, x2: g.x2, y2: g.y2, pt_uids: g.pt_uids })),
    p3d_groups: groups.map((g) => ({ label: g.label, group_index: g.group_index })),
    rejections: issues.filter((i) => i.severity === 'REJECTION').map((i) => ({ kind: i.kind, uid: i.etabs_uid, reason: i.reason })),
    validation_warnings: issues.filter((i) => i.severity === 'WARNING').map((i) => ({ kind: i.kind, uid: i.etabs_uid, reason: i.reason })),
  }
}

export async function deleteFloor(db, floorId) {
  await db.query('DELETE FROM floors WHERE id = $1', [floorId])
}
