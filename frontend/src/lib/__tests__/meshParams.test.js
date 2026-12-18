import { describe, it, expect } from 'vitest'
import { DEFAULT_PARAMS, inRange, runParams } from '../meshParams.js'

describe('settings defaults and ranges', () => {
  it('start at the engine defaults', () => {
    expect(DEFAULT_PARAMS).toMatchObject({ mesh_core_slab: true, edge_max_side: 520, min_strip: 200 })
  })
  it('max side at the slab edge accepts 300 to 1000 only', () => {
    expect([299, 300, 520, 1000, 1001].map((v) => inRange(v, 'edge_max_side'))).toEqual([false, true, true, true, false])
  })
  it('min strip width accepts 50 to 400 only', () => {
    expect([49, 50, 200, 400, 401].map((v) => inRange(v, 'min_strip'))).toEqual([false, true, true, true, false])
  })
  it('an empty or non-numeric field is out of range', () => {
    expect(inRange('', 'min_strip')).toBe(false)
    expect(inRange('abc', 'edge_max_side')).toBe(false)
    expect(inRange('250', 'min_strip')).toBe(true)      // form fields hold strings
  })
})

describe('runParams', () => {
  it('sends numbers, a real boolean, and the line edits', () => {
    const edits = [{ axis: 'X', coordinate: 5, edit_type: 'ADD' }]
    const p = runParams({ ...DEFAULT_PARAMS, edge_max_side: '600', min_strip: '120', mesh_core_slab: false }, edits)
    expect(p).toMatchObject({ edge_max_side: 600, min_strip: 120, mesh_core_slab: false, opening_growth: 0 })
    expect(p.line_edits).toBe(edits)
    expect(p.exclude_column_sections).toEqual(['DriftRecorder'])
  })
  it('unticking "ignore DriftRecorder" sends none', () => {
    expect(runParams({ ...DEFAULT_PARAMS, exclude_drift: false }, []).exclude_column_sections).toEqual([])
  })
})
