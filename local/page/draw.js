/* draw.js - the drawing. Four layers in one SVG, x in model inches, y negated:
     gBase   slab or elements, their sides, loads. Drawn once per edit: one path per thickness, one for the sides, one for the edges.
     gModel  walls, beams, columns, openings. Drawn again only when one of them changed.
     gUn     the rings of unfinished places
     gOver   hover, picks, shades: at most once per frame, and only when its text changed
   Zoom and pan change the viewBox only. What keeps its size on the screen takes it from --tk-px (cadview sets it): no redraw for that either. */
const PLAN = {model:'', over:'', base:'', un:null};
const P = (x, y) => `${Math.round(x * 100) / 100},${-Math.round(y * 100) / 100}`, PT = p => P(p[0], p[1]);
const ringD = r => 'M' + r.map(PT).join('L') + 'Z';
const DR = {                       /* pieces for the overlay */
  poly:(r, c) => `<path class="${c}" d="${ringD(r)}"/>`,
  seg:(a, b, c) => `<path class="${c}" d="M${PT(a)}L${PT(b)}"/>`,
  segs:(L, c) => `<path class="${c}" d="${L.map(s => `M${PT(s[0])}L${PT(s[1])}`).join('')}"/>`,
  sides:(m, L, c) => DR.segs(L.map(s => [m.at(s[0]), m.at(s[1])]), c),
  dot:(p, r, c) => `<circle class="${c}" cx="${p[0]}" cy="${-p[1]}" style="r:calc(${r}px*var(--tk-px))"/>`,
  dots:(ps, r, c) => ps.map(p => DR.dot(p, r, c)).join(''),
  box:(a, b, c) => DR.poly([[a[0], a[1]], [b[0], a[1]], [b[0], b[1]], [a[0], b[1]]], c),
  /* the elements as they would be with these nodes in their new places */
  shades:(m, mv) => { const f = new Set(); mv.forEach((_, u) => (m.nf.get(u) || []).forEach(id => f.add(id))); let ok = '', bad = '';
    f.forEach(id => { const r = m.ring(m.F.get(id), mv); MeshDoc.G.folded(r) ? bad += ringD(r) : ok += ringD(r); });
    return (ok ? `<path class="gh" d="${ok}"/>` : '') + (bad ? `<path class="fold" d="${bad}"/>` : '') + DR.dots([...mv.values()], 4.5, 'to'); }
};
const over = h => { if(h !== PLAN.over){ PLAN.over = h; $('gOver').innerHTML = h; } };
/* pixels on the screen -> inches in the model */
const px = n => n / cad.scale();

/* ---------- thickness and loads ---------- */
/* what may never be joined: {thick, loads, key} of a slab object */
function partsOf(f){
  const t = {}, l = {}, out = new Map(); (f.slab_props || []).forEach(s => t[s.section] = s.thickness_in);
  (f.shell_loads || []).forEach(q => (l[q.shell_uid] = l[q.shell_uid] || []).push([q.pattern, q.direction, q.load_ksi]));
  f.shells.forEach(s => { const loads = (l[s.uid] || []).map(q => q.join(' ')).sort(), th = t[s.section];
    out.set(String(s.uid), {uid:String(s.uid), section:s.section, thick:th, loads, load:loads.join(' + '), key:(th == null ? s.section : th) + '|' + loads.join(' + '), shell:s}); });
  return out;
}
const COLOURS = ['#cfe3f7', '#fbe0b4', '#d6f0d2', '#efd5ef', '#d3ecec', '#f2d4d4', '#e0dcf5', '#e4e8c8'];
const PINNED = {10:'#cfe3f7', 12:'#fbe0b4'};
/* one colour per thickness of the project: 10 and 12 in as in the mockup, the others in turn, thinnest first. The same thickness has the same colour on every floor */
function thickColour(t){ if(t == null) return '#eef2f8'; if(PINNED[t]) return PINNED[t]; const k = MT.thick.filter(x => !PINNED[x]).indexOf(t); return COLOURS[2 + Math.max(k, 0) % (COLOURS.length - 2)]; }
const colourOf = part => !MT.show.thickness || !part ? '#eef2f8' : thickColour(part.thick);
/* hatches [angle, spacing in model inches, crossed]: every load set but the usual one (by area, over the project) has its own */
const HATCHES = [[45, 30], [135, 30], [90, 30], [0, 30], [45, 30, 1], [0, 30, 1], [45, 16], [135, 16], [90, 16], [0, 16], [45, 16, 1], [0, 16, 1]];
function hatchOf(name){ const k = MT.loads.sets.filter(n => n !== MT.loads.usual).indexOf(name); return k < 0 ? -1 : k % HATCHES.length; }
const hatchDefs = () => HATCHES.map(([a, w, cross], k) => { const l = (x1, y1, x2, y2) => `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="#55606e" stroke-width="1.2"/>`;
  return `<pattern id="mtHatch${k}" width="${w}" height="${w}" patternUnits="userSpaceOnUse" patternTransform="rotate(${a})">${l(w / 2, 0, w / 2, w)}${cross ? l(0, w / 2, w, w / 2) : ''}</pattern>`; }).join('');

/* ---------- the layers ---------- */
let cad = null;
function initPlan(){
  $('mtSvg').innerHTML = `<defs>${hatchDefs()}</defs><g id="gBase"></g><g id="gModel"></g><g id="gUn"></g><g id="gOver"></g>`;
  cad = TK.CadView($('mtView'), {svg:$('mtSvg'), extents, status:{set textContent(t){ say(t); }}, onHover:(w, e) => { $('mtAt').textContent = hoverText(w, e); return null; }});
  initPointer();
}
function extents(){ const b = MT.view && MT.view.floor.bbox; return b ? {x:b.x_min, y:-b.y_max, w:b.x_max - b.x_min, h:b.y_max - b.y_min} : {x:0, y:0, w:100, h:100}; }
function hoverText(w, e){
  const t = e.target, at = `x ${w.x.toFixed(1)}, y ${(-w.y).toFixed(1)} in`; if(t && t.dataset && t.dataset.tip) return t.dataset.tip + ' · ' + at;
  const s = MT.view && under([w.x, -w.y]); return (s ? s + ' · ' : '') + at;
}
/* the element or slab object under the pointer, in words */
function under(p){
  const m = MT.doc && MT.doc.mesh; let part, head;
  if(m){ const f = m.faceAt(p); if(!f) return ''; part = MT.parts.get(String(f.par)); head = `Element ${f.id}`; }
  else { const s = slabAt(p); if(!s) return ''; part = MT.parts.get(String(s.uid)); head = 'Slab ' + (s.label || s.uid); }
  return head + ' · ' + (part ? [part.section, part.thick != null ? part.thick + ' in' : '', part.name].filter(Boolean).join(' · ') : 'no slab object');
}
const shellRing = s => (s.vertices || s.corners || []).map(u => MT.pts[u]).filter(Boolean);
/* the slab object there, the small one before the large one it lies on */
function slabAt(p){ let b = null, a = 1e18; MT.view.floor.shells.forEach(s => { if(MT.doc && MT.doc.floor.out.slab.has(String(s.uid))) return; const r = shellRing(s); if(r.length < 3 || !MeshDoc.G.inside(p, r)) return; const k = Math.abs(MeshDoc.G.area(r)); if(k < a){ a = k; b = s; } }); return b; }

function plan(fit){
  $('mtName').textContent = meshName(); if(!MT.view){ ['gBase', 'gModel', 'gUn', 'gOver'].forEach(i => $(i).innerHTML = ''); PLAN.model = PLAN.over = ''; return; }
  base(); model(); rings_(); over(''); if(CMD.cur && CMD.cur.redraw) CMD.cur.redraw();
  if(fit) PLAN.fit = true; fitNow();
}
/* the whole floor on the screen; behind the Import page it waits until the plan is there again */
function fitNow(){ if(!PLAN.fit) return; requestAnimationFrame(() => { if(!PLAN.fit || !$('mtView').clientWidth) return; PLAN.fit = false; cad.fit(); }); }
function base(){
  const f = MT.view.floor, m = MT.doc.mesh, on = MT.layers, fill = new Map(), hatch = new Map(), put = (map, k, d) => map.set(k, (map.get(k) || '') + d);
  const add = (part, d) => { put(fill, colourOf(part), d); const k = MT.show.loads && part ? hatchOf(part.name) : -1; if(k >= 0) put(hatch, k, d); }; let h = '', bad = '', off_ = '';
  if(m && on.mesh){
    const at = new Map(); m.nf.forEach((_, u) => at.set(u, PT(m.at(u))));
    m.F.forEach(x => { const part = MT.parts.get(String(x.par)); let d = 'M'; x.r.forEach((u, i) => d += (i ? 'L' : '') + at.get(u)); d += 'Z'; add(part, d); });
    let a = '', b = ''; m.topo().e.forEach(s => { const d = `M${at.get(s.a)}L${at.get(s.b)}`; s.f.length === 1 ? b += d : a += d; });
    MT.doc.unfinished().forEach(u => { if(u.red && m.F.has(u.f)) bad += ringD(m.ring(m.F.get(u.f))); });
    h = `<path class="ln" d="${a}"/><path class="bd" d="${b}"/>` + (bad ? `<path class="fold" d="${bad}"/>` : '');
    const left = leftNow(f); f.shells.forEach(s => { const r = shellRing(s);
      if(r.length > 2 && (left.uids.has(String(s.uid)) || left.sections.has(s.section) && (!isDummy(s.section) || on.offslab))) off_ += ringD(r); });
  } else if(on.shells){
    const off = slabsLeftOut(f), gone = MT.doc.floor.out.slab; let b = '';
    f.shells.forEach(s => { const r = shellRing(s); if(r.length < 3) return; const d = ringD(r), part = MT.parts.get(String(s.uid));
      if(gone.has(String(s.uid)) || off.has(s.section)){ if(gone.has(String(s.uid)) || !isDummy(s.section) || on.offslab) off_ += d; return; } add(part, d); b += d; });
    h = `<path class="bd" d="${b}"/>`;
  }
  $('gBase').innerHTML = (off_ ? `<path class="off" d="${off_}"/>` : '') + [...fill].map(([c, d]) => `<path d="${d}" fill="${c}"/>`).join('') + [...hatch].map(([k, d]) => `<path fill="url(#mtHatch${k})" d="${d}"/>`).join('') + h;
}
function model(){
  const v = MT.view, f = v.floor, on = MT.layers, out = MT.doc.floor.out, L = []; const run = MT.run;
  if(on.openings && v.opening_list) v.opening_list.openings.forEach(o => L.push(`<polygon class="op${MT.ticked.includes(o.uid) ? ' cut' : ''}" data-op="${esc(o.uid)}" points="${o.vertices.map(PT).join(' ')}" data-tip="${esc('Opening ' + o.uid + (MT.ticked.includes(o.uid) ? ' · cut out' : ' · not cut') + (MT.tab === 'auto' ? ' (click to change)' : ''))}"/>`));
  f.plan_segments.forEach(g => { const wall = g.kind === 'WALL'; if(wall ? !on.walls : !on.beams) return; const no = wall && out.wall.has(String(g.uid));
    L.push(`<line class="${wall ? 'wall' : 'beam'}${no ? ' no' : ''}" x1="${g.x1}" y1="${-g.y1}" x2="${g.x2}" y2="${-g.y2}" data-tip="${esc((wall ? 'Wall ' : 'Beam ') + (g.label || g.uid) + (no ? ' · not used (deleted by you)' : ''))}"/>`); });
  if(on.columns){ const b = f.bbox, r = Math.max(6, Math.min(12, (b.x_max - b.x_min) / 400)), all = columnsShown(), gone = dummyOnly(f), lone = onLeftOut(f), left = new Set(MT.doc.left || []);
    all.forEach(c => { const mine = out.col.has(String(c.uid)), dum = gone(c), rec = left.has(String(c.uid)), alone = !dum && lone(c), no = mine || alone; if(dum && !on.offslab && !mine) return;
      L.push(`<rect class="col${no ? ' no' : dum || rec ? ' out' : ''}" x="${c.x - r}" y="${-c.y - r}" width="${2 * r}" height="${2 * r}" data-tip="${esc('Column ' + (c.label || c.uid) + ' · ' + (c.section || 'no section') + (mine ? ' · not used (deleted by you)' : alone ? ' · not used: it stands only on slab that is left out' : dum ? ' · left out: it stands only on a dummy slab' : rec ? ' · left out' : ''))}"/>`); });
    const cmp = run ? run.column_compare : (source() === 'P3D' && v.column_list && v.column_list.compare); if(on.leftout && cmp) cmp.left_out.forEach(c => L.push(`<rect class="col out" x="${c.x - r}" y="${-c.y - r}" width="${2 * r}" height="${2 * r}" data-tip="${esc('Gravity column ' + (c.label || c.uid) + ' left out: ' + c.reason)}"/>`)); }
  const x = f.bbox; lineEdits().forEach(e => L.push(e.axis === 'X' ? `<line class="edit ${e.edit_type}" x1="${e.coordinate}" y1="${-x.y_max}" x2="${e.coordinate}" y2="${-x.y_min}"/>` : `<line class="edit ${e.edit_type}" x1="${x.x_min}" y1="${-e.coordinate}" x2="${x.x_max}" y2="${-e.coordinate}"/>`));
  const h = L.join(''); if(h !== PLAN.model){ PLAN.model = h; $('gModel').innerHTML = h; }
}
/* the places of the last check before export (pages.js): red rings until the next edit or Esc */
const CK = {doc:null, no:0, lines:[], i:-1};
const ckOn = () => !!CK.doc && CK.doc === MT.doc && CK.doc.no === CK.no;
function ckOff(){ if(!CK.doc) return; CK.doc = null; rings_(); }
function rings_(){ const u = MT.doc && MT.tab === 'draw' && MT.showUn ? MT.doc.unfinished() : [];
  $('gUn').innerHTML = u.map(x => DR.dot(x.p, 7, 'un')).join('') + (ckOn() ? CK.lines.map((l, i) => l.at ? DR.dot(l.at, i === CK.i ? 13 : 9, i === CK.i ? 'ck on' : 'ck') : '').join('') : ''); }
/* the columns of the mesh shown, or of the source chosen for the next run */
function columnsShown(){ const v = MT.view, r = MT.run; return r && r.plan_columns ? r.plan_columns : !r && source() === 'P3D' && v.column_list ? v.column_list.columns : v.floor.plan_columns; }
function meshName(){
  const v = MT.view; if(!v) return 'No model loaded: File > Import'; const r = MT.run;
  return `Floor Plan ${v.floor.story_label}: ` + (!r ? 'slab as in the model' : r.peek ? r.peek : `Mesh #${r.id}${MT.doc && MT.doc.drawn ? ', edited by you' : ''}`);
}
