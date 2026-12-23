// ---------------------------------------------------------------------------
// etabsText.js - the slab openings of an ETABS text model (.$et / .e2k).
//
// The .accdb export names the openings of a level but holds no shape for them.
// The text model does:
//   POINT "id" x y                               (model wide, plan coordinates)
//   AREA "A1" FLOOR|AREA|PANEL n "p1".."pn" ...  (model wide)
//   AREAASSIGN "A1" "P04" ... OPENING "Yes" ...  (gives the level)
// One area can be on several levels, and the assigns of one area on one level
// can be spread over several lines. Wall (PANEL) openings are not slab openings.
//
// Pure: text in, data out.
//   { stories: { P02: { openings: [{uid, vertices: [[x,y],...]}], unread: [{uid, reason}], wall: [uid] } },
//     fileErrors: [ ... ] }
// Every story of the file has an entry, also one without openings.
// Nothing is dropped silently: an opening whose shape cannot be read is in unread,
// and the wall openings, which are not used, are in wall.
// ---------------------------------------------------------------------------

const UNITS = /^UNITS\s+"([^"]*)"\s+"([^"]*)"/
const STORY = /^STORY\s+"([^"]+)"/
const POINT = /^POINT\s+"([^"]+)"\s+(\S+)\s+(\S+)/
const AREA = /^AREA\s+"([^"]+)"\s+(\w+)\s+(\d+)\s+(.*)$/
const ASSIGN = /^AREAASSIGN\s+"([^"]+)"\s+"([^"]+)"(.*)$/
const IS_OPENING = /\bOPENING\s+"Yes"/i

function area(v) {
  let a = 0
  for (let i = 0; i < v.length; i++) {
    const p = v[i]
    const q = v[(i + 1) % v.length]
    a += p[0] * q[1] - q[0] * p[1]
  }
  return Math.abs(a) / 2
}

// The outline of one area: { vertices } or { reason }.
function outline(a, points) {
  if (!a) return { reason: 'the file has no AREA line for it' }
  if (a.ids.length !== a.n) return { reason: `its AREA line lists ${a.ids.length} of ${a.n} points` }
  const vertices = []
  for (const id of a.ids) {
    const p = points.get(id)
    if (!p || !p.every(Number.isFinite)) return { reason: `point ${id} is not in the file` }
    const last = vertices[vertices.length - 1]
    if (!last || last[0] !== p[0] || last[1] !== p[1]) vertices.push(p)
  }
  const [first, last] = [vertices[0], vertices[vertices.length - 1]]
  if (vertices.length > 1 && first[0] === last[0] && first[1] === last[1]) vertices.pop()
  if (vertices.length < 3 || !(area(vertices) > 0)) return { reason: 'its points enclose no area in plan' }
  return { vertices }
}

export function parseEtabsText(text) {
  const points = new Map()
  const areas = new Map()
  const assigns = new Map()      // story -> area -> the text of all its assign lines
  const storyNames = []
  let lengthUnit = null
  for (const raw of String(text).split('\n')) {
    const line = raw.trim()
    let m
    if ((m = POINT.exec(line))) points.set(m[1], [Number(m[2]), Number(m[3])])
    else if ((m = ASSIGN.exec(line))) {
      if (!assigns.has(m[2])) assigns.set(m[2], new Map())
      const of = assigns.get(m[2])
      of.set(m[1], (of.get(m[1]) || '') + ' ' + m[3])
    } else if ((m = AREA.exec(line))) {
      const n = Number(m[3])
      areas.set(m[1], { type: m[2], n, ids: [...m[4].matchAll(/"([^"]*)"/g)].slice(0, n).map((q) => q[1]) })
    } else if ((m = STORY.exec(line))) storyNames.push(m[1])
    else if (lengthUnit === null && (m = UNITS.exec(line))) lengthUnit = m[2].toUpperCase()
  }

  if (!storyNames.length || !points.size) return { stories: {}, fileErrors: ['this is not an ETABS text model (.$et or .e2k): no stories or points were found'] }
  if (lengthUnit !== 'IN') {
    return { stories: {}, fileErrors: [lengthUnit === null
      ? 'the file has no UNITS line, so its length unit is unknown'
      : `the file is in ${lengthUnit} length units; this app works in inches. In ETABS set the units to inches and save the model again`] }
  }

  const stories = Object.fromEntries([...new Set([...storyNames, ...assigns.keys()])].map((s) => [s, { openings: [], unread: [], wall: [] }]))
  for (const [story, of] of assigns) {
    for (const [uid, words] of of) {
      if (!IS_OPENING.test(words)) continue
      const a = areas.get(uid)
      if (a?.type === 'PANEL') { stories[story].wall.push(uid); continue }      // an opening in a wall, not in the slab
      const o = outline(a, points)
      if (o.vertices) stories[story].openings.push({ uid, vertices: o.vertices })
      else stories[story].unread.push({ uid, reason: o.reason })
    }
  }
  return { stories, fileErrors: [] }
}
