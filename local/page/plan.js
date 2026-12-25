/* plan.js - the drawing: slab, openings, walls, beams, columns, mesh, line edits. World units are inches; SVG y is down, so y is negated. */
const PALETTE = ['#cfe3f7','#f7e0c8','#d6f0d2','#efd5ef','#f5f0c4','#d3ecec','#f2d4d4','#e0dcf5'];
const isDummy = s => /dummy/i.test(s || '');
/* the slab types of this level that are not meshed: unticked ones, and every Dummy type not ticked in (as the server does it) */
function slabsLeftOut(floor){
  const s = MT.project.settings;
  return new Set([...s.exclude_slab_sections, ...floor.shells.map(x => x.section).filter(n => isDummy(n) && !s.mesh_dummy_sections.includes(n))]);
}
/* is this column only on a dummy slab that is not meshed? (service.columns_on_dummy_only is the rule; this draws it) */
function dummyOnly(floor){
  const off = slabsLeftOut(floor), pts = {}; floor.points.forEach(q => pts[q.uid] = [q.x, q.y]);
  const polys = floor.shells.map(s => ({s, xy:(s.vertices || s.corners || []).map(u => pts[u]).filter(Boolean)})).filter(o => o.xy.length > 2);
  const gone = polys.filter(o => off.has(o.s.section) && isDummy(o.s.section)), kept = polys.filter(o => !off.has(o.s.section));
  const on = (o, c) => { let inside = false;
    for(let i = 0, j = o.xy.length - 1; i < o.xy.length; j = i++){
      const [ax, ay] = o.xy[j], [bx, by] = o.xy[i], dx = bx - ax, dy = by - ay;
      const t = Math.max(0, Math.min(1, ((c.x - ax)*dx + (c.y - ay)*dy)/(dx*dx + dy*dy || 1)));
      if(Math.hypot(c.x - ax - t*dx, c.y - ay - t*dy) <= 1) return true;
      if((ay > c.y) !== (by > c.y) && c.x < ax + (c.y - ay)*dx/dy) inside = !inside; }
    return inside; };
  return c => gone.some(o => on(o, c)) && !kept.some(o => on(o, c));
}
function sectionColour(s){ let h = 0; for(const c of String(s || '')) h = (h*31 + c.charCodeAt(0)) >>> 0; return PALETTE[h % PALETTE.length]; }
let cad = null;
const LAYERS = [['shells','Slab'],['offslab','Slab Not Meshed'],['openings','Openings'],['walls','Walls'],['beams','Beams'],['columns','Columns'],['leftout','Left Out'],['mesh','Mesh']];

function layerBar(){
  const b = $('mtLayers'); b.innerHTML = '';
  LAYERS.forEach(([k, label]) => { const l = TK.el('label'); const i = TK.el('input', {type:'checkbox', id:'mtL_' + k}); i.checked = MT.layers[k];
    i.onchange = () => { i.blur(); MT.layers[k] = i.checked; plan(); }; l.appendChild(i); l.appendChild(TK.el('span', {text:label})); b.appendChild(l); });
  b.appendChild(TK.el('span', {cls:'tk-zoomchip', id:'mtZoom', text:'100%'}));
}
function extents(){ const b = MT.view && MT.view.floor.bbox; return b ? {x:b.x_min, y:-b.y_max, w:b.x_max - b.x_min, h:b.y_max - b.y_min} : {x:0, y:0, w:100, h:100}; }
function initPlan(){
  layerBar();
  cad = TK.CadView($('mtView'), {svg:$('mtSvg'), extents, zoomChip:$('mtZoom'), onHover:(w, e) => { $('mtStatus').textContent = hoverText(w, e); return null; }});
  $('mtSvg').addEventListener('click', planClick);
}
function hoverText(w, e){
  const t = e.target, at = `x ${w.x.toFixed(1)}, y ${(-w.y).toFixed(1)} in`;
  if(t && t.dataset && t.dataset.tip) return t.dataset.tip + ' · ' + at;
  return at;
}
const P = (x, y) => `${x},${-y}`;
function plan(fit){
  const svg = $('mtSvg'), v = MT.view;
  $('mtEmpty').innerHTML = v ? '' : (MT.project ? 'Load a model: <b>Import</b> (ETABS .accdb export).' : 'Open or create a project: <b>Project</b> group above.');
  if(!v){ svg.innerHTML = ''; return; }
  const f = v.floor, run = MT.run, on = MT.layers, L = [];
  const at = {}; f.points.forEach(p => at[p.uid] = p);
  const off = slabsLeftOut(f);
  if(on.shells) f.shells.forEach(s => (off.has(s.section) && !on.offslab) || L.push(`<polygon class="slab${off.has(s.section) ? ' off' : ''}" style="fill:${sectionColour(s.section)}" points="${s.vertices.map(u => P(at[u].x, at[u].y)).join(' ')}" data-tip="${esc('Slab ' + (s.label || s.uid) + ' · ' + (s.section || 'no section') + (s.diaphragm ? ' · ' + s.diaphragm : '') + (off.has(s.section) ? ' · not meshed' : ''))}"/>`));
  if(on.openings && v.opening_list) v.opening_list.openings.forEach(o => L.push(`<polygon class="op${MT.ticked.includes(o.uid) ? ' cut' : ''}" data-op="${esc(o.uid)}" points="${o.vertices.map(p => P(p[0], p[1])).join(' ')}" data-tip="${esc('Opening ' + o.uid + (MT.ticked.includes(o.uid) ? ' · cut out' : ' · not cut') + ' (click to change)')}"/>`));
  if(on.mesh && run && run.nodes.length){ const xy = {}; run.nodes.forEach(n => xy[n.local_uid] = n);
    L.push(`<path class="mesh" d="${run.elements.map(e => 'M' + e.nodes.map(k => P(xy[k].x, xy[k].y)).join('L') + 'Z').join('')}"/>`); }
  f.plan_segments.forEach(g => { const wall = g.kind === 'WALL'; if(wall ? !on.walls : !on.beams) return;
    L.push(`<line class="${wall ? 'wall' : 'beam'}" x1="${g.x1}" y1="${-g.y1}" x2="${g.x2}" y2="${-g.y2}" data-tip="${esc((wall ? 'Wall ' : 'Beam ') + (g.label || g.uid))}"/>`); });
  if(on.columns){ const b = f.bbox, r = Math.max(6, Math.min(18, (b.x_max - b.x_min)/400));
    const p3d = run ? run.plan_columns : (source() === 'P3D' && v.column_list ? v.column_list.columns : null);
    const gone = dummyOnly(f), all = p3d || f.plan_columns, cols = all.filter(c => !gone(c));
    if(on.offslab) all.filter(gone).forEach(c => L.push(`<circle class="col out" cx="${c.x}" cy="${-c.y}" r="${r}" data-tip="${esc('Column ' + (c.label || c.uid) + ' left out: it stands only on a dummy slab')}"/>`));
    cols.forEach(c => L.push(`<circle class="col${/driftrecorder|dummy/i.test((c.section || '') + ' ' + (c.label || '')) ? ' rec' : ''}" cx="${c.x}" cy="${-c.y}" r="${r}" data-tip="${esc('Column ' + (c.label || c.uid) + ' · ' + (c.section || 'no section'))}"/>`));
    const cmp = run ? run.column_compare : (p3d && v.column_list.compare);
    if(on.leftout && cmp) cmp.left_out.forEach(c => L.push(`<circle class="col out" cx="${c.x}" cy="${-c.y}" r="${r}" data-tip="${esc('Gravity column ' + (c.label || c.uid) + ' left out: ' + c.reason)}"/>`)); }
  const b = f.bbox;
  lineEdits().forEach(e => L.push(e.axis === 'X' ? `<line class="edit ${e.edit_type}" x1="${e.coordinate}" y1="${-b.y_max}" x2="${e.coordinate}" y2="${-b.y_min}"/>`
    : `<line class="edit ${e.edit_type}" x1="${b.x_min}" y1="${-e.coordinate}" x2="${b.x_max}" y2="${-e.coordinate}"/>`));
  if(MT.edit) editMarks(L);
  svg.innerHTML = L.join('');
  if(fit) requestAnimationFrame(() => cad.fit()); else cad.apply();
}
function planClick(e){
  if(!MT.view) return;
  const w = cad.toWorld(e.clientX, e.clientY);
  if(MT.edit) return editClick(w);
  if(MT.lineTool){ const t = MT.lineTool; MT.pending.push({axis:t.axis, edit_type:t.type, coordinate:Math.round((t.axis === 'X' ? w.x : -w.y)*10)/10}); plan(); panel(); return; }
  const op = e.target.dataset && e.target.dataset.op;
  if(op) toggleOpening(op);
}
function toggleOpening(uid){ MT.ticked = MT.ticked.includes(uid) ? MT.ticked.filter(u => u !== uid) : [...MT.ticked, uid]; plan(); panel(); }
