/* doc.js - the level shown as a drawing: its Doc (mesh.js), the meshes loaded for it, and the save behind it (server/drawn.py).
   Nothing here is waited for while drawing. The save starts 0.4 s after the last edit; the events are numbered, so a lost or late save is sent again. */
const DRAWN = {sync:null, meta:new Map(), measure:0};
class Sync {
  constructor(fid, doc, versions){
    Object.assign(this, {fid, doc, versions:versions || {}, q:[], t:0, busy:null, told:false});
    doc.send = e => { this.q.push(e); this.later(400); };
  }
  later(ms){ clearTimeout(this.t); this.t = setTimeout(() => this.push(), ms); }
  push(){ return this.busy || (this.busy = this.send().finally(() => this.busy = null)); }
  async send(){
    if(!this.q.length) return true; const n = this.q.length;
    const r = await TK.api('/api/drawn/push', {project:MT.project && MT.project.folder, floor_id:this.fid, events:this.q.slice()});
    if(!r || r.error || r.have == null){ if(!this.told) say('Not saved yet, I go on trying: ' + ((r && r.error) || 'the server does not answer'), true); this.told = true; this.later(3000); return false; }
    if(this.told){ this.told = false; say('Saved again'); }
    this.versions = r.versions; while(this.q.length && this.q[0].no <= r.have) this.q.shift();
    if(this.q.length && this.q[0].no !== r.have + 1){ this.q = []; say('This floor was changed in another window: loaded again', true); if(MT.floorId === this.fid) await showFloor(this.fid); return false; }
    if(this.q.length && this.q.length < n) this.later(0); else if(this.q.length) this.later(3000);
    return !this.q.length;
  }
  /* before anybody else reads the level: run, save, export, copy, another floor */
  async flush(){ clearTimeout(this.t); for(let k = 0; k < 4 && this.q.length; k++) await this.push(); if(this.busy) await this.busy; return !this.q.length; }
}
const flush = async () => !DRAWN.sync || await DRAWN.sync.flush() || (say('The last edits are not saved yet. Try again in a moment.', true), false);

/* what stays of a stored run beside its mesh */
function metaOf(run){ const {nodes, elements, ...rest} = run; return rest; }
/* a level as it came from the server: floor/view with drawn and run */
function openDoc(v){
  const f = v.floor; MT.pts = {}; f.points.forEach(q => MT.pts[q.uid] = [+q.x, +q.y]); MT.parts = partsOf(f);
  MT.thick = v.thick; MT.loads = v.loads; MT.parts.forEach(p => p.name = v.loads.of[p.uid]);
  MT.doc = new MeshDoc.Doc({columns:[], walls:f.plan_segments.filter(g => g.kind === 'WALL').map(g => ({uid:String(g.uid), x1:g.x1, y1:g.y1, x2:g.x2, y2:g.y2})), tol:MT.project.settings.slab_edge_tol || 0,
    mat:u => { const p = MT.parts.get(String(u)); return p ? p.key : ''; }}, v.drawn);
  DRAWN.meta = new Map(); DRAWN.sync = new Sync(f.id != null ? f.id : MT.floorId, MT.doc, v.drawn.versions); DRAWN.at = MT.doc.no; if(v.run) keepRun(MT.doc.ver, v.run); shown();
}
function keepRun(ver, run){ DRAWN.meta.set(ver, metaOf(run)); MT.doc.keep(ver, MeshDoc.Mesh.ofRun(MT.doc.floor, run)); }
/* the mesh on the plan is another one: its run, and the columns it was made with */
function shown(){
  const d = MT.doc, r = d.ver == null ? null : DRAWN.meta.get(d.ver) || DRAWN.meta.get(forkOf(d)) || null; MT.run = r && Object.assign({}, r, {id:runId(d.ver) || r.id});
  const off = new Set(r && r.params ? (r.params.exclude_column_uids || []).map(String) : Object.entries(MT.project.settings.column_choices || {}).filter(([k, x]) => x && k.startsWith(source() + ':')).map(([k]) => k.split(':')[1])); d.left = [...off];
  d.floor.columns = columnsShown().filter(c => !off.has(String(c.uid))).map(c => ({uid:String(c.uid), x:+c.x, y:+c.y})); d.un = null;
}
const runId = ver => ver == null ? null : typeof ver === 'number' ? ver : DRAWN.sync.versions[ver];
const forkOf = d => { const s = d.steps.find(x => x.fork && x.fork.to === d.ver); return s ? s.fork.from : null; };
async function loadVersion(ver){
  if(runId(ver) == null && !await flush()) return false; const r = await api('run/show', {run_id:runId(ver)}); if(!r) return false; keepRun(ver, r.run); return true;
}
/* after a reopen the run under the first edit is not known yet: undo brings its mesh back without the server, its report comes from there */
async function metaFor(d){ const v = d.ver; if(v == null || DRAWN.meta.has(v) || DRAWN.meta.has(forkOf(d)) || runId(v) == null) return; const r = await api('run/show', {run_id:runId(v)}); if(r) DRAWN.meta.set(v, metaOf(r.run)); }
/* undo and redo may need a mesh that is not loaded: load it and go on */
async function docStep(fn){ const d = MT.doc; for(;;){ const r = fn(d); if(r.need == null){ await metaFor(d); return MT.doc === d ? r : null; } if(!await loadVersion(r.need) || MT.doc !== d) return null; } }

/* every edit goes through here: do it, draw it, say it. fn(doc) -> the answer of a Doc edit, or null = nothing was changed */
function edit(fn, no){
  const r = fn(MT.doc); if(!r){ say(no || 'Nothing changed'); return null; }
  shown(); plan(); panel(); bars(); prompt_(); later_(); say(sayEdit(r)); return r;
}
const sayEdit = r => `${r.what}: ` + [r.from !== r.to && r.from + r.to > 0 ? `${r.from} -> ${r.to} elements` : r.said || 'done', r.from !== r.to && r.said ? r.said : '', r.unfinished ? `${r.unfinished} unfinished` : ''].filter(Boolean).join('. ');
async function historyStep(by){
  if(!MT.doc) return say(by < 0 ? 'Nothing to undo' : 'Nothing to redo'); const r = await docStep(d => d.step(by)); if(!r) return;
  if(r.none) return say(by < 0 ? 'Nothing to undo' : 'Nothing to redo'); if(CMD.cur && CMD.cur.after) CMD.cur.after();
  shown(); render(); later_(); say((by < 0 ? 'Undone: ' : 'Redone: ') + r.what);
}
async function undoAutoMesh(){
  unpeek(); const d = MT.doc; if(!d || d.autoAt() < 0) return say('No auto mesh to undo on this floor'); const n = d.pos - 1 - d.autoAt();
  const r = await docStep(x => x.undoAuto()); if(!r) return; shown(); render(); later_(); say('Undone: Auto mesh' + (n ? ` and ${n} edit${n > 1 ? 's' : ''} after it` : ''));
}
/* a run that finished, or a mesh picked from the list, becomes the mesh shown: one step */
async function showMesh(what, id, auto){
  unpeek(); const d = MT.doc; if(!d.meshes.has(id)){ const r = await api('run/show', {run_id:id}); if(!r || MT.doc !== d) return false; keepRun(id, r.run); }
  const key = Object.keys(DRAWN.sync.versions).find(k => DRAWN.sync.versions[k] === id), ver = key || id; if(key && !d.meshes.has(key)){ DRAWN.meta.set(key, DRAWN.meta.get(id)); d.meshes.set(key, d.meshes.get(id)); }
  if(d.ver === ver) return true; d.swap(what, ver, !!key || (DRAWN.meta.get(id) || {}).kind === 'EDIT', d.meshes.get(ver), auto); shown(); render(); return true;
}
/* a run is ready: the mesh of its floor from now on, also when another floor is on the plan */
async function runArrived(fid, id){
  if(fid === MT.floorId){ await refreshRuns(); return showMesh('Auto mesh', id, true); }
  const v = await api('floor/view', {floor_id:fid}); if(!v) return; const d = new MeshDoc.Doc({columns:[], walls:[], tol:0, mat:() => ''}, v.drawn), s = new Sync(fid, d, v.drawn.versions); d.swap('Auto mesh', id, false, null, true); await s.flush();
}
/* the engine's measure of the drawn mesh, once things are quiet; a newer edit drops the answer */
function later_(){
  clearTimeout(DRAWN.measure); const d = MT.doc, no = d.no; if(!d.drawn) return;
  DRAWN.measure = setTimeout(async () => { if(MT.doc !== d || d.no !== no || !await DRAWN.sync.flush()) return; const r = await TK.api('/api/drawn/measure', {project:MT.project.folder, floor_id:MT.floorId});
    if(!r || r.error || MT.doc !== d || d.no !== no) return; const m = DRAWN.meta.get(d.ver) || DRAWN.meta.get(forkOf(d)) || {}; DRAWN.meta.set(d.ver, Object.assign({}, m, r.run)); DRAWN.at = d.no; shown(); panel(); }, 1200);
}
