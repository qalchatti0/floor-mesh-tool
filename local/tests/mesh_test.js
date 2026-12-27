/* mesh_test.js - the mesh module without a browser: node local/tests/mesh_test.js [run.json ...]
   2,000 random edits with a fixed seed on every mesh given and on made-up floors: slab area kept, no side with 3 elements, thicknesses never joined,
   undo to the start gives the first mesh exactly, redo gives the last one, and the numbered steps alone rebuild it. */
const fs = require('fs'), path = require('path');
const M = require(process.env.MESH_JS || path.join(__dirname, '..', 'page', 'mesh.js')), {Mesh, Doc, G, key} = M;
let bad = 0; const ok = (name, yes, note) => { if(!yes) bad++; if(!yes || !process.env.QUIET) console.log(`${yes ? 'PASS' : 'FAIL'} ${name}${note ? ' (' + note + ')' : ''}`); };
const rnd = seed => () => { seed = seed + 0x6D2B79F5 | 0; let t = Math.imul(seed ^ seed >>> 15, 1 | seed); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; };

/* a made-up floor: nx x ny elements, wavy inner lines, an opening, a thicker part, columns and one wall */
function made(nx, ny, wave = 12){
  const id = (i, j) => 1 + i + j * (nx + 1), nodes = [], faces = [], hole = (i, j) => i >= 8 && i < 11 && j >= 5 && j < 8, columns = []; let f = 1;
  const rim = (i, j) => i === 0 || j === 0 || i === nx || j === ny || (i >= 8 && i <= 11 && j >= 5 && j <= 8);
  for(let j = 0; j <= ny; j++) for(let i = 0; i <= nx; i++){ const c = i % 4 === 0 && j % 4 === 0, w = c || rim(i, j) || j === 10 ? 0 : wave; nodes.push({local_uid:id(i, j), x:i * 100 + w * Math.sin(i * 7 + j * 3), y:j * 100 + w * Math.sin(i * 5 + j * 11)}); if(c) columns.push({uid:'C' + i + '_' + j, x:i * 100, y:j * 100}); }
  for(let j = 0; j < ny; j++) for(let i = 0; i < nx; i++) if(!hole(i, j)) faces.push({local_uid:f++, nodes:[id(i, j), id(i + 1, j), id(i + 1, j + 1), id(i, j + 1)], parent_uid:i < 6 && j >= ny - 4 ? 'T12' : j < 3 ? 'L2' : 'S10', section:'S'});
  const used = new Set(faces.flatMap(e => e.nodes));
  return {run:{nodes:nodes.filter(n => used.has(n.local_uid)), elements:faces}, floor:{columns, walls:[{uid:'W1', x1:1300, y1:1000, x2:1700, y2:1000}], tol:12, mat:p => p}};
}
function ofFixture(file){
  const d = JSON.parse(fs.readFileSync(file, 'utf8')), fl = d.floor, t = {}, loads = {}, m = {}; fl.slab_props.forEach(s => t[s.section] = s.thickness_in);
  (fl.shell_loads || []).forEach(l => (loads[l.shell_uid] = loads[l.shell_uid] || []).push([l.pattern, l.direction, l.load_ksi].join(':'))); fl.shells.forEach(s => m[s.uid] = (t[s.section] || '?') + '|' + (loads[s.uid] || []).sort().join(';'));
  return {run:d.run, floor:{columns:fl.plan_columns.filter(c => c.section !== 'DriftRecorder'), walls:fl.plan_segments.filter(g => g.kind === 'WALL'), tol:12, mat:p => m[p] || '?'}};
}
const flat = m => JSON.stringify([[...m.xy].sort((a, b) => a[0] - b[0]), [...m.F.values()].sort((a, b) => a.id - b.id)]);
const outline = m => { let A = 0; m.topo().e.forEach(s => { if(s.f.length === 1){ const f = s.f[0], i = f.r.findIndex((u, k) => u === s.a && f.r[(k + 1) % f.r.length] === s.b), [a, b] = i >= 0 ? [m.at(s.a), m.at(s.b)] : [m.at(s.b), m.at(s.a)]; A += (a[0] * b[1] - b[0] * a[1]) / 2; } }); return A; };
/* areas per thickness and load: what an edit may only change along the slab edge */
const parts = m => { const o = {}; m.F.forEach(f => { const k = m.mat(f); o[k] = (o[k] || 0) + G.area(m.ring(f)); }); return o; };
function replay(events, floor, first){      /* what the server does: the numbered steps alone, from the first one on */
  let mesh = null, log = [], pos = 0;
  events.forEach(e => { if(e.op === 'do'){ log.length = pos; log.push(e.step); pos++; if(e.step.base && !mesh) mesh = {n:new Map(e.step.base.nodes.map(x => [x[0], [x[1], x[2]]])), f:new Map(e.step.base.faces.map(x => [x.id, x]))}; } const k = e.op === 'undo' ? 0 : 1; if(e.op === 'redo') pos++; const s = log[e.op === 'undo' ? --pos : pos - 1]; if(!s.d || !mesh) return;
    s.d.n.forEach(x => x[1 + k] ? mesh.n.set(x[0], x[1 + k]) : mesh.n.delete(x[0])); s.d.f.forEach(x => x[1 + k] ? mesh.f.set(x[0], x[1 + k]) : mesh.f.delete(x[0])); });
  return mesh && JSON.stringify([[...mesh.n].sort((a, b) => a[0] - b[0]), [...mesh.f.values()].sort((a, b) => a.id - b.id)]);
}
function monkey(name, src, edits, seed, kinds, stay){
  const doc = new Doc(src.floor, {ver:7}), R = rnd(seed), events = []; doc.send = e => events.push(JSON.parse(JSON.stringify(e))); doc.keep(7, Mesh.ofRun(doc.floor, src.run)); const first = flat(doc.mesh), A0 = doc.mesh.area();
  const pick = a => a[Math.floor(R() * a.length)], count = {}, why = []; let area = A0, worst = 0, undone = 0, slow = 0, tot = 0, longest = 0;
  const xs = [...doc.mesh.xy.values()], box = [Math.min(...xs.map(p => p[0])), Math.min(...xs.map(p => p[1])), Math.max(...xs.map(p => p[0])), Math.max(...xs.map(p => p[1]))], any = () => [box[0] + R() * (box[2] - box[0]), box[1] + R() * (box[3] - box[1])];
  for(let k = 0; k < edits; k++){
    const m = doc.mesh, op = pick(kinds), before = m.area(), rimWas = outline(m), partsWas = parts(m); let r = null, borders = 0; const mix = new Map([...m.nf.keys()].filter(u => m.mixed(u)).map(u => [u, m.around(u).map(v => Math.hypot(m.at(v)[0] - m.at(u)[0], m.at(v)[1] - m.at(u)[1])).reduce((x, y) => x + y, 0)])); const t0 = performance.now();
    const was = new Map(op === 'J' || op === 'X' || op === 'L' || op === 'l' ? [...m.F.values()].map(f => [f.id, G.area(m.ring(f))]) : []); let mine = [];
    if(op === 'E'){ const s = pick([...m.topo().e.values()]); if(s.f.length === 2) r = doc.deleteLine(m.trace(s.a, s.b)); }
    if(op === 'L') r = doc.drawLine(any(), any());
    if(op === 'l'){ const a = any(); r = doc.drawLine(a, [a[0] + (R() - .5) * 400, a[1] + (R() < .5 ? 0 : (R() - .5) * 400)]); }
    if(op === 'X') r = doc.split(any(), R() < .3);
    if(op === 'J'){ const f = m.faceAt(any()); if(f){ const ids = [f.id]; f.r.forEach((u, i) => { const s = m.side(u, f.r[(i + 1) % f.r.length]); s.f.forEach(g => { if(R() < .5 && m.same(f, g)) ids.push(g.id); }); }); mine = ids; r = doc.merge(ids); } }
    if(op === 'M'){ const u = pick([...m.nf.keys()]), p = m.at(u); r = doc.move('Move node', new Map([[u, m.slide(u, [p[0] + (R() - .5) * 60, p[1] + (R() - .5) * 60])]])); }
    if(op === 'A'){ const u = pick([...m.nf.keys()]), i = R() < .5 ? 0 : 1, mv = new Map(); m.alignPick(u, i, 12).forEach(v => { const q = m.at(v).slice(); q[i] = m.at(u)[i]; mv.set(v, m.slide(v, q)); }); r = doc.move('Align', mv); }
    if(op === 'D'){ const f = pick([...m.F.values()]); if(m.F.size > 20) r = doc.deleteFaces([f.id], R() < .5); }
    if(op === 'U'){ for(let j = Math.floor(R() * 4); j >= 0; j--){ doc.step(-1); undone++; } if(R() < .6) doc.step(1); if(!doc.mesh) { doc.step(1); } }
    const ms = performance.now() - t0; mix.forEach((len, u) => { if(!doc.mesh.nf.has(u)) borders += len / 2; });       /* a dropped node on the line between two thicknesses: at most 12 in high over its two sides */ tot += ms; longest = Math.max(longest, ms); if(r) count[op] = (count[op] || 0) + 1;
    const now = doc.mesh, over = [...now.topo().e.values()].filter(s => s.f.length > 2).length; if(over) why.push(`${k} ${op}: ${over} sides with 3 elements`);
    if(op === 'J') was.forEach((a, id) => { const f = now.F.get(id); if(!mine.includes(id) && (!f || Math.abs(G.area(now.ring(f)) - a) > 1000)) why.push(`${k} J: element ${id}, not picked, changed its shape`); });
    const small = [...now.F.values()].filter(f => f.r.length < 3 || new Set(f.r).size < 3).length; if(small) why.push(`${k} ${op}: ${small} elements with under 3 nodes`);
    if([...now.xy.keys()].some(u => !now.nf.has(u))) why.push(`${k} ${op}: a node without an element`); if([...now.F.values()].some(f => f.r.some(u => !now.xy.has(u)))) why.push(`${k} ${op}: an element without its node`);
    if(op !== 'U' && op !== 'D'){ const a = now.area(), rim = outline(now) - rimWas; const off = Math.abs(a - before - rim); worst = Math.max(worst, off); if(off > .01) why.push(`${k} ${op}: area ${before.toFixed(2)} -> ${a.toFixed(2)}, the slab edge gives ${rim.toFixed(2)}`);
      if('ELXJl'.includes(op)){ const p = parts(now), may = 'EJ'.includes(op) ? borders * 12 : 0; Object.keys(partsWas).forEach(q => { if(Math.abs((p[q] || 0) - partsWas[q]) > .01 + Math.abs(rim) + may) why.push(`${k} ${op}: ${q} area ${partsWas[q].toFixed(1)} -> ${(p[q] || 0).toFixed(1)}`); }); }
      if('LlXJ'.includes(op) === true && op !== 'J' && Math.abs(rim) > .01) why.push(`${k} ${op}: the slab edge moved`); }
    if(why.length > 8) break;
  }
  why.slice(0, 8).forEach(w => console.log('   ' + w)); const kept = doc.mesh.area();
  ok(`${name}: ${edits} random edits`, !why.length, `${JSON.stringify(count)}, ${undone} undone, ${src.run.elements.length} -> ${doc.mesh.F.size} elements, area ${A0.toFixed(0)} -> ${kept.toFixed(0)}, worst inner difference ${worst.toExponential(1)}, ${(tot / edits).toFixed(2)} ms mean, ${longest.toFixed(0)} ms longest, ${doc.unfinished().length} unfinished`);
  if(stay) return doc;
  const last = flat(doc.mesh), pos = doc.pos; ok(`${name}: the numbered steps alone give the same mesh`, replay(events, src.floor) === last); while(doc.pos) if(doc.step(-1).need != null) break; ok(`${name}: undo to the start gives the first mesh exactly`, flat(doc.mesh) === first && doc.ver === 7 && !doc.drawn); while(doc.pos < pos) doc.step(1); ok(`${name}: redo gives the last mesh exactly`, flat(doc.mesh) === last);
  return doc;
}
module.exports = {made, ofFixture, monkey, ok};
if(require.main === module){
  const files = process.argv.slice(2), all = ['E', 'L', 'l', 'X', 'J', 'M', 'A', 'U', 'l', 'X'];
  monkey('made up 40 x 30', made(40, 30), 2000, 1227, all); monkey('made up 20 x 16, deletes', made(20, 16), 2000, 5, ['E', 'J', 'E', 'l', 'U', 'M', 'D']); monkey('made up 20 x 16, lines out', made(20, 16), 400, 9, ['E', 'J']);
  files.forEach((f, i) => { const s = ofFixture(f), m = Mesh.ofRun(Object.assign({}, s.floor, {out:{col:new Set(), wall:new Set()}}), s.run), un = m.unfinished(); console.log(`${path.basename(f)}: ${m.F.size} elements, ${[...m.F.values()].filter(x => x.r.length > 4).length} with a line that stops on a wall, ${un.length} unfinished at the start: ${[...new Set(un.map(u => u.what))].join(', ')}`); monkey(path.basename(f), s, 2000, 100 + i, all); });
  console.log(bad ? `${bad} FAIL` : 'no page errors'); process.exit(bad ? 1 : 0);
}
