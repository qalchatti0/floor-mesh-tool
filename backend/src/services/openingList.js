// ---------------------------------------------------------------------------
// openingList.js - which openings of the ETABS text model belong to a floor?
//
// The text model's openings are placed on the slab of the uploaded export. Only
// an opening that mostly lies on that slab is offered; the others are listed
// with the reason. Nothing is dropped silently.
//
// Pure functions: floor JSON in, plain objects out.
// ---------------------------------------------------------------------------

// An opening starts ticked when it is this large (sq in) and at least this many times as long as it is wide. The hand
// meshes leave most smaller and near-square ones solid: just around the old limit of 20,000 sq in (18,000 to 21,200)
// it was 13 of 16. On the 12 floors no opening at least twice as long as wide lies between 20,540 and 32,600 sq in,
// so this limit is not on a sharp edge.
export const DEFAULT_ON_MIN_AREA = 25000
export const DEFAULT_ON_MIN_RATIO = 2
export const CORE_COUNT_MIN_AREA = 20000   // openings from this size (sq in) count towards the open share of a wall core
// A wall core more than this share open starts unticked: what is left of its slab is strips between the shafts, too
// narrow for an element each. The hand meshes leave such a core solid. The user can still tick the openings.
export const CORE_OPEN_MAX = 1 / 3
export const CORE_WALL_GAP = 150   // in: walls this close stand around the same core (a door or a coupling beam between them)
export const CORE_CLOSED_MIN = 0.7  // the part of a core's outline that walls and coupling beams stand on: two walls in an L are no core
export const MIN_ON_SLAB = 0.5     // the part of an opening's own area that must lie on this floor's slab
export const MATCH_TOL = 1         // in, per corner: the same opening on two levels
const RECORDER = 'DriftRecorder'   // the section of frames that are no real columns
const COLUMN_ON_EDGE = 0.01       // in: a column this close to an opening's outline is on it

export function polygonArea(v) {
  let a = 0
  for (let i = 0; i < v.length; i++) {
    const p = v[i]
    const q = v[(i + 1) % v.length]
    a += p[0] * q[1] - q[0] * p[1]
  }
  return Math.abs(a) / 2
}

const edgesOf = (v) => v.map((p, i) => [p, v[(i + 1) % v.length]])

// The y where two edges cross, or null.
function crossingY([a, b], [c, d]) {
  const rx = b[0] - a[0], ry = b[1] - a[1], sx = d[0] - c[0], sy = d[1] - c[1]
  const den = rx * sy - ry * sx
  if (Math.abs(den) < 1e-12) return null
  const t = ((c[0] - a[0]) * sy - (c[1] - a[1]) * sx) / den
  const u = ((c[0] - a[0]) * ry - (c[1] - a[1]) * rx) / den
  return t > 0 && t < 1 && u > 0 && u < 1 ? a[1] + t * ry : null
}

// The inside of a polygon along the line y, as [from, to] intervals.
function intervals(edges, y) {
  const xs = []
  for (const [a, b] of edges) if ((a[1] > y) !== (b[1] > y)) xs.push(a[0] + ((b[0] - a[0]) * (y - a[1])) / (b[1] - a[1]))
  xs.sort((p, q) => p - q)
  const out = []
  for (let i = 0; i + 1 < xs.length; i += 2) out.push([xs[i], xs[i + 1]])
  return out
}

/**
 * The area of an opening that lies on the slabs (their union: overlapping slab objects count once).
 * Cut into horizontal bands at every corner and crossing; inside a band the covered width changes
 * evenly, so its width at mid height times the band height is exact.
 */
export function areaOnSlab(vertices, slabs) {
  const ys0 = vertices.map((p) => p[1]), xs0 = vertices.map((p) => p[0])
  const lo = Math.min(...ys0), hi = Math.max(...ys0), left = Math.min(...xs0), right = Math.max(...xs0)
  const near = slabs.filter((s) => {
    const xs = s.map((p) => p[0]), ys = s.map((p) => p[1])
    return Math.min(...xs) < right && Math.max(...xs) > left && Math.min(...ys) < hi && Math.max(...ys) > lo
  })
  const own = edgesOf(vertices)
  const others = near.map(edgesOf)
  const all = [...own, ...others.flat()].filter(([a, b]) => Math.max(a[1], b[1]) >= lo && Math.min(a[1], b[1]) <= hi)
  const cuts = [...ys0]
  for (let i = 0; i < all.length; i++) {
    cuts.push(all[i][0][1], all[i][1][1])
    for (let k = i + 1; k < all.length; k++) {
      const y = crossingY(all[i], all[k])
      if (y !== null) cuts.push(y)
    }
  }
  const ys = [...new Set(cuts.filter((y) => y >= lo && y <= hi))].sort((a, b) => a - b)
  let total = 0
  for (let i = 0; i + 1 < ys.length; i++) {
    const h = ys[i + 1] - ys[i]
    if (h < 1e-9) continue
    const mid = ys[i] + h / 2
    const covered = others.flatMap((e) => intervals(e, mid)).sort((a, b) => a[0] - b[0])
    const merged = []
    for (const [a, b] of covered) {
      const last = merged[merged.length - 1]
      if (last && a <= last[1]) last[1] = Math.max(last[1], b)
      else merged.push([a, b])
    }
    for (const [a, b] of intervals(own, mid)) for (const [c, d] of merged) total += Math.max(0, Math.min(b, d) - Math.max(a, c)) * h
  }
  return total
}

const toSegment = (p, a, b) => {
  const dx = b[0] - a[0], dy = b[1] - a[1], n = dx * dx + dy * dy
  const t = n > 0 ? Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / n)) : 0
  return Math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)
}
const wallsApart = ([a, b], [c, d]) => (crossingY([a, b], [c, d]) !== null ? 0
  : Math.min(toSegment(a, c, d), toSegment(b, c, d), toSegment(c, a, b), toSegment(d, a, b)))

// The outline around a set of points, counter-clockwise.
function hull(points) {
  const pts = [...points].sort((p, q) => p[0] - q[0] || p[1] - q[1])
  const half = (list) => {
    const out = []
    for (const p of list) {
      while (out.length > 1) {
        const a = out[out.length - 2], b = out[out.length - 1]
        if ((b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0]) > 0) break
        out.pop()
      }
      out.push(p)
    }
    return out.slice(0, -1)
  }
  return [...half(pts), ...half(pts.reverse())]
}

const lengthOf = ([a, b]) => Math.hypot(b[0] - a[0], b[1] - a[1])

// [length, width] of the smallest rectangle around an opening, at any angle. One of its sides lies along a hull edge.
export function sidesOf(vertices) {
  const h = hull(vertices)
  let best = [0, 0]
  let area = Infinity
  for (const [a, b] of edgesOf(h)) {
    const n = lengthOf([a, b])
    if (n === 0) continue
    const ux = (b[0] - a[0]) / n, uy = (b[1] - a[1]) / n
    const along = h.map((p) => p[0] * ux + p[1] * uy), across = h.map((p) => p[1] * ux - p[0] * uy)
    const l = Math.max(...along) - Math.min(...along), w = Math.max(...across) - Math.min(...across)
    if (l * w < area) { area = l * w; best = [Math.max(l, w), Math.min(l, w)] }
  }
  return best
}

const startsTicked = (vertices) => {
  const [length, width] = sidesOf(vertices)
  return polygonArea(vertices) >= DEFAULT_ON_MIN_AREA && length >= DEFAULT_ON_MIN_RATIO * width * (1 - 1e-6)
}

// The part of an outline (0-1) that lies within 12 in of a line.
function closedShare(outline, lines) {
  let on = 0, all = 0
  for (const [a, b] of edgesOf(outline)) {
    const n = Math.max(1, Math.ceil(lengthOf([a, b]) / 6)), step = lengthOf([a, b]) / n
    for (let k = 0; k < n; k++) {
      const p = [0, 1].map((i) => a[i] + ((b[i] - a[i]) * (k + 0.5)) / n)
      all += step
      if (lines.some(([c, d]) => toSegment(p, c, d) <= 12)) on += step
    }
  }
  return all ? on / all : 0
}

// Walls drawn in pieces, one behind the other, are one line: [{ walls, length from end to end }].
function wallLines(walls) {
  const inLine = ([a, b], [c, d]) => { const n = lengthOf([a, b]); return n > 0 && [c, d].every((p) => Math.abs((b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])) / n <= 1) }
  let left = [...walls].sort((p, q) => lengthOf(q) - lengthOf(p))
  const out = []
  while (left.length) {
    const own = [left[0]]
    left = left.slice(1)
    for (let k = 0; k < own.length; k++) {
      own.push(...left.filter((w) => inLine(own[0], w) && wallsApart(w, own[k]) <= CORE_WALL_GAP))
      left = left.filter((w) => !own.includes(w))
    }
    const ends = own.flat()
    out.push({ walls: own, length: Math.max(...ends.flatMap((p) => ends.map((q) => lengthOf([p, q])))) })
  }
  return out
}

// The outlines of the wall cores of a floor: walls within CORE_WALL_GAP of each other, and the hull around them. Where walls and beams do not
// close most of that hull (a long outer wall beside a core), the longest line of walls is no part of it: without it the rest is grouped again.
export function wallCores(segments) {
  const lines = segments.map((g) => ({ wall: g.kind === 'WALL', at: [[g.x1, g.y1], [g.x2, g.y2]] }))
  const all = lines.map((l) => l.at)
  const out = []
  const group = (walls) => {
    let left = walls
    while (left.length) {
      const own = [left[0]]
      left = left.slice(1)
      for (let k = 0; k < own.length; k++) {
        own.push(...left.filter((w) => wallsApart(w, own[k]) <= CORE_WALL_GAP))
        left = left.filter((w) => !own.includes(w))
      }
      const h = hull(own.flat())
      if (h.length < 3 || polygonArea(h) <= 1) continue
      if (closedShare(h, all) >= CORE_CLOSED_MIN) { out.push(h); continue }
      const lines = wallLines(own)
      const longest = Math.max(...lines.map((l) => l.length))
      group(lines.filter((l) => l.length < longest - 1).flatMap((l) => l.walls))
    }
  }
  group(lines.filter((l) => l.wall).map((l) => l.at))
  return out
}

const inHull = (p, h) => h.every((a, i) => { const b = h[(i + 1) % h.length]; return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0]) >= 0 })

function centroid(v) {
  let a = 0, x = 0, y = 0
  for (let i = 0; i < v.length; i++) {
    const p = v[i], q = v[(i + 1) % v.length], c = p[0] * q[1] - q[0] * p[1]
    a += c; x += (p[0] + q[0]) * c; y += (p[1] + q[1]) * c
  }
  return [x / (3 * a), y / (3 * a)]
}

// The openings (uids) of the cores that are mostly open. Only openings of CORE_COUNT_MIN_AREA or more count.
function inOpenCores(openings, segments) {
  const large = openings.filter((o) => polygonArea(o.vertices) >= CORE_COUNT_MIN_AREA)
  const out = new Set()
  if (!large.length) return out
  for (const h of wallCores(segments)) {
    const mine = large.filter((o) => inHull(centroid(o.vertices), h))
    if (mine.reduce((n, o) => n + polygonArea(o.vertices), 0) > CORE_OPEN_MAX * polygonArea(h)) mine.forEach((o) => out.add(o.uid))
  }
  return out
}

// The columns that stand in an opening. With the opening cut out they have no slab around them, so it starts unticked.
// A column on the outline (within COLUMN_ON_EDGE) has slab beside it: it does not stand in the opening.
function columnsInside(vertices, columns) {
  const edges = edgesOf(vertices)
  const inside = (c) => intervals(edges, c.y).some(([a, b]) => a < c.x && c.x < b) && edges.every(([a, b]) => toSegment([c.x, c.y], a, b) > COLUMN_ON_EDGE)
  return columns.filter((c) => c.section !== RECORDER && inside(c)).map((c) => String(c.label ?? c.uid))
}

// The entry of one story for one floor: { openings: offered, not_used: [{uid, reason}] }.
export function entryForFloor(entry, floor) {
  const at = new Map(floor.points.map((p) => [p.uid, [p.x, p.y]]))
  const slabs = floor.shells.map((s) => s.vertices.map((u) => at.get(u)))
  const openings = []
  const not_used = [...entry.unread]
  for (const o of entry.openings) {
    const own = polygonArea(o.vertices)
    const share = Math.min(1, areaOnSlab(o.vertices, slabs) / own)
    if (share < MIN_ON_SLAB - 1e-9) {
      not_used.push({ uid: o.uid, reason: share < 0.005 ? 'no slab of this level under it' : `only ${Math.round(share * 100)} % of it lies on the slab of this level` })
      continue
    }
    openings.push({ uid: o.uid, vertices: o.vertices, area: Math.round(own), on_slab: Math.round(share * 1000) / 1000, default_on: startsTicked(o.vertices) })
  }
  const core = inOpenCores(openings, floor.plan_segments || [])
  for (const o of openings) {
    if (core.has(o.uid)) Object.assign(o, { default_on: false, in_open_core: true })
    const inside = columnsInside(o.vertices, floor.plan_columns || [])
    if (inside.length) Object.assign(o, { default_on: false, columns_inside: inside })
  }
  return { openings, not_used }
}

// Do two outlines have the same corners (any start corner, either way round), each within MATCH_TOL?
export function sameOutline(a, b) {
  const n = a.length
  if (b.length !== n) return false
  for (const way of [1, -1]) {
    for (let start = 0; start < n; start++) {
      if (a.every((p, i) => { const q = b[(((start + way * i) % n) + n) % n]; return Math.hypot(p[0] - q[0], p[1] - q[1]) <= MATCH_TOL })) return true
    }
  }
  return false
}

// For a copy to another level: the target's openings that are a chosen source opening, each used once.
// A source opening without a match gets none: the mesh service sees the difference and decides.
export function matchOpenings(chosen, onTarget) {
  const free = [...onTarget]
  const out = []
  for (const s of chosen) {
    const k = free.findIndex((t) => sameOutline(s.vertices, t.vertices))
    if (k >= 0) out.push(...free.splice(k, 1))
  }
  return out
}

// What the engine gets: the floor with the openings to cut out (none = an empty list).
export function withOpenings(floor, openings = []) {
  return { ...floor, openings: openings.map((o) => ({ uid: o.uid, vertices: o.vertices })) }
}
