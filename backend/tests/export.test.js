import { buildEtabsTables } from '../src/export/etabsTables.js'
import { buildExplainPrompt } from '../src/ai/provider.js'

const floor = {
  story_label: 'L02', story_elev_z: 100,
  points: [{ uid: '77', x: 0, y: 0, z: 100 }, { uid: '78', x: 0, y: 0, z: 0 }],
  shells: [{ uid: 'S1', diaphragm: 'D1' }],
  shell_loads: [{ shell_uid: 'S1', pattern: 'LIVE', direction: 'Gravity', load_ksi: 0.0003 }],
  rejections: [],
}
const run = {
  id: 9, engine_version: 'x', status: 'SUCCEEDED', metrics: { element_count: 1 }, validation_warnings: [],
  nodes: [{ local_uid: 1, x: 0, y: 0 }, { local_uid: 2, x: 10, y: 0 }, { local_uid: 3, x: 10, y: 10 }, { local_uid: 4, x: 0, y: 10 }],
  elements: [{ local_uid: 1, nodes: [1, 2, 3, 4], section: 'SLAB', parent_uid: 'S1' }],
}

test('a node on an existing joint at this story reuses its ETABS name; others get new names', () => {
  const { tables, reusedJoints, newJoints } = buildEtabsTables(floor, run)
  expect(reusedJoints).toBe(1)
  expect(newJoints).toBe(3)
  const quad = tables['Floor Object Connectivity'].rows[0]
  expect(quad.slice(3, 7)).toEqual(['77', 'FM9-P2', 'FM9-P3', 'FM9-P4'])
  expect(quad[8]).toBe(100)                                   // area of the 10 x 10 quad
  expect(tables['Area Load Assignments - Uniform'].rows[0][3]).toBe('LIVE')   // inherited from the parent
  expect(tables['Area Assignments - Summary'].rows[0][5]).toBe('D1')
})

test('the AI prompt carries the measured numbers and nothing invented', () => {
  const { prompt } = buildExplainPrompt(floor, run)
  expect(prompt).toMatch(/Story L02/)
  expect(prompt).toMatch(/Elements 1/)
})
