// Shared by mapRuns.test.js and userSettings.test.js: a fake mesh service that also answers /map and /layout, and a small floor.
import { fakeMeshClient } from './helpers.js'

// what the fake service answers to /map and /layout, and what it was asked
export const fake = { sameLayout: true, mapStatus: 'SUCCEEDED', mapCalls: [], meshCalls: [] }
export const client = {
  ...fakeMeshClient,
  async mesh(floor, params, autoTune) { fake.meshCalls.push(params); return fakeMeshClient.mesh(floor, params, autoTune) },
  async layout(a, b) {
    return fake.sameLayout ? { same: true, differences: [], max_shift_in: 0.1 }
      : { same: false, differences: [`column C1 at (1.0, 1.0) on ${a.story_label} has no match within 0.5 in on ${b.story_label}`], max_shift_in: 0.1 }
  },
  async map(a, meshA, b, params) {
    fake.mapCalls.push({ a: a.story_label, b: b.story_label, meshA, params })
    const layout = await this.layout(a, b)
    const mapping = { source_story: a.story_label, max_node_move_in: 0.1, nodes_moved: 2, layout }
    if (!layout.same || fake.mapStatus !== 'SUCCEEDED') {
      return { status: 'REJECTED', rejection_reason: layout.same ? 'the copied mesh breaks a rule' : 'the layout differs', mapping, nodes: [], elements: [] }
    }
    return {
      status: 'SUCCEEDED', engine_version: 'fake-1', rejection_reason: null, params: { ...params },
      nodes: meshA.nodes.map((n) => ({ ...n, x: n.x + 0.1 })), elements: meshA.elements,
      metrics: { element_count: meshA.elements.length, area_error: 0 }, validation_warnings: [], mapping, ...(fake.openings && { openings: fake.openings }),
    }
  },
}

export function floorJson(label, offset = 0) {
  const pts = [[0, 0], [1200, 0], [1200, 800], [0, 800]].map(([x, y], k) => ({ uid: `p${k}`, label: `${k}`, x: x + offset, y, z: 0 }))
  return {
    story_label: label, story_elev_z: 0, source_filename: 't.accdb', source_sha256: 'x', parse_engine_version: 'test', schema_version: '2.0',
    bbox: { x_min: offset, x_max: 1200 + offset, y_min: 0, y_max: 800 },
    points: pts,
    shells: [{ uid: 'S1', label: '1', section: 'SLAB', diaphragm: null, area: 960000, computed_area: 960000, perimeter: 4000, vertices: pts.map((p) => p.uid) }],
    shell_loads: [], slab_props: [{ section: 'SLAB', thickness_in: 10, material: 'C', modeling_type: null }],
    plan_columns: [{ uid: 'C1', label: '1', section: 'COL', x: 600 + offset, y: 400, pt_i_uid: null, pt_j_uid: null }],
    plan_segments: [], rejections: [], validation_warnings: [],
  }
}

