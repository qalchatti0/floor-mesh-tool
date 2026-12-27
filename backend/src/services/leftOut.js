// ---------------------------------------------------------------------------
// leftOut.js - for a copy to another level: this level's slab parts and columns
// that stand where the left-out ones of the copied run stand. Uids differ from
// level to level, places do not. Pure functions.
// ---------------------------------------------------------------------------
import { SAME_TOL } from './columnList.js'

const near = (a, b) => Math.hypot(a.x - b.x, a.y - b.y) <= SAME_TOL

function outline(floor) {
  const at = new Map(floor.points.map((p) => [p.uid, p]))
  return (shell) => (shell.vertices || shell.corners).map((u) => at.get(u))
}

// every corner of each outline lies on a corner of the other
const sameOutline = (a, b) => a.every((p) => b.some((q) => near(p, q))) && b.every((p) => a.some((q) => near(p, q)))

// OUT: { uids: shells of `target`, missing: labels of the source parts with no twin }
export function matchShells(source, uids = [], target) {
  const of = outline(source)
  const on = outline(target)
  const out = []
  const missing = []
  for (const s of source.shells.filter((x) => uids.includes(String(x.uid)))) {
    const t = target.shells.find((x) => !out.includes(String(x.uid)) && sameOutline(of(s), on(x)))
    if (t) out.push(String(t.uid))
    else missing.push(s.label || s.uid)
  }
  return { uids: out, missing }
}

export function matchColumns(source, uids = [], target) {
  const off = source.filter((c) => uids.includes(String(c.uid)))
  return target.filter((c) => off.some((s) => near(s, c))).map((c) => String(c.uid))
}
