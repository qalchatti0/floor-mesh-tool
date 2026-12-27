/* edit.js - the draft's mesh edit commands (Align, Split, Merge, Undo, Redo) through the dispatcher, options in the Panel.
   The server does the edit and measures it with the engine. They are replaced in a later block. */
const EDIT_OPT = {axis:'y', tol:12, pick:'node', target:'auto', split:'through', merge:'line', value:''};
const newEdit = op => ({op, elements:[], node:null, at:null, window:null, moves:null});

function editDiscard(){ MT.edit = newEdit(MT.edit.op); CMD.redraw(); plan(); }
function editPrompt(){
  const e = MT.edit;
  if(e.op === 'split') return 'Split: click an element near the side the new line is to cross.';
  if(e.op === 'merge') return `Merge: click elements side by side (${e.elements.length} picked), then Merge {Enter}.`;
  if(e.moves) return `Align: ${e.moves.length} node(s) would move.` + (e.skipped.length ? ` ${e.skipped.length} row(s) left: ${e.skipped[0].row}, ${e.skipped[0].why}.` : '');
  if(EDIT_OPT.pick === 'node' && e.node == null) return 'Align: click a node of the row.';
  if(EDIT_OPT.pick === 'window' && !e.window) return 'Align: drag a window over the nodes.';
  if(EDIT_OPT.target === 'node' && e.at == null) return 'Align: click the node to align to.';
  return 'Align: Show {Enter} to see the moves.';
}
function editOptions(host){
  const e = MT.edit;
  const row = label => { const r = TK.el('div', {cls:'rw'}); r.appendChild(TK.el('label', {text:label})); host.appendChild(r); return r; };
  const choice = (key, label, list) => { const s = TK.el('select', {id:'mtOpt_' + key, cls:'col2'}); list.forEach(([v, t]) => s.appendChild(new Option(t, v))); s.value = EDIT_OPT[key];
    s.onchange = () => { s.blur(); EDIT_OPT[key] = s.value; editDiscard(); }; row(label).appendChild(s); };
  const box = (key, label, unit) => { const i = TK.el('input', {type:'text', id:'mtOpt_' + key}); i.value = EDIT_OPT[key]; const r = row(label);
    i.onchange = () => { EDIT_OPT[key] = i.value; e.moves = null; CMD.redraw(); plan(); }; i.onkeydown = k => { if(k.key === 'Enter'){ k.stopPropagation(); i.blur(); } };
    r.appendChild(i); r.appendChild(TK.el('span', {cls:'u', text:unit})); i.style.gridColumn = '2/5'; };
  if(e.op === 'align'){
    choice('axis', 'Direction', [['y', 'To One y'], ['x', 'To One x']]); box('tol', 'Take nodes within', 'in');
    choice('pick', 'Pick by', [['node', 'Pick A Node'], ['window', 'Drag A Window'], ['floor', 'Whole Floor']]);
    choice('target', 'Line up on', [['auto', 'Fixed Node Or Average'], ['node', 'Node I Click'], ['value', 'Value I Type']]);
    if(EDIT_OPT.target === 'value') box('value', EDIT_OPT.axis, 'in');
    if(e.moves){ const d = TK.el('button', {type:'button', cls:'wide', id:'mtDiscard'}); d.innerHTML = 'Discard<kbd>Q</kbd>'; d.onclick = () => { d.blur(); editDiscard(); }; host.appendChild(d); }
  }
  if(e.op === 'split') choice('split', 'New line', [['through', 'Runs Through'], ['stop', 'Stops In Next Element']]);
  if(e.op === 'merge') choice('merge', 'Merge', [['line', 'Take The Whole Line Out'], ['picked', 'Join Only The Picked']]);
}
function alignSpec(){
  const e = MT.edit;
  return {op:'align', axis:EDIT_OPT.axis, tol:EDIT_OPT.tol, pick:EDIT_OPT.pick, target:EDIT_OPT.target, value:EDIT_OPT.value, node:e.node, window:e.window, at:e.at};
}
async function editAccept(){
  const e = MT.edit; if(!e) return;
  if(e.op === 'merge') return editApply({op:'merge', mode:EDIT_OPT.merge, elements:e.elements});
  if(e.op !== 'align') return;
  if(e.moves) return editApply(alignSpec());
  const r = await api('edit/preview', {run_id:MT.run.id, spec:alignSpec()}); if(!r) return;
  if(r.refused){ editDiscard(); return say('Not moved: ' + r.refused, true); }
  e.moves = r.moves; e.skipped = r.skipped; say(editPrompt()); CMD.redraw(); plan();
}
async function editApply(spec){
  const r = await api('edit/apply', {run_id:MT.run.id, spec}, true); if(!r) return;
  if(r.error){ editDiscard(); return say('Nothing changed: ' + r.error, true); }
  MT.run = r.run; if(MT.edit) MT.edit = newEdit(MT.edit.op); await refreshRuns(); render(); say(r.said);
}
async function refreshRuns(){ const v = await api('floor/view', {floor_id:MT.floorId}); if(v){ MT.view = v; MT.history = v.history || {}; } }

/* ---------- picking on the plan (w = model inches, y up) ---------- */
function nearestNode(w){ let best = null, d = 1e18; MT.run.nodes.forEach(n => { const q = (n.x - w.x) ** 2 + (n.y - w.y) ** 2; if(q < d){ d = q; best = n.local_uid; } }); return best; }
function elementAt(w){
  const xy = {}; MT.run.nodes.forEach(n => xy[n.local_uid] = n); const x = w.x, y = w.y;
  const hit = MT.run.elements.find(el => { let inside = false; el.nodes.forEach((k, i) => { const a = xy[k], b = xy[el.nodes[(i + 1) % el.nodes.length]];
    if((a.y > y) !== (b.y > y) && x < a.x + (y - a.y) * (b.x - a.x) / (b.y - a.y)) inside = !inside; }); return inside; });
  return hit ? hit.local_uid : null;
}
function editClick(w){
  const e = MT.edit;
  if(e.op === 'align'){
    if(e.moves) return;
    if(EDIT_OPT.pick === 'node' && e.node == null) e.node = nearestNode(w);
    else if(EDIT_OPT.target === 'node') e.at = nearestNode(w);
    CMD.redraw(); return plan();
  }
  const el = elementAt(w); if(el == null) return say('Click inside an element', true);
  if(e.op === 'split') return editApply({op:'split', mode:EDIT_OPT.split, element:el, point:[w.x, w.y]});
  e.elements = e.elements.includes(el) ? e.elements.filter(k => k !== el) : [...e.elements, el]; CMD.redraw(); plan();
}
function editMarks(L){
  const e = MT.edit; if(!MT.run) return;
  const xy = {}; MT.run.nodes.forEach(n => xy[n.local_uid] = n); const r = 7;
  e.elements.forEach(k => { const el = MT.run.elements[k - 1]; if(el) L.push(`<polygon class="pick" points="${el.nodes.map(u => P(xy[u].x, xy[u].y)).join(' ')}"/>`); });
  [e.node, e.at].forEach(u => { if(u != null && xy[u]) L.push(`<circle class="pick" cx="${xy[u].x}" cy="${-xy[u].y}" r="${r}"/>`); });
  if(e.window){ const [x0, y0, x1, y1] = e.window; L.push(`<rect class="win" x="${Math.min(x0, x1)}" y="${-Math.max(y0, y1)}" width="${Math.abs(x1 - x0)}" height="${Math.abs(y1 - y0)}"/>`); }
  (e.moves || []).forEach(m => L.push(`<line class="move" x1="${m.from[0]}" y1="${-m.from[1]}" x2="${m.to[0]}" y2="${-m.to[1]}"/><circle class="ghost" cx="${m.to[0]}" cy="${-m.to[1]}" r="${r}"/>`));
}

/* Align window: a drag of its own, the plan does not pan or box */
let winFrom = null, winRect = null;
const wantsWindow = () => !!(MT.edit && MT.edit.op === 'align' && EDIT_OPT.pick === 'window' && !MT.edit.window && !MT.edit.moves);
function editCommand(id, key, label, group, extra){
  CMD.add(id, Object.assign({key, label, tab:'draw', group,
    start:() => { MT.edit = newEdit(id); }, stop:() => { MT.edit = null; winRect = null; },
    prompt:() => editPrompt(), panel:h => editOptions(h),
    enterText:() => id === 'split' ? null : id === 'merge' ? 'Merge' : MT.edit.moves ? 'Apply' : 'Show',
    enter:() => editAccept(), click:w => editClick(w)}, extra || {}));
}
editCommand('align', 'A', 'Align', 'nodes', {
  back(){ const e = MT.edit; if(!(e.node != null || e.at != null || e.window || e.moves)) return false; MT.edit = newEdit('align'); return true; },
  keys:{X:() => { EDIT_OPT.axis = 'x'; editDiscard(); }, Y:() => { EDIT_OPT.axis = 'y'; editDiscard(); }, Q:() => editDiscard()},
  down(w){ if(!wantsWindow()) return false; winFrom = w; return true; },
  move(w){ if(!winRect){ winRect = document.createElementNS('http://www.w3.org/2000/svg', 'rect'); winRect.setAttribute('class', 'win'); $('mtSvg').appendChild(winRect); }
    winRect.setAttribute('x', Math.min(winFrom.x, w.x)); winRect.setAttribute('y', -Math.max(winFrom.y, w.y)); winRect.setAttribute('width', Math.abs(w.x - winFrom.x)); winRect.setAttribute('height', Math.abs(w.y - winFrom.y)); },
  up(w){ winRect = null; if(!wantsWindow()) return; MT.edit.window = [winFrom.x, winFrom.y, w.x, w.y]; CMD.redraw(); plan(); }});
editCommand('split', 'X', 'Split Element', 'elements');
editCommand('merge', 'J', 'Merge Elements', 'elements', {
  back(){ if(!MT.edit.elements.length) return false; MT.edit = newEdit('merge'); return true; }});
CMD.add('undo', {key:'Ctrl+Z', label:'Undo', before:true, instant:true, start:() => historyStep(-1)});
CMD.add('redo', {key:'Ctrl+Y', label:'Redo', before:true, instant:true, start:() => historyStep(1)});
