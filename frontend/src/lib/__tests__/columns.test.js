import { describe, expect, test } from 'vitest'
import { clock, columnExclusions, countBySection, shownColumns, suspectColumns } from '../columns.js'

const c = (uid, section = 'COL') => ({ uid, section, x: 0, y: 0 })
const floor = { plan_columns: [c('a'), c('b'), c('d', 'DriftRecorder')] }
const list = { has_story: true, columns: [c('1')], compare: { left_out: [{ ...c('b'), reason: 'not in the P3D model' }, { ...c('d', 'DriftRecorder'), reason: 'not in the P3D model' }], moved: [], added: [] } }
const base = { floor, list, source: 'P3D', excludeDrift: true, run: null }

describe('shownColumns', () => {
  test('P3D: its columns are used, the Gravity columns it lacks are listed', () => {
    const v = shownColumns(base)
    expect(v.used.map((x) => x.uid)).toEqual(['1'])
    expect(v.leftOut.map((x) => [x.uid, x.recorder])).toEqual([['b', false], ['d', true]])
  })
  test('Gravity: only the ignored recorder frames are left out', () => {
    const v = shownColumns({ ...base, source: 'GRAVITY' })
    expect(v.used).toHaveLength(2)
    expect(v.leftOut.map((x) => x.uid)).toEqual(['d'])
    expect(shownColumns({ ...base, source: 'GRAVITY', excludeDrift: false }).used).toHaveLength(3)
  })
  test('a level the P3D file lacks shows the Gravity columns', () => {
    expect(shownColumns({ ...base, list: { has_story: false } }).source).toBe('GRAVITY')
  })
  test('a selected run shows the columns it was made with, whatever the form says', () => {
    const run = { id: 7, status: 'SUCCEEDED', params: { columns: { source: 'GRAVITY' } } }
    expect(shownColumns({ ...base, run })).toMatchObject({ source: 'GRAVITY', runId: 7 })
  })
})

test('counts by section and the clock', () => {
  expect(countBySection([c('a', 'X'), c('b', 'Y'), c('d', 'Y')])).toEqual([['Y', 2], ['X', 1]])
  expect([clock(0), clock(78.4), clock(600)]).toEqual(['0:00', '1:18', '10:00'])
})

describe('DriftRecorder and dummy columns', () => {
  const k = (uid, section, label = `C${uid}`) => ({ uid, section, label, x: 0, y: 0 })
  const cols = [k('1', 'COL'), k('2', 'COL', 'Dummy1'), k('3', 'DriftRecorder'), k('4', 'DriftRecorder'), k('5', 'DUMMY 12'), k('6', 'COL')]

  test('are found by section, or "dummy" in the label, grouped by section', () => {
    expect(suspectColumns(cols).map((g) => [g.section, g.count, g.whole, g.drift])).toEqual([
      ['DriftRecorder', 2, true, true], ['COL', 1, false, false], ['DUMMY 12', 1, true, false],
    ])
    expect(suspectColumns([k('1', 'COL')])).toEqual([])
  })
  test('ticked = left out: whole sections by name, a dummy label by uid only', () => {
    expect(columnExclusions(cols, { excludeDrift: true, kept: [] })).toEqual({ sections: ['DriftRecorder', 'DUMMY 12'], uids: ['2'] })
    expect(columnExclusions(cols, { excludeDrift: false, kept: ['COL', 'DUMMY 12'] })).toEqual({ sections: [], uids: [] })
    expect(columnExclusions([], { excludeDrift: true, kept: [] })).toEqual({ sections: ['DriftRecorder'], uids: [] })
  })
  test('the plan leaves them out for the next run and for a shown run', () => {
    const f = { plan_columns: cols }
    const next = shownColumns({ floor: f, list: null, source: 'GRAVITY', excludeDrift: true, kept: [], run: null })
    expect(next.used.map((c) => c.uid)).toEqual(['1', '6'])
    expect(next.leftOut.filter((c) => c.recorder).map((c) => c.uid)).toEqual(['3', '4'])
    const run = { id: 1, status: 'SUCCEEDED', params: { exclude_column_sections: ['DriftRecorder'], exclude_column_uids: ['2'] } }
    expect(shownColumns({ floor: f, list: null, source: 'GRAVITY', excludeDrift: false, run }).used.map((c) => c.uid)).toEqual(['1', '5', '6'])
  })
})
