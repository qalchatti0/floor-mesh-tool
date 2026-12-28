// ---------------------------------------------------------------------------
// meshExport.js - what every export of a mesh run needs, whatever the file:
//
//   NAMING   A mesh node that coincides with an existing joint at this story
//            (a column top, a wall corner, a slab vertex) REUSES that joint's
//            ETABS unique name - otherwise ETABS would get two coincident
//            joints and the column would not connect to the slab. New nodes and
//            quads get names that cannot clash with the model's numeric names:
//            "FM<run>-P<n>" and "FM<run>-F<n>".
//   LOADS    Every element inherits the loads and the diaphragm of its parent slab.
// ---------------------------------------------------------------------------
export const MATCH_TOL = 0.01

// (x, y) -> the joint of this story within MATCH_TOL, or null.
export function jointFinder(floor) {
  const z = floor.story_elev_z
  const bucket = new Map()
  const key = (x, y) => `${Math.round(x)},${Math.round(y)}`
  for (const p of floor.points) {
    if (Math.abs(p.z - z) > 1e-6) continue
    const k = key(p.x, p.y)
    if (!bucket.has(k)) bucket.set(k, [])
    bucket.get(k).push(p)
  }
  return (x, y) => {
    const rx = Math.round(x)
    const ry = Math.round(y)
    for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) {
      for (const p of bucket.get(`${rx + dx},${ry + dy}`) || []) {
        if (Math.abs(p.x - x) <= MATCH_TOL && Math.abs(p.y - y) <= MATCH_TOL) return p
      }
    }
    return null
  }
}

/**
 * IN : floor JSON (getFloorJson), run (getRun)
 * OUT: nodes    Map local_uid -> { node, name, joint }   joint = the reused joint, or null for a new node
 *      elements [{ element, name, label, loads, diaphragm }]
 */
export function prepareMesh(floor, run) {
  const prefix = `FM${run.id}-`
  const findJoint = jointFinder(floor)
  const nodes = new Map(run.nodes.map((n) => {
    const joint = findJoint(n.x, n.y)
    return [n.local_uid, { node: n, joint, name: joint ? joint.uid : `${prefix}P${n.local_uid}` }]
  }))
  const loadsByParent = new Map()
  for (const l of floor.shell_loads) {
    if (!loadsByParent.has(l.shell_uid)) loadsByParent.set(l.shell_uid, [])
    loadsByParent.get(l.shell_uid).push(l)
  }
  const diaphragm = new Map(floor.shells.map((s) => [s.uid, s.diaphragm]))
  const elements = run.elements.map((e) => ({
    element: e,
    name: `${prefix}F${e.local_uid}`,
    label: `MF${e.local_uid}`,
    loads: loadsByParent.get(e.parent_uid) || [],
    diaphragm: diaphragm.get(e.parent_uid) || null,
  }))
  return { nodes, elements }
}
