/* app.js - state, server calls, the bars and the File / Edit menus of the Floor Mesh Tool page. */
const MT = {
  project:null,                 /* project_view from the server */
  floorId:null, view:null,      /* floor_view of the level shown */
  run:null, edit:null, ticked:[], pending:[], lineTool:null, compareIds:[], compare:null, job:null, layout:null, copyFrom:null,
  layers:{shells:true, offslab:false, walls:true, beams:true, columns:true, leftout:true, openings:true, mesh:true},
  open:{report:true},           /* side panel sections that are unfolded */
  defaults:{}, projectsDir:''
};
const $ = id => document.getElementById(id);
const esc = s => TK.esc(String(s == null ? '' : s));
const clock = s => s == null ? '' : `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, '0')}`;

/* every server call: a refusal comes back as {error}; it is shown in the command line and null is returned */
async function api(route, body, quiet){
  const r = await TK.api('/api/' + route, Object.assign({project:MT.project && MT.project.folder}, body || {}));
  if(r && r.error && !quiet){ say(r.error, true); return null; }
  return r;
}
function say(text, bad){ const m = $('mtMsg'); m.textContent = text || ''; m.title = text || ''; m.classList.toggle('bad', !!bad); if(bad) TK.toast(text, true); }
function actions(list){ const a = $('mtAct'); a.innerHTML = ''; (list || []).forEach(([label, fn, id]) => { const b = TK.el('button', {type:'button', cls:'tk-chip', text:label, id:id || null}); b.onclick = fn; a.appendChild(b); }); }

/* ---------- project ---------- */
async function pickFolder(){ say('A Windows folder dialog is open (it may be behind the browser)'); const r = await api('pick', {kind:'folder', start:(MT.project && MT.project.folder) || MT.projectsDir}); say(''); return r && r.path; }
async function askFolder(title, ok){
  return new Promise(done => {
    const w = modal(`<h3>${esc(title)}</h3><p class="tk-mini">A project is a folder of files.</p><div id="mtPick"></div><div class="mt-btns"><button class="tk-b on" id="mtOk">${esc(ok)}</button><button class="tk-b" id="mtNo">Cancel</button></div>`);
    const pb = TK.pathBox({kind:'folder', id:'mtFolder', value:''}); w.querySelector('#mtPick').appendChild(pb);
    const fin = v => { closeModal(); done(v); };
    w.querySelector('#mtOk').onclick = () => fin(pb.input.value.trim()); w.querySelector('#mtNo').onclick = () => fin(''); w.tkCancel = () => fin('');
    pb.input.addEventListener('keydown', e => { if(e.key === 'Enter') fin(pb.input.value.trim()); }); pb.input.focus();
  });
}
function modal(html){ closeModal(); const m = TK.el('div', {cls:'mt-modal', id:'mtModal'}); m.innerHTML = '<div>' + html + '</div>'; document.body.appendChild(m); return m; }
function closeModal(){ const m = $('mtModal'); if(m) m.remove(); }
async function newProject(){ const f = await askFolder('New Project', 'Create'); if(!f) return; const v = await api('project/new', {folder:f}); if(v) await setProject(v); }
async function openProject(){ const f = await askFolder('Open Project', 'Open'); if(!f) return; const v = await api('project/open', {folder:f}); if(v) await setProject(v); }
async function setProject(v){
  MT.project = v; MT.floorId = null; MT.view = null; MT.run = null; MT.compare = null; MT.compareIds = []; MT.pending = []; MT.layout = null;
  TK.chrome.sub(v.name + ' · ' + v.folder);
  fillLevels();
  if(v.floors.length) await showFloor(v.floors[0].id); else render(true);
}
async function refreshProject(){ const v = await api('project/view'); if(!v) return false; MT.project = v; fillLevels(); return true; }
function fillLevels(){
  const s = TK.chrome.item('level'); if(!s) return; s.innerHTML = '';
  const fl = (MT.project && MT.project.floors) || [];
  if(!fl.length){ s.appendChild(new Option('no level loaded', '')); s.disabled = true; return; }
  s.disabled = false;
  fl.forEach(f => { const twice = fl.filter(g => g.story_label === f.story_label).length > 1;
    s.appendChild(new Option(f.story_label + (twice ? ' (' + f.source_filename + ')' : ''), f.id)); });
  if(MT.floorId != null) s.value = MT.floorId;
}
function defaultTicks(list){ return list && list.openings ? list.openings.filter(o => o.default_on).map(o => o.uid) : []; }
async function showFloor(id, keepRun){
  const same = MT.floorId === +id;
  const v = await api('floor/view', {floor_id:+id}); if(!v) return;
  MT.floorId = +id; MT.view = v;
  if(!same){ stopEdit(); MT.ticked = defaultTicks(v.opening_list); MT.pending = []; MT.compare = null; MT.compareIds = []; MT.layout = null; MT.copyFrom = null; MT.lineTool = null; MT.run = null;
    const ok = v.runs.find(r => r.status === 'SUCCEEDED'); if(ok) await loadRun(ok.id); }
  else if(keepRun != null) await loadRun(keepRun);
  fillLevels(); render(!same);
}
async function loadRun(id){ if(id == null){ MT.run = null; return; } const r = await api('run/show', {run_id:id}); MT.run = r ? r.run : null; }
async function showRun(id){ stopEdit(); await loadRun(id); render(); }

/* ---------- the run ---------- */
function source(){ const v = MT.view, s = MT.project.settings.column_source;
  return s || (v && v.column_list && v.column_list.has_story ? 'P3D' : 'GRAVITY'); }
function lineEdits(){ return [...((MT.run && MT.run.line_edits) || []), ...MT.pending]; }
async function setSetting(changes){ const r = await api('settings/set', {changes}); if(!r) return false; MT.project.settings = r.settings; return true; }

async function runMesh(){
  if(!MT.view) return say('Open a project and load a model first', true);
  stopEdit();
  if(MT.job && MT.job.state === 'RUNNING') return say(MT.job.story_label + ' is still being meshed. Wait for it or cancel it first.', true);
  const edits = lineEdits(), v = MT.view;
  const request = {column_source:source(), openings:MT.ticked, opening_list_id:v.opening_list ? v.opening_list.id : null, line_edits:edits,
    parent_run_id:edits.length && MT.run ? MT.run.id : null};
  const r = await api('run/start', {floor_id:MT.floorId, request}, true);
  if(!r) return;
  if(r.suspects) return askSuspects(r.suspects, async () => runMesh());
  if(r.error) return say(r.error, true);
  MT.job = r.job; MT.sent = MT.pending.slice(); watchJob();
}
/* columns that look like recorders or dummies: listed, advised for removal, one tick box each. Nothing is removed without this answer. */
function askSuspects(list, then, goText){
  const rows = list.map(c => `<tr><td><input type="checkbox" data-k="${esc(c.key)}" ${c.remove === false ? '' : 'checked'}></td><td>${esc(c.label || c.uid)}</td><td>${esc(c.section || '-')}</td><td>${c.x.toFixed(0)}, ${c.y.toFixed(0)}</td></tr>`).join('');
  const w = modal(`<h3>${list.length} Column(s) Look Like Recorders Or Dummies</h3><p>Their section or label holds DriftRecorder or Dummy. They are not real columns: <b>remove them from the mesh</b> (advised). Untick one to keep it as a mesh node.</p>
    <table class="mt-tbl"><tr><th>Remove</th><th>Column</th><th>Section</th><th>x, y (in)</th></tr>${rows}</table>
    <div class="mt-btns"><button class="tk-b on" id="mtSusGo">${goText || 'Run With These Choices'}</button><button class="tk-b" id="mtSusNo">Cancel</button></div>`);
  w.querySelector('#mtSusNo').onclick = closeModal; w.tkCancel = closeModal;
  w.querySelector('#mtSusGo').onclick = async () => { const ch = {}; w.querySelectorAll('input[data-k]').forEach(i => ch[i.dataset.k] = i.checked); closeModal();
    if(await setSetting({column_choices:ch})) await then(); };
}
async function watchJob(){
  const tick = async () => {
    const r = await TK.api('/api/run/job', {id:MT.job.id}); if(!r || !r.job) { say((r && r.error) || 'the server does not answer', true); MT.job = null; return bars(); }
    MT.job = r.job; const j = r.job;
    if(j.state === 'RUNNING'){ say(`Meshing ${j.story_label}… ${clock(j.elapsed_s)}${j.last_seconds ? ' (last time ' + clock(j.last_seconds) + ')' : ''}${j.auto_tune ? ' · searching the density' : ''}`);
      actions([['Cancel Run', cancelRun, 'mtCancel']]); bars(); return setTimeout(tick, 500); }
    actions([]); MT.job = null;
    if(j.state === 'CANCELLED') say(`Run of ${j.story_label} cancelled: nothing was stored.`);
    else if(j.state === 'FAILED') say(j.error, true);
    else { say(`${j.story_label}: run #${j.run_id} finished in ${clock(j.elapsed_s)}.`);
      if(j.floor_id === MT.floorId){ MT.pending = MT.pending.filter(e => !(MT.sent || []).includes(e)); await showFloor(MT.floorId, j.run_id); } await refreshProject(); }
    bars();
  };
  tick();
}
async function cancelRun(){ if(MT.job) await api('run/cancel', {id:MT.job.id}); }
function undoMesh(){ stopEdit(); MT.run = null; MT.pending = []; MT.compare = null; render(); say('Mesh hidden. The runs stay in History.'); }

/* ---------- bars ---------- */
function bars(){
  const has = !!MT.view, running = !!(MT.job && MT.job.state === 'RUNNING'), ok = !!(MT.run && MT.run.status === 'SUCCEEDED');
  TK.chrome.set('run', {disabled:!has || running}); TK.chrome.set('cancel', {disabled:!running});
  TK.chrome.set('unmesh', {disabled:!MT.run}); TK.chrome.set('export2', {disabled:!ok});
  TK.chrome.set('align', {disabled:!ok || running}); TK.chrome.set('split', {disabled:!ok || running}); TK.chrome.set('merge', {disabled:!ok || running});
  TK.chrome.set('undoedit', {disabled:!ok || !MT.run.can_undo}); TK.chrome.set('redoedit', {disabled:!ok || !MT.run.can_redo});
  TK.chrome.set('loadmodel', {disabled:!MT.project}); TK.chrome.set('loadp3d', {disabled:!MT.project}); TK.chrome.set('loadtext', {disabled:!MT.project});
}
function render(fit){ plan(fit); panel(); bars(); }
