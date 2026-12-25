/* panel.js - the side panel: the pass / fail line first, then folded sections. */
function section(key, title, body){ return `<details data-sec="${key}"${MT.open[key] ? ' open' : ''}><summary>${title}</summary><div class="body">${body}</div></details>`; }
function verdict(){
  const r = MT.run;
  if(!MT.view) return '';
  if(!r) return '<span>No mesh shown</span>';
  if(r.status !== 'SUCCEEDED') return `<span class="tk-ng">✗ Run #${r.id} ${esc(r.status)}</span>`;
  const bad = r.metrics.broken_rules || [];
  return bad.length ? `<span class="tk-ng">✗ Run #${r.id}: ${bad.length} rule(s) broken · ${r.metrics.element_count} elements</span>` : `<span class="tk-ok">✓ Run #${r.id}: every mesh rule passes · ${r.metrics.element_count} elements</span>`;
}
function reportBody(){
  const r = MT.run; if(!r) return '<p class="tk-mini">Run the mesh, or pick a run in History.</p>';
  if(r.status !== 'SUCCEEDED') return `<p class="tk-ng">${esc(r.status)}: ${esc(r.rejection_reason)}</p>`;
  const m = r.metrics, p = r.params, w = r.validation_warnings || [];
  const check = (ok, t) => `<li class="${ok ? 'pass' : 'fail'}">${ok ? '✓' : '✗'} ${esc(t)}</li>`;
  let h = '<ul class="mt-checks">' + check(m.columns_on_node === m.columns_total, `columns on a node: ${m.columns_on_node} of ${m.columns_total}`) +
    check(m.segments_fully_on_edges === m.segments_total, `walls/beams along mesh edges: ${m.segments_fully_on_edges} of ${m.segments_total}`) +
    check(m.bad_elements === 0, `folded elements: ${m.bad_elements}`) + check(Math.abs(m.area_error) <= 0.03, `mesh area vs slab: ${(m.area_error*100).toFixed(2)}%`) +
    check(m.min_angle_deg >= 12, `sharpest corner: ${Math.round(m.min_angle_deg)}°`) + '</ul>';
  if(m.broken_rules && m.broken_rules.length) h += `<b class="tk-ng">Rules Broken (${m.broken_rules.length})</b><ul class="mt-list">${m.broken_rules.map(t => `<li>${esc(t)}</li>`).join('')}</ul>`;
  const rows = [];
  if(m.column_bays > 0) rows.push(['Bays', `${m.split_bays} of ${m.column_bays} column bays are split`]);
  if(p.columns) rows.push(['Columns', p.columns.source === 'P3D' ? 'P3D model: ' + p.columns.source_filename : 'Gravity model']);
  if(p.openings) rows.push(['Openings', `${p.openings.uids.length} cut${p.openings.not_cut.length ? ', solid: ' + p.openings.not_cut.join(', ') : ''}`]);
  if(p.run_seconds != null) rows.push(['Time', clock(p.run_seconds)]);
  rows.push(['Settings', `h ${p.target_size} in · s ${p.snap_tol} in · wall ${p.wall_snap_tol} in`]);
  if(p.mapping) rows.push(['Copied', `from run #${p.mapping.source_run_id}: ${p.mapping.nodes_moved ?? 0} nodes moved, at most ${(+(p.mapping.max_node_move_in || 0)).toFixed(3)} in`]);
  rows.push(['Engine', r.engine_version + (r.auto_tuned ? ' · auto-tuned' : '')]);
  if(r.tuning) rows.push(['Search', `${r.tuning.trials.length} settings tried, ${r.tuning.passed_all_rules ? 'best one passes every rule' : 'none passed every rule - least-bad shown'}`]);
  h += `<table class="mt-tbl">${rows.map(([a, b]) => `<tr><th>${a}</th><td>${esc(b)}</td></tr>`).join('')}</table>`;
  h += `<div class="mt-btns"><button class="tk-b" data-act="export">Export ETABS Tables (.xlsx)</button></div><b>${w.length} Warning(s)</b>`;
  h += `<ul class="mt-list">${w.slice(0, 40).map(x => `<li><b>${esc(x.kind)} ${esc(x.uid)}</b> — ${esc(x.reason)}</li>`).join('')}${w.length > 40 ? `<li>… and ${w.length - 40} more</li>` : ''}</ul>`;
  return h;
}
function num(key, label, unit, dis){
  const v = MT.project.settings[key];
  return `<div class="mt-row"><span>${label}</span><input class="tk-in" type="number" data-set="${key}" id="mtS_${key}" value="${v}"${unit === 'in' ? ' data-num="len" data-unit="in"' : ''}${dis ? ' disabled' : ''}><span class="u">${unit}</span></div>`;
}
function check(key, label){ return `<div><label><input type="checkbox" data-set="${key}" id="mtS_${key}"${MT.project.settings[key] ? ' checked' : ''}> ${label}</label></div>`; }
function settingsBody(){
  const s = MT.project.settings, f = MT.view.floor, sections = [...new Set(f.shells.map(x => x.section).filter(Boolean))].sort();
  const cl = MT.view.column_list;
  return check('auto_tune', 'Pick The Density Automatically (search 15 settings)') +
    num('target_size', 'Target element size h', 'in', s.auto_tune) + num('snap_tol', 'Column snap tolerance s', 'in', s.auto_tune) + num('wall_snap_tol', 'Wall snap tolerance', 'in', s.auto_tune) +
    num('opening_growth', 'Opening growth', '%') + num('opening_snap', 'Opening snap to columns / walls', 'in') + num('edge_max_side', 'Longest side on the edge', 'in') + num('min_strip', 'Thin strip below', 'in') +
    check('mesh_core_slab', 'Mesh The Slab Inside Cores') +
    `<div class="mt-row"><span>Columns from</span><select class="tk-in" data-set="column_source" id="mtS_column_source"><option value="GRAVITY">Gravity model</option><option value="P3D"${cl && cl.has_story ? '' : ' disabled'}>P3D list</option></select><span></span></div>` +
    `<b>Slab Types Meshed</b><ul class="mt-list">${sections.map(n => `<li><label><input type="checkbox" data-slab="${esc(n)}"${slabsLeftOut(f).has(n) ? '' : ' checked'}> ${esc(n)}</label></li>`).join('') || '<li>none on this level</li>'}</ul>` +
    num('slab_edge_tol', 'Slab edge tolerance', 'in') +
    (MT.project.engine.edge_tol_param ? '' : '<p class="tk-mini tk-warn">This engine does not take the slab edge tolerance yet: the value is kept, not sent.</p>');
}
function columnsBody(){
  const v = MT.view, cl = v.column_list, src = source();
  let h = `<p>Used: <b>${src === 'P3D' ? 'P3D list' : 'Gravity model'}</b> · ${src === 'P3D' && cl && cl.columns ? cl.columns.length : v.floor.plan_columns.length} column(s)</p>`;
  if(cl){ h += `<p class="tk-mini">P3D export: ${esc(cl.source_filename)}${cl.has_story ? '' : ' · it has no columns on this level'}</p>`;
    if(cl.compare){ const c = cl.compare; h += `<p>Same ${c.same} · moved ${c.moved.length} · only in P3D ${c.added.length} · Gravity left out ${c.left_out.length}</p>
      <ul class="mt-list">${c.left_out.map(x => `<li>${esc(x.label || x.uid)}: ${esc(x.reason)}</li>`).join('')}</ul>`; }
    if(cl.rejected && cl.rejected.length) h += `<b>Not Usable In The P3D List (${cl.rejected.length})</b><ul class="mt-list">${cl.rejected.map(x => `<li>${esc(x.uid)}: ${esc(x.reason)}</li>`).join('')}</ul>`; }
  else h += '<p class="tk-mini">No P3D export loaded (Import).</p>';
  const cols = src === 'P3D' && cl && cl.columns ? cl.columns : v.floor.plan_columns;
  const sus = cols.filter(c => /driftrecorder|dummy/i.test(c.section || '') || /driftrecorder|dummy/i.test(c.label || ''));
  if(sus.length) h += `<b>Recorder / Dummy Columns (${sus.length}) — tick = remove (advised)</b><ul class="mt-list">${sus.map(c => { const k = `${src}:${c.label || c.uid}:${c.section || ''}`, a = MT.project.settings.column_choices[k];
    return `<li><label><input type="checkbox" data-sus="${esc(k)}"${a ? ' checked' : ''}> ${esc(c.label || c.uid)} · ${esc(c.section || '-')}${a === undefined ? ' <span class="tk-warn">not answered</span>' : ''}</label></li>`; }).join('')}</ul>`;
  return h;
}
const sizeText = o => { const xs = o.vertices.map(p => p[0]), ys = o.vertices.map(p => p[1]); return `${Math.round(Math.max(...xs) - Math.min(...xs))} x ${Math.round(Math.max(...ys) - Math.min(...ys))} in, ${o.area} sq in`; };
function openingsBody(){
  const ol = MT.view.opening_list;
  if(!ol) return '<p class="tk-mini">No ETABS text model loaded (Import, .$et or .e2k): no opening is cut out.</p>';
  if(!ol.has_story) return `<p class="tk-mini">${esc(ol.source_filename)} has no level with this name.</p>`;
  const hint = o => [o.on_slab < 1 ? Math.round(o.on_slab*100) + '% on the slab' : '', o.in_open_core ? 'in an open core' : '', o.columns_inside ? 'column inside: ' + o.columns_inside.join(', ') : ''].filter(Boolean).join(' · ');
  return `<div class="mt-btns"><button class="tk-b" data-act="opAll">All</button><button class="tk-b" data-act="opNone">None</button><button class="tk-b" data-act="opDef">Default</button></div>
    <p class="tk-mini">${MT.ticked.length} of ${ol.openings.length} ticked · from ${esc(ol.source_filename)}</p>
    <ul class="mt-list">${ol.openings.map(o => `<li><label><input type="checkbox" data-opt="${esc(o.uid)}"${MT.ticked.includes(o.uid) ? ' checked' : ''}> <b>${esc(o.uid)}</b> ${sizeText(o)} <span class="tk-mini">${esc(hint(o))}</span></label></li>`).join('')}</ul>
    ${ol.not_used.length ? `<b>Not Offered (${ol.not_used.length})</b><ul class="mt-list">${ol.not_used.map(x => `<li>${esc(x.uid)}: ${esc(x.reason)}</li>`).join('')}</ul>` : ''}`;
}
function linesBody(){
  const t = MT.lineTool, b = (axis, type, label) => `<button class="tk-b${t && t.axis === axis && t.type === type ? ' on' : ''}" data-line="${axis}:${type}">${label}</button>`;
  const inh = (MT.run && MT.run.line_edits) || [];
  return `<div class="mt-btns">${b('X', 'ADD', 'Add Vertical')}${b('Y', 'ADD', 'Add Horizontal')}${b('X', 'REMOVE', 'Remove Vertical')}${b('Y', 'REMOVE', 'Remove Horizontal')}</div>
    <p class="tk-mini">${t ? 'Click the plan to place the line. Esc = stop.' : 'Pick one, then click the plan. The next run uses the lines.'}</p>
    ${inh.length ? `<p class="tk-mini">Carried from the shown run: ${inh.length} edit(s).</p>` : ''}
    <ul class="mt-list">${MT.pending.map((e, k) => `<li>${e.edit_type} ${e.axis === 'X' ? 'x' : 'y'} = ${e.coordinate} in <button class="tk-b" data-unline="${k}">✕</button></li>`).join('')}</ul>`;
}
const stamp = t => { const d = new Date(t); return d.toLocaleDateString() + ' ' + d.toLocaleTimeString([], {hour:'2-digit', minute:'2-digit'}); };
function historyBody(){
  const runs = MT.view.runs;
  if(!runs.length) return '<p class="tk-mini">No run on this level yet.</p>';
  return `<table class="mt-tbl"><tr><th></th><th>Run</th><th>When</th><th>Elements</th><th></th></tr>${runs.map(r => `<tr data-run="${r.id}" class="${MT.run && MT.run.id === r.id ? 'on' : ''}">
    <td><input type="checkbox" data-cmp="${r.id}" title="Tick two runs to compare"${MT.compareIds.includes(r.id) ? ' checked' : ''}></td>
    <td>#${r.id}${r.kind === 'EDIT' ? ' edited' : r.params && r.params.mapping ? ' copied' : ''}</td><td>${stamp(r.created_at)}</td>
    <td>${r.status === 'SUCCEEDED' ? r.element_count : `<span class="tk-ng">${esc(r.status)}</span>`}</td><td><button class="tk-b" data-del="${r.id}" title="Delete this run">✕</button></td></tr>`).join('')}</table>`;
}
function compareBody(){
  const c = MT.compare;
  if(!c) return '<p class="tk-mini">Tick two runs in History.</p>';
  const rows = [['Elements', r => r.metrics && r.metrics.element_count], ['h / s (in)', r => r.params && `${r.params.target_size} / ${r.params.snap_tol}`],
    ['Columns on node', r => r.metrics && `${r.metrics.columns_on_node}/${r.metrics.columns_total}`], ['Walls on edges', r => r.metrics && `${r.metrics.segments_fully_on_edges}/${r.metrics.segments_total}`],
    ['Folded', r => r.metrics && r.metrics.bad_elements], ['Area error', r => r.metrics && `${(r.metrics.area_error*100).toFixed(2)}%`], ['Sharpest corner', r => r.metrics && `${Math.round(r.metrics.min_angle_deg)}°`],
    ['Line edits', r => ((r.params || {}).line_edits || []).length], ['Warnings', r => r.warning_count]];
  return `<table class="mt-tbl"><tr><th></th><th>#${c.a.id}</th><th>#${c.b.id}</th></tr>${rows.map(([n, f]) => `<tr><th>${n}</th><td>${esc(f(c.a) ?? '-')}</td><td>${esc(f(c.b) ?? '-')}</td></tr>`).join('')}</table>`;
}
function copyBody(){
  const src = MT.view.map_sources;
  if(!src.length) return '<p class="tk-mini">No other level has a successful run to copy from.</p>';
  const l = MT.layout;
  let text = '';
  if(l) text = l.same ? `<p class="tk-ok">Same layout as ${esc(l.source_story)} (largest difference ${(+l.max_shift_in || 0).toFixed(3)} in).</p>`
    : `<p class="tk-ng">Different layout from ${esc(l.source_story)}: the mesh cannot be copied.</p><ul class="mt-list">${(l.differences || []).slice(0, 30).map(d => `<li>${esc(typeof d === 'string' ? d : [d.kind, d.uid, d.reason].filter(Boolean).join(' '))}</li>`).join('')}</ul>`;
  return `<div class="mt-row"><span>Copy the mesh of</span><select class="tk-in" id="mtCopyFrom">${src.map(s => `<option value="${s.run_id}"${MT.copyFrom === s.run_id ? ' selected' : ''}>${esc(s.story_label)} · #${s.run_id} (${s.element_count})</option>`).join('')}</select><span></span></div>
    <div class="mt-btns"><button class="tk-b" data-act="layout">Check Layout</button><button class="tk-b" data-act="copy">Copy Mesh To This Level</button></div>${text}`;
}
function issuesBody(){
  const f = MT.view.floor, li = x => `<li><b>${esc(x.kind)} ${esc(x.uid)}</b> — ${esc(x.reason)}</li>`;
  return `${f.unshaped_openings ? `<p class="tk-warn">${f.unshaped_openings} opening(s) of the model have no shape in the export.</p>` : ''}
    <b>Not Meshed (${f.rejections.length})</b><ul class="mt-list">${f.rejections.slice(0, 200).map(li).join('')}</ul><b>Warnings (${f.validation_warnings.length})</b><ul class="mt-list">${f.validation_warnings.slice(0, 200).map(li).join('')}</ul>`;
}
function panel(){
  const side = $('mtSide');
  if(!MT.view){ side.innerHTML = ''; return; }
  const top = side.scrollTop, v = MT.view;
  const secs = [['report', 'Run Report', reportBody()], ['settings', 'Run Settings', settingsBody()], ['columns', 'Columns', columnsBody()],
    ['openings', `Openings (${MT.ticked.length} cut)`, openingsBody()], ['lines', `Line Edits (${lineEdits().length})`, linesBody()],
    ['history', `History (${v.runs.length})`, historyBody()], ['compare', 'Compare', compareBody()], ['copy', 'Copy Mesh From Another Level', copyBody()],
    ['issues', `Model Issues (${v.floor.rejections.length + v.floor.validation_warnings.length})`, issuesBody()]];
  const all = secs.every(([k]) => MT.open[k]);
  side.innerHTML = `<div id="mtHead"><div class="verdict">${verdict()}</div><button class="tk-b" data-act="expand">${all ? 'Fold All' : 'Expand All'}</button></div>` + secs.map(s => section(...s)).join('');
  const cs = $('mtS_column_source'); if(cs) cs.value = source();
  TK.NumBox && TK.NumBox.scan(side);
  side.scrollTop = top;
}
function initPanel(){
  const side = $('mtSide');
  side.addEventListener('toggle', e => { const k = e.target.dataset && e.target.dataset.sec; if(k) MT.open[k] = e.target.open; }, true);
  side.addEventListener('change', async e => {
    const t = e.target, d = t.dataset;
    if(t.type === 'checkbox') t.blur();          /* a ticked box must not swallow the next key */
    if(d.set){ const v = t.type === 'checkbox' ? t.checked : t.tagName === 'SELECT' ? t.value : t.value === '' ? null : +t.value;
      if(v === null) return panel();
      if(await setSetting({[d.set]:v})) say(''); plan(); panel(); }
    else if(d.slab !== undefined){ const key = isDummy(d.slab) ? 'mesh_dummy_sections' : 'exclude_slab_sections', list = new Set(MT.project.settings[key]);
      (isDummy(d.slab) ? t.checked : !t.checked) ? list.add(d.slab) : list.delete(d.slab); await setSetting({[key]:[...list]}); plan(); panel(); }
    else if(d.sus){ await setSetting({column_choices:{[d.sus]:t.checked}}); panel(); }
    else if(d.opt) toggleOpening(d.opt);
    else if(d.cmp){ const id = +d.cmp; MT.compareIds = t.checked ? [...MT.compareIds.slice(-1), id] : MT.compareIds.filter(x => x !== id); MT.compare = null;
      if(MT.compareIds.length === 2){ const r = await api('run/compare', {a:MT.compareIds[0], b:MT.compareIds[1]}); if(r){ MT.compare = r; MT.open.compare = true; } } panel(); }
    else if(t.id === 'mtCopyFrom'){ MT.copyFrom = +t.value; MT.layout = null; panel(); }
  });
  side.addEventListener('click', async e => {
    const t = e.target.closest('[data-act],[data-line],[data-unline],[data-del],tr[data-run]'); if(!t || e.target.matches('input,select')) return;
    const d = t.dataset;
    if(d.del !== undefined){ if(await TKFile.askYN(`Delete run #${d.del}?`)){ const id = +d.del; if(await api('run/delete', {run_id:id})){ const keep = MT.run && MT.run.id !== id ? MT.run.id : null; if(!keep) MT.run = null;
          MT.compare = null; MT.compareIds = MT.compareIds.filter(x => x !== id); await showFloor(MT.floorId, keep); say(`Run #${id} deleted.`); } } return; }
    if(d.run !== undefined) return showRun(+d.run);
    if(d.line){ const [axis, type] = d.line.split(':'), o = MT.lineTool; MT.lineTool = o && o.axis === axis && o.type === type ? null : {axis, type}; return panel(); }
    if(d.unline !== undefined){ MT.pending.splice(+d.unline, 1); plan(); return panel(); }
    const act = d.act;
    if(act === 'expand'){ const open = t.textContent === 'Expand All'; side.querySelectorAll('details').forEach(x => MT.open[x.dataset.sec] = open); return panel(); }
    if(act === 'export') return TK.chrome.openPage('export');
    const ol = MT.view.opening_list;
    if(act === 'opAll'){ MT.ticked = ol.openings.map(o => o.uid); plan(); return panel(); }
    if(act === 'opNone'){ MT.ticked = []; plan(); return panel(); }
    if(act === 'opDef'){ MT.ticked = defaultTicks(ol); plan(); return panel(); }
    if(act === 'layout' || act === 'copy'){ const from = +$('mtCopyFrom').value; MT.copyFrom = from;
      if(act === 'layout'){ const r = await api('copy/check', {floor_id:MT.floorId, source_run_id:from}); if(r){ MT.layout = r; panel(); } return; }
      await copyMesh(from); }
  });
}
async function copyMesh(from){
      say('Copying the mesh…'); const r = await api('copy/run', {floor_id:MT.floorId, source_run_id:from}, true);
      if(!r) return; if(r.suspects) return askSuspects(r.suspects, () => copyMesh(from), 'Copy With These Choices');
      if(r.error){ say(r.error, true); if(r.mapping){ MT.layout = Object.assign({same:false, source_story:'the source level'}, r.mapping); panel(); } return; }
      await showFloor(MT.floorId, r.run.id); say(`Mesh copied: run #${r.run.id}.`);
}
