/* cmds2.js - Draw Line, Delete, Unfinished places, Even Out, Copy To Floors, and the lengths typed while a line or a move is on its way. */

/* ---------- a typed length: digits while the command waits for its end; the text stands beside the pointer ---------- */
const TY = {t:''};
const LEN = Object.assign(document.createElement('input'), {type:'text'}); LEN.dataset.num = 'len'; LEN.dataset.unit = 'in';
const lengthOf = t => { try { const v = TK.NumBox.parse(t.trim(), LEN); return Number.isFinite(v) ? v : null; } catch(e){ return null; } };
/* null = nothing typed; [length] along the pointer's direction; [x, y] = the shift itself */
function typed(){ if(!TY.t.trim()) return null; const v = TY.t.split(',').map(lengthOf); return v.length > 2 || v.some(x => x == null) ? null : v; }
function typeKey(e){
  const c = CMD.cur; if(!c || !c.typing || !c.typing() || e.ctrlKey || e.metaKey || e.altKey) return false; const k = e.key;
  if(/^[0-9.\-]$/.test(k) || (TY.t && /^[,'"\/ mftinc]$/.test(k))) TY.t += k;
  else if(k === 'Backspace' && TY.t) TY.t = TY.t.slice(0, -1);
  else if(k === 'Escape' && TY.t) TY.t = '';
  else if(k === 'Enter' && TY.t){ if(typed()) c.typed(); else { say(`"${TY.t}" is not a length`, true); TY.t = ''; } }
  else return false;
  e.preventDefault(); rehover(); return true;
}
/* the end of a line or move from a, with the pointer at q: the typed length in the same direction */
function typedEnd(a, q){ const v = typed(); if(!v) return q; if(v.length > 1) return [a[0] + v[0], a[1] + v[1]]; const L = Math.hypot(q[0] - a[0], q[1] - a[1]); return L < 1e-9 ? q : [a[0] + (q[0] - a[0]) / L * v[0], a[1] + (q[1] - a[1]) / L * v[0]]; }

/* ---------- Draw Line {L}: two clicks ---------- */
const LN = {a:null};
/* the point a click would take: a node, the middle of a side, a side. Ortho wins: the line stays level or upright, the snap only gives its end. */
function snapAt(p, ev, a){
  const m = mesh(); let q = [...p], h = 0; const ortho = a && MT.ortho; if(ortho){ h = Math.abs(p[0] - a[0]) >= Math.abs(p[1] - a[1]) ? 1 : 2; q = h === 1 ? [p[0], a[1]] : [a[0], p[1]]; }
  if(!MT.snap || ev.altKey) return {q};
  const u = near(p); if(u != null){ const c = m.at(u); return {q:h === 1 ? [c[0], a[1]] : h === 2 ? [a[0], c[1]] : [...c], at:c, k:'node'}; }
  const s = m.sideAt(ortho ? q : p, px(9), false); if(!s) return {q}; const A = m.at(s.a), B = m.at(s.b);
  if(ortho){ const far = h === 1 ? [a[0] + (q[0] >= a[0] ? 1e5 : -1e5), a[1]] : [a[0], a[1] + (q[1] >= a[1] ? 1e5 : -1e5)], c = MeshDoc.G.cross(a, far, A, B); if(!c || c.u < 0 || c.u > 1 || c.t < 0) return {q}; const e = [A[0] + c.u * (B[0] - A[0]), A[1] + c.u * (B[1] - A[1])]; return {q:e, at:e, k:'side'}; }
  const mid = MeshDoc.G.mid(A, B); if(Math.hypot(mid[0] - p[0], mid[1] - p[1]) < px(9)) return {q:mid, at:mid, k:'mid'};
  const e = MeshDoc.G.segD(p, A, B).q; return {q:e, at:e, k:'side'};
}
/* the marks of the kit: square = node, triangle = middle, cross = on a side */
function snapMark(s){ if(!s.at) return ''; const r = px(6), [x, y] = s.at; return s.k === 'node' ? DR.poly([[x - r, y - r], [x + r, y - r], [x + r, y + r], [x - r, y + r]], 'sn') : s.k === 'mid' ? DR.poly([[x - r, y - r], [x + r, y - r], [x, y + r]], 'sn') : DR.segs([[[x - r, y - r], [x + r, y + r]], [[x - r, y + r], [x + r, y - r]]], 'sn'); }
const lineTo = (p, ev) => { const s = snapAt(p, ev, LN.a); return Object.assign(s, {q:typedEnd(LN.a, s.q)}); };
function drawnLine(b){ const a = LN.a; LN.a = null; TY.t = ''; label(); if(!edit(d => d.drawLine(a, b), 'No line: it has to cross two mesh lines')) CMD.redraw(); }
CMD.add('line', {key:'L', label:'Draw Line', tab:'draw', group:'lines',
  start(){ LN.a = null; TY.t = ''; }, stop(){ LN.a = null; TY.t = ''; label(); }, after(){ LN.a = null; TY.t = ''; label(); },
  prompt:() => LN.a ? 'Draw line: click the end, or type the length and Enter   [F8 Ortho, Alt = no snap]' : 'Draw line: click the start',
  panel:h => { h.innerHTML = note('Click the start, then the end. The line counts from the first to the last mesh line it crosses.'); },
  hover(p, ev){ if(!LN.a){ label(); return over(snapMark(snapAt(p, ev))); } const s = lineTo(p, ev), h = mesh().hits(LN.a, s.q), r = h.length > 1 ? [h[0].p, h[h.length - 1].p] : null;
    over((r ? DR.seg(r[0], r[1], 'dl') : DR.seg(LN.a, s.q, 'ghl')) + DR.dot(LN.a, 4, 'to') + snapMark(s)); label(ev, TY.t || inch(Math.hypot(...(r ? [r[1][0] - r[0][0], r[1][1] - r[0][1]] : [s.q[0] - LN.a[0], s.q[1] - LN.a[1]])))); },
  click(p, ev){ if(!LN.a){ LN.a = snapAt(p, ev).q; return CMD.redraw(); } drawnLine(lineTo(p, ev).q); },
  typing:() => !!LN.a, typed(){ if(MOUSE.last) drawnLine(lineTo(world(MOUSE.last), MOUSE.last).q); },
  back(){ if(!LN.a) return false; LN.a = null; TY.t = ''; label(); return true; }
});

/* ---------- Delete {D}: one kind at a time ---------- */
const DL = {kind:'col', s:new Set(), keep:true};
const NAMES = {col:'column', wall:'wall', slab:'slab part', el:'element'};
const kind = () => DL.kind === 'slab' && mesh() ? 'el' : DL.kind;
const wallsHere = () => MT.view.floor.plan_segments.filter(g => g.kind === 'WALL');
/* what may be picked: [id, points] of the kind, without what is deleted already */
function things(){
  const k = kind(), out = MT.doc.floor.out; if(k === 'el') return [...mesh().F.values()].map(f => [f.id, mesh().ring(f)]);
  if(k === 'col') return columnsShown().filter(c => !out.col.has(String(c.uid))).map(c => [String(c.uid), [[+c.x, +c.y]]]);
  if(k === 'wall') return wallsHere().filter(g => !out.wall.has(String(g.uid))).map(g => [String(g.uid), [[g.x1, g.y1], [g.x2, g.y2]]]);
  const off = slabsLeftOut(MT.view.floor); return MT.view.floor.shells.filter(s => !out.slab.has(String(s.uid)) && !off.has(s.section)).map(s => [String(s.uid), shellRing(s)]).filter(t => t[1].length > 2);
}
function thingAt(p, gone){
  const k = kind(), out = MT.doc.floor.out; let id = null, d = 1e18;
  if(k === 'el'){ const f = mesh().faceAt(p); return f ? f.id : null; }
  if(k === 'slab'){ const s = slabAt(p); return s && !slabsLeftOut(MT.view.floor).has(s.section) ? String(s.uid) : null; }
  if(k === 'col') columnsShown().forEach(c => { const h = Math.hypot(c.x - p[0], c.y - p[1]); if(out.col.has(String(c.uid)) === !!gone && h < Math.min(d, Math.max(px(13), 14))){ d = h; id = String(c.uid); } });
  else wallsHere().forEach(g => { const h = MeshDoc.G.segD(p, [g.x1, g.y1], [g.x2, g.y2]).d; if(out.wall.has(String(g.uid)) === !!gone && h < Math.min(d, px(10))){ d = h; id = String(g.uid); } });
  return id;
}
const thingDraw = (r, how) => r.length === 1 ? DR.box([r[0][0] - px(8), r[0][1] - px(8)], [r[0][0] + px(8), r[0][1] + px(8)], how ? 'pf' : 'ho') : r.length === 2 ? DR.seg(r[0], r[1], how ? 'pl' : 'hl') : DR.poly(r, how ? 'pf' : 'ho');
/* the same columns in the other list (Gravity model or P3D): deleted together, whichever the next run uses */
function twins(uids){
  const s = new Set(uids), v = MT.view, all = [...v.floor.plan_columns, ...((v.column_list || {}).columns || [])], at = [...columnsShown(), ...all].filter(c => s.has(String(c.uid)));
  all.forEach(c => { if(at.some(q => Math.hypot(q.x - c.x, q.y - c.y) < 3)) s.add(String(c.uid)); }); return [...s];
}
CMD.add('delete', {key:'D', label:'Delete', tab:null, group:'model', before:true, noMesh:true,
  start(){ DL.s.clear(); }, stop(){ DL.s.clear(); }, after(){ DL.s.clear(); },
  prompt:() => `Delete ${NAMES[kind()]}s: click or drag a box (${DL.s.size} picked), right-click takes out, Enter deletes`,
  panel(h){ const r = E2('div', {cls:'rw'}), s = E2('select', {id:'mtDelKind', cls:'col2'}); [['col', 'Columns'], ['wall', 'Walls'], ['slab', mesh() ? 'Elements' : 'Slab Parts']].forEach(([v, t]) => s.appendChild(new Option(t, v)));
    s.value = DL.kind; s.onchange = () => { s.blur(); DL.kind = s.value; DL.s.clear(); CMD.redraw(); }; r.append(E2('label', {text:'What'}), s); h.appendChild(r);
    if(kind() === 'el'){ const t = E2('div', {cls:'rw tk'}); t.innerHTML = `<label><input type="checkbox" id="mtDelKeep"${DL.keep ? ' checked' : ''}> Stays an opening in later auto meshes</label>`; t.querySelector('input').onchange = e => { DL.keep = e.target.checked; e.target.blur(); }; h.appendChild(t); }
    h.appendChild(E2('div', {cls:'nt', text:'Deleted in this tool only, never in the model. Ctrl+Z brings it back.'})); },
  enterText:() => DL.s.size ? 'Delete' : null,
  hover(p){ const id = thingAt(p); let h = ''; if(DL.s.size || id != null) things().forEach(([i, r]) => { if(DL.s.has(i)) h += thingDraw(r, true); if(i === id) h += thingDraw(r); }); over(h); cursor(id != null ? 'pointer' : ''); },
  click(p){ const id = thingAt(p); if(id == null){ if(!['el', 'slab'].includes(kind()) && thingAt(p, true) != null) say('Deleted already. Ctrl+Z brings it back'); return; } DL.s.has(id) ? DL.s.delete(id) : DL.s.add(id); picks(); },
  /* left to right: what lies in the box; right to left: what it touches */
  box(a, b){ const x0 = Math.min(a[0], b[0]), x1 = Math.max(a[0], b[0]), y0 = Math.min(a[1], b[1]), y1 = Math.max(a[1], b[1]), q = p => p[0] >= x0 && p[0] <= x1 && p[1] >= y0 && p[1] <= y1, R = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
    const cuts = r => r.some(q) || r.some((p, i) => (r.length > 2 || i === 0) && r.length > 1 && R.some((c, j) => { const t = MeshDoc.G.cross(p, r[(i + 1) % r.length], c, R[(j + 1) % 4]); return t && t.t >= 0 && t.t <= 1 && t.u >= 0 && t.u <= 1; })) || r.length > 2 && MeshDoc.G.inside(R[0], r);
    things().forEach(([id, r]) => { if(b[0] < a[0] ? cuts(r) : r.every(q)) DL.s.add(id); }); picks(); },
  right(p){ const id = thingAt(p); if(id == null || !DL.s.delete(id)) return false; picks(); return true; },
  enter(){ const k = kind(), ids = [...DL.s], n = words(ids.length, NAMES[k]); if(!ids.length) return;
    if(k === 'el' && ids.length >= mesh().F.size) return say('Not deleted: that is the whole mesh. Undo Auto Mesh takes it away');
    DL.s.clear(); edit(d => k === 'el' ? d.deleteFaces(ids, DL.keep) : d.deleteOut(k, k === 'col' ? twins(ids) : ids, n)); },
  back(){ if(!DL.s.size) return false; DL.s.clear(); return true; }
});

/* ---------- Unfinished places: U shows / hides the rings, N goes to the next one, same zoom ---------- */
const UN = {i:-1};
const unList = () => MT.doc ? MT.doc.unfinished() : [];
function toggleUn(){ if(!CMD.meshOk()) return say('Run Mesh first', true); if(MT.tab !== 'draw') setTab('draw'); MT.showUn = !MT.showUn; rings_(); panel(); say(`Unfinished places ${MT.showUn ? 'shown' : 'hidden'}: ${unList().length}`); }
function goTo(p){ cad.st.cx = p[0]; cad.st.cy = -p[1]; cad.apply(); rehover(); }
function goUn(i){ const L = unList(); if(!L.length) return say('No unfinished places'); if(MT.tab !== 'draw') setTab('draw'); MT.showUn = true; UN.i = (i + L.length) % L.length; const u = L[UN.i]; goTo(u.p); rings_(); panel(); say(`Unfinished ${UN.i + 1} of ${L.length}: ${u.what}`); }
const nextUn = () => CMD.meshOk() ? goUn(UN.i + 1) : say('Run Mesh first', true);
function unBody(){ const L = unList(); if(!L.length) return note('Every element has 4 nodes and every column stands on a corner.');
  return `<ul class="mt-list pick">${L.slice(0, 200).map((u, i) => `<li data-un="${i}" class="${i === UN.i ? 'on' : ''}">${i + 1}. ${esc(u.what)}</li>`).join('')}${L.length > 200 ? `<li>… and ${L.length - 200} more</li>` : ''}</ul>`; }

/* ---------- Even Out {O}: a box, the shades from the engine's own shaping, Enter does it ---------- */
const EO = {mv:null, wait:false, k:0, box:null};
async function evenAsk(nodes){
  const d = MT.doc, no = d.no, k = ++EO.k; EO.mv = null; EO.wait = true; const busy = setTimeout(() => { if(EO.k === k && EO.wait) prompt_(); }, 300); over('');
  const r = await api('drawn/even', {floor_id:MT.floorId, mesh:d.mesh.data(), nodes}); clearTimeout(busy); if(EO.k !== k) return; EO.wait = false;
  if(!r || MT.doc !== d || d.no !== no){ return CMD.redraw(); }
  const mv = new Map(Object.entries(r.moves).map(([u, q]) => [+u, q])), stay = Object.entries(r.stay || {}).map(([w, n]) => `${n} ${w}`).join(', ');
  if(!mv.size) say('Even out: ' + r.said + (stay ? `. Stay: ${stay}` : '')); else { EO.mv = mv; say(`Even out: ${words(mv.size, 'node')} would move` + (stay ? `. Stay: ${stay}` : '')); } CMD.redraw();
}
const evenOff = () => { EO.k++; EO.mv = null; EO.wait = false; EO.box = null; };
CMD.add('even', {key:'O', label:'Even Out', tab:'draw', group:'elements', start:evenOff, stop:evenOff, after:evenOff,
  prompt:() => EO.wait ? 'Even out: working on it' : EO.mv ? `Even out: ${words(EO.mv.size, 'node')} will move. Enter does it, Esc drops it` : `Even out: drag a box over the area${SEL.size ? `, Enter takes the ${words(SEL.size, 'picked node')}` : ''}`,
  panel:h => { h.innerHTML = note('Nodes on a column, wall or slab corner stay, also those between two thicknesses or loads and those of unfinished elements.'); },
  enterText:() => EO.mv ? 'Even Out' : SEL.size && !EO.wait ? 'Show' : null,
  hover(){ over(EO.mv ? DR.shades(mesh(), EO.mv) : picked(SEL)); },
  box(a, b){ const n = mesh().nodesIn(a, b); n.length ? evenAsk(n) : say('No nodes in this box'); },
  enter(){ if(!EO.mv) return evenAsk([...SEL].filter(u => mesh().nf.has(u))); const mv = EO.mv; evenOff(); edit(d => d.move('Even out', mv)); },
  back(){ if(!EO.mv && !EO.wait) return false; evenOff(); return true; }
});

/* ---------- Copy To Floors {C} ---------- */
const CP = {L:null, on:new Set(), also:false, k:0, busy:false};
async function copyLook(){
  const k = ++CP.k; CP.L = null; CP.on.clear(); CP.busy = false; if(!await flush()) return; const r = await api('copy/like', {floor_id:MT.floorId}); if(CP.k !== k) return;
  CP.L = r ? r.floors : []; CP.L.forEach(f => f.same && CP.on.add(f.floor_id)); CMD.redraw();
}
CMD.add('copy', {key:'C', label:'Copy To Floors', tab:'draw', group:'model', start(){ CP.also = false; copyLook(); }, stop(){ CP.k++; }, after(){ copyLook(); },
  prompt:() => CP.busy ? 'Copy: working on it' : !CP.L ? 'Copy: looking at the other floors' : CP.on.size ? `Copy this mesh to ${words(CP.on.size, 'floor')}: Enter` : 'Copy: no other floor is ticked',
  panel(h){ if(!CP.L){ h.innerHTML = note('Looking at the other floors.'); return; } const n = MT.doc.out.col.length + MT.doc.out.wall.length;
    h.innerHTML = CP.L.map(f => `<div class="rw tk"><label class="${f.same ? '' : 'dim'}"><input type="checkbox" data-cpf="${f.floor_id}"${CP.on.has(f.floor_id) ? ' checked' : ''}${f.same ? '' : ' disabled'}> ${esc(f.story_label)}</label></div>` + (f.same ? f.drawn ? note('Has your own edits: Undo on that floor brings them back.') : '' : note('Not the same: ' + esc(f.why)))).join('') +
      (n ? `<div class="rw tk"><label><input type="checkbox" id="mtCpAlso"${CP.also ? ' checked' : ''}> Also delete the same columns and walls there (${n})</label></div>` : '') + (CP.L.length ? '' : note('No other floor in this project.'));
    h.onchange = e => { const t = e.target; t.blur(); if(t.id === 'mtCpAlso') CP.also = t.checked; else if(t.dataset.cpf){ t.checked ? CP.on.add(+t.dataset.cpf) : CP.on.delete(+t.dataset.cpf); prompt_(); enterButton(); } }; },
  enterText:() => CP.L && CP.on.size && !CP.busy ? 'Copy' : null, hover(){ over(''); },
  async enter(){ if(CP.busy || !await flush()) return; CP.busy = true; prompt_(); enterButton(); const from = MT.view.floor.story_label, r = await api('copy/to', {floor_id:MT.floorId, targets:[...CP.on], also_delete:CP.also}); CP.busy = false;
    if(r) say(`Copied ${from} to ${r.done.map(x => x.story_label).join(', ')}`); if(CMD.cur && CMD.cur.id === 'copy'){ if(r) CP.on.clear(); CMD.redraw(); } }
});

/* ---------- what the user deleted, in the sections of the Auto Mesh tab ---------- */
const holesOn = () => MT.doc ? MT.doc.holes.filter(h => h.on).length : 0;
function holesBody(){ const L = MT.doc ? MT.doc.holes : []; if(!L.length) return '';
  return `<h4>Deleted By You (${L.length})</h4><ul class="mt-list">${L.map((h, i) => `<li><label><input type="checkbox" data-hole="${esc(h.id)}"${h.on ? ' checked' : ''}> <span>Element ${i + 1} ${sizeText({vertices:h.ring, area:Math.round(Math.abs(MeshDoc.G.area(h.ring)))})}</span></label></li>`).join('')}</ul>` + note('Ticked = stays an opening in the next auto mesh.'); }
function goneBody(){ const o = MT.doc && MT.doc.out; if(!o || !(o.col.length + o.wall.length + o.slab.length)) return ''; const here = new Set(columnsShown().map(c => String(c.uid)));
  return note('Deleted by you: ' + [[o.col.filter(u => here.has(String(u))).length, 'column'], [o.wall.length, 'wall'], [o.slab.length, 'slab part']].filter(x => x[0]).map(x => words(...x)).join(', ') + '. Ctrl+Z brings them back.'); }
