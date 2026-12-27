/* cmds.js - the drawing commands. Each one works on MT.doc (mesh.js) in the page: hover and shades go to the overlay, a click or Enter is one edit().
   p = [x, y] in model inches. The dispatcher calls hover / move at most once per frame. */
const SEL = new Set();                        /* the picked nodes; they go into the next command and stay after it */
const mesh = () => MT.doc && MT.doc.mesh;
const near = (p, n = 11) => mesh().nodeAt(p, px(n)), nearSide = (p, n = 11, inner = true) => mesh().sideAt(p, px(n), inner);
const at_ = u => mesh().at(u);
const cursor = c => { $('mtView').style.cursor = c || ''; };
/* the length or the shift beside the pointer (the one thing that may stand over the plan) */
function label(ev, t){ const l = $('mtTyped'); if(!t){ l.hidden = true; return; } const r = $('mtView').getBoundingClientRect(); l.hidden = false; l.textContent = t; l.style.transform = `translate(${Math.min(ev.clientX - r.left + 16, r.width - 170)}px,${Math.min(ev.clientY - r.top + 14, r.height - 26)}px)`; }
const inch = v => (Math.round(Math.abs(v) * 10) / 10) + ' in';
const picked = s => DR.dots([...s].filter(u => mesh().nf.has(u)).map(at_), 5.5, 'pk');
const words = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;

/* ---------- Select Nodes {V}, also with no command on the Drawing tab ---------- */
CMD.add('select', {key:'V', label:'Select Nodes', tab:'draw', group:'nodes',
  prompt:() => `Select: click nodes or drag a box. Right-click takes out. ${SEL.size} picked`,
  panel:h => { h.innerHTML = note('The picked nodes go into the next command.'); },
  hover(p){ const u = near(p); over(picked(SEL) + (u != null ? DR.dot(at_(u), 7, 'hv') : '')); cursor(u != null ? 'pointer' : ''); },
  click(p){ const u = near(p); u != null ? SEL.add(u) : SEL.clear(); picks(); },
  box(a, b){ mesh().nodesIn(a, b).forEach(u => SEL.add(u)); picks(); },
  right(p){ const u = near(p); if(u == null || !SEL.delete(u)) return false; picks(); return true; },
  back(){ if(!SEL.size) return false; SEL.clear(); return true; }
});
const picks = () => { prompt_(); enterButton(); rehover(); };

/* ---------- Align {A}: Y = one height, X = one upright line ---------- */
const AL = {ax:'Y', tol:12, m:null, sel:new Set()};
const alignTo = (m, s) => { const i = AL.ax === 'Y' ? 1 : 0, mv = new Map(); s.forEach(u => { if(u === m || !mesh().nf.has(u)) return; const q = [...at_(u)]; q[i] = at_(m)[i]; mv.set(u, mesh().slide(u, q)); }); return mv; };
const alignAuto = u => mesh().alignPick(u, AL.ax === 'Y' ? 1 : 0, AL.tol);
CMD.add('align', {key:'A', label:'Align', tab:'draw', group:'nodes',
  start(){ AL.m = null; AL.sel = new Set(); }, stop(){ AL.m = null; AL.sel = new Set(); },
  prompt:() => AL.m != null ? `Align ${AL.ax.toLowerCase()}: ${words(AL.sel.size, 'node')} will move. Click or box adds, right-click takes out, Enter does it, Esc = back`
    : `Align ${AL.ax.toLowerCase()}: click the node that gives the ${AL.ax.toLowerCase()}   [X / Y changes the direction]`,
  panel(h){ const row = (t, el) => { const r = E2('div', {cls:'rw'}); r.append(E2('label', {text:t}), el); h.appendChild(r); return r; };
    const s = E2('select', {id:'mtAlAx', cls:'col2'}); [['Y', 'To One y'], ['X', 'To One x']].forEach(([v, t]) => s.appendChild(new Option(t, v))); s.value = AL.ax; s.onchange = () => { s.blur(); alignAxis(s.value); }; row('Direction', s);
    const i = E2('input', {type:'text', id:'mtAlTol', value:AL.tol, 'data-num':'len', 'data-unit':'in'}); i.style.gridColumn = '2/5'; i.value = AL.tol;
    i.onchange = () => { try { AL.tol = Math.max(0, TK.NumBox.parse(i.value.trim(), i)); } catch(e){ say(`"${i.value}" is not a number: the value is kept.`, true); } if(AL.m != null) AL.sel = alignAuto(AL.m); picks(); };
    row('Take nodes within', i).appendChild(E2('span', {cls:'u', text:'in'})); },
  enterText:() => AL.m != null ? 'Align' : null,
  enter(){ const mv = alignTo(AL.m, AL.sel), ax = AL.ax; AL.m = null; AL.sel = new Set(); if(!edit(d => d.move('Align ' + ax, mv), 'Align: these nodes are in line already')) picks(); },
  keys:{X:() => alignAxis('X'), Y:() => alignAxis('Y')},
  hover(p){ const u = near(p); let h = '';
    if(AL.m == null){ if(u != null) h = DR.shades(mesh(), alignTo(u, new Set([...alignAuto(u), ...freeSel()]))) + DR.dot(at_(u), 7, 'pk ring'); }
    else h = DR.shades(mesh(), alignTo(AL.m, AL.sel)) + picked(AL.sel) + DR.dot(at_(AL.m), 8, 'pk ring') + (u != null ? DR.dot(at_(u), 7, 'hv') : ''); over(h); },
  click(p){ const u = near(p); if(u == null) return; if(AL.m == null){ AL.m = u; AL.sel = new Set([...alignAuto(u), ...freeSel()].filter(v => v !== u)); }
    else if(mesh().held(u)) say('A node on a column, wall or slab corner does not move'); else if(u !== AL.m) AL.sel.add(u); picks(); },
  box(a, b){ if(AL.m == null) return; mesh().nodesIn(a, b).forEach(u => mesh().held(u) || u === AL.m || AL.sel.add(u)); picks(); },
  right(p){ const u = near(p); if(u == null || !AL.sel.delete(u)) return false; picks(); return true; },
  back(){ if(AL.m == null) return false; AL.m = null; AL.sel = new Set(); return true; }, after(){ AL.m = null; AL.sel = new Set(); }
});
const freeSel = () => [...SEL].filter(u => mesh().nf.has(u) && !mesh().held(u));
function alignAxis(x){ AL.ax = x; if($('mtAlAx')) $('mtAlAx').value = x; if(AL.m != null) AL.sel = alignAuto(AL.m); picks(); }

/* ---------- Delete Line {E}: one click, the whole line ---------- */
CMD.add('delline', {key:'E', label:'Delete Line', tab:'draw', group:'lines',
  prompt:() => 'Delete line: click one piece, the whole line goes',
  panel:h => { h.innerHTML = note('Orange = goes. Dotted red = stays, it lies between two thicknesses or loads. Dashed blue = the crossing line runs straight there.'); },
  hover(p){ const m = mesh(), s = nearSide(p); cursor(s ? 'pointer' : ''); if(!s) return over(''); const q = m.planLine(m.trace(s.a, s.b));
    over(DR.sides(m, q.go, 'pl') + DR.sides(m, q.stay, 'stay') + DR.segs(q.drop.filter(([u, n]) => MeshDoc.G.bend(m.at(n[0]), m.at(u), m.at(n[1])) > .5).map(([, n]) => [m.at(n[0]), m.at(n[1])]), 'ghl')); },
  click(p){ const s = nearSide(p); if(s) edit(d => d.deleteLine(d.mesh.trace(s.a, s.b)), 'Not deleted: the line lies between two thicknesses or two loads'); }
});

/* ---------- Move {M}: hold a node, or a line, and drag ---------- */
const MV = {d:null};
function moveHit(p){ const m = mesh(), u = near(p); if(u != null) return {u}; const s = nearSide(p); if(!s) return null; const L = m.trace(s.a, s.b), a = m.at(L[0][0]), b = m.at(L[L.length - 1][1]);
  return {L, h:Math.abs(b[0] - a[0]) >= Math.abs(b[1] - a[1])}; }
/* where the held node or line goes for this pointer: {mv, guides, text} */
function moveTo(d, p, ev){
  const m = mesh(), mv = new Map(); let g = '';
  if(d.u != null){ const from = m.at(d.u); let q = [...p]; if(MT.ortho) q = Math.abs(p[0] - from[0]) >= Math.abs(p[1] - from[1]) ? [p[0], from[1]] : [from[0], p[1]];
    if(typed()) q = typedEnd(from, q);
    else if(MT.snap && !ev.altKey) m.topo().nb.get(d.u).forEach(v => { const c = m.at(v); [0, 1].forEach(i => { if(Math.abs(c[i] - q[i]) < px(7) && Math.abs(c[1 - i] - q[1 - i]) > 20 && !(MT.ortho && q[i] === from[i])){ q[i] = c[i];
      const lo = Math.min(c[1 - i], q[1 - i]) - 60, hi = Math.max(c[1 - i], q[1 - i]) + 60; g += DR.seg(i ? [lo, c[1]] : [c[0], lo], i ? [hi, c[1]] : [c[0], hi], 'guide'); } }); });
    q = m.slide(d.u, q); mv.set(d.u, q); return {mv, g, t:`x ${inch(q[0] - from[0])}, y ${inch(q[1] - from[1])}`}; }
  const i = d.h ? 1 : 0, w = typed(); let v = p[i] - d.from[i]; if(w) v = (v < 0 ? -1 : 1) * w[0]; d.nodes.forEach(u => { const q = [...m.at(u)]; q[i] += v; mv.set(u, m.slide(u, q)); });
  return {mv, g, t:(d.h ? (v > 0 ? 'up ' : 'down ') : (v > 0 ? 'right ' : 'left ')) + inch(v)};
}
CMD.add('move', {key:'M', label:'Move', tab:'draw', group:'nodes',
  stop(){ MV.d = null; TY.t = ''; label(); }, prompt:() => 'Move: hold a node and drag it, or hold a line and drag the whole line   [Alt = no snap, a number = the distance]',
  typing:() => !!MV.d, typed(){ const p = MOUSE.last; MOUSE.down = null; if(p) CMD.all.move.up(world(p), p); },
  panel:h => { h.innerHTML = note('A line moves square to itself. Its nodes on a column, wall or slab corner stay, the line bends to them.'); },
  hover(p){ const m = mesh(), h = moveHit(p); cursor(h ? h.u != null ? 'move' : h.h ? 'ns-resize' : 'ew-resize' : ''); if(!h) return over('');
    over(h.u != null ? [...m.nf.get(h.u)].map(id => DR.poly(m.ring(m.F.get(id)), 'ho')).join('') + DR.dot(m.at(h.u), 6, 'hv full') : DR.sides(m, h.L, 'hl')); },
  down(p){ const h = moveHit(p); TY.t = ''; if(!h) return false; MV.d = Object.assign(h, {from:h.u != null ? [...at_(h.u)] : p, nodes:h.L ? MeshDoc.Mesh.nodesOf(h.L).filter(u => !mesh().held(u)) : null}); return true; },
  move(p, ev){ if(!MV.d) return; const r = moveTo(MV.d, p, ev); over(r.g + DR.shades(mesh(), r.mv)); label(ev, TY.t || r.t); },
  up(p, ev){ const d = MV.d; MV.d = null; label(); if(!d) return; const r = moveTo(d, p, ev); TY.t = ''; edit(x => x.move(d.u != null ? 'Move node' : 'Move line', r.mv, d.u != null ? 'done' : ''), d.u != null ? 'Not moved: a node on a slab corner stays' : 'Not moved: every node of this line is held'); },
  back(){ if(!MV.d) return false; MV.d = null; TY.t = ''; label(); return true; }, after(){ MV.d = null; TY.t = ''; label(); }
});

/* ---------- Split {X}: the new line through the side nearest the pointer; Shift = through the whole row ---------- */
CMD.add('split', {key:'X', label:'Split Element', tab:'draw', group:'elements',
  prompt:() => 'Split: click an element, the line runs through the side nearest the pointer   [Shift = the whole row]',
  panel:h => { h.innerHTML = note('Hold Shift to split the whole row.'); },
  hover(p, ev){ const m = mesh(), s = m.planSplit(p, ev.shiftKey); over(s ? DR.poly(m.ring(s.f), 'ho') + DR.segs(s.pts.slice(1).map((x, i) => [s.pts[i].p, x.p]), 'dl') : ''); },
  click(p, ev){ edit(d => d.split(p, ev.shiftKey), 'Not split: click inside an element with 4 or more nodes'); }
});

/* ---------- Merge {J} ---------- */
const JN = new Set();
CMD.add('merge', {key:'J', label:'Merge Elements', tab:'draw', group:'elements',
  start(){ JN.clear(); }, stop(){ JN.clear(); }, after(){ JN.clear(); },
  prompt:() => `Merge: click elements side by side (${JN.size} picked), Enter joins them`,
  panel:h => { h.innerHTML = note('Two thicknesses or two loads are never joined.'); }, enterText:() => JN.size > 1 ? 'Merge' : null,
  hover(p){ const m = mesh(), f = m.faceAt(p); over([...JN].map(id => m.F.get(id)).filter(Boolean).map(x => DR.poly(m.ring(x), 'pf')).join('') + (f ? DR.poly(m.ring(f), 'ho') : '')); },
  click(p){ const m = mesh(), f = m.faceAt(p); if(!f) return; if(JN.has(f.id)) JN.delete(f.id); else { const g = m.F.get([...JN][0]); if(g && !m.same(f, g)) return say('Not taken: another thickness or load'); JN.add(f.id); } picks(); },
  right(p){ const f = mesh().faceAt(p); if(!f || !JN.delete(f.id)) return false; picks(); return true; },
  enter(){ const ids = [...JN]; JN.clear(); if(!edit(d => d.merge(ids), 'Not joined: pick elements side by side')) picks(); },
  back(){ if(!JN.size) return false; JN.clear(); return true; }
});
CMD.add('undo', {key:'Ctrl+Z', label:'Undo', before:true, instant:true, start:() => historyStep(-1)});
CMD.add('redo', {key:'Ctrl+Y', label:'Redo', before:true, instant:true, start:() => historyStep(1)});
