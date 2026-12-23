// ---------------------------------------------------------------------------
// etabsModel.js - turn a stored mesh run into a csi-model/1 file (target
// "etabs") for the CSI bridge, which writes it into a COPY of the model.
// Nothing here talks to ETABS. STATUS: NOT tested in ETABS.
//
// WHAT IS IN THE FILE
//   nodes     only the ones an area uses. "existing" = the ETABS unique name of
//             a joint that is already there (reuse it, do not add one). No
//             restraint or spring is written, so an existing joint keeps its own.
//   areas     one per element, corners counter-clockwise seen from above (+Z),
//             3 nodes for a triangle. "replaces" = the parent slab the element
//             takes over from: the bridge deletes those, in the copy only. A
//             slab that no element comes from is not listed and stays.
//             opening: true areas only where a cut opening lies over a slab that
//             stays (a slab that is deleted leaves the hole by itself).
//   loads     uniform area loads, inherited from the parent slab.
//   Sections, diaphragms and load patterns already exist in the model: they are
//   referred to by name, never redefined ("patterns" and "materials" are empty).
//
// checkEtabsModel() lists why a run must not be exported. Empty = build it.
//   A column needs a node. A wall end needs a node OR may lie on an element
//   side: the engine puts none where a wall piece meets a coupling beam in line.
// ---------------------------------------------------------------------------
import { MATCH_TOL, jointFinder, prepareMesh } from './meshExport.js'
import { ON_SLAB_TOL, onAnySlab, shoelaceArea } from '../parser/buildFloors.js'
import { areaOnSlab } from '../services/openingList.js'

const MIN_AREA = 1            // sq in: below this an element has no area
const OVER_AREA = 144         // sq in and 1 % of the element: the engine's own measure of "covers an opening"
const OVER_SHARE = 0.01

const overLimit = (area) => Math.max(OVER_AREA, OVER_SHARE * area)
const xy = (pts) => pts.map((p) => [p.x, p.y])

function cross(o, a, b) {
  return (a.x - o.x) * (b.y - o.y) - (a.y - o.y) * (b.x - o.x)
}

// Do the closed segments ab and cd touch or cross?
function segmentsMeet(a, b, c, d) {
  const eps = 1e-9
  const d1 = cross(c, d, a), d2 = cross(c, d, b), d3 = cross(a, b, c), d4 = cross(a, b, d)
  if (((d1 > eps && d2 < -eps) || (d1 < -eps && d2 > eps)) && ((d3 > eps && d4 < -eps) || (d3 < -eps && d4 > eps))) return true
  const within = (p, q, r) => r.x >= Math.min(p.x, q.x) - eps && r.x <= Math.max(p.x, q.x) + eps && r.y >= Math.min(p.y, q.y) - eps && r.y <= Math.max(p.y, q.y) + eps
  return (Math.abs(d1) <= eps && within(c, d, a)) || (Math.abs(d2) <= eps && within(c, d, b))
    || (Math.abs(d3) <= eps && within(a, b, c)) || (Math.abs(d4) <= eps && within(a, b, d))
}

// Do two sides that share no corner meet?
function isBowTie(pts) {
  const n = pts.length
  for (let i = 0; i < n; i++) {
    for (let k = i + 2; k < n; k++) {
      if (i === 0 && k === n - 1) continue
      if (segmentsMeet(pts[i], pts[i + 1], pts[k], pts[(k + 1) % n])) return true
    }
  }
  return false
}

// Strictly inside an opening, more than ON_SLAB_TOL from its sides: no slab is meant to be there.
function insideOpening(x, y, openings) {
  return openings.some((o) => {
    let inside = false
    let near = Infinity
    for (let i = 0, j = o.vertices.length - 1; i < o.vertices.length; j = i++) {
      const [ax, ay] = o.vertices[j], [bx, by] = o.vertices[i]
      if ((ay > y) !== (by > y) && x < ((bx - ax) * (y - ay)) / (by - ay) + ax) inside = !inside
      const dx = bx - ax, dy = by - ay
      const t = Math.max(0, Math.min(1, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy || 1)))
      near = Math.min(near, Math.hypot(x - ax - t * dx, y - ay - t * dy))
    }
    return inside && near > ON_SLAB_TOL
  })
}

const loadDir = (d) => (/^gravity$/i.test(d) ? 'gravity' : /^(global[- ]?)?z$/i.test(d) ? 'Z' : null)

// The elements as the file writes them: repeated corners dropped, corners counter-clockwise.
function shapeElements(mesh) {
  return mesh.elements.map((el) => {
    let ids = el.element.nodes.filter((u, i, all) => u !== all[(i + 1) % all.length])
    let pts = ids.map((u) => mesh.nodes.get(u).node)
    if (shoelaceArea(pts) < 0) {
      ids = [ids[0], ...ids.slice(1).reverse()]
      pts = ids.map((u) => mesh.nodes.get(u).node)
    }
    return { ...el, ids, pts }
  })
}

function split(floor, elements) {
  const at = new Map(floor.points.map((p) => [p.uid, p]))
  const parents = new Set(elements.map((e) => e.element.parent_uid).filter(Boolean))
  const slabs = floor.shells.map((s) => ({ uid: s.uid, pts: s.vertices.map((u) => at.get(u)) }))
  return { slabs, replaced: slabs.filter((s) => parents.has(s.uid)), kept: slabs.filter((s) => !parents.has(s.uid)) }
}

// Is (x, y) on a side of one of these elements?
function onElementSide(x, y, elements) {
  return elements.some(({ pts }) => pts.some((a, i) => {
    const b = pts[(i + 1) % pts.length]
    const dx = b.x - a.x, dy = b.y - a.y
    const t = Math.max(0, Math.min(1, ((x - a.x) * dx + (y - a.y) * dy) / (dx * dx + dy * dy || 1)))
    return Math.hypot(x - a.x - t * dx, y - a.y - t * dy) <= MATCH_TOL
  }))
}

// The column and wall ends to check: [{ what, x, y, joint, wall }]. joint = the column's own joint at this story.
function featureEnds(floor, run) {
  const params = run.params || {}
  const skipSections = params.exclude_column_sections ?? ['DriftRecorder']
  const skipUids = new Set((params.exclude_column_uids || []).map(String))
  // P3D joint names mean nothing in this model: those columns are checked by position only
  const at = new Map(params.columns?.source === 'P3D' ? [] : floor.points.map((p) => [p.uid, p]))
  const ends = []
  for (const c of floor.plan_columns || []) {
    if (skipSections.includes(c.section) || skipUids.has(String(c.uid))) continue
    ends.push({ what: `column ${c.label ?? c.uid}`, x: c.x, y: c.y, joint: at.get(c.pt_i_uid) || at.get(c.pt_j_uid) || null })
  }
  for (const g of floor.plan_segments || []) {
    if (g.kind !== 'WALL') continue
    ends.push({ what: `wall ${g.label ?? g.uid} end 1`, x: g.x1, y: g.y1, joint: null, wall: true })
    ends.push({ what: `wall ${g.label ?? g.uid} end 2`, x: g.x2, y: g.y2, joint: null, wall: true })
  }
  return ends
}

/**
 * IN : floor = the floor with the columns and openings of the run, run (getRun),
 *      newerUpload = file name of a later upload of this level, or null
 * OUT: [string]  why this run must not be exported; empty = export
 */
export function checkEtabsModel(floor, run, { newerUpload = null } = {}) {
  const problems = []
  const at = (p) => `(${+p.x.toFixed(2)}, ${+p.y.toFixed(2)})`
  if (newerUpload) {
    problems.push(`The mesh was made on an older version of ${floor.story_label}: ${newerUpload} was uploaded after it. Run the mesh on the new upload.`)
  }
  const mesh = prepareMesh(floor, run)
  const elements = shapeElements(mesh)
  const openings = floor.openings || []
  const { slabs, replaced, kept } = split(floor, elements)
  const slabUids = new Set(slabs.map((s) => s.uid))

  for (const e of elements) {
    const { name, pts, element } = e
    // a bow-tie with equal halves also sums to zero area: name it what it is
    const bowTie = pts.length > 3 && isBowTie(pts)
    if (bowTie || pts.length < 3 || Math.abs(shoelaceArea(pts)) < MIN_AREA) {
      problems.push(`Element ${name} ${bowTie ? 'is a bow-tie: two of its sides cross' : 'has no area'}.`)
      continue
    }
    if (!element.section) problems.push(`Element ${name} has no slab section: its parent slab has no section assignment.`)
    if (!slabUids.has(element.parent_uid)) problems.push(`Element ${name} has no parent slab on this level.`)
    for (const l of e.loads) {
      if (!loadDir(l.direction)) problems.push(`Slab ${element.parent_uid}: load ${l.pattern} acts in "${l.direction}"; only Gravity and Z can be written.`)
    }
    const area = Math.abs(shoelaceArea(pts))
    const flat = xy(pts)
    const centre = { x: pts.reduce((s, p) => s + p.x, 0) / pts.length, y: pts.reduce((s, p) => s + p.y, 0) / pts.length }
    for (const o of openings) {
      if (areaOnSlab(flat, [o.vertices]) > overLimit(area)) problems.push(`Element ${name} lies over opening ${o.uid}.`)
    }
    if (!onAnySlab(centre.x, centre.y, slabs.map((s) => s.pts))) {
      problems.push(`Element ${name} at ${at(centre)} lies over a hole or off the slab.`)
    }
    for (const s of kept) {
      if (areaOnSlab(flat, [xy(s.pts)]) > overLimit(area)) {
        problems.push(`Element ${name} lies over slab ${s.uid}, which no element replaces: the copy would hold two slabs there.`)
      }
    }
  }

  // two nodes at one place, among the nodes the file would write
  const used = [...new Set(elements.flatMap((e) => e.ids))].map((u) => mesh.nodes.get(u))
  const sorted = [...used].sort((a, b) => a.node.x - b.node.x)
  for (let i = 0; i < sorted.length; i++) {
    for (let k = i + 1; k < sorted.length && sorted[k].node.x - sorted[i].node.x <= MATCH_TOL; k++) {
      if (Math.abs(sorted[k].node.y - sorted[i].node.y) <= MATCH_TOL) {
        problems.push(`Two nodes at one place ${at(sorted[i].node)}: mesh nodes ${sorted[i].node.local_uid} and ${sorted[k].node.local_uid}.`)
      }
    }
  }
  const joints = new Set()
  for (const u of used) {
    if (!u.joint) continue
    if (joints.has(u.name)) problems.push(`Two nodes reuse joint ${u.name}.`)
    joints.add(u.name)
  }

  // every column on a replaced slab needs a node; every wall end a node or an element side
  const nodeAt = jointFinder({ story_elev_z: 0, points: used.map((u) => ({ uid: u.name, x: u.node.x, y: u.node.y, z: 0 })) })
  const reused = new Set(used.filter((u) => u.joint).map((u) => u.name))
  const under = replaced.map((s) => s.pts)
  for (const f of featureEnds(floor, run)) {
    if (!onAnySlab(f.x, f.y, under) || insideOpening(f.x, f.y, openings)) continue
    if (!nodeAt(f.x, f.y) && f.wall && onElementSide(f.x, f.y, elements)) continue
    if (!nodeAt(f.x, f.y)) problems.push(`The ${f.what} at ${at(f)} has no mesh node: it would not connect to the slab.`)
    else if (f.joint && !reused.has(f.joint.uid)) {
      problems.push(`The ${f.what} at ${at(f)}: its joint ${f.joint.uid} is at another elevation than the story, so the mesh node would not connect to it.`)
    }
  }
  return [...new Set(problems)]
}

/** IN : floor (as above), run - both already passed checkEtabsModel.  OUT: the csi-model/1 object. */
export function buildEtabsModel(floor, run) {
  const mesh = prepareMesh(floor, run)
  const elements = shapeElements(mesh)
  const z = floor.story_elev_z
  const story = floor.story_label

  const nodes = new Map()                                        // id -> node of the file
  const idOfUid = new Map()
  const addNode = (id, x, y, joint) => {
    nodes.set(id, joint ? { id, x: joint.x, y: joint.y, z: joint.z, existing: joint.uid } : { id, x, y, z })
    return id
  }
  for (const u of new Set(elements.flatMap((e) => e.ids))) {
    const { node, joint } = mesh.nodes.get(u)
    idOfUid.set(u, addNode(`FM${run.id}-P${u}`, node.x, node.y, joint))
  }

  const areas = []
  const loads = []
  for (const e of elements) {
    areas.push({ id: e.name, nodes: e.ids.map((u) => idOfUid.get(u)), section: e.element.section, opening: false,
      diaphragm: e.diaphragm || '', story, replaces: e.element.parent_uid })
    for (const l of e.loads) loads.push({ area: e.name, pattern: l.pattern, dir: loadDir(l.direction), v: l.load_ksi })
  }

  // opening areas: only over a slab that stays in the model
  const { kept } = split(floor, elements)
  const findJoint = jointFinder(floor)
  const nodeAt = jointFinder({ story_elev_z: 0, points: [...nodes.values()].map((n) => ({ uid: n.id, x: n.x, y: n.y, z: 0 })) })
  let holes = 0
  let extra = 0
  for (const o of floor.openings || []) {
    if (!kept.length || !(areaOnSlab(o.vertices, kept.map((s) => xy(s.pts))) > OVER_AREA)) continue
    let pts = o.vertices.map(([x, y]) => ({ x, y }))
    if (shoelaceArea(pts) < 0) pts = pts.reverse()
    const ids = pts.map((p) => nodeAt(p.x, p.y)?.uid ?? addNode(`FM${run.id}-OP${++extra}`, p.x, p.y, findJoint(p.x, p.y)))
    areas.push({ id: `FM${run.id}-O${++holes}`, nodes: ids, section: '', opening: true, diaphragm: '', story })
  }

  const sections = new Map((floor.slab_props || []).map((s) => [s.section, s]))
  return {
    format: 'csi-model/1',
    target: 'etabs',
    units: 'kip_in_F',
    source: { tool: 'floor-mesh-tool', version: run.engine_version, project: floor.source_filename || '', modelHash: floor.source_sha256 || '' },
    activeDOF: [1, 1, 1, 1, 1, 1],
    materials: [],
    frameSections: [],
    areaSections: [...new Set(elements.map((e) => e.element.section))].map((name) => (
      { name, material: sections.get(name)?.material ?? '', kind: 'existing', t: sections.get(name)?.thickness_in ?? null })),
    nodes: [...nodes.values()],
    frames: [],
    areas,
    patterns: [],
    loads: { node: [], frame: [], area: loads },
    combos: [],
    run: false,
    want: [],
  }
}
