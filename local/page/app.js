/* app.js - state, server calls, the command line, questions, the project and the runs of the Floor Mesh Tool page. */
const MT = {
  project:null,                 /* project_view from the server */
  floorId:null, view:null,      /* floor_view of the level shown */
  run:null, doc:null, parts:new Map(), pts:{}, thick:[], loads:{sets:[], usual:null, of:{}}, showUn:true, ticked:[], pending:[], lineTool:null, compareIds:[], compare:null, job:null, layout:null, copyFrom:null,
  tab:'auto', page:null, pages:[], panel:true, ortho:false, snap:true, show:{thickness:true, loads:true},
  layers:{shells:true, offslab:false, walls:true, beams:true, columns:true, leftout:true, openings:true, mesh:true},
  open:{settings:true, cmd:true},   /* panel sections that are unfolded */
  ask:null, defaults:{}, projectsDir:'', file:{file:null, work:false, dirty:true}   /* the project file and the dot */
};
const $ = id => document.getElementById(id);
const esc = s => TK.esc(String(s == null ? '' : s));
const clock = s => s == null ? '' : `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, '0')}`;

/* every server call: a refusal comes back as {error}; it is shown in the command line and null is returned */
async function api(route, body, quiet){
  const r = await TK.api('/api/' + route, Object.assign({project:MT.project && MT.project.folder}, body || {}));
  if(r && r._file){ MT.file = r._file; showDot(); }
  if(r && r.error && !quiet){ say(r.error, true); return null; }
  return r;
}

/* ---------- the command line: log (3 lines, scrolls) and one prompt line ---------- */
function say(text, bad, key){
  if(!text) return;
  const log = $('mtLog'), last = log.lastElementChild;
  const d = key && last && last.dataset.key === key ? last : log.appendChild(document.createElement('div'));
  d.textContent = text; d.title = text; d.className = bad ? 'bad' : ''; if(key) d.dataset.key = key;
  while(log.childElementCount > 200) log.firstElementChild.remove();
  log.scrollTop = log.scrollHeight;
}
TK.toast = (msg, bad) => say(msg, bad);
function prompt_(){
  const c = CMD.cur;
  const t = MT.ask ? MT.ask.text + '  Y / N, Esc stays' : MT.page ? 'Esc closes the page'
    : c ? c.prompt() : !MT.view ? 'No model loaded: File > Import' : MT.tab === 'auto' ? `Run Mesh {R} meshes ${MT.view.floor.story_label}` : MT.doc && MT.doc.mesh ? CMD.all.select.prompt() + '   [or press a command key]' : 'Run Mesh first: Auto Mesh tab {Alt+A}';
  $('mtPrompt').textContent = 'Command: ' + t; $('mtPrompt').title = t;
}
/* a question in the command line: resolves 'y', 'n' or null (Esc) */
function ask(text){
  if(MT.ask) MT.ask.done(null);
  return new Promise(done => { MT.ask = {text, done:v => { MT.ask = null; say(text + '  ' + (v === 'y' ? 'Yes' : v === 'n' ? 'No' : 'Cancelled')); prompt_(); done(v); }}; prompt_(); });
}

/* ---------- project ---------- */
function busy(){ if(!(MT.job && MT.job.state === 'RUNNING')) return false; say(MT.job.story_label + ' is still being meshed. Wait for it or cancel it first.', true); return true; }
async function pickPath(kind, types){
  say('A Windows dialog is open (it may be behind the browser)');
  const r = await api('pick', {kind, types, start:fileDir() || MT.projectsDir});
  if(!r) return ''; if(!r.path) say('Cancelled'); return r.path || '';
}
/* New / Open with unsaved work: asked in the command line. true = go on. */
async function mayLeave(){
  if(!MT.file.work) return true;
  const a = await ask('Save first?');
  return a === 'y' ? await TKFile.save() : a === 'n';
}
async function newProject(){
  if(busy() || !await mayLeave()) return;
  const v = await api('project/new'); if(v){ await setProject(v); say('New project. The first Save asks for its file.'); }
}
async function openProject(){
  if(busy() || !await mayLeave()) return;
  const f = await pickPath('file', [['Floor Mesh project', '*.json']]); if(!f) return;
  const v = await api('project/open', {path:f}); if(v) await setProject(v);
}
async function saveProject(path){
  const r = await TK.api('/api/project/save', {project:MT.project && MT.project.folder, path});
  if(!r || r.error) throw new Error((r && r.error) || 'the server does not answer');
  if(r._file) MT.file = r._file;
  MT.project.name = r.name; showName(); showDot(); if(MT.page === 'export') openPage('export');
  return {file:r.file};
}
const stem = () => (MT.file.file || '').replace(/^.*[\\/]/, '').replace(/\.json$/i, '');
const fileDir = () => MT.file.file ? MT.file.file.replace(/[\\/][^\\/]*$/, '') : '';
function showDot(){ const d = $('mtStat'); d.innerHTML = '<i></i>' + (MT.file.dirty ? 'Not saved' : 'Saved'); d.classList.toggle('dirty', MT.file.dirty); }
async function setProject(v){
  CMD.leave();
  OPT.job = OPT.back = OPT.i = null; MT.project = v; MT.floorId = null; MT.view = null; MT.run = null; MT.doc = null; SEL.clear(); MT.compare = null; MT.compareIds = []; MT.pending = []; MT.layout = null;
  showName();
  fillLevels();
  if(v.floors.length) await showFloor(v.floors[0].id); else render(true);
}
function showName(){ const p = MT.project; $('mtProj').textContent = p ? p.name : ''; $('mtProj').title = MT.file.file || ''; }
async function refreshProject(){ const v = await api('project/view'); if(!v) return false; MT.project = v; showName(); fillLevels(); return true; }
function fillLevels(){
  const s = $('mtFloor'); s.innerHTML = '';
  const fl = (MT.project && MT.project.floors) || [];
  if(!fl.length){ s.appendChild(new Option('no floor', '')); return; }
  fl.forEach(f => { const twice = fl.filter(g => g.story_label === f.story_label).length > 1;
    s.appendChild(new Option(f.story_label + (twice ? ' (' + f.source_filename + ')' : ''), f.id)); });
  if(MT.floorId != null) s.value = MT.floorId;
}
function defaultTicks(list){ return list && list.openings ? list.openings.filter(o => o.default_on).map(o => o.uid) : []; }
async function showFloor(id){
  const same = MT.floorId === +id; endPeek(); if(!await flush()) return fillLevels();
  const v = await api('floor/view', {floor_id:+id}); if(!v) return;
  MT.floorId = +id; MT.view = v;
  if(!same){ CMD.leave(); SEL.clear(); MT.ticked = defaultTicks(v.opening_list); MT.pending = []; MT.compare = null; MT.compareIds = []; MT.layout = null; MT.copyFrom = null; MT.lineTool = null; }
  openDoc(v); fillLevels(); render(!same);
}
async function showRun(id){ CMD.leave(); await showMesh(`Mesh #${id} shown`, id); }
/* the list of meshes of this floor, after one was added */
async function refreshRuns(){ const f = MT.floorId, r = await api('run/list', {floor_id:f}); if(r && MT.floorId === f){ MT.view.runs = r.runs; MT.view.map_sources = r.map_sources; panel(); } }

/* ---------- the run ---------- */
function source(){ const v = MT.view, s = MT.project.settings.column_source;
  return s || (v && v.column_list && v.column_list.has_story ? 'P3D' : 'GRAVITY'); }
function lineEdits(){ return [...((MT.run && MT.run.line_edits) || []), ...MT.pending]; }
async function setSetting(changes){ const r = await api('settings/set', {changes}); if(!r) return false; MT.project.settings = r.settings; return true; }

/* the columns and the ticked openings: what a run and every try of Optimize start from */
const inputs = () => ({column_source:source(), openings:MT.ticked, opening_list_id:MT.view.opening_list ? MT.view.opening_list.id : null});
async function runMesh(){
  if(!MT.view) return say('Load a model first: File > Import', true);
  CMD.leave(); unpeek();
  if(busy() || !await flush()) return;
  const edits = lineEdits();
  const request = {...inputs(), line_edits:edits,
    parent_run_id:edits.length && MT.run ? MT.run.id : null};
  const r = await api('run/start', {floor_id:MT.floorId, request}, true);
  if(!r) return;
  if(r.suspects) return askSuspects(r.suspects, runMesh);
  if(r.error) return say(r.error, true);
  MT.job = r.job; MT.sent = MT.pending.slice(); render(); watchJob();
}
/* columns that look like recorders or dummies: one question, before the first run. Nothing is removed without this answer. */
async function askSuspects(list, then){
  const open = list.filter(c => c.remove == null);
  const a = await ask(`${open.length} column(s) look like recorders or dummies: remove them?`);
  if(!a) return;
  const ch = {}; open.forEach(c => ch[c.key] = a === 'y');
  if(await setSetting({column_choices:ch})){ render(); await then(); }
}
function progress(j){ return `Meshing ${j.story_label}… ${clock(j.elapsed_s)}${j.last_seconds ? ' (last time ' + clock(j.last_seconds) + ')' : ''}${j.auto_tune ? ' · searching the density' : ''}`; }
async function watchJob(){
  const tick = async () => {
    const r = await TK.api('/api/run/job', {id:MT.job.id, project:MT.project && MT.project.folder}); if(!r || !r.job) { say((r && r.error) || 'the server does not answer', true); MT.job = null; return render(); }
    MT.job = r.job; const j = r.job;
    if(j.state === 'RUNNING'){ say(progress(j), false, 'job'); const p = $('mtProg'); if(p) p.textContent = clock(j.elapsed_s) + ' · Stop'; return setTimeout(tick, 500); }
    MT.job = null;
    if(j.state === 'CANCELLED') say(`Run of ${j.story_label} cancelled: nothing was stored.`, false, 'job');
    else if(j.state === 'FAILED') say(j.error, true, 'job');
    else { say(`${j.story_label}: run #${j.run_id} finished in ${clock(j.elapsed_s)}.`, false, 'job');
      if(j.floor_id === MT.floorId) MT.pending = MT.pending.filter(e => !(MT.sent || []).includes(e)); await runArrived(j.floor_id, j.run_id); await refreshProject(); }
    render();
  };
  tick();
}
async function cancelRun(){ if(MT.job) await api('run/cancel', {id:MT.job.id}); }

/* ---------- copy from another level, delete a run ---------- */
async function copyMesh(from){
  say('Copying the mesh…'); const r = await api('copy/run', {floor_id:MT.floorId, source_run_id:from}, true);
  if(!r) return; if(r.suspects) return askSuspects(r.suspects, () => copyMesh(from));
  if(r.error){ say(r.error, true); if(r.mapping){ MT.layout = Object.assign({same:false, source_story:'the source level'}, r.mapping); panel(); } return; }
  await showMesh('Copy', r.run.id); await refreshRuns(); say(`Mesh copied: run #${r.run.id}.`);
}
async function deleteRun(id){
  if(MT.run && MT.run.id === id) return say(`Mesh #${id} is the one on the plan: show another one first`, true);
  const d = MT.doc, used = d.steps.some(s => [...(s.run || []), ...Object.values(s.fork || {})].some(v => runId(v) === id));
  if(await ask(`Delete run #${id}?` + (used ? ' Undo then stops before it.' : '')) !== 'y' || !await flush()) return;
  const r = await api('run/delete', {run_id:id}); if(!r) return; if(r.steps_cut) await showFloor(MT.floorId);
  MT.compare = null; MT.compareIds = MT.compareIds.filter(x => x !== id); await refreshRuns(); say(`Run #${id} deleted.`);
}
function render(fit){ plan(fit); panel(); bars(); prompt_(); }
