/* start.js - build the command row, the keys and menus, and open the last project. */
const GROUPS = {auto:[['Mesh', ['run', 'undomesh']], ['Before meshing', ['delete']]],
  draw:[['Nodes', ['select', 'align', 'move']], ['Lines', ['line', 'delline']], ['Elements', ['split', 'merge', 'even']], ['Model', ['delete', 'copy']]]};
const BAR = {run:['Run Mesh', 'R', () => runMesh()], undomesh:['Undo Auto Mesh', '', () => undoAutoMesh()]};
function buildBar(){
  const bar = $('mtBar');
  Object.entries(GROUPS).forEach(([tab, groups]) => groups.forEach(([name, ids]) => {
    const g = E2('span', {cls:'mt-gp', 'data-tab':tab}); g.appendChild(E2('em', {text:name.toUpperCase()}));
    ids.forEach(id => { const c = BAR[id] ? {label:BAR[id][0], key:BAR[id][1]} : CMD.all[id];
      /* each command once per tab; Delete stands in both */
      const short = {select:'Select', split:'Split', merge:'Merge', copy:'Copy To Floors'}[id] || c.label;
      const b = E2('button', {type:'button', id:`cmd-${tab === 'auto' && id === 'delete' ? 'delete-auto' : id}`, 'data-cmd':id}); b.innerHTML = esc(short) + (c.key ? `<kbd>${c.key}</kbd>` : '');
      b.onclick = () => { b.blur(); BAR[id] ? BAR[id][2]() : CMD.start(id); }; g.appendChild(b); });
    bar.appendChild(g); }));
  $('mtFloor').onchange = e => { const v = e.target.value; e.target.blur(); if(v) showFloor(+v); };
}
/* state changes colour only: a button that cannot act now stays, and a press says why */
function bars(){
  const ok = CMD.meshOk(), busy_ = !!(MT.job && MT.job.state === 'RUNNING');
  $('mtBar').querySelectorAll('.mt-gp').forEach(g => g.hidden = g.dataset.tab !== MT.tab);
  $('mtBar').querySelectorAll('button').forEach(b => {
    const id = b.dataset.cmd, c = CMD.all[id];
    b.classList.toggle('on', !!CMD.cur && CMD.cur.id === id);
    b.classList.toggle('dim', id === 'run' ? !MT.view || busy_ : id === 'undomesh' ? !(MT.doc && MT.doc.autoAt() >= 0) : !c.before && !ok);
  });
  const lay = $('mtLay');
  if(!lay.childElementCount) [['thickness', 'Thickness'], ['loads', 'Loads'], ['ortho', 'Ortho', 'F8'], ['snap', 'Snap', 'F3']].forEach(([k, n, key]) => {
    const b = E2('button', {type:'button', id:'mt-' + k}); b.innerHTML = n + (key ? `<kbd>${key}</kbd>` : '');
    b.onclick = () => { b.blur(); if(key){ MT[k] = !MT[k]; say(`${n} ${MT[k] ? 'on' : 'off'}`); } else { MT.show[k] = !MT.show[k]; plan(); } bars(); }; lay.appendChild(b); });
  $('mt-thickness').classList.toggle('on', MT.show.thickness); $('mt-loads').classList.toggle('on', MT.show.loads);
  ['ortho', 'snap'].forEach(k => { $('mt-' + k).classList.toggle('on', MT[k]); $('mt-' + k).hidden = MT.tab !== 'draw'; });
  tabs();
}
(async function(){
  buildBar();
  $('mtMenus').appendChild(TKFile.menus({
    file:{import:() => openPage('import'), export:() => openPage('export')},
    edit:{select:() => CMD.start('select'), del:() => CMD.start('delete'), undo:() => CMD.start('undo'), redo:() => CMD.start('redo')}}));
  /* dirty() false: unsaved work is asked about in the command line, never in a box (newProject) */
  TKFile.install({name:() => stem(), dir:() => fileDir(), setDir:() => {}, dirty:() => false, hasServer:() => true, startDir:() => MT.projectsDir,
    write:(name, dir) => saveProject(dir + (dir.includes('\\') ? '\\' : '/') + name + '.json'),
    pickSave:async (start, name) => { const r = await api('pick', {kind:'saveas', start, name:(MT.file.file ? name : MT.project.name + '_FloorMesh') + '.json'});
      if(r && r.path){ const path = /\.json$/i.test(r.path) ? r.path : r.path + '.json'; return {path}; } return {path:''}; }, open:() => openProject(), newProject:() => newProject(),
    toast:(m, bad) => { if(!/^New project/.test(m)) say(m, bad); }});
  $('mtMenus').querySelectorAll('.tkm-m').forEach(m => m.id = 'tkm-m-' + m.dataset.menu);
  TKPop.install({drawings:'#mtView'});
  initPlan(); initPanel(); initKeys();
  render();
  const s = await TK.api('/api/state', {});
  if(!s || s.error) return say((s && s.error) || 'The server does not answer: start the tool from its .bat.', true);
  MT.defaults = s.defaults; MT.projectsDir = s.projects_dir;
  const v = await api('project/view', {project:s.last});
  if(v) await setProject(v); else render(true);
  if(s.note) say(s.note, true);
  if(v && s.restored) say(`Came back to the work not yet saved in ${MT.file.file || v.name}. Ctrl+S saves it.`);
  if(s.job){ MT.job = s.job; watchJob(); }
  if(s.tries){ OPT.job = s.tries; panel(); tryWatch(s.tries.id); }
  document.body.dataset.ready = '1';
})();
