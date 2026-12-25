/* pages.js - Project Setting, Settings File (JSON), Import, Export, Guide, Keys. */
const E2 = TK.el;
function card(title){ const c = E2('div', {cls:'tk-card'}); c.appendChild(E2('h3', {text:title})); return c; }
const noProject = el => { const c = card('No Project'); c.appendChild(E2('p', {text:'Open or create a project first (bar 2).'})); el.appendChild(c); };

function importRow(c, label, id, types, route, after){
  const r = E2('div', {cls:'tk-row'}), pb = TK.pathBox({kind:'file', id, types, placeholder:'full path of the file'}), go = E2('button', {type:'button', cls:'tk-b', id:id + 'Go', text:'Load'});
  pb.style.flex = '1'; r.append(pb, go);
  c.appendChild(TK.field(label, r));
  go.onclick = async () => { const path = pb.input.value.trim().replace(/^"|"$/g, ''); if(!path) return TK.toast('Pick the file first', true);
    go.disabled = true; go.textContent = 'Reading…'; document.body.style.cursor = 'progress';
    const res = await api(route, {path});
    go.disabled = false; go.textContent = 'Load'; document.body.style.cursor = '';
    if(res){ await refreshProject(); await after(res); } };
}
function importPage(){ return {title:'Import', chip:'import', render(el){
  if(!MT.project) return noProject(el);
  const c = card('Load Into This Project'), done = E2('div', {cls:'tk-mini', id:'mtImported'});
  const reload = async () => { if(MT.floorId != null){ const v = await api('floor/view', {floor_id:MT.floorId}); if(v){ const had = MT.view && MT.view.opening_list; MT.view = v; if(!had) MT.ticked = defaultTicks(v.opening_list); render(); } } };
  importRow(c, 'Gravity Model Export (.accdb)', 'mtImpModel', [['Access database', '*.accdb *.mdb']], 'load/model', async r => {
    done.textContent = r.floors.map(f => `${f.story_label}: ${f.shells} slabs, ${f.columns} columns, ${f.segments} walls/beams, ${f.rejections} not meshed, ${f.warnings} warnings`).join(' | ');
    if(MT.floorId == null && r.floors.length) await showFloor(r.floors[0].id); TK.toast(r.floors.length + ' level(s) loaded'); });
  importRow(c, 'P3D Model Export — Columns (.accdb)', 'mtImpP3d', [['Access database', '*.accdb *.mdb']], 'load/columns', async r => { done.textContent = `P3D columns: ${r.column_list.levels} level(s) from ${r.column_list.source_filename}`; await reload(); TK.toast('P3D column list loaded'); });
  importRow(c, 'ETABS Text Model — Openings (.$et, .e2k)', 'mtImpText', [['ETABS text model', '*.$et *.e2k']], 'load/openings', async r => { const o = r.opening_list; done.textContent = `${o.openings} opening(s) on ${o.levels} level(s) from ${o.source_filename}; ${o.unread.length} not readable; levels not in the file: ${o.floors_not_in_file.join(', ') || 'none'}`; await reload(); TK.toast('Openings loaded'); });
  c.appendChild(done); el.appendChild(c);
  const c2 = card('Levels In This Project');
  const t = E2('table', {cls:'mt-tbl'});
  t.innerHTML = '<tr><th>Level</th><th>From</th><th>Slabs</th><th>Columns</th><th>Runs</th><th></th></tr>' + MT.project.floors.map(f => `<tr><td>${esc(f.story_label)}</td><td>${esc(f.source_filename)}</td><td>${f.shells}</td><td>${f.columns}</td><td>${f.runs}</td><td><button type="button" class="tk-b" data-delfloor="${f.id}">✕</button></td></tr>`).join('');
  t.onclick = async e => { const id = e.target.dataset.delfloor; if(!id) return; const f = MT.project.floors.find(x => x.id === +id);
    if(!await TKFile.askYN(`Delete level ${esc(f.story_label)} and its ${f.runs} run(s)?`)) return;
    if(await api('floor/delete', {floor_id:+id})){ await refreshProject(); if(MT.floorId === +id){ MT.view = null; MT.floorId = null; MT.run = null; if(MT.project.floors.length) await showFloor(MT.project.floors[0].id); else render(); } TK.chrome.openPage('import'); } };
  c2.appendChild(t); el.appendChild(c2); }}; }

function exportPage(){ return {title:'Export', chip:'export', render(el){
  if(!MT.project || !MT.run || MT.run.status !== 'SUCCEEDED'){ const c = card('ETABS Tables (.xlsx)'); c.appendChild(E2('p', {text:'Show a succeeded run first (History).'})); el.appendChild(c); return; }
  const c = card('ETABS Tables (.xlsx)'), run = MT.run, f = MT.view.floor;
  const dir = MT.project.settings.export_dir || MT.project.folder + (MT.project.folder.includes('\\') ? '\\exports' : '/exports');
  const sep = dir.includes('\\') ? '\\' : '/';
  const name = `mesh_${f.story_label.replace(/[^A-Za-z0-9]+/g, '_')}_run${run.id}.xlsx`;
  c.appendChild(E2('p', {text:`Level ${f.story_label}, run #${run.id}, ${run.elements.length} elements. Import into the Gravity model this level came from.`}));
  const pb = TK.pathBox({kind:'file', id:'mtExpPath', value:dir + sep + name, types:[['Excel workbook', '*.xlsx']]});
  c.appendChild(TK.field('File', pb));
  const go = E2('button', {type:'button', cls:'tk-b on', id:'mtExpGo', text:'Export'}), out = E2('div', {cls:'tk-mini', id:'mtExpOut'});
  go.onclick = async () => { go.disabled = true; const r = await api('export', {run_id:run.id, path:pb.input.value.trim()}); go.disabled = false; if(r){ out.textContent = 'Written: ' + r.path; say('Exported ' + r.path); TK.toast('Exported'); } };
  const row = E2('div', {cls:'tk-row'}); row.append(go); c.appendChild(row); c.appendChild(out); el.appendChild(c); }}; }

function projectPage(){
  const base = TK.pages.project({
    get:() => { const s = MT.project.settings; return {name:MT.project.name, job:s.job, title:s.title, outDir:s.export_dir}; },
    autoTitle:() => MT.project.name,
    set:async (k, v) => { if(k === 'name'){ const r = await api('project/rename', {name:v}); if(r){ MT.project = r; TK.chrome.sub(r.name + ' · ' + r.folder); } return; }
      if(k === 'log') return; await setSetting({[k === 'outDir' ? 'export_dir' : k]:v}); }});
  return {title:base.title, chip:base.chip, render(el){ if(!MT.project) return noProject(el); base.render(el);
    const log = el.querySelector('.tk-switch'); if(log) log.closest('.tk-field').remove();     /* no log in this tool */
    const c = card('Project Folder'); const pb = TK.pathBox({kind:'folder', id:'mtProjDir', value:MT.project.folder}); pb.input.readOnly = true; c.appendChild(TK.field('Folder', pb));
    c.appendChild(E2('div', {cls:'tk-mini', text:'Everything is saved into this folder as you work. Output Folder above: where the Excel export goes (blank = exports inside the project folder).'})); el.appendChild(c); }};
}
function jsonPage(){
  const base = TK.pages.json({tool:'floor-mesh-tool', format:1, get:() => Object.assign({}, MT.project.settings),
    set:async o => { const c = {}; Object.keys(MT.defaults).forEach(k => { if(k in o) c[k] = o[k]; }); if(await setSetting(c)) render(); },
    fileStem:() => MT.project.name + '_settings', server:null});
  return {title:base.title, chip:base.chip, render(el){ if(!MT.project) return noProject(el); base.render(el); }};
}
function guidePage(){ return {title:'Guide', chip:'guide', render(el){
  const add = (t, lines) => { const c = card(t); const u = E2('ul'); lines.forEach(x => u.appendChild(E2('li', {text:x}))); c.appendChild(u); el.appendChild(c); };
  add('Steps', ['New Project: pick an empty folder.', 'Import: the Gravity model export (.accdb). Optional: the P3D export for the column list, the ETABS text model for the openings.',
    'Pick the level (bar 2), tick the openings, set the run settings in the panel.', 'Run Mesh {R}. The command line shows the time; Cancel Run stops it and stores nothing.',
    'Read the report. Line edits change the next run. History keeps every run; no run writes over another.', 'Export: the ETABS import tables of the shown run.']);
  add('The Drawing', ['Wheel = zoom, middle button = pan, double middle click or F = fit, Z = zoom window.', 'Click an opening to tick or untick it.']); }}; }
