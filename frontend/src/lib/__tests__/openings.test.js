import { describe, it, expect } from 'vitest'
import { allTicks, defaultTicks, openingAt, openingsHint, sizeText, toggleTick } from '../openings.js'
import { DEFAULT_PARAMS, inRange, runParams } from '../meshParams.js'

const rect = (uid, x, y, w, h, on) => ({ uid, vertices: [[x, y], [x + w, y], [x + w, y + h], [x, y + h]], area: w * h, default_on: on })
const list = { has_story: true, openings: [rect('A1', 0, 0, 200, 100, true), rect('A2', 10, 10, 40, 40, false)] }

describe('ticks', () => {
  it('default, all, and toggling', () => {
    expect(defaultTicks(list)).toEqual(['A1'])
    expect(allTicks(list)).toEqual(['A1', 'A2'])
    expect(toggleTick(['A1'], 'A2')).toEqual(['A1', 'A2'])
    expect(toggleTick(['A1', 'A2'], 'A1')).toEqual(['A2'])
    expect(defaultTicks(null)).toEqual([])
  })
})

describe('the panel texts', () => {
  it('size and area', () => {
    expect(sizeText(rect('A', 0, 0, 96, 120))).toBe('96 x 120 in, 11,520 sq in')
  })
  it('warns only while no shapes are loaded for the level', () => {
    expect(openingsHint({ unshaped_openings: 3 }, null)).toBe('3 openings of this level have no shape in this export. Load the ETABS text file (.$et) to cut them out.')
    expect(openingsHint({ unshaped_openings: 1 }, { has_story: false })).toMatch(/^1 opening of this level has no shape/)
    expect(openingsHint({ unshaped_openings: null }, null)).toMatch(/If this level has slab openings/)
    expect(openingsHint({ unshaped_openings: 0 }, null)).toBeNull()
    expect(openingsHint({ unshaped_openings: 3 }, list)).toBeNull()
  })
})

describe('a click on the plan', () => {
  it('takes the smallest opening under it', () => {
    expect(openingAt(list.openings, 20, 20).uid).toBe('A2')
    expect(openingAt(list.openings, 150, 50).uid).toBe('A1')
    expect(openingAt(list.openings, 500, 50)).toBeNull()
  })
})

describe('opening_snap', () => {
  it('is 60 in by default, ranges 0 to 60 and is sent as a number', () => {
    expect(DEFAULT_PARAMS.opening_snap).toBe(60)          // owner 12-26
    expect([-1, 0, 60, 61].map((v) => inRange(v, 'opening_snap'))).toEqual([false, true, true, false])
    expect(runParams({ ...DEFAULT_PARAMS, opening_snap: '24' }, []).opening_snap).toBe(24)
    expect(runParams({ ...DEFAULT_PARAMS, opening_snap: '' }, []).opening_snap).toBe(0)
  })
})
