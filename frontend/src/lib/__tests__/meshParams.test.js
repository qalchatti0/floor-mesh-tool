import { describe, it, expect } from 'vitest'
import { DEFAULT_PARAMS, inRange, runParams, settingsText } from '../meshParams.js'

describe('settings defaults and ranges', () => {
  it('start at the engine defaults', () => {
    expect(DEFAULT_PARAMS).toMatchObject({ mesh_core_slab: true, edge_max_side: 565, min_strip: 200 })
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

describe('slab edge tolerance and what is left out', () => {
  it('defaults to 12 in and accepts 0 to 120', () => {
    expect(DEFAULT_PARAMS.edge_tol).toBe(12)
    expect([-1, 0, 120, 121, ''].map((v) => inRange(v, 'edge_tol'))).toEqual([false, true, true, false, false])
  })
  it('sends the tolerance; an empty box is not sent as 0', () => {
    expect(runParams({ ...DEFAULT_PARAMS, edge_tol: '0' }, []).edge_tol).toBe(0)
    expect(runParams({ ...DEFAULT_PARAMS, edge_tol: '' }, [])).not.toHaveProperty('edge_tol')
  })
  it('sends the slab and column choices', () => {
    const p = runParams(DEFAULT_PARAMS, [], { sections: ['DummySlab'], slabUids: ['7'], columns: { sections: ['DriftRecorder', 'Dummy'], uids: ['2'] } })
    expect(p).toMatchObject({ exclude_sections: ['DummySlab'], exclude_slab_uids: ['7'],
      exclude_column_sections: ['DriftRecorder', 'Dummy'], exclude_column_uids: ['2'] })
  })
})

describe('settings of a stored run', () => {
  const p = { target_size: 400, snap_tol: 150, wall_snap_tol: 40 }
  it('shows the slab edge tolerance, also when it is 0', () => {
    expect(settingsText({ ...p, edge_tol: 0 })).toBe('h 400 in · s 150 in · wall 40 in · slab edge 0 in')
  })
  it('leaves it out for a run that has none', () => {
    expect(settingsText(p)).toBe('h 400 in · s 150 in · wall 40 in')
  })
})
