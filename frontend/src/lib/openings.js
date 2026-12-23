// ---------------------------------------------------------------------------
// openings.js - the slab openings of a floor: which are ticked, what the panel
// says, and which one is under the cursor. Pure functions, tested without a
// browser.
// ---------------------------------------------------------------------------
import { pointInPolygon } from './floorGeometry.js'

export const offered = (list) => list?.openings || []
export const defaultTicks = (list) => offered(list).filter((o) => o.default_on).map((o) => o.uid)
export const allTicks = (list) => offered(list).map((o) => o.uid)
export const toggleTick = (ticked, uid) => (ticked.includes(uid) ? ticked.filter((u) => u !== uid) : [...ticked, uid])

// "96 x 120 in, 11,520 sq in" (the size is that of the box around it)
export function sizeText(o) {
  const xs = o.vertices.map((p) => p[0]), ys = o.vertices.map((p) => p[1])
  const n = (v) => Math.round(v).toLocaleString('en-US')
  return `${n(Math.max(...xs) - Math.min(...xs))} x ${n(Math.max(...ys) - Math.min(...ys))} in, ${n(o.area)} sq in`
}

// What the panel warns about when no shapes are there for this level, or null.
export function openingsHint(floor, list) {
  if (list?.has_story) return null
  const n = floor.unshaped_openings
  if (n === 0) return null
  if (n > 0) {
    return `${n} opening${n === 1 ? '' : 's'} of this level ${n === 1 ? 'has' : 'have'} no shape in this export. Load the ETABS text file (.$et) to cut ${n === 1 ? 'it' : 'them'} out.`
  }
  return 'If this level has slab openings, load the ETABS text file (.$et) to cut them out. Without it the slab is meshed solid.'
}

// The smallest opening under a point in inches, or null.
export function openingAt(openings, x, y) {
  const hit = openings.filter((o) => pointInPolygon(x, y, o.vertices.map(([px, py]) => ({ x: px, y: py }))))
  return hit.sort((a, b) => a.area - b.area)[0] || null
}
