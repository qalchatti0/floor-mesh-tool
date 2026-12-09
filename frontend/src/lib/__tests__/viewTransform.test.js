// Unit tests for the view transform.
//
// These are pure-function tests: no React, no Konva, no browser. That is the
// whole reason the transform was kept in its own file. If the plan ever draws
// upside down or off-screen, this file tells you whether the maths or the
// rendering is at fault.

import { describe, it, expect } from 'vitest'
import {
  fitToBox, worldToScreen, screenToWorld, zoomAt, panBy, clamp,
} from '../viewTransform.js'

const BBOX = { x_min: -2000, x_max: 2000, y_min: -1000, y_max: 1000 }

describe('fitToBox', () => {
  it('centres the floor in the viewport', () => {
    const v = fitToBox(BBOX, 800, 600, 0)
    // The centre of the model is (0, 0); it must land on the centre of the
    // viewport, (400, 300).
    expect(worldToScreen(0, 0, v)).toEqual([400, 300])
  })

  it('picks the limiting axis, so nothing is pushed off-screen', () => {
    // 4000 in wide into 800 px = 0.2 px/in.  2000 in tall into 600 px = 0.3.
    // The width is the tighter constraint, so 0.2 must win.
    const v = fitToBox(BBOX, 800, 600, 0)
    expect(v.scale).toBeCloseTo(0.2, 10)
  })

  it('survives a degenerate floor instead of producing NaN', () => {
    const v = fitToBox({ x_min: 5, x_max: 5, y_min: 5, y_max: 5 }, 800, 600, 0)
    const [sx, sy] = worldToScreen(5, 5, v)
    expect(Number.isFinite(sx)).toBe(true)
    expect(Number.isFinite(sy)).toBe(true)
  })
})

describe('the y flip', () => {
  it('puts a point that is HIGHER in the model HIGHER on the screen', () => {
    const v = fitToBox(BBOX, 800, 600, 0)
    const [, yLow] = worldToScreen(0, -500, v)   // low in the model
    const [, yHigh] = worldToScreen(0, 500, v)   // high in the model
    // Screen y grows downwards, so "higher on screen" means a SMALLER y.
    expect(yHigh).toBeLessThan(yLow)
  })
})

describe('screenToWorld', () => {
  it('is the exact inverse of worldToScreen', () => {
    const v = fitToBox(BBOX, 800, 600, 24)
    for (const [x, y] of [[0, 0], [-2000, -1000], [1234.5, -678.9]]) {
      const [sx, sy] = worldToScreen(x, y, v)
      const back = screenToWorld(sx, sy, v)
      expect(back.x).toBeCloseTo(x, 6)
      expect(back.y).toBeCloseTo(y, 6)
    }
  })
})

describe('zoomAt', () => {
  it('keeps the point under the cursor under the cursor', () => {
    const v = fitToBox(BBOX, 800, 600, 24)
    const cursor = [610, 190]
    const before = screenToWorld(cursor[0], cursor[1], v)

    const zoomed = zoomAt(v, cursor[0], cursor[1], 1.35)
    const after = screenToWorld(cursor[0], cursor[1], zoomed)

    expect(after.x).toBeCloseTo(before.x, 6)
    expect(after.y).toBeCloseTo(before.y, 6)
    expect(zoomed.scale).toBeCloseTo(v.scale * 1.35, 10)
  })

  it('returns a new object so React actually re-renders', () => {
    const v = fitToBox(BBOX, 800, 600, 24)
    expect(zoomAt(v, 400, 300, 1.1)).not.toBe(v)
  })

  it('respects the scale limits', () => {
    const v = { scale: 1, offsetX: 0, offsetY: 0 }
    expect(zoomAt(v, 0, 0, 1e9, 1e-4, 10).scale).toBe(10)
    expect(zoomAt(v, 0, 0, 1e-9, 1e-4, 10).scale).toBe(1e-4)
  })
})

describe('panBy', () => {
  it('moves the drawing by exactly the pixel delta given', () => {
    const v = fitToBox(BBOX, 800, 600, 0)
    const [x0, y0] = worldToScreen(0, 0, v)
    const [x1, y1] = worldToScreen(0, 0, panBy(v, 37, -14))
    expect(x1 - x0).toBeCloseTo(37, 10)
    expect(y1 - y0).toBeCloseTo(-14, 10)
  })

  it('does not change the scale', () => {
    const v = fitToBox(BBOX, 800, 600, 0)
    expect(panBy(v, 100, 100).scale).toBe(v.scale)
  })
})

describe('clamp', () => {
  it('holds a value inside its limits', () => {
    expect(clamp(5, 0, 10)).toBe(5)
    expect(clamp(-5, 0, 10)).toBe(0)
    expect(clamp(50, 0, 10)).toBe(10)
  })
})
