/* pages.js - the tabs of the title row and the Import and Export pages. */
const E2 = TK.el;
const PAGE_NAME = {import:'Import', export:'Export'};
function card(title){ const c = E2('div', {cls:'tk-card'}); c.appendChild(E2('h3', {text:title})); return c; }

function tabs(){
  const t = $('mtTabs');
  if(!t.childElementCount) [['auto', 'Auto Mesh', 'Alt+A'], ['draw', 'Drawing', 'Alt+D']].forEach(([k, n, key]) => {
    const b = E2('button', {type:'button', cls:'mt-tab', id:'tab-' + k}); b.innerHTML = `${n}<kbd>${key}</kbd>`; b.onclick = () => { b.blur(); setTab(k); }; t.appendChild(b); });
  t.querySelectorAll('[data-page]').forEach(b => { if(!MT.pages.includes(b.dataset.page)) b.remove(); });
  MT.pages.forEach(p => { if($('tab-' + p)) return;
    const b = E2('button', {type:'button', cls:'mt-tab', id:'tab-' + p, 'data-page':p}); b.innerHTML = `${PAGE_NAME[p]}<i class="x" title="Close (Esc)">×</i>`;
    b.onclick = e => { b.blur(); if(e.target.classList.contains('x')){ MT.pages = MT.pages.filter(x => x !== p); if(MT.page === p) closePage(); else tabs(); } else openPage(p); };
    t.appendChild(b); });
  t.querySelectorAll('.mt-tab').forEach(b => b.classList.toggle('on', b.id === 'tab-' + (MT.page || MT.tab)));
}
function setTab(tab){
  if(MT.page) closePage(); if(tab !== 'auto') unpeek();
  if(tab === 'auto') CMD.leave();
  MT.tab = tab; render();
}
function openPage(name){
  CMD.leave(); unpeek(); MT.lineTool = null;
  if(!MT.pages.includes(name)) MT.pages.push(name);
  MT.page = name; $('mtWork').hidden = true; const el = $('mtPage'); el.hidden = false; el.innerHTML = '';
  (name === 'import' ? importPage : exportPage)(el);
  tabs(); bars(); prompt_();
}
function closePage(){
  if(!MT.page) return;
  MT.page = null; $('mtPage').hidden = true; $('mtWork').hidden = false; tabs(); render();
}
function importRow(c, label, id, types, route, after){
  const r = E2('div', {cls:'tk-row'}), pb = TK.pathBox({kind:'file', id, types, placeholder:'full path of the file'}), go = E2('button', {type:'button', cls:'tk-b', id:id + 'Go', text:'Load'});
  pb.style.flex = '1'; r.append(pb, go);
  c.appendChild(TK.field(label, r));
  go.onclick = async () => { const path = pb.input.value.trim().replace(/^"|"$/g, ''); if(!path) return say('Pick the file first', true);
    go.disabled = true; go.textContent = 'Reading…'; document.body.style.cursor = 'progress';
    const res = await api(route, {path});
    go.disabled = false; go.textContent = 'Load'; document.body.style.cursor = '';
    if(res){ await refreshProject(); await after(res); } };
}
async function reloadFloor(){
  if(MT.floorId == null) return;
  const v = await api('floor/view', {floor_id:MT.floorId});
  if(v){ const had = MT.view && MT.view.opening_list; MT.view = v; openDoc(v); if(!had) MT.ticked = defaultTicks(v.opening_list); plan(); panel(); bars(); }
}
function importPage(el){
  el.appendChild(E2('h2', {text:'Import'}));
  const c = card('Load Into This Project'), done = E2('div', {cls:'tk-mini', id:'mtImported'});
  importRow(c, 'ETABS Export (.accdb)', 'mtImpModel', [['Access database', '*.accdb *.mdb']], 'load/model', async r => {
    done.textContent = r.floors.map(f => `${f.story_label}: ${f.shells} slabs, ${f.columns} columns, ${f.segments} walls/beams, ${f.rejections} not meshed, ${f.warnings} warnings`).join(' | ');
    if(MT.floorId == null && r.floors.length) await showFloor(r.floors[0].id); say(r.floors.length + ' level(s) loaded'); });
  importRow(c, 'P3D Columns (.accdb)', 'mtImpP3d', [['Access database', '*.accdb *.mdb']], 'load/columns', async r => { done.textContent = `P3D columns: ${r.column_list.levels} level(s) from ${r.column_list.source_filename}`; await reloadFloor(); say('P3D column list loaded'); });
  importRow(c, 'Openings (.$et, .e2k)', 'mtImpText', [['ETABS text model', '*.$et *.e2k']], 'load/openings', async r => { const o = r.opening_list; done.textContent = `${o.openings} opening(s) on ${o.levels} level(s) from ${o.source_filename}; ${o.unread.length} not readable; levels not in the file: ${o.floors_not_in_file.join(', ') || 'none'}`; await reloadFloor(); say('Openings loaded'); });
  c.appendChild(done); el.appendChild(c);
  const c2 = card('Levels In This Project');
  const t = E2('table', {cls:'mt-tbl'});
  t.innerHTML = '<tr><th>Level</th><th>From</th><th>Slabs</th><th>Columns</th><th>Runs</th><th></th></tr>' + ((MT.project && MT.project.floors) || []).map(f => `<tr><td>${esc(f.story_label)}</td><td>${esc(f.source_filename)}</td><td>${f.shells}</td><td>${f.columns}</td><td>${f.runs}</td><td><button type="button" class="tk-b" data-delfloor="${f.id}">✕</button></td></tr>`).join('');
  t.onclick = async e => { const id = e.target.dataset.delfloor; if(!id) return; const f = MT.project.floors.find(x => x.id === +id);
    if(await ask(`Delete level ${f.story_label} and its ${f.runs} run(s)?`) !== 'y') return;
    if(await api('floor/delete', {floor_id:+id})){ await refreshProject(); if(MT.floorId === +id){ MT.view = null; MT.floorId = null; MT.run = null; if(MT.project.floors.length) await showFloor(MT.project.floors[0].id); else render(); } if(MT.page === 'import') openPage('import'); } };
  c2.appendChild(t); el.appendChild(c2);
}
function exportDir(){
  const s = MT.project.settings; if(s.export_dir) return s.export_dir;
  const d = fileDir(); return d ? d + (d.includes('\\') ? '\\exports' : '/exports') : '';
}
/* Check Before Export: it lists and marks, it never disables a button */
function ckList(box){
  const L = CK.lines;
  box.innerHTML = L.length ? `<p><b>${words(L.length, 'line')}</b>. A click goes to the place.</p><ul class="mt-list pick">${L.map((l, i) => `<li data-ck="${i}">${i + 1}. ${esc(l.text)}</li>`).join('')}</ul>` : '<p>Nothing found</p>';
  box.onclick = e => { const t = e.target.closest('li[data-ck]'); if(t) ckGo(+t.dataset.ck); };
}
function ckGo(i){
  const l = CK.lines[i]; if(!ckOn()) return say('The mesh changed: open Export again', true); if(!l.at) return say(l.text);
  CK.i = i; setTab('draw'); goTo(l.at); rings_(); say(l.text);
}
async function checkNow(box){
  box.textContent = 'Checking…'; const d = MT.doc, no = d.no, r = await api('check', {run_id:MT.run.id});
  if(!r){ box.textContent = 'Not checked.'; return; } if(MT.doc !== d || d.no !== no) return;
  Object.assign(CK, {doc:d, no, lines:r.lines, i:-1}); ckList(box); rings_();
}
function exportCard(title, id, note_, dir, name, types, route){
  const c = card(title); c.appendChild(E2('p', {text:note_}));
  const pb = TK.pathBox({kind:'file', id:id + 'Path', value:dir ? dir + (dir.includes('\\') ? '\\' : '/') + name : '', placeholder:'full path of the ' + types[0][1].slice(1) + ' file', types});
  c.appendChild(TK.field('File', pb));
  const go = E2('button', {type:'button', cls:'tk-b on', id:id + 'Go', text:'Export'}), out = E2('div', {cls:'tk-mini', id:id + 'Out'}), run = MT.run.id;
  go.onclick = async () => { const path = pb.input.value.trim(); if(!path) return say('Type or browse the file path first', true);
    go.disabled = true; const r = await api(route, {run_id:run, path}); go.disabled = false; if(r){ out.textContent = 'Written: ' + r.path; say('Exported ' + r.path); } };
  const row = E2('div', {cls:'tk-row'}); row.append(go); c.appendChild(row); c.appendChild(out); return c;
}
function exportPage(el){
  el.appendChild(E2('h2', {text:'Export'}));
  if(DRAWN.sync && DRAWN.sync.q.length){                 /* the last edits first: they may make another run */
    el.appendChild(E2('p', {text:'Saving the last edits…'}));
    return void flush().then(ok => { if(ok && MT.page === 'export'){ shown(); openPage('export'); } });
  }
  if(MT.doc && DRAWN.sync) shown();                     /* the run id of a drawn mesh is known only after its save */
  const c0 = card('Check Before Export'), box = E2('div', {id:'mtChecks'}); c0.appendChild(box); el.appendChild(c0);
  if(!MT.project || !MT.run || MT.run.status !== 'SUCCEEDED'){ const c = card('Excel Tables For ETABS'); c.appendChild(E2('p', {text:'Show a succeeded run first (Meshes Of This Floor).'})); el.appendChild(c); return; }
  const run = MT.run, f = MT.view.floor, dir = exportDir(), level = f.story_label.replace(/[^A-Za-z0-9]+/g, '_');
  el.appendChild(exportCard('Excel Tables For ETABS', 'mtExp', `Level ${f.story_label}, run #${run.id}, ${MT.doc.mesh ? MT.doc.mesh.F.size : 0} elements. Import into the Gravity model this level came from.`,
    dir, `mesh_${level}_run${run.id}.xlsx`, [['Excel workbook', '*.xlsx']], 'export'));
  el.appendChild(exportCard('ETABS Model File (csi-model/1)', 'mtMod', 'For the CSI bridge, which writes the mesh into a copy of the model. Not tried in ETABS yet.',
    dir, `${level}_run${run.id}.json`, [['Model file', '*.json']], 'export/model'));
  checkNow(box);
}
