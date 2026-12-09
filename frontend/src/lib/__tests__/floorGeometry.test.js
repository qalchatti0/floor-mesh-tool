// Unit tests for the floor geometry helpers.
//
// pointInPolygon is the most-reused function in the project: the canvas uses
// it for hover, and the Phase 3 mesh engine uses the same test for PARENT
// LOOKUP - deciding which coarse shell a generated cell inherits its
// thickness, material and loads from. Leaving it untested because "it's just
// hover" would leave the property-inheritance step untested too.

import { describe, it, expect } from 'vitest'
import {
  buildPointIndex, shellToScreenPoints, pointInPolygon, findShellAt, describeShell,
} from '../floorGeometry.js'
import { fitToBox, worldToScreen } from '../viewTransform.js'

// A tiny two-shell floor. Shell A is the unit square scaled to 100 in;
// shell B sits immediately to its right.
const FLOOR = {
  bbox: { x_min: 0, x_max: 200, y_min: 0, y_max: 100 },
  points: [
    { uid: 'p1', label: '1', x: 0,   y: 0,   z: 10 },
    { uid: 'p2', label: '2', x: 100, y: 0,   z: 10 },
    { uid: 'p3', label: '3', x: 100, y: 100, z: 10 },
    { uid: 'p4', label: '4', x: 0,   y: 100, z: 10 },
    { uid: 'p5', label: '5', x: 200, y: 0,   z: 10 },
    { uid: 'p6', label: '6', x: 200, y: 100, z: 10 },
  ],
  shells: [
    { uid: 'A', label: 'FA', corners: ['p1', 'p2', 'p3', 'p4'], section: 'S10', area: 10000, perimeter: 400 },
    { uid: 'B', label: 'FB', corners: ['p2', 'p5', 'p6', 'p3'], section: 'S12', area: 10000, perimeter: 400 },
  ],
  shell_loads: [
    { shell_uid: 'A', pattern: 'LIVE', direction: 'Gravity', load_ksi: 0.000347 },
    { shell_uid: 'A', pattern: 'ADL',  direction: 'Gravity', load_ksi: 0.000035 },
    { shell_uid: 'B', pattern: 'LIVE', direction: 'Gravity', load_ksi: 0.000347 },
  ],
  slab_props: [
    { section: 'S10', thickness_in: 10, material: '5 ksi' },
    { section: 'S12', thickness_in: 12, material: '5 ksi' },
  ],
  plan_columns: [],
  plan_segments: [],
}

const SQUARE = [{ x: 0, y: 0 }, { x: 100, y: 0 }, { x: 100, y: 100 }, { x: 0, y: 100 }]

describe('buildPointIndex', () => {
  it('gives O(1) lookup by uid', () => {
    const ix = buildPointIndex(FLOOR)
    expect(ix.get('p3')).toEqual({ uid: 'p3', label: '3', x: 100, y: 100, z: 10 })
    expect(ix.get('nope')).toBeUndefined()
  })
})

describe('pointInPolygon', () => {
  it('finds a point in the middle', () => {
    expect(pointInPolygon(50, 50, SQUARE)).toBe(true)
  })

  it('rejects points outside, on every side', () => {
    expect(pointInPolygon(-1, 50, SQUARE)).toBe(false)
    expect(pointInPolygon(101, 50, SQUARE)).toBe(false)
    expect(pointInPolygon(50, -1, SQUARE)).toBe(false)
    expect(pointInPolygon(50, 101, SQUARE)).toBe(false)
  })

  it('handles a concave shape, which a bounding-box test would get wrong', () => {
    // An L-shape. The notch at (75, 75) is inside the bounding box but
    // outside the polygon - this is the case that makes ray casting worth
    // writing instead of comparing against min/max x and y.
    const L = [
      { x: 0, y: 0 }, { x: 100, y: 0 }, { x: 100, y: 50 },
      { x: 50, y: 50 }, { x: 50, y: 100 }, { x: 0, y: 100 },
    ]
    expect(pointInPolygon(25, 25, L)).toBe(true)    // in the solid part
    expect(pointInPolygon(75, 25, L)).toBe(true)    // in the lower arm
    expect(pointInPolygon(75, 75, L)).toBe(false)   // in the notch
  })

  it('is not fooled by a vertex sitting exactly on the test ray', () => {
    // A ray fired horizontally from y = 100 passes straight through two
    // vertices. The (yi > y) !== (yj > y) form counts each edge once, so the
    // count stays odd/even correctly instead of double counting.
    const tri = [{ x: 0, y: 0 }, { x: 100, y: 100 }, { x: 0, y: 200 }]
    expect(pointInPolygon(-5, 100, tri)).toBe(false)
    expect(pointInPolygon(10, 100, tri)).toBe(true)
  })
})

describe('findShellAt', () => {
  const ix = buildPointIndex(FLOOR)

  it('picks the shell the point is actually in', () => {
    expect(findShellAt(50, 50, FLOOR, ix).uid).toBe('A')
    expect(findShellAt(150, 50, FLOOR, ix).uid).toBe('B')
  })

  it('returns null off the floor rather than guessing the nearest', () => {
    expect(findShellAt(500, 500, FLOOR, ix)).toBeNull()
  })

  it('skips a shell whose corner is missing instead of crashing', () => {
    const broken = { ...FLOOR, shells: [{ ...FLOOR.shells[0], corners: ['p1', 'p2', 'gone', 'p4'] }] }
    expect(findShellAt(50, 50, broken, ix)).toBeNull()
  })
})

describe('shellToScreenPoints', () => {
  const ix = buildPointIndex(FLOOR)

  it('flattens to the [x1,y1,x2,y2,...] array Konva wants', () => {
    const view = fitToBox(FLOOR.bbox, 400, 200, 0)
    const pts = shellToScreenPoints(FLOOR.shells[0], ix, view)
    expect(pts).toHaveLength(8)
    // First corner must equal the transform applied directly.
    expect(pts.slice(0, 2)).toEqual(worldToScreen(0, 0, view))
  })

  it('returns null on a missing corner instead of a NaN-cornered shape', () => {
    // A NaN corner renders as garbage with no error, which is far harder to
    // diagnose than nothing being drawn.
    const bad = { ...FLOOR.shells[0], corners: ['p1', 'p2', 'gone', 'p4'] }
    expect(shellToScreenPoints(bad, ix, fitToBox(FLOOR.bbox, 400, 200, 0))).toBeNull()
  })
})

describe('describeShell', () => {
  it('joins loads by shell uid and thickness/material by section name', () => {
    // That second join is the property-inheritance lookup the mesh engine
    // performs for every generated cell.
    const d = describeShell(FLOOR.shells[0], FLOOR)
    expect(d.thickness_in).toBe(10)
    expect(d.material).toBe('5 ksi')
    expect(d.loads.map((l) => l.pattern).sort()).toEqual(['ADL', 'LIVE'])
  })

  it('reports nulls rather than throwing when the section has no slab_props row', () => {
    const orphan = { ...FLOOR.shells[0], section: 'S99' }
    const d = describeShell(orphan, FLOOR)
    expect(d.thickness_in).toBeNull()
    expect(d.material).toBeNull()
  })
})

// ---- schema 2.0: N-sided slabs and the mesh overlay -----------------------
import { meshToScreen, sectionColor, shellVertexUids } from '../floorGeometry.js'

describe('schema 2.0 polygons and mesh overlay', () => {
  it('reads `vertices` (2.0) and `corners` (1.x) the same way', () => {
    expect(shellVertexUids({ vertices: ['a', 'b', 'c', 'd', 'e'] })).toHaveLength(5)
    expect(shellVertexUids({ corners: ['a', 'b', 'c', 'd'] })).toHaveLength(4)
  })

  it('hit-tests a five-sided slab', () => {
    const floor = {
      points: [{ uid: '1', x: 0, y: 0 }, { uid: '2', x: 100, y: 0 }, { uid: '3', x: 100, y: 100 },
               { uid: '4', x: 50, y: 150 }, { uid: '5', x: 0, y: 100 }],
      shells: [{ uid: 'P', vertices: ['1', '2', '3', '4', '5'] }],
    }
    const idx = buildPointIndex(floor)
    expect(findShellAt(50, 120, floor, idx)?.uid).toBe('P')     // inside the roof triangle
    expect(findShellAt(95, 140, floor, idx)).toBe(null)          // outside it
  })

  it('turns a run into one screen polygon per element and skips a broken one', () => {
    const view = { scale: 1, offsetX: 0, offsetY: 0 }
    const run = {
      nodes: [{ local_uid: 1, x: 0, y: 0 }, { local_uid: 2, x: 10, y: 0 }, { local_uid: 3, x: 10, y: 10 }, { local_uid: 4, x: 0, y: 10 }],
      elements: [{ local_uid: 1, nodes: [1, 2, 3, 4] }, { local_uid: 2, nodes: [1, 2, 99, 4] }],
    }
    const out = meshToScreen(run, view)
    expect(out).toHaveLength(1)
    expect(out[0].pts).toEqual([0, 0, 10, 0, 10, -10, 0, -10])   // y flipped
  })

  it('gives the same section the same colour every time', () => {
    expect(sectionColor('5_10" PT Slab')).toBe(sectionColor('5_10" PT Slab'))
  })
})
