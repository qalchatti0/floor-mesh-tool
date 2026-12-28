import { describe, expect, it } from 'vitest'
import { defaultOffSections, leftOutParts, leftOutUids, nothingToMesh, offOfRun, slabExclusions, slabTypes, toggle } from '../slabTypes.js'

const s = (uid, section, area = 14400) => ({ uid, label: `L${uid}`, section, area })
const floor = { shells: [s('1', 'A', 28800), s('2', 'DummySlab'), s('3', 'A'), s('4', 'B dummy')] }

describe('slab types', () => {
  it('lists every section with its objects and area in sq ft, largest first', () => {
    expect(slabTypes(floor)).toEqual([
      { section: 'A', count: 2, sqft: 300 }, { section: 'B dummy', count: 1, sqft: 100 }, { section: 'DummySlab', count: 1, sqft: 100 },
    ])
  })
  it('starts with the sections named dummy unticked, whatever the case', () => {
    expect(defaultOffSections(floor)).toEqual(['B dummy', 'DummySlab'])
  })
  it('a shell is left out by its section or picked on its own', () => {
    expect([...leftOutUids(floor, ['DummySlab'], ['3'])].sort()).toEqual(['2', '3'])
  })
  it('shades again what the stored run left out', () => {
    const off = offOfRun({ exclude_sections: ['DummySlab'], exclude_slab_uids: [3] })
    expect([...leftOutUids(floor, off.sections, off.uids)].sort()).toEqual(['2', '3'])
    expect(offOfRun({ exclude_sections: [], exclude_slab_uids: [] })).toEqual({ sections: [], uids: [] })
    expect(offOfRun({ exclude_sections: [] })).toBe(null)
    expect(offOfRun(null)).toBe(null)
  })
  it('names the picked parts; a uid of another floor is ignored', () => {
    expect(leftOutParts(floor, ['3', '99'])).toEqual([{ uid: '3', label: 'L3', section: 'A', sqft: 100 }])
  })
  it('sends sections by name, and slabs without a section by uid', () => {
    const f = { shells: [s('1', 'A'), s('2', null), s('3', '')] }
    expect(slabExclusions(f, ['A', 'no section'], ['3'])).toEqual({ sections: ['A'], slabUids: ['3', '2'] })
    expect(slabExclusions(f, ['A'], ['2'])).toEqual({ sections: ['A'], slabUids: ['2'] })
  })
  it('knows when nothing is left to mesh', () => {
    expect(nothingToMesh(floor, ['A', 'DummySlab', 'B dummy'], [])).toBe(true)
    expect(nothingToMesh(floor, ['DummySlab', 'B dummy'], ['1', '3'])).toBe(true)
    expect(nothingToMesh(floor, ['A'], [])).toBe(false)
  })
  it('toggle adds and removes', () => {
    expect(toggle(toggle(['a'], 'b'), 'a')).toEqual(['b'])
  })
})
