/* mesh.js - the mesh in the page: nodes, elements as rings of 3 or more nodes, sides, lines, held nodes, thickness and load per element,
   every edit, undo / redo and the list of unfinished places. No drawing code and no server calls in here (tests/mesh_test.js runs it in node).

   The rules it keeps, whatever is drawn:
   - an edit is never refused for a mesh rule; only what the user touched changes (a crossing line may run straight between its two remaining nodes)
   - two thicknesses or two loads are never joined
   - no edit moves a column, a wall or a slab corner; a node on the slab edge slides along the edge
   - the area of the slab is kept (all but Delete)

   Doc   = one floor: the mesh shown, what the user deleted (out, holes) and the history over all of it.
   Mesh  = one version of the mesh. Faces are never changed in place: a new face replaces the old one, so a step holds only what changed. */
const MeshDoc = (() => {
'use strict';
const ON = 0.6;            /* in: a node this close to a column or wall stands on it */
const FLAT = 0.5;          /* in: a node this close to a side lies on it (the engine's hanging node tolerance) */
const THROUGH = 2;         /* in: a drawn line this close to a node goes through it */
const TURN = 40;           /* deg: a mesh line goes on through the straightest side within this */
const H = Math.hypot, BIG = 4194304;
const key = (a, b) => a < b ? a * BIG + b : b * BIG + a;

/* ---------- plane geometry ---------- */
const G = {
  segD(p, a, b){ const dx = b[0] - a[0], dy = b[1] - a[1], t = Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy || 1))),
    q = [a[0] + t * dx, a[1] + t * dy]; return {d:H(p[0] - q[0], p[1] - q[1]), q, t}; },
  inside(p, r){ let k = false; for(let i = 0, j = r.length - 1; i < r.length; j = i++){ const a = r[i], b = r[j];
    if((a[1] > p[1]) !== (b[1] > p[1]) && p[0] < a[0] + (p[1] - a[1]) * (b[0] - a[0]) / (b[1] - a[1])) k = !k; } return k; },
  area(r){ let A = 0; for(let i = 0, n = r.length; i < n; i++){ const a = r[i], b = r[(i + 1) % n]; A += a[0] * b[1] - b[0] * a[1]; } return A / 2; },
  mean(r){ let x = 0, y = 0; r.forEach(p => { x += p[0]; y += p[1]; }); return [x / r.length, y / r.length]; },
  mid:(a, b) => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2],
  cross(a, b, c, d){ const r = [b[0] - a[0], b[1] - a[1]], s = [d[0] - c[0], d[1] - c[1]], n = r[0] * s[1] - r[1] * s[0]; if(Math.abs(n) < 1e-9) return null;
    return {t:((c[0] - a[0]) * s[1] - (c[1] - a[1]) * s[0]) / n, u:((c[0] - a[0]) * r[1] - (c[1] - a[1]) * r[0]) / n}; },
  bend(a, u, b){ let d = Math.atan2(b[1] - u[1], b[0] - u[0]) - Math.atan2(u[1] - a[1], u[0] - a[0]); d = Math.abs(d * 180 / Math.PI) % 360; return d > 180 ? 360 - d : d; },
  folded(r){ if(G.area(r) < 0.5) return true; const n = r.length;
    for(let i = 0; i < n; i++) for(let j = i + 2; j < n; j++){ if(i === 0 && j === n - 1) continue; const c = G.cross(r[i], r[(i + 1) % n], r[j], r[(j + 1) % n]);
      if(c && c.t > .001 && c.t < .999 && c.u > .001 && c.u < .999) return true; }
    return false; }
};

/* ---------- one version of the mesh ----------
   floor = {columns:[{uid,x,y}], walls:[{uid,x1,y1,x2,y2}], tol, mat(parentUid) -> text of thickness and load, out:{col:Set, wall:Set}} (shared with the Doc) */
class Mesh {
  constructor(floor, data){
    this.floor = floor; this.xy = new Map(); this.F = new Map(); this.nf = new Map(); this.nn = 1; this.ne = 1; this.ver = 0; this.tx = null; this.T = null;
    data.nodes.forEach(([u, x, y]) => { this.xy.set(u, [x, y]); if(u >= this.nn) this.nn = u + 1; });
    data.faces.forEach(f => { this.put(f.id, Object.freeze({id:f.id, r:f.r.slice(), par:f.par, sec:f.sec})); if(f.id >= this.ne) this.ne = f.id + 1; });
    this.rim = data.rim || this.outline();
  }
  /* a stored run: 4 nodes per element. A node that stands on the side of an element it does not belong to (a line that stops on a wall) is put into
     that element's ring, so the elements are joined there in the drawing too. */
  static ofRun(floor, run){
    const faces = run.elements.map(e => ({id:e.local_uid, r:(e.ring || e.nodes).slice(), par:e.parent_uid, sec:e.section}));
    const nodes = run.nodes.map(n => [n.local_uid, +n.x, +n.y]), xy = new Map(nodes.map(n => [n[0], [n[1], n[2]]]));
    faces.forEach(f => { if(G.area(f.r.map(u => xy.get(u))) < 0) f.r.reverse(); });
    if(!run.ringed) for(let again = true, k = 0; again && k < 9; k++){                     /* two nodes on one side: one per round */
      again = false; const use = new Map();
      faces.forEach(f => f.r.forEach((a, i) => { const b = f.r[(i + 1) % f.r.length], q = key(a, b); use.has(q) ? use.set(q, null) : use.set(q, {f, a, b}); }));
      const one = [...use.values()].filter(Boolean), ends = new Set(one.flatMap(s => [s.a, s.b]));
      one.forEach(s => { const a = xy.get(s.a), b = xy.get(s.b), L = H(b[0] - a[0], b[1] - a[1]); let best = null, at = 2;
        ends.forEach(u => { if(u === s.a || u === s.b) return; const p = xy.get(u); if(p[0] < Math.min(a[0], b[0]) - 1 || p[0] > Math.max(a[0], b[0]) + 1 || p[1] < Math.min(a[1], b[1]) - 1 || p[1] > Math.max(a[1], b[1]) + 1) return;
          const d = G.segD(p, a, b); if(d.d <= FLAT && d.t * L > FLAT && (1 - d.t) * L > FLAT && d.t < at){ at = d.t; best = u; } });
        if(best != null && !s.f.r.includes(best)){ s.f.r.splice(s.f.r.findIndex((u, i) => u === s.a && s.f.r[(i + 1) % s.f.r.length] === s.b) + 1, 0, best); again = true; } });
    }
    return new Mesh(floor, {nodes, faces, rim:run.rim});
  }
  data(){ return {nodes:[...this.xy].map(([u, p]) => [u, p[0], p[1]]), faces:[...this.F.values()].map(f => ({id:f.id, r:f.r, par:f.par, sec:f.sec})), rim:this.rim}; }

  /* ----- the only two writers; an open transaction remembers what was there ----- */
  put(id, f){
    const was = this.F.get(id); if(this.tx && !this.tx.f.has(id)) this.tx.f.set(id, was || null);
    if(was) was.r.forEach(u => { const s = this.nf.get(u); if(s){ s.delete(id); if(!s.size) this.nf.delete(u); } });
    if(f){ this.F.set(id, f); f.r.forEach(u => { let s = this.nf.get(u); if(!s) this.nf.set(u, s = new Set()); s.add(id); }); } else this.F.delete(id);
    this.T = null;
  }
  place(u, p){ if(this.tx && !this.tx.n.has(u)) this.tx.n.set(u, this.xy.get(u) || null); p ? this.xy.set(u, p) : this.xy.delete(u); this.T = null; }
  ringTo(f, r, from){ const s = from || f; this.put(f.id, Object.freeze({id:f.id, r, par:s.par, sec:s.sec})); return this.F.get(f.id); }

  /* ----- what is where ----- */
  at(u){ return this.xy.get(u); }
  ring(f, mv){ return f.r.map(u => mv && mv.get(u) || this.xy.get(u)); }
  mat(f){ return this.floor.mat(f.par); }
  same(f, g){ return this.mat(f) === this.mat(g); }
  area(){ let A = 0; this.F.forEach(f => A += G.area(this.ring(f))); return A; }
  topo(){                      /* sides and neighbours of the whole mesh, made once per edit */
    if(this.T) return this.T; const e = new Map(), nb = new Map(), add = (a, b) => { const s = nb.get(a); s ? s.includes(b) || s.push(b) : nb.set(a, [b]); };
    this.F.forEach(f => { for(let i = 0, n = f.r.length; i < n; i++){ const a = f.r[i], b = f.r[(i + 1) % n], k = key(a, b), s = e.get(k); s ? s.f.push(f) : e.set(k, {a, b, f:[f]}); add(a, b); add(b, a); } });
    return this.T = {e, nb};
  }
  side(a, b){ return this.topo().e.get(key(a, b)); }
  /* live answers during an edit, from the faces of the node only */
  around(u){ const s = new Set(); (this.nf.get(u) || []).forEach(id => { const r = this.F.get(id).r, n = r.length; r.forEach((v, i) => { if(v === u){ s.add(r[(i + 1) % n]); s.add(r[(i + n - 1) % n]); } }); }); return [...s]; }
  users(a, b){ const o = []; (this.nf.get(a) || []).forEach(id => { const f = this.F.get(id), n = f.r.length; f.r.forEach((v, i) => { const w = f.r[(i + 1) % n]; if(v === a && w === b || v === b && w === a) o.push({f, i, fwd:v === a}); }); }); return o; }

  col(u){ const p = this.at(u), o = this.floor.out.col; return this.floor.columns.find(c => !o.has(c.uid) && H(c.x - p[0], c.y - p[1]) < ON); }
  wall(u){ const p = this.at(u), o = this.floor.out.wall; return this.floor.walls.find(w => !o.has(w.uid) && G.segD(p, [w.x1, w.y1], [w.x2, w.y2]).d < ON); }
  outer(u){ const o = []; this.around(u).forEach(v => { if(this.users(u, v).length === 1) o.push(v); }); return o; }        /* the slab edge sides at a node */
  /* may the slab edge run straight from a to c? Not when a point of the first outline is more than the edge tolerance off it. */
  edgeOk(a, c, u){ const tol = Math.max(this.floor.tol, ON); if(u && G.segD(u, a, c).d > tol) return false; const L = H(c[0] - a[0], c[1] - a[1]);
    return !this.rim.some(p => { const s = G.segD(p, a, c); return s.d > tol && s.d < 3 * tol && s.t * L > 1 && (1 - s.t) * L > 1; }); }
  corner(u){ const o = this.outer(u); if(!o.length) return false; return o.length !== 2 || G.segD(this.at(u), this.at(o[0]), this.at(o[1])).d > Math.max(this.floor.tol, ON); }
  held(u){ return !!(this.col(u) || this.wall(u) || this.corner(u)); }
  /* where a node may go: anywhere, along the slab edge, or nowhere (a slab corner) */
  slide(u, to){ const o = this.outer(u); if(!o.length) return to; const p = this.at(u); if(this.corner(u)) return p;
    const a = this.at(o[0]), c = this.at(o[1]), s = [G.segD(to, a, p), G.segD(to, p, c)], k = s[0].d <= s[1].d ? 0 : 1, L = k ? H(c[0] - p[0], c[1] - p[1]) : H(p[0] - a[0], p[1] - a[1]);
    const far = Math.min(.45, 1 / (L || 1)), t = k ? Math.min(s[1].t, 1 - far) : Math.max(s[0].t, far), A = k ? p : a, B = k ? c : p; return [A[0] + t * (B[0] - A[0]), A[1] + t * (B[1] - A[1])]; }
  mixed(u){ const f = [...(this.nf.get(u) || [])].map(id => this.F.get(id)); return f.some(g => !this.same(g, f[0])); }          /* between two thicknesses or loads */

  faceAt(p){ let hit = null; this.F.forEach(f => { if(!hit && G.inside(p, this.ring(f))) hit = f; }); return hit; }
  nodeAt(p, r){ let b = null, d = r; this.nf.forEach((_, u) => { const q = this.xy.get(u), k = H(q[0] - p[0], q[1] - p[1]); if(k < d){ d = k; b = u; } }); return b; }
  sideAt(p, r, inner = true){ let b = null, d = r; this.topo().e.forEach(s => { if(inner && (s.f.length < 2 || s.f[0] === s.f[1])) return; const A = this.at(s.a), B = this.at(s.b);
    if(p[0] < Math.min(A[0], B[0]) - d || p[0] > Math.max(A[0], B[0]) + d || p[1] < Math.min(A[1], B[1]) - d || p[1] > Math.max(A[1], B[1]) + d) return; const k = G.segD(p, A, B).d; if(k < d){ d = k; b = s; } }); return b; }
  nodesIn(a, b){ const x0 = Math.min(a[0], b[0]), x1 = Math.max(a[0], b[0]), y0 = Math.min(a[1], b[1]), y1 = Math.max(a[1], b[1]); return [...this.nf.keys()].filter(u => { const q = this.at(u); return q[0] >= x0 && q[0] <= x1 && q[1] >= y0 && q[1] <= y1; }); }

  /* the ring without the nodes of lines that stop on a wall: with 4 left the element is finished, as in the engine */
  core(f){ let r = f.r; for(let i = 0; r.length > 4 && i < r.length; i++){ const n = r.length, u = r[i]; if(G.segD(this.at(u), this.at(r[(i + n - 1) % n]), this.at(r[(i + 1) % n])).d <= FLAT && this.wall(u)){ r = r.filter((_, k) => k !== i); i = -1; } } return r; }

  /* ----- a mesh line ----- */
  /* the whole line through one side: straight on at each node, ends at a slab edge or an opening; [[from, to], ...] in order */
  trace(a, b){
    const {e, nb} = this.topo(), out = [[a, b]], seen = new Set([key(a, b)]);
    for(const back of [false, true]){ let p = back ? b : a, u = back ? a : b;
      for(;;){ let best = null, bd = TURN; nb.get(u).forEach(v => { if(v === p) return; const s = e.get(key(u, v)); if(s.f.length < 2 || s.f[0] === s.f[1]) return; const d = G.bend(this.at(p), this.at(u), this.at(v)); if(d < bd){ bd = d; best = v; } });
        if(best == null || seen.has(key(u, best))) break; seen.add(key(u, best)); back ? out.unshift([best, u]) : out.push([u, best]); p = u; u = best; } }
    return out;
  }
  static nodesOf(L){ return [...new Set([L[0][0], ...L.map(s => s[1])])]; }
  /* what Delete line would do: sides that go, sides that stay (two thicknesses or loads, or an element that goes round another one), nodes that go with their two neighbours */
  planLine(L){
    const go = [], stay = []; L.forEach(s => { const x = this.side(s[0], s[1]); (x && x.f.length === 2 && x.f[0] !== x.f[1] && this.same(x.f[0], x.f[1]) ? go : stay).push(s); });
    const gone = new Set(go.map(s => key(s[0], s[1]))), drop = [];
    new Set(go.flat()).forEach(u => { const n = this.topo().nb.get(u).filter(v => !gone.has(key(u, v))); if(n.length === 2 && this.mayDrop(u, n)) drop.push([u, n]); });
    return {go, stay, drop};
  }
  /* a node left with two sides goes, the line runs straight. Not on a column, wall or slab corner. */
  mayDrop(u, n){
    if(this.col(u) || this.wall(u)) return false; const a = this.at(n[0]), c = this.at(n[1]);
    if(this.outer(u).length) return n.every(v => this.users(u, v).length === 1) && this.edgeOk(a, c, this.at(u));
    return !this.mixed(u) || G.segD(this.at(u), a, c).d <= Math.max(this.floor.tol, ON);            /* the line between two thicknesses or loads shifts no more than the slab edge may */
  }
  /* keep: elements that were not picked keep their shape, so only a node on a straight line goes */
  drop(u, keep){
    const n = this.around(u); if(keep && n.length === 2 && this.nf.get(u).size > 1 && G.segD(this.at(u), this.at(n[0]), this.at(n[1])).d > ON) return false; if(n.length !== 2 || !this.mayDrop(u, n) || this.users(n[0], n[1]).length) return false; const fs = [...this.nf.get(u)].map(id => this.F.get(id));
    if(fs.some(f => new Set(f.r).size < 4)) return false;
    fs.forEach(f => this.ringTo(f, f.r.filter(v => v !== u))); return true;
  }
  /* take one side out: its two elements become one. The larger one gives the slab object. */
  removeSide(a, b){
    const s = this.users(a, b); if(s.length !== 2 || s[0].f === s[1].f || s[0].fwd === s[1].fwd || !this.same(s[0].f, s[1].f)) return false;
    const turn = (r, i) => r.slice(i).concat(r.slice(0, i)), [x, y] = s, f = x.f, g = y.f, n = f.r.length, m = g.r.length;
    let r = turn(f.r, (x.i + 1) % n).concat(turn(g.r, (y.i + 1) % m).slice(1, -1));                 /* f from the side's end round to its start, then g between them */
    for(let i = 0; r.length > 3 && i < r.length; i++){ const k = r.length; if(r[i] === r[(i + 2) % k]){ const cut = [(i + 1) % k, (i + 2) % k]; r = r.filter((_, j) => !cut.includes(j)); i = -1; } }   /* a side with the element on both sides and a free end */
    const big = G.area(this.ring(f)) >= G.area(this.ring(g)) ? f : g; this.put(g.id, null); this.ringTo(f, r, big); return true;
  }
  /* a new node on a side: both elements get it */
  insert(a, b, p){ const u = this.nn++; this.place(u, p); const fs = new Map(); this.users(a, b).forEach(x => fs.set(x.f.id, x.f));
    fs.forEach(f => { const r = []; f.r.forEach((v, i) => { r.push(v); const w = f.r[(i + 1) % f.r.length]; if(v === a && w === b || v === b && w === a) r.push(u); }); this.ringTo(f, r); }); return u; }
  /* divide the element that holds the line u-v */
  cut(u, v){
    if(u === v || this.users(u, v).length) return 0; const m = G.mid(this.at(u), this.at(v));
    for(const id of this.nf.get(u) || []){ const f = this.F.get(id); if(!f.r.includes(v) || !G.inside(m, this.ring(f))) continue; let best = null;
      f.r.forEach((x, i) => { if(x !== u) return; f.r.forEach((y, j) => { if(y !== v) return; const r = f.r.slice(i).concat(f.r.slice(0, i)), k = (j - i + f.r.length) % f.r.length, p = r.slice(0, k + 1), q = r.slice(k).concat(r[0]);
        if(p.length < 3 || q.length < 3) return; const w = Math.min(G.area(p.map(z => this.at(z))), G.area(q.map(z => this.at(z)))); if(!best || w > best.w) best = {w, p, q}; }); });
      if(!best) continue; this.ringTo(f, best.p); this.put(this.ne, Object.freeze({id:this.ne, r:best.q, par:f.par, sec:f.sec})); this.ne++; return 1; }
    return 0;
  }
  sweep(){ this.tx.f.forEach((was, id) => { const f = this.F.get(id); [...(was ? was.r : []), ...(f ? f.r : [])].forEach(u => { if(!this.nf.has(u) && this.xy.has(u)) this.place(u, null); }); }); this.tx.n.forEach((_, u) => { if(!this.nf.has(u) && this.xy.has(u)) this.place(u, null); }); }

  /* ----- where a drawn line meets the mesh, in order ----- */
  hits(p, q){
    const o = [], L = H(q[0] - p[0], q[1] - p[1]); if(L < 1) return o; const near = new Set(), dx = (q[0] - p[0]) / L, dy = (q[1] - p[1]) / L;
    this.nf.forEach((_, u) => { const c = this.at(u), d = Math.abs((c[0] - p[0]) * dy - (c[1] - p[1]) * dx); if(d >= THROUGH) return; const s = (c[0] - p[0]) * dx + (c[1] - p[1]) * dy; if(s > -THROUGH && s < L + THROUGH){ near.add(u); o.push({t:s / L, u, p:c}); } });
    this.topo().e.forEach(s => { if(near.has(s.a) || near.has(s.b)) return; const a = this.at(s.a), b = this.at(s.b), c = G.cross(p, q, a, b); if(c && c.u > 0 && c.u < 1 && c.t > -1 / L && c.t < 1 + 1 / L) o.push({t:c.t, s, p:[a[0] + c.u * (b[0] - a[0]), a[1] + c.u * (b[1] - a[1])]}); });
    return o.sort((x, y) => x.t - y.t);
  }

  /* ----- split: the new line through the side nearest the pointer and the side across ----- */
  sidesOf(f){              /* the 4 sides of an element with 4 corners, nodes in the middle of a side belong to the side; null for any other shape */
    const n = f.r.length, r = this.ring(f), c = n === 4 ? [0, 1, 2, 3] : [...r.keys()].filter(i => G.bend(r[(i + n - 1) % n], r[i], r[(i + 1) % n]) > 10); if(c.length !== 4) return null;
    return c.map((i, k) => { const s = [f.r[i]]; for(let j = i; j !== c[(k + 1) % 4];){ j = (j + 1) % n; s.push(f.r[j]); } return s; });
  }
  through(s){              /* the place a split line crosses a side: the node nearest its middle, else its middle */
    const a = this.at(s[0]), b = this.at(s[s.length - 1]), m = G.mid(a, b); let u = null, d = 1e18; s.slice(1, -1).forEach(v => { const q = this.at(v), k = H(q[0] - m[0], q[1] - m[1]); if(k < d){ d = k; u = v; } });
    return u != null ? {u, p:this.at(u)} : {a:s[0], b:s[1], p:m};
  }
  planSplit(p, row){
    const f = this.faceAt(p); if(!f) return null; let S = this.sidesOf(f);
    if(!S){ const n = f.r.length; if(n < 4) return null; S = f.r.map((u, i) => [u, f.r[(i + 1) % n]]); }
    let b = 0, d = 1e18; S.forEach((s, i) => { for(let k = 0; k + 1 < s.length; k++){ const w = G.segD(p, this.at(s[k]), this.at(s[k + 1])).d; if(w < d){ d = w; b = i; } } });
    const o = (b + Math.floor(S.length / 2)) % S.length, pts = [this.through(S[b]), this.through(S[o])];
    if(row) for(const end of [0, 1]){ let g = f, x = pts[end ? pts.length - 1 : 0]; const seen = new Set([f.id]);
      while(x.u == null){ const s = this.side(x.a, x.b), h = s.f.find(z => z !== g); if(!h || seen.has(h.id)) break; seen.add(h.id); const T = this.sidesOf(h); if(!T) break;
        const i = T.findIndex(t => t.length === 2 && key(t[0], t[1]) === key(x.a, x.b)); if(i < 0) break; x = this.through(T[(i + 2) % 4]); g = h; end ? pts.push(x) : pts.unshift(x); } }
    return {f, pts};
  }

  /* the nodes Align takes with the picked one: the same mesh line, within the tolerance; nodes on columns, walls and slab corners stay out. i = 1 for one y, 0 for one x */
  alignPick(u, i, tol){
    const p = this.at(u), n = this.topo().nb.get(u).filter(v => { const q = this.at(v), s = this.side(u, v); return s.f.length === 2 && s.f[0] !== s.f[1] && Math.abs(q[i] - p[i]) < Math.abs(q[1 - i] - p[1 - i]); });
    const s = new Set(); n.forEach(v => Mesh.nodesOf(this.trace(u, v)).forEach(w => { if(w !== u && !this.held(w) && Math.abs(this.at(w)[i] - p[i]) <= tol) s.add(w); })); return s;
  }

  /* ----- unfinished places: listed, never in the way ----- */
  unfinished(){
    const o = [], done = new Set(), add = (k, p, what, red, f) => { if(!done.has(k)){ done.add(k); o.push({key:k, p, what, red:!!red, f}); } };
    this.F.forEach(f => { const r = this.ring(f); if(G.folded(r)) return add('f' + f.id, G.mean(r), 'folded element', true, f.id); const c = this.core(f); if(c.length === 4) return;
      const q = c.map(u => this.at(u)), n = c.length; if(n === 3) return add('f' + f.id, G.mean(q), 'element with 3 nodes', false, f.id);
      q.map((p, i) => [G.bend(q[(i + n - 1) % n], p, q[(i + 1) % n]), i]).sort((x, y) => x[0] - y[0]).slice(0, n - 4).forEach(([, i]) => add('n' + c[i], q[i], `element with ${n} nodes`, false, f.id)); });
    this.nf.forEach((s, u) => { if(s.size > 4) add('n' + u, this.at(u), `${s.size} elements at one node`); });
    const used = new Map(); this.nf.forEach((_, u) => { const p = this.at(u), k = Math.round(p[0]) * 1e7 + Math.round(p[1]); used.set(k, p); });
    this.floor.columns.forEach(c => { if(this.floor.out.col.has(c.uid)) return; for(let i = -1; i < 2; i++) for(let j = -1; j < 2; j++){ const p = used.get((Math.round(c.x) + i) * 1e7 + Math.round(c.y) + j); if(p && H(p[0] - c.x, p[1] - c.y) < ON) return; }
      const p = [c.x, c.y]; if(this.faceAt(p) || this.sideAt(p, 1, false)) add('c' + c.uid, p, 'column with no element corner on it'); });
    return o;
  }
  outline(){ const s = new Set(); this.topo().e.forEach(x => { if(x.f.length === 1){ s.add(x.a); s.add(x.b); } }); return [...s].map(u => this.at(u)); }
}

/* ---------- one floor: the mesh shown, what is deleted, the history ----------
   floor: see Mesh, without out. send(event) gets {no, op:'do'|'undo'|'redo', step} for every change, numbered; a step is plain data. */
const EMPTY = {col:[], wall:[], slab:[]};
class Doc {
  constructor(floor, was){
    was = was || {}; this.floor = Object.assign({}, floor, {out:{col:new Set(), wall:new Set(), slab:new Set()}}); this.out = EMPTY; this.holes = []; this.setOut(was.out || EMPTY); this.holes = was.holes || [];
    this.ver = was.ver == null ? null : was.ver; this.drawn = !!was.drawn; this.mesh = null; this.meshes = new Map(); this.steps = (was.steps || []).slice(); this.pos = was.pos == null ? this.steps.length : was.pos;
    this.no = was.no || 0; this.send = () => {}; this.un = null;
  }
  setOut(o){ this.out = o; ['col', 'wall', 'slab'].forEach(k => { const s = this.floor.out[k]; s.clear(); (o[k] || []).forEach(u => s.add(u)); }); if(this.mesh) this.mesh.T = null; }
  /* the mesh of a version; the caller loads it once from the server */
  keep(ver, mesh){ this.meshes.set(ver, mesh); if(ver === this.ver) this.mesh = mesh; this.un = null; }
  show_(ver){ this.ver = ver; this.mesh = ver == null ? null : this.meshes.get(ver) || null; this.un = null; }
  unfinished(){ return this.mesh ? this.un || (this.un = this.mesh.unfinished()) : []; }
  event(op, step){ this.no++; this.send({no:this.no, op, step}); }

  /* one edit = one step. fn changes the mesh and may give a text; false = nothing was done */
  commit(what, fn){
    const m = this.mesh, tx = {n:new Map(), f:new Map(), s:{out:this.out, holes:this.holes, rim:m ? m.rim : null}}, n0 = m ? m.F.size : 0; if(m) m.tx = tx; let said;
    try { said = fn(m); if(m && said !== false) m.sweep(); } catch(e){ said = e; }
    if(m) m.tx = null;
    const d = {n:[], f:[], s:{}}, flat = f => f && {id:f.id, r:f.r, par:f.par, sec:f.sec};
    tx.n.forEach((b, u) => { const a = m.xy.get(u) || null; if(b !== a && !(a && b && a[0] === b[0] && a[1] === b[1])) d.n.push([u, b, a]); });
    tx.f.forEach((b, id) => { const a = m.F.get(id) || null; if(b !== a) d.f.push([id, flat(b), flat(a)]); });
    if(tx.s.out !== this.out) d.s.out = [tx.s.out, this.out]; if(tx.s.holes !== this.holes) d.s.holes = [tx.s.holes, this.holes]; if(m && tx.s.rim !== m.rim) d.s.rim = [tx.s.rim, m.rim];
    if(said === false || said instanceof Error){ this.put(d, 0); if(said instanceof Error) throw said; return null; }
    if(!d.n.length && !d.f.length && !Object.keys(d.s).length) return null;
    const step = {what, d}, mesh = !!(d.n.length || d.f.length);
    if(mesh && !this.drawn){          /* the first edit of a run is a version of its own; the run is never written over */
      const from = this.ver, to = 'v' + (this.no + 1), base = {nodes:m.data().nodes, faces:m.data().faces, rim:m.rim}; step.fork = {from, to}; this.meshes.delete(from); this.meshes.set(to, m); this.ver = to; this.drawn = true; step.base = Doc.before(base, d); }
    step.ver = this.ver; this.push(step); return {what, said:typeof said === 'string' ? said : '', from:n0, to:m ? m.F.size : 0, unfinished:this.unfinished().length};
  }
  /* the whole mesh as it was before the step: sent once, when a version starts */
  static before(now, d){ const n = new Map(now.nodes.map(x => [x[0], x])), f = new Map(now.faces.map(x => [x.id, x])); d.n.forEach(([u, b]) => b ? n.set(u, [u, b[0], b[1]]) : n.delete(u)); d.f.forEach(([id, b]) => b ? f.set(id, b) : f.delete(id));
    return {nodes:[...n.values()], faces:[...f.values()], rim:d.s.rim ? d.s.rim[0] : now.rim}; }
  push(step){ this.steps.length = this.pos; const {base, ...kept} = step; this.steps.push(kept); this.pos++; this.un = null; if(this.mesh) this.mesh.ver++; this.event('do', step); }
  put(d, k){                  /* k 0 = as before the step, 1 = as after it */
    const m = this.mesh, i = 1 + k; if(m){ d.f.forEach(x => m.put(x[0], null)); d.n.forEach(x => m.place(x[0], x[i] ? [x[i][0], x[i][1]] : null)); d.f.forEach(x => x[i] && m.put(x[0], Object.freeze({id:x[i].id, r:x[i].r, par:x[i].par, sec:x[i].sec}))); }
    if(d.s.out) this.setOut(d.s.out[k]); if(d.s.holes) this.holes = d.s.holes[k]; if(d.s.rim && m) m.rim = d.s.rim[k]; this.un = null; if(m){ m.T = null; m.ver++; }
  }
  /* another mesh on the plan: a run that finished (auto), a version from the list, or none */
  swap(what, ver, drawn, mesh, auto){
    if(auto && this.ver != null) this.push(this.swapTo('Old mesh taken away', null, false));
    if(mesh) this.meshes.set(ver, mesh); const s = this.swapTo(what, ver, drawn); if(auto) s.auto = true; this.push(s);
  }
  swapTo(what, ver, drawn){ const s = {what, run:[this.ver, ver], drawn:[this.drawn, !!drawn]}; this.show_(ver); this.drawn = !!drawn; return s; }

  /* -> {what} | {none:true} | {need:version}: the page loads that version, keeps it and calls again */
  step(by){
    const s = by < 0 ? this.steps[this.pos - 1] : this.steps[this.pos]; if(!s) return {none:true};
    if(s.run){ const k = by < 0 ? 0 : 1, v = s.run[k]; if(v != null && !this.meshes.has(v)) return {need:v}; this.show_(v); this.drawn = s.drawn[k]; if(s.out) this.setOut(s.out[k]); }
    else { if((s.d.n.length || s.d.f.length) && !this.mesh) return {need:this.ver}; this.put(s.d, by < 0 ? 0 : 1);
      if(s.fork){ const {from, to} = s.fork, now = by < 0 ? from : to; this.meshes.delete(by < 0 ? to : from); this.meshes.set(now, this.mesh); this.ver = now; this.drawn = by > 0; } }
    this.pos += by < 0 ? -1 : 1; if(this.mesh) this.mesh.ver++; this.event(by < 0 ? 'undo' : 'redo'); return {what:s.what};
  }
  /* the auto mesh that Undo Auto Mesh would take back; none when no mesh is shown */
  autoAt(){ if(this.ver != null) for(let i = this.pos - 1; i >= 0; i--) if(this.steps[i].auto) return i; return -1; }
  /* back to the floor before the last run; edits after it go with it -> {what, after} */
  undoAuto(){ const i = this.autoAt(); if(i < 0) return {none:true}; let after = 0; while(this.pos > i){ const last = this.steps[this.pos - 1], r = this.step(-1); if(r.need != null) return r; if(!last.auto) after++; } return {what:this.steps[i].what, after}; }

  /* ----- the edits ----- */
  deleteLine(L, what = 'Delete line'){
    return this.commit(what, m => { const p = m.planLine(L); if(!p.go.length) return false; let round = 0; p.go.forEach(s => { if(m.users(s[0], s[1]).length && !m.removeSide(s[0], s[1])) round++; });
      new Set(p.go.flat()).forEach(u => m.nf.has(u) && m.drop(u, what === 'Merge')); const t = []; if(p.stay.length) t.push(`${p.stay.length} piece${p.stay.length > 1 ? 's stay' : ' stays'} between two thicknesses or loads`);
      if(round) t.push(`${round} piece${round > 1 ? 's stay' : ' stays'}: an element would go round another one`); return t.join('. '); });
  }
  merge(ids){ const s = new Set(ids), L = []; this.mesh.topo().e.forEach(x => { if(x.f.length === 2 && x.f[0] !== x.f[1] && s.has(x.f[0].id) && s.has(x.f[1].id)) L.push([x.a, x.b]); }); return L.length ? this.deleteLine(L, 'Merge') : null; }
  drawAlong(what, pts){       /* pts in order: {u} a node, or {a, b, p} a new node on side a-b */
    return this.commit(what, m => { const made = [], ids = pts.map(x => { if(x.u != null) return x.u; const u = m.insert(x.a, x.b, x.p); made.push(u); return u; }); let n = 0; for(let i = 1; i < ids.length; i++) n += m.cut(ids[i - 1], ids[i]); if(!n) return false;
      made.forEach(u => { const r = m.around(u); if(r.length === 2 && !m.users(r[0], r[1]).length) [...m.nf.get(u)].forEach(id => { const f = m.F.get(id); m.ringTo(f, f.r.filter(v => v !== u)); }); }); return ''; });
  }
  drawLine(p, q){ const h = this.mesh.hits(p, q).map(x => x.u != null ? {u:x.u} : {a:x.s.a, b:x.s.b, p:x.p}); return h.length < 2 ? null : this.drawAlong('Draw line', h); }
  split(p, row){ const s = this.mesh.planSplit(p, row); return s && this.drawAlong(row ? 'Split row' : 'Split', s.pts); }
  /* mv: node -> place, already slid along the slab edge */
  move(what, mv, said){ return this.commit(what, m => { let n = 0; mv.forEach((q, u) => { const p = m.at(u); if(p && (p[0] !== q[0] || p[1] !== q[1])){ m.place(u, [q[0], q[1]]); n++; } }); return n ? said || `${n} node${n > 1 ? 's' : ''} moved` : false; }); }
  deleteFaces(ids, stayOpen){
    return this.commit('Delete', m => { const fs = ids.map(id => m.F.get(id)).filter(Boolean); if(!fs.length) return false; const pts = fs.flatMap(f => m.ring(f));
      if(stayOpen) this.holes = this.holes.concat(fs.map(f => ({id:`${this.no + 1}.${f.id}`, on:true, ring:m.ring(f).map(p => [p[0], p[1]])}))); m.rim = m.rim.concat(pts.map(p => [p[0], p[1]])); fs.forEach(f => m.put(f.id, null));
      return `${fs.length} element${fs.length > 1 ? 's' : ''}`; });
  }
  deleteOut(kind, uids, said){ const have = new Set(this.out[kind]), add = uids.filter(u => !have.has(u)); if(!add.length) return null; return this.commit('Delete', () => { this.setOut(Object.assign({}, this.out, {[kind]:this.out[kind].concat(add)})); return said; }); }
  holeOn(id, on){ return this.commit(on ? 'Opening kept' : 'Opening not kept', () => { if(!this.holes.some(h => h.id === id && h.on !== on)) return false; this.holes = this.holes.map(h => h.id === id ? Object.assign({}, h, {on}) : h); return ''; }); }
}
return {Mesh, Doc, G, key, ON, THROUGH, TURN};
})();
if(typeof module !== 'undefined') module.exports = MeshDoc;
