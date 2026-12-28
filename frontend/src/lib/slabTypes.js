// ---------------------------------------------------------------------------
// slabTypes.js - which slab objects of a floor are meshed. A section can be
// unticked as a whole, a single slab part can be picked on the plan. Pure functions.
// ---------------------------------------------------------------------------
const NONE = 'no section'
const sectionOf = (shell) => shell.section || NONE
const sqft = (areaIn2) => (areaIn2 || 0) / 144      // the floor JSON holds in²

// [{ section, count, sqft }], largest area first
export function slabTypes(floor) {
  const m = new Map()
  for (const s of floor.shells) {
    const t = m.get(sectionOf(s)) || { section: sectionOf(s), count: 0, sqft: 0 }
    t.count += 1; t.sqft += sqft(s.area)
    m.set(t.section, t)
  }
  return [...m.values()].sort((a, b) => b.sqft - a.sqft || a.section.localeCompare(b.section))
}

// a dummy slab is not meshed unless he ticks it
export function defaultOffSections(floor) {
  return slabTypes(floor).map((t) => t.section).filter((s) => /dummy/i.test(s))
}

// what a stored run left out, so the plan shades it again after a reload; null = a run from before slab parts could be left out
export const offOfRun = (params) => (Array.isArray(params?.exclude_slab_uids)
  ? { sections: [...(params.exclude_sections || [])], uids: params.exclude_slab_uids.map(String) } : null)

// uids of every shell that is not meshed
export function leftOutUids(floor, offSections, offUids) {
  const off = new Set(offSections)
  const picked = new Set(offUids.map(String))
  return new Set(floor.shells.filter((s) => off.has(sectionOf(s)) || picked.has(String(s.uid))).map((s) => s.uid))
}

// what the engine is told: it knows sections by name, so slabs that have none go by uid
export function slabExclusions(floor, offSections, offUids) {
  const bare = offSections.includes(NONE) ? floor.shells.filter((s) => !s.section).map((s) => String(s.uid)) : []
  return { sections: offSections.filter((s) => s !== NONE), slabUids: [...new Set([...offUids.map(String), ...bare])] }
}

export const nothingToMesh = (floor, offSections, offUids) => leftOutUids(floor, offSections, offUids).size === floor.shells.length

// the picked parts, for their list
export function leftOutParts(floor, offUids) {
  const by = new Map(floor.shells.map((s) => [String(s.uid), s]))
  return offUids.filter((u) => by.has(String(u))).map((u) => {
    const s = by.get(String(u))
    return { uid: String(u), label: s.label, section: sectionOf(s), sqft: sqft(s.area) }
  })
}

export const toggle = (list, x) => (list.includes(x) ? list.filter((v) => v !== x) : [...list, x])
