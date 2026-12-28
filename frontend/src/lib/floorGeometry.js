// ---------------------------------------------------------------------------
// floorGeometry.js
//
// Small pure helpers that turn the canonical floor JSON into things a canvas
// can draw or test against. Like viewTransform.js this file has no React and
// no Konva in it, so it can be unit tested on its own.
// ---------------------------------------------------------------------------

import { worldToScreen } from './viewTransform.js'

/**
 * Build the point lookup the rest of the app reads from.
 *
 * The floor JSON stores shells by CORNER UID, not by coordinate:
 *     { uid: "2177", corners: ["190", "4592", "4591", "188"] }
 * so every draw needs a way to turn "190" into (x, y). Doing that with
 * points.find(...) inside the render loop is a linear scan per corner - on a
 * 300-shell floor that is 1200 scans every frame, on every pan.
 *
 * IN : floor  the canonical floor object
 * OUT: Map<uid, {x, y, z}>   - one build, then O(1) per lookup
 *
 * ANALOGY - VBA: this is the Dictionary you build once before the loop,
 * instead of calling Match() against the whole column on every iteration.
 */
/**
 * The vertex list of a shell, whichever schema version wrote it.
 * 2.0 (Access export): `vertices`, any number >= 3.  1.x (workbooks): `corners`, exactly 4.
 */
export function shellVertexUids(shell) {
  return shell.vertices || shell.corners || []
}

export function buildPointIndex(floor) {
  const index = new Map()
  for (const p of floor.points) index.set(p.uid, p)
  return index
}

/**
 * Flatten one shell into the flat number array Konva's <Line> wants.
 *
 * Konva does not take [{x,y}, {x,y}] - it takes [x1, y1, x2, y2, ...].
 *
 * IN : shell, pointIndex (from buildPointIndex), view
 * OUT: [x1, y1, x2, y2, ...] in SCREEN pixels - 4 corners for a refined quad,
 *      N vertices for a coarse ETABS slab (schema 2.0 calls them `vertices`;
 *      the 1.x fixtures called them `corners` - both are read),
 *      or null if any corner is missing (a parse bug - draw nothing rather
 *      than draw a shape with a NaN corner, which Konva renders as garbage).
 */
export function shellToScreenPoints(shell, pointIndex, view) {
  const flat = []
  for (const uid of shellVertexUids(shell)) {
    const p = pointIndex.get(uid)
    if (!p) return null
    const [sx, sy] = worldToScreen(p.x, p.y, view)
    flat.push(sx, sy)
  }
  return flat
}

/**
 * Is a world point inside a shell?  Standard ray-casting test.
 *
 * The rule, in plain English: fire a ray from the test point out to infinity
 * and count how many polygon edges it crosses. Odd number of crossings means
 * the point started inside; even means outside.
 *
 * Used for hover ("which shell is under the cursor") in Phase 2, and again in
 * Phase 3's PARENT LOOKUP - the step that decides which coarse shell a new
 * mesh cell inherits its thickness, material and loads from. Same test, two
 * jobs.
 *
 * IN : x, y (world) ; corners = [{x,y}, ...] in perimeter order
 * OUT: true / false
 */
export function pointInPolygon(x, y, corners) {
  let inside = false
  for (let i = 0, j = corners.length - 1; i < corners.length; j = i++) {
    const xi = corners[i].x, yi = corners[i].y
    const xj = corners[j].x, yj = corners[j].y

    // Does this edge straddle the horizontal line y = testY?
    const straddles = (yi > y) !== (yj > y)
    if (!straddles) continue

    // x where the edge crosses that horizontal line.
    const xCross = ((xj - xi) * (y - yi)) / (yj - yi) + xi
    if (x < xCross) inside = !inside
  }
  return inside
}

/**
 * Find the shell under a world point, or null.
 *
 * Searched back-to-front so that if two shells overlap, the one drawn LAST
 * (visually on top) is the one that gets picked. Picking the first match
 * would report a shell the user cannot see.
 */
export function findShellAt(x, y, floor, pointIndex) {
  for (let i = floor.shells.length - 1; i >= 0; i--) {
    const shell = floor.shells[i]
    const ids = shellVertexUids(shell)
    const corners = ids.map((uid) => pointIndex.get(uid)).filter(Boolean)
    if (corners.length < 3 || corners.length !== ids.length) continue
    if (pointInPolygon(x, y, corners)) return shell
  }
  return null
}

/**
 * Collect everything worth showing about one shell in a hover tooltip.
 *
 * The loads live in a SEPARATE array keyed by shell uid, and the thickness and
 * material live in a THIRD array keyed by section name. So the tooltip needs
 * two joins:
 *     shell -> shell_loads   (by shell uid)
 *     shell -> slab_props    (by section name)
 *
 * That second join is the property-inheritance lookup the mesh engine performs
 * for every generated cell. Seeing it here first, on a hover tooltip, is the
 * cheapest possible place to get it wrong and notice.
 */
export function describeShell(shell, floor) {
  const loads = floor.shell_loads.filter((l) => l.shell_uid === shell.uid)
  const prop = floor.slab_props.find((s) => s.section === shell.section) || null
  return {
    uid: shell.uid,
    label: shell.label,
    section: shell.section,
    area: shell.area,
    perimeter: shell.perimeter,
    thickness_in: prop ? prop.thickness_in : null,
    material: prop ? prop.material : null,
    loads,
  }
}

/**
 * Mesh overlay: one stored mesh run -> flat screen-pixel arrays per element.
 *
 * The run stores nodes by local_uid and elements by four node ids - the same
 * "reference by id, never copy coordinates" rule as the floor JSON - so this
 * is the same Dictionary-then-loop pattern as buildPointIndex.
 *
 * IN : run { nodes: [{local_uid,x,y}], elements: [{local_uid, nodes:[4 ids], section}] }, view
 * OUT: [{ el, pts: [x1,y1,...,x4,y4] }]
 */
export function meshToScreen(run, view) {
  if (!run || !run.nodes || !run.elements) return []
  const byId = new Map(run.nodes.map((n) => [n.local_uid, n]))
  const out = []
  for (const el of run.elements) {
    const pts = []
    let ok = true
    for (const id of el.nodes) {
      const n = byId.get(id)
      if (!n) { ok = false; break }
      const [sx, sy] = worldToScreen(n.x, n.y, view)
      pts.push(sx, sy)
    }
    if (ok) out.push({ el, pts })
  }
  return out
}

/**
 * A stable colour per slab section, so a reviewer sees at a glance which
 * elements inherited which section. Same section -> same colour, every run.
 */
const PALETTE = ['#cfe3f7', '#f7e0c8', '#d6f0d2', '#efd5ef', '#f5f0c4', '#d3ecec', '#f2d4d4', '#e0dcf5']
export function sectionColor(section) {
  let h = 0
  const s = String(section || '')
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) >>> 0
  return PALETTE[h % PALETTE.length]
}
