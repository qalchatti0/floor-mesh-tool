/* edit.js - the mesh edit commands: Align, Split, Merge, Undo, Redo. Options and prompts stay in the command line;
   the server does the edit and measures it with the engine. */
const EDIT_OPT = {axis:'y', tol:12, pick:'node', target:'auto', split:'through', merge:'line', value:''};

function startEdit(op){
  if(!MT.run || MT.run.status !== 'SUCCEEDED') return say('Run or pick a mesh first', true);
  TK.chrome.closePage(); MT.lineTool = null;
  MT.edit = {op, elements:[], node:null, at:null, window:null, moves:null}; editBar(); plan();
}
function stopEdit(){ if(!MT.edit) return; MT.edit = null; actions([]); say(''); }
function editDiscard(){ const op = MT.edit.op; MT.edit = {op, elements:[], node:null, at:null, window:null, moves:null}; editBar(); plan(); }

function editPrompt(){
  const e = MT.edit;
  if(e.op === 'split') return 'Split: click an element near the side the new line is to cross.';
  if(e.op === 'merge') return `Merge: click elements side by side (${e.elements.length} picked), then Apply {Enter}.`;
  if(e.moves) return `Align: ${e.moves.length} node(s) would move.` + (e.skipped.length ? ` ${e.skipped.length} row(s) left: ${e.skipped[0].row}, ${e.skipped[0].why}.` : '');
  if(EDIT_OPT.pick === 'node' && e.node == null) return 'Align: click a node of the row.';
  if(EDIT_OPT.pick === 'window' && !e.window) return 'Align: drag a window over the nodes.';
  if(EDIT_OPT.target === 'node' && e.at == null) return 'Align: click the node to align to.';
  return 'Align: Show {Enter} to see the moves.';
}
function editBar(){
  const e = MT.edit, a = $('mtAct'); a.innerHTML = ''; say(editPrompt());
  const choice = (key, list) => { const s = TK.el('select', {id:'mtOpt_' + key}); list.forEach(([v, t]) => s.appendChild(new Option(t, v))); s.value = EDIT_OPT[key];
    s.onchange = () => { s.blur(); EDIT_OPT[key] = s.value; editDiscard(); }; a.appendChild(s); };
  const box = (key, label, unit) => { a.appendChild(TK.el('span', {text:label})); const i = TK.el('input', {type:'text', id:'mtOpt_' + key, cls:'mt-num'}); i.value = EDIT_OPT[key];
    i.onchange = () => { EDIT_OPT[key] = i.value; e.moves = null; say(editPrompt()); plan(); }; i.onkeydown = k => { if(k.key === 'Enter'){ i.onchange(); i.blur(); k.stopPropagation(); } };
    a.appendChild(i); a.appendChild(TK.el('span', {text:unit})); };
  const chip = (text, fn, id) => { const b = TK.el('button', {type:'button', cls:'tk-chip', text, id}); b.onclick = () => { b.blur(); fn(); }; a.appendChild(b); };
  if(e.op === 'align'){
    choice('axis', [['y', 'To One y'], ['x', 'To One x']]); box('tol', 'Within', 'in');
    choice('pick', [['node', 'Pick A Node'], ['window', 'Drag A Window'], ['floor', 'Whole Floor']]);
    choice('target', [['auto', 'Fixed Node Or Average'], ['node', 'Node I Click'], ['value', 'Value I Type']]);
    if(EDIT_OPT.target === 'value') box('value', EDIT_OPT.axis, 'in');
    chip(e.moves ? 'Apply {Enter}' : 'Show {Enter}', editAccept, 'mtApply'); if(e.moves) chip('Discard {Q}', editDiscard, 'mtDiscard');
  }
  if(e.op === 'split') choice('split', [['through', 'Runs Through'], ['stop', 'Stops In Next Element']]);
  if(e.op === 'merge'){ choice('merge', [['line', 'Take The Whole Line Out'], ['picked', 'Join Only The Picked']]); chip('Apply {Enter}', editAccept, 'mtApply'); }
  chip('Cancel {Esc}', () => { stopEdit(); render(); }, 'mtStop');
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
  e.moves = r.moves; e.skipped = r.skipped; editBar(); plan();
}
async function editApply(spec){
  const r = await api('edit/apply', {run_id:MT.run.id, spec}, true); if(!r) return;
  if(r.error){ editDiscard(); return say('Nothing changed: ' + r.error, true); }
  MT.run = r.run; editDiscard(); await refreshRuns(); render(); say(r.said);
}
async function editStep(by){
  if(!MT.run) return say('Run or pick a mesh first', true);
  const r = await api('edit/step', {run_id:MT.run.id, by}); if(!r) return;
  stopEdit(); MT.run = r.run; await refreshRuns(); render(); say(r.said);
}
async function refreshRuns(){ const v = await api('floor/view', {floor_id:MT.floorId}); if(v) MT.view = v; }

/* ---------- picking on the plan ---------- */
function nearestNode(w){ let best = null, d = 1e18; MT.run.nodes.forEach(n => { const q = (n.x - w.x) ** 2 + (n.y + w.y) ** 2; if(q < d){ d = q; best = n.local_uid; } }); return best; }
function elementAt(w){
  const xy = {}; MT.run.nodes.forEach(n => xy[n.local_uid] = n); const x = w.x, y = -w.y;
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
    say(editPrompt()); return plan();
  }
  const el = elementAt(w); if(el == null) return say('Click inside an element', true);
  if(e.op === 'split') return editApply({op:'split', mode:EDIT_OPT.split, element:el, point:[w.x, -w.y]});
  e.elements = e.elements.includes(el) ? e.elements.filter(k => k !== el) : [...e.elements, el]; say(editPrompt()); plan();
}
/* drag a window (Align): caught before the plan pans */
function initEditDrag(){
  let from = null;
  const on = () => MT.edit && MT.edit.op === 'align' && EDIT_OPT.pick === 'window' && !MT.edit.window && !MT.edit.moves;
  $('mtView').addEventListener('pointerdown', ev => { if(!on() || ev.button !== 0) return; ev.stopPropagation(); ev.preventDefault(); from = cad.toWorld(ev.clientX, ev.clientY); }, true);
  window.addEventListener('pointerup', ev => { if(!from) return; const to = cad.toWorld(ev.clientX, ev.clientY), a = from; from = null;
    if(!on() || (a.x === to.x && a.y === to.y)) return; MT.edit.window = [a.x, -a.y, to.x, -to.y];
    setTimeout(() => { say(editPrompt()); plan(); }, 0); });
}
function editMarks(L){
  const e = MT.edit; if(!MT.run) return;
  const xy = {}; MT.run.nodes.forEach(n => xy[n.local_uid] = n); const r = 7;
  e.elements.forEach(k => { const el = MT.run.elements[k - 1]; if(el) L.push(`<polygon class="pick" points="${el.nodes.map(u => P(xy[u].x, xy[u].y)).join(' ')}"/>`); });
  [e.node, e.at].forEach(u => { if(u != null && xy[u]) L.push(`<circle class="pick" cx="${xy[u].x}" cy="${-xy[u].y}" r="${r}"/>`); });
  if(e.window){ const [x0, y0, x1, y1] = e.window; L.push(`<rect class="win" x="${Math.min(x0, x1)}" y="${-Math.max(y0, y1)}" width="${Math.abs(x1 - x0)}" height="${Math.abs(y1 - y0)}"/>`); }
  (e.moves || []).forEach(m => L.push(`<line class="move" x1="${m.from[0]}" y1="${-m.from[1]}" x2="${m.to[0]}" y2="${-m.to[1]}"/><circle class="ghost" cx="${m.to[0]}" cy="${-m.to[1]}" r="${r}"/>`));
}
