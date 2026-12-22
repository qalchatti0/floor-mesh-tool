import { describe, expect, test } from 'vitest'
import { clock, countBySection, shownColumns } from '../columns.js'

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
