import { describe, it, expect } from 'vitest'
import { mappingText, layoutText } from '../copyMesh.js'

describe('copy mesh texts', () => {
  const m = { source_story: 'P02', source_run_id: 7, nodes_moved: 7, max_node_move_in: 0.1042 }
  it('says where a copied run came from and the largest node movement', () => {
    expect(mappingText(m)).toBe('Copied from P02 (run #7): 7 nodes moved, at most 0.104 in')
    expect(mappingText({ ...m, nodes_moved: 1 })).toContain('1 node moved')
    expect(mappingText(undefined)).toBe(null)
  })
  it('layoutText tells the user whether the copy is possible', () => {
    expect(layoutText({ same: true, source_story: 'P02', max_shift_in: 0.13 })).toMatch(/^Same layout as P02/)
    expect(layoutText({ same: false, source_story: 'P02', differences: ['x'] })).toMatch(/cannot be copied/)
    expect(layoutText(null)).toBe('')
  })
})
