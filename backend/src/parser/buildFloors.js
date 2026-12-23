// ---------------------------------------------------------------------------
// buildFloors.js  -  ETABS tables  ->  one canonical floor JSON per story.
//
// This is the PLAN-REDUCTION step (Roadmap §2). Everything 3-D in the export is
// reduced to what the mesher needs in plan:
//
//     floor object  -> polygon of N plan points   (N >= 3; the export spreads a
//                                                  polygon over several rows)
//     column        -> 1 plan point               (I and J collapse)
//     wall          -> 2 plan points              (the 2 of 4 corners at this story)
//     beam          -> 2 plan points
//
// Z is carried for export and never compared, sorted or searched.
//
// Every object that cannot be reduced cleanly goes into `rejections` with a
// NAMED reason. Every object that reduces but looks wrong goes into
// `validation_warnings`. Nothing is silently dropped and nothing is guessed.
//
// Pure function: no file I/O, no database. Tables in, plain objects out. That
// is what lets the same code run inside the upload route, inside a test, and
// inside the fixture script without any of them knowing about the others.
// ---------------------------------------------------------------------------

export const PARSE_ENGINE_VERSION = 'accdb-2.0'
export const SCHEMA_VERSION = '2.0'

// Walls and beams within this many inches of the X or Y axis are treated as
// axis-aligned and SNAPPED (Session 33 decision: ETABS coordinate noise reaches
// 0.0006 in; real skew starts at several inches).
export const AXIS_TOL = 0.01
// A column or wall within this distance of a slab edge still counts as "on the
// slab". Columns sit ON shell corners, so a strict inside test fails them.
export const ON_SLAB_TOL = 1.0
// Reported vs computed area: anything further apart than this is a warning.
export const AREA_WARN_REL = 0.01

// The export is inconsistent about this one column name.
function uidOf(row) {
  return String(row['Unique Name'] ?? row['UniqueName'] ?? '')
}

function round6(v) {
  return Math.round(v * 1e6) / 1e6
}

// Shoelace formula: signed area of a polygon given [{x,y}, ...] in order.
// Positive = counter-clockwise. Used for the area check and for orientation.
export function shoelaceArea(pts) {
  let a = 0
  for (let i = 0; i < pts.length; i++) {
    const p = pts[i]
    const q = pts[(i + 1) % pts.length]
    a += p.x * q.y - q.x * p.y
  }
  return a / 2
}

function polygonPerimeter(pts) {
  let s = 0
  for (let i = 0; i < pts.length; i++) {
    const p = pts[i]
    const q = pts[(i + 1) % pts.length]
    s += Math.hypot(q.x - p.x, q.y - p.y)
  }
  return s
}

// Distance from point to segment - used for "is this column on the slab edge".
function distPointToSegment(px, py, ax, ay, bx, by) {
  const dx = bx - ax
  const dy = by - ay
  const len2 = dx * dx + dy * dy
  let t = len2 === 0 ? 0 : ((px - ax) * dx + (py - ay) * dy) / len2
  t = Math.max(0, Math.min(1, t))
  return Math.hypot(px - (ax + t * dx), py - (ay + t * dy))
}

function pointInPolygon(x, y, pts) {
  let inside = false
  for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
    const a = pts[i]
    const b = pts[j]
    if ((a.y > y) !== (b.y > y)) {
      const xCross = ((b.x - a.x) * (y - a.y)) / (b.y - a.y) + a.x
      if (x < xCross) inside = !inside
    }
  }
  return inside
}

// Boundary-tolerant "is this plan point on any slab of this story".
export function onAnySlab(x, y, polygons) {
  for (const pts of polygons) {
    if (pointInPolygon(x, y, pts)) return true
    for (let i = 0; i < pts.length; i++) {
      const a = pts[i]
      const b = pts[(i + 1) % pts.length]
      if (distPointToSegment(x, y, a.x, a.y, b.x, b.y) <= ON_SLAB_TOL) return true
    }
  }
  return false
}

/**
 * Read the multi-row floor table into one record per floor object.
 *
 * THE FORMAT (this is what the August export was missing - see the handoff):
 *   the first row of a floor carries Story, FloorBay, Area and Order = 1 plus
 *   corners 1-4; each continuation row has a blank Story, the same Unique Name,
 *   Order = 2, 3, ... and the next four corners. A 123-sided slab is 31 rows.
 *
 * IN : rows of "Floor Object Connectivity"
 * OUT: Map<uid, { uid, story, label, vertexUids[], area, perimeter }>
 */
export function collectFloorObjects(rows) {
  // Sort by (uid, Order) so a shuffled table still reassembles correctly.
  const sorted = [...rows].sort((a, b) => {
    const ua = uidOf(a)
    const ub = uidOf(b)
    if (ua !== ub) return ua < ub ? -1 : 1
    return Number(a.Order || 0) - Number(b.Order || 0)
  })
  const out = new Map()
  for (const r of sorted) {
    const uid = uidOf(r)
    if (!out.has(uid)) {
      out.set(uid, { uid, story: null, label: null, vertexUids: [], area: null, perimeter: null })
    }
    const rec = out.get(uid)
    if (r.Story) {
      rec.story = String(r.Story)
      rec.label = r.FloorBay != null ? String(r.FloorBay) : null
      rec.area = r.Area != null ? Number(r.Area) : null
      rec.perimeter = r.Perimeter != null ? Number(r.Perimeter) : null
    }
    for (const k of ['UniquePt1', 'UniquePt2', 'UniquePt3', 'UniquePt4']) {
      if (r[k] != null && r[k] !== '') rec.vertexUids.push(String(r[k]))
    }
  }
  return out
}

/**
 * Build every story's floor JSON.
 *
 * IN : tables       output of readAccessTables()
 *      meta         { source_filename, source_sha256 }
 *      options      { stories: [..] optional filter,
 *                     allColumns: true keeps the columns that have no slab of THIS file under them }
 * OUT: { stories: [ floorJson, ... ], fileErrors: [ ... ] }
 */
export function buildFloors(tables, meta = {}, options = {}) {
  const fileErrors = []
  for (const t of ['Point Object Connectivity', 'Floor Object Connectivity']) {
    if (!tables[t] || tables[t].length === 0) {
      fileErrors.push(`table "${t}" is missing or empty - re-export from ETABS with this table ticked`)
    }
  }
  if (fileErrors.length) return { stories: [], fileErrors }

  // ---- lookups built once (the VBA Dictionary-before-the-loop pattern) ----
  // Points per story. ETABS gives a joint a separate UID at every story, so
  // filtering by story here is what makes plan reduction work: a column's
  // bottom joint simply is not in this story's point set.
  const pointsByStory = new Map()
  const pointStory = new Map()
  for (const r of tables['Point Object Connectivity']) {
    const story = String(r.Story)
    const uid = uidOf(r)
    if (!pointsByStory.has(story)) pointsByStory.set(story, new Map())
    pointsByStory.get(story).set(uid, {
      uid, label: r.PointBay != null ? String(r.PointBay) : null,
      x: Number(r.X), y: Number(r.Y), z: Number(r.Z),
    })
    pointStory.set(uid, story)
  }

  const sectionByArea = new Map()
  for (const r of tables['Area Assignments - Section Properties'] || []) {
    sectionByArea.set(uidOf(r), { section: String(r['Section Property']), type: String(r['Property Type']) })
  }
  const diaphragmByArea = new Map()
  for (const r of tables['Area Assignments - Summary'] || []) {
    if (r.Diaphragm) diaphragmByArea.set(uidOf(r), String(r.Diaphragm))
  }
  const loadsByArea = new Map()
  for (const r of tables['Area Load Assignments - Uniform'] || []) {
    const uid = uidOf(r)
    if (!loadsByArea.has(uid)) loadsByArea.set(uid, [])
    loadsByArea.get(uid).push({
      shell_uid: uid, pattern: String(r['Load Pattern']),
      direction: String(r.Direction), load_ksi: Number(r.Load),
    })
  }
  // Column/beam section names. Needed so recorder-only frames (section
  // "DriftRecorder" in this model) can be told apart from real columns.
  const frameSection = new Map()
  for (const r of tables['Frame Assignments - Section Properties'] || []) {
    frameSection.set(uidOf(r), String(r['Section Property']))
  }
  const slabProps = (tables['Slab Property Definitions'] || []).map((r) => ({
    section: String(r.Name),
    thickness_in: Number(r['Slab Thickness']),
    material: String(r.Material),
    modeling_type: r['Modeling Type'] != null ? String(r['Modeling Type']) : null,
  }))

  const floorObjects = collectFloorObjects(tables['Floor Object Connectivity'])

  // Area objects assigned as openings that the export gives no geometry for: counted per story, so the floor page
  // can say the level has openings that are not cut out.
  const withShape = new Set([...floorObjects.keys(), ...(tables['Wall Object Connectivity'] || []).map(uidOf)])
  const unshaped = new Map()      // story -> Set of uids
  for (const r of tables['Area Assignments - Section Properties'] || []) {
    if (String(r['Property Type']) !== 'Opening' || withShape.has(uidOf(r))) continue
    const s = String(r.Story)
    if (!unshaped.has(s)) unshaped.set(s, new Set())
    unshaped.get(s).add(uidOf(r))
  }

  // Group every object by story once.
  const byStory = (rows) => {
    const m = new Map()
    for (const r of rows || []) {
      const s = String(r.Story)
      if (!m.has(s)) m.set(s, [])
      m.get(s).push(r)
    }
    return m
  }
  const wallsByStory = byStory(tables['Wall Object Connectivity'])
  const colsByStory = byStory(tables['Column Object Connectivity'])
  const beamsByStory = byStory(tables['Beam Object Connectivity'])
  const floorsByStory = new Map()
  for (const f of floorObjects.values()) {
    if (!f.story) continue
    if (!floorsByStory.has(f.story)) floorsByStory.set(f.story, [])
    floorsByStory.get(f.story).push(f)
  }

  // Story order: the Story Definitions table lists top-down; keep that order.
  const storyOrder = (tables['Story Definitions'] || []).map((r) => String(r.Name))
  let storyNames = [...floorsByStory.keys()]
  storyNames.sort((a, b) => storyOrder.indexOf(a) - storyOrder.indexOf(b))
  if (options.stories) storyNames = storyNames.filter((s) => options.stories.includes(s))

  const stories = []
  for (const story of storyNames) {
    stories.push(buildOneStory({
      story,
      pts: pointsByStory.get(story) || new Map(),
      floorObjs: floorsByStory.get(story) || [],
      walls: wallsByStory.get(story) || [],
      cols: colsByStory.get(story) || [],
      beams: beamsByStory.get(story) || [],
      sectionByArea, diaphragmByArea, loadsByArea, slabProps, pointStory, frameSection, meta, allColumns: !!options.allColumns,
      unshapedOpenings: unshaped.get(story)?.size || 0,
    }))
  }
  return { stories, fileErrors }
}

function buildOneStory(ctx) {
  const { story, pts, floorObjs, walls, cols, beams, sectionByArea, diaphragmByArea, loadsByArea, slabProps, pointStory, frameSection, meta, allColumns, unshapedOpenings } = ctx
  const rejections = []
  const warnings = []
  const usedPoints = new Set()

  // ---------------- shells (the coarse floor objects) ----------------
  const shells = []
  const polygons = []
  for (const f of floorObjs) {
    const assign = sectionByArea.get(f.uid)
    if (assign && assign.type !== 'Slab') {
      // Openings live in the same table family. Their geometry is normally NOT in
      // this export (they are counted above); the shapes come from the ETABS text model.
      rejections.push({ kind: 'SHELL', uid: f.uid, reason: `property type ${assign.type} - not a slab, not meshed` })
      continue
    }
    const missing = f.vertexUids.filter((u) => !pts.has(u))
    if (missing.length) {
      const elsewhere = missing.filter((u) => pointStory.has(u))
      rejections.push({ kind: 'SHELL', uid: f.uid, reason: elsewhere.length === missing.length
        ? `${missing.length} vertex point(s) belong to another story - a sloped slab (ramp?), out of plan-view scope`
        : `${missing.length} vertex point(s) not found in the point table` })
      continue
    }
    // Drop a repeated consecutive vertex (closing point written twice).
    const uids = []
    for (const u of f.vertexUids) if (uids[uids.length - 1] !== u) uids.push(u)
    if (uids.length > 1 && uids[0] === uids[uids.length - 1]) uids.pop()
    if (uids.length < 3) {
      rejections.push({ kind: 'SHELL', uid: f.uid, reason: `only ${uids.length} distinct vertices - not a polygon` })
      continue
    }
    const poly = uids.map((u) => pts.get(u))
    const computed = Math.abs(shoelaceArea(poly))
    if (computed <= 0) {
      rejections.push({ kind: 'SHELL', uid: f.uid, reason: 'zero enclosed area' })
      continue
    }
    if (f.area && Math.abs(computed - f.area) / f.area > AREA_WARN_REL) {
      const pct = ((Math.abs(computed - f.area) / f.area) * 100).toFixed(1)
      warnings.push({ kind: 'SHELL', uid: f.uid,
        reason: `reported area ${f.area.toFixed(1)} in2 but its vertices enclose ${computed.toFixed(1)} in2 - ${pct}% apart` })
    }
    uids.forEach((u) => usedPoints.add(u))
    polygons.push(poly)
    shells.push({
      uid: f.uid,
      label: f.label,
      vertices: uids,
      section: assign ? assign.section : null,
      diaphragm: diaphragmByArea.get(f.uid) || null,
      area: f.area,
      computed_area: round6(computed),
      perimeter: f.perimeter != null ? f.perimeter : round6(polygonPerimeter(poly)),
    })
    if (!assign) warnings.push({ kind: 'SHELL', uid: f.uid, reason: 'no section assignment found - export the Area Assignments table' })
  }

  // ---------------- columns: 1 plan point ----------------
  const plan_columns = []
  for (const r of cols) {
    const uid = uidOf(r)
    const i = String(r.UniquePtI)
    const j = String(r.UniquePtJ)
    const here = [i, j].filter((u) => pts.has(u))
    if (here.length !== 1) {
      rejections.push({ kind: 'COLUMN', uid, reason: here.length === 0
        ? 'neither end joint is at this story'
        : 'both end joints at this story - sloped or zero-height column, out of scope' })
      continue
    }
    const p = pts.get(here[0])
    if (!allColumns && !onAnySlab(p.x, p.y, polygons)) {
      rejections.push({ kind: 'COLUMN', uid, reason: 'no slab under this column at this story (another tower?) - not a mesh constraint' })
      continue
    }
    usedPoints.add(here[0])
    plan_columns.push({ uid, label: r.ColumnBay != null ? String(r.ColumnBay) : null,
      section: frameSection.get(uid) || null,
      x: p.x, y: p.y, pt_i_uid: i, pt_j_uid: j })
  }

  // ---------------- walls and beams: 2 plan points ----------------
  const plan_segments = []
  const addSegment = (kind, uid, label, a, b, ptUids) => {
    const dx = Math.abs(a.x - b.x)
    const dy = Math.abs(a.y - b.y)
    if (dx < 1e-9 && dy < 1e-9) {
      rejections.push({ kind, uid, reason: 'both plan points coincide - sloped or zero-length, out of scope' })
      return
    }
    const off = Math.min(dx, dy)
    if (off > AXIS_TOL) {
      rejections.push({ kind, uid, reason: `skewed - off axis by ${off.toFixed(4)} in, out of MVP scope` })
      return
    }
    // Snap: make the near-zero difference exactly zero, keep it on the first point.
    let x1 = a.x, y1 = a.y, x2 = b.x, y2 = b.y
    if (dx <= dy) x2 = x1
    else y2 = y1
    const mid = { x: (x1 + x2) / 2, y: (y1 + y2) / 2 }
    if (!onAnySlab(x1, y1, polygons) && !onAnySlab(x2, y2, polygons) && !onAnySlab(mid.x, mid.y, polygons)) {
      rejections.push({ kind, uid, reason: 'no slab along this segment at this story - not a mesh constraint' })
      return
    }
    plan_segments.push({ uid, kind, label, x1, y1, x2, y2, pt_uids: ptUids })
  }
  for (const r of walls) {
    const uid = uidOf(r)
    const corners = ['UniquePt1', 'UniquePt2', 'UniquePt3', 'UniquePt4'].map((k) => String(r[k]))
    const here = corners.filter((u) => pts.has(u))
    if (here.length !== 2) {
      rejections.push({ kind: 'WALL', uid, reason: `${here.length} of 4 corners at this story (expected 2)` })
      continue
    }
    here.forEach((u) => usedPoints.add(u))
    addSegment('WALL', uid, r.WallBay != null ? String(r.WallBay) : null, pts.get(here[0]), pts.get(here[1]), corners)
  }
  for (const r of beams) {
    const uid = uidOf(r)
    const i = String(r.UniquePtI)
    const j = String(r.UniquePtJ)
    if (!pts.has(i) || !pts.has(j)) {
      rejections.push({ kind: 'BEAM', uid, reason: 'an end joint is not at this story' })
      continue
    }
    usedPoints.add(i); usedPoints.add(j)
    addSegment('BEAM', uid, r.BeamBay != null ? String(r.BeamBay) : null, pts.get(i), pts.get(j), [i, j])
  }

  // ---------------- assemble ----------------
  const points = [...usedPoints].map((u) => pts.get(u))
  points.sort((a, b) => Number(a.uid) - Number(b.uid))
  let bbox = null
  for (const poly of polygons) for (const p of poly) {
    if (!bbox) bbox = { x_min: p.x, x_max: p.x, y_min: p.y, y_max: p.y }
    bbox.x_min = Math.min(bbox.x_min, p.x); bbox.x_max = Math.max(bbox.x_max, p.x)
    bbox.y_min = Math.min(bbox.y_min, p.y); bbox.y_max = Math.max(bbox.y_max, p.y)
  }
  // Story elevation = the most common Z among this story's points (carried only).
  const zCount = new Map()
  for (const p of pts.values()) zCount.set(p.z, (zCount.get(p.z) || 0) + 1)
  let story_elev_z = 0
  let best = -1
  for (const [z, n] of zCount) if (n > best) { best = n; story_elev_z = z }

  const usedSections = new Set(shells.map((s) => s.section))
  const shell_loads = shells.flatMap((s) => loadsByArea.get(s.uid) || [])

  return {
    schema_version: SCHEMA_VERSION,
    source_filename: meta.source_filename || null,
    source_sha256: meta.source_sha256 || null,
    parse_engine_version: PARSE_ENGINE_VERSION,
    story_label: story,
    story_elev_z,
    st_col: null,
    bbox,
    points,
    shells,
    shell_loads,
    slab_props: slabProps.filter((p) => usedSections.has(p.section)),
    plan_columns,
    plan_segments,
    p3d_groups: [],
    unshaped_openings: unshapedOpenings,
    rejections,
    validation_warnings: warnings,
  }
}
