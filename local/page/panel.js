/* panel.js - the Panel: the result line, then one section per subject. A section that is not used is one line. */
const SECTIONS = {auto:['settings', 'slab', 'openings', 'cols', 'vers', 'opt', 'leg'], draw:['cmd', 'un', 'leg']};
function section(key, title, right, body){
  const open = !!MT.open[key];
  return `<section class="sec" data-sec="${key}"><button type="button" class="sh${key === 'settings' ? ' main' : ' fold'}" data-fold="${key}"><i>${open ? '▾' : '▸'}</i><b>${title}</b><span>${right || ''}</span></button>${open ? `<div class="sb">${body()}</div>` : ''}</section>`;
}
const note = t => `<div class="nt">${t}</div>`;
function verdict(){
  const r = MT.run;
  if(!MT.view) return '<span>No model loaded</span>';
  if(!r) return `<span>${esc(MT.view.floor.story_label)}: not meshed yet</span>`;
  if(r.status !== 'SUCCEEDED') return `<span class="tk-ng">✗ Run #${r.id} ${esc(r.status)}</span>`;
  const n = MT.doc.mesh ? MT.doc.mesh.F.size : 0, m = r.metrics; if(r.peek) return `<span>${esc(r.peek)} · ${n} elements</span>`;
  if(MT.doc.drawn && (!m || DRAWN.at !== MT.doc.no)) return `<span>Mesh #${r.id}, edited by you · ${n} elements</span>`;
  const bad = m.broken_rules || [];
  return bad.length ? `<span class="tk-ng">✗ Run #${r.id}: ${bad.length} rule(s) broken · ${n} elements</span>` : `<span class="tk-ok">✓ Run #${r.id}: every mesh rule passes · ${n} elements</span>`;
}
function reportBody(){
  const r = MT.run; if(!r) return '';
  if(r.status !== 'SUCCEEDED') return `<p class="tk-ng">${esc(r.status)}: ${esc(r.rejection_reason)}</p>`;
  const m = r.metrics, p = r.params || {}, w = r.validation_warnings || [];
  const check = (ok, t) => `<li class="${ok ? 'pass' : 'fail'}">${ok ? '✓' : '✗'} ${esc(t)}</li>`;
  if(!m) return note('Edited by you, not measured yet.');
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
  const tol = p.slab_edge_tol != null ? p.slab_edge_tol : p.edge_tol;
  rows.push(['Settings', `h ${p.target_size} in · s ${p.snap_tol} in · wall ${p.wall_snap_tol} in` + (tol != null ? ` · edge tolerance ${tol} in` : '') + ` · lines stop on walls: ${p.wall_stops === false ? 'no' : 'yes'}`]);
  const lo = p.left_out || {};
  [['columns', 'Columns gone with left-out slab'], ['walls', 'Walls gone with left-out slab'], ['not_reached', 'Columns near left-out slab, not reached']]
    .forEach(([k, n]) => { if(lo[k] && lo[k].length) rows.push([n, lo[k].join(', ')]); });
  if(p.mapping) rows.push(['Copied', `from run #${p.mapping.source_run_id}: ${p.mapping.nodes_moved ?? 0} nodes moved, at most ${(+(p.mapping.max_node_move_in || 0)).toFixed(3)} in`]);
  rows.push(['Engine', r.engine_version + (r.auto_tuned ? ' · auto-tuned' : '')]);
  if(r.tuning) rows.push(['Search', `${r.tuning.trials.length} settings tried, ${r.tuning.passed_all_rules ? 'best one passes every rule' : 'none passed every rule - least-bad shown'}`]);
  h += `<table class="mt-tbl">${rows.map(([a, b]) => `<tr><th>${a}</th><td>${esc(b)}</td></tr>`).join('')}</table>`;
  h += `<div class="mt-btns"><button type="button" class="tk-b" data-act="export">Export ETABS Tables (.xlsx)</button></div><b>${w.length} Warning(s)</b>`;
  h += `<ul class="mt-list">${w.map(x => `<li><b>${esc(x.kind)} ${esc(x.uid)}</b> — ${esc(x.reason)}</li>`).join('')}</ul>`;
  return h;
}
const STEP = {target_size:25, snap_tol:10, wall_snap_tol:5, opening_growth:1, opening_snap:5, edge_max_side:25, min_strip:10, slab_edge_tol:1};
function num(key, label, unit, dis){
  const v = MT.project.settings[key], d = dis ? ' disabled' : '';
  return `<div class="rw"><label for="mtS_${key}">${label}</label><input type="text" data-set="${key}" id="mtS_${key}" value="${v}"${unit === 'in' ? ' data-num="len" data-unit="in"' : ''}${d}><button type="button" data-step="${key}" data-by="-1"${d}>−</button><button type="button" data-step="${key}" data-by="1"${d}>+</button><span class="u">${unit}</span></div>`;
}
function tick(key, label){ return `<div class="rw tk"><label><input type="checkbox" data-set="${key}" id="mtS_${key}"${MT.project.settings[key] ? ' checked' : ''}> ${label}</label></div>`; }
const running = () => !!(MT.job && MT.job.state === 'RUNNING');
function settingsBody(){
  if(!MT.view) return note('Load a model first: File, Import.');
  const s = MT.project.settings, t = MT.lineTool, inh = (MT.run && MT.run.line_edits) || [];
  const b = (axis, type, label) => `<button type="button" class="tk-b${t && t.axis === axis && t.type === type ? ' on' : ''}" data-line="${axis}:${type}">${label}</button>`;
  return tick('auto_tune', 'Pick the density by itself') +
    num('target_size', 'Target element size h', 'in', s.auto_tune) + num('snap_tol', 'Column snap tolerance s', 'in', s.auto_tune) + num('wall_snap_tol', 'Wall snap tolerance', 'in', s.auto_tune) +
    num('opening_growth', 'Opening growth', '%') + num('opening_snap', 'Opening snap to walls', 'in') + num('edge_max_side', 'Longest side on the edge', 'in') + num('min_strip', 'Thin strip below', 'in') +
    num('slab_edge_tol', 'Slab edge tolerance', 'in') +
    tick('mesh_core_slab', 'Mesh the slab inside cores') + tick('wall_stops', 'Lines may stop at a wall') +
    (MT.project.engine.edge_tol_param ? '' : note('This engine does not take the slab edge tolerance yet: the value is kept, not sent.')) +
    `<h4>Line Edits (${lineEdits().length})</h4><div class="mt-btns">${b('X', 'ADD', 'Add Vertical')}${b('Y', 'ADD', 'Add Horizontal')}${b('X', 'REMOVE', 'Remove Vertical')}${b('Y', 'REMOVE', 'Remove Horizontal')}</div>` +
    note(t ? 'Click the plan to place the line. Esc = stop.' : 'The next run uses the lines.') + (inh.length ? note(`Carried from the shown run: ${inh.length} edit(s).`) : '') +
    (MT.pending.length ? `<ul class="mt-list">${MT.pending.map((e, k) => `<li>${e.edit_type} ${e.axis === 'X' ? 'x' : 'y'} = ${e.coordinate} in <button type="button" class="tk-b" data-unline="${k}">✕</button></li>`).join('')}</ul>` : '') +
    (running() ? `<button type="button" class="wide pri" id="mtCancel" data-act="cancel"><span id="mtProg">Meshing · Stop</span></button>`
      : `<button type="button" class="wide pri" data-act="run">Run Mesh</button>`) +
    `<button type="button" class="wide${(MT.doc && MT.doc.autoAt() >= 0) ? '' : ' dim'}" data-act="undomesh">Undo Auto Mesh</button>`;
}
const slabTypes = () => MT.view ? [...new Set(MT.view.floor.shells.map(x => x.section).filter(Boolean))].sort() : [];
const sqft = s => { const r = shellRing(s); return r.length > 2 ? Math.abs(MeshDoc.G.area(r)) / 144 : 0; };
const sf = v => Math.round(v).toLocaleString('en-US') + ' sq ft';
/* a tick = meshed: the slab type (a setting), and each part of a type that has several (left out = deleted on this floor, undoable) */
function slabBody(){
  if(!MT.view) return note('No slab yet.');
  const off = slabsLeftOut(MT.view.floor), gone = MT.doc.floor.out.slab;
  return slabTypes().map(n => { const parts = MT.view.floor.shells.filter(s => s.section === n && shellRing(s).length > 2), on = !off.has(n);
    return `<div class="rw tk"><label><input type="checkbox" data-slab="${esc(n)}"${on ? ' checked' : ''}> ${esc(n)} <span class="nt">${sf(parts.reduce((t, s) => t + sqft(s), 0))}</span></label></div>` +
      (parts.length > 1 ? parts.map(s => `<div class="rw tk part" data-part="${esc(s.uid)}"><label><input type="checkbox" data-part-tick="${esc(s.uid)}"${on && !gone.has(String(s.uid)) ? ' checked' : ''}${on ? '' : ' disabled'}> ${esc(s.label || s.uid)} <span class="nt">${sf(sqft(s))}</span></label></div>`).join('') : ''); }).join('') || note('No slab type on this floor.');
}
function partTick(uid, on){
  edit(d => on ? d.commit('Slab part back', () => { d.setOut(Object.assign({}, d.out, {slab:d.out.slab.filter(u => u !== uid)})); return ''; })
    : d.deleteOut('slab', [uid], 'Slab part left out'));
}
/* the row under the pointer outlines its part on the plan */
let parted = false;
function partHover(e){
  const row = e && e.target.closest('[data-part]'), s = row && MT.view.floor.shells.find(x => String(x.uid) === row.dataset.part);
  if(s){ parted = true; over(DR.poly(shellRing(s), 'ho')); } else if(parted){ parted = false; rest(e); }
}
function columnsBody(){
  const v = MT.view; if(!v) return note('No columns yet.');
  const cl = v.column_list, src = source();
  const used = (src === 'P3D' && cl && cl.columns ? cl.columns : v.floor.plan_columns), unused = used.filter(onLeftOut(v.floor, {sections:slabsLeftOut(v.floor), uids:MT.doc.floor.out.slab, tol:MT.project.settings.slab_edge_tol})).length;
  let h = `<div class="rw"><label for="mtS_column_source">Columns from</label><select class="col2" data-set="column_source" id="mtS_column_source"><option value="GRAVITY"${src === 'GRAVITY' ? ' selected' : ''}>Gravity model</option><option value="P3D"${src === 'P3D' ? ' selected' : ''}${cl && cl.has_story ? '' : ' disabled'}>P3D list</option></select></div>` +
    note(`Used: <b>${src === 'P3D' ? 'P3D list' : 'Gravity model'}</b> · ${used.length - unused} column(s)${unused ? `, ${unused} more only on left-out slab` : ''}`);
  if(cl){ h += note(`P3D export: ${esc(cl.source_filename)}${cl.has_story ? '' : ' · it has no columns on this level'}`);
    if(cl.compare){ const c = cl.compare; h += note(`Same ${c.same} · moved ${c.moved.length} · only in P3D ${c.added.length} · Gravity left out ${c.left_out.length}`) + `<ul class="mt-list">${c.left_out.map(x => `<li>${esc(x.label || x.uid)}: ${esc(x.reason)}</li>`).join('')}</ul>`; }
    if(cl.rejected && cl.rejected.length) h += `<h4>Not Usable In The P3D List (${cl.rejected.length})</h4><ul class="mt-list">${cl.rejected.map(x => `<li>${esc(x.uid)}: ${esc(x.reason)}</li>`).join('')}</ul>`; }
  else h += note('No P3D export loaded (File, Import).');
  const cols = src === 'P3D' && cl && cl.columns ? cl.columns : v.floor.plan_columns;
  const lone = onLeftOut(v.floor, {sections:slabsLeftOut(v.floor), uids:MT.doc.floor.out.slab, tol:MT.project.settings.slab_edge_tol});
  const sus = cols.filter(c => (/driftrecorder|dummy/i.test(c.section || '') || /driftrecorder|dummy/i.test(c.label || '')) && !lone(c));
  if(sus.length) h += `<h4>Recorder / Dummy Columns (${sus.length}): tick = remove (advised)</h4><ul class="mt-list">${sus.map(c => { const k = `${src}:${c.label || c.uid}:${c.section || ''}`, a = MT.project.settings.column_choices[k];
    return `<li><label><input type="checkbox" data-sus="${esc(k)}"${a ? ' checked' : ''}> ${esc(c.label || c.uid)} · ${esc(c.section || '-')}${a === undefined ? ' <span class="tk-warn">not answered</span>' : ''}</label></li>`; }).join('')}</ul>`;
  return h + issuesBody();
}
const sizeText = o => { const xs = o.vertices.map(p => p[0]), ys = o.vertices.map(p => p[1]); return `${Math.round(Math.max(...xs) - Math.min(...xs))} x ${Math.round(Math.max(...ys) - Math.min(...ys))} in, ${o.area} sq in`; };
function openingsBody(){
  const ol = MT.view && MT.view.opening_list;
  if(!ol) return note('No ETABS text model loaded (File, Import, .$et or .e2k): no opening is cut out.');
  if(!ol.has_story) return note(`${esc(ol.source_filename)} has no level with this name.`);
  const hint = o => [o.on_slab < 1 ? Math.round(o.on_slab*100) + '% on the slab' : '', o.in_open_core ? 'in an open core' : '', o.columns_inside ? 'column inside: ' + o.columns_inside.join(', ') : ''].filter(Boolean).join(' · ');
  return `<div class="mt-btns"><button type="button" class="tk-b" data-act="opAll">All</button><button type="button" class="tk-b" data-act="opNone">None</button><button type="button" class="tk-b" data-act="opDef">Default</button></div>` +
    note(`${MT.ticked.length} of ${ol.openings.length} ticked · from ${esc(ol.source_filename)}`) +
    `<ul class="mt-list">${ol.openings.map(o => `<li><label><input type="checkbox" data-opt="${esc(o.uid)}"${MT.ticked.includes(o.uid) ? ' checked' : ''}> <span><b>${esc(o.uid)}</b> ${sizeText(o)} <span class="nt">${esc(hint(o))}</span></span></label></li>`).join('')}</ul>` +
    (ol.not_used.length ? `<h4>Not Offered (${ol.not_used.length})</h4><ul class="mt-list">${ol.not_used.map(x => `<li>${esc(x.uid)}: ${esc(x.reason)}</li>`).join('')}</ul>` : '');
}
const stamp = t => { const d = new Date(t); return d.toLocaleDateString() + ' ' + d.toLocaleTimeString([], {hour:'2-digit', minute:'2-digit'}); };
function historyBody(){
  const runs = MT.view.runs;
  if(!runs.length) return note('No run on this level yet.');
  return `<table class="mt-tbl"><tr><th></th><th>Run</th><th>When</th><th>Elem.</th><th></th></tr>${runs.map(r => `<tr data-run="${r.id}" class="${MT.run && MT.run.id === r.id ? 'on' : ''}">
    <td><input type="checkbox" data-cmp="${r.id}" title="Tick two runs to compare"${MT.compareIds.includes(r.id) ? ' checked' : ''}></td>
    <td>#${r.id}${r.kind === 'EDIT' ? ' edited' : r.params && r.params.mapping ? ' copied' : ''}</td><td>${stamp(r.created_at)}</td>
    <td>${r.status === 'SUCCEEDED' ? r.element_count : `<span class="tk-ng">${esc(r.status)}</span>`}</td><td><button type="button" class="tk-b" data-del="${r.id}" title="Delete this run">✕</button></td></tr>`).join('')}</table>`;
}
function compareBody(){
  const c = MT.compare;
  if(!c) return note('Tick two runs to compare them.');
  const rows = [['Elements', r => r.metrics && r.metrics.element_count], ['h / s (in)', r => r.params && `${r.params.target_size} / ${r.params.snap_tol}`],
    ['Columns on node', r => r.metrics && `${r.metrics.columns_on_node}/${r.metrics.columns_total}`], ['Walls on edges', r => r.metrics && `${r.metrics.segments_fully_on_edges}/${r.metrics.segments_total}`],
    ['Folded', r => r.metrics && r.metrics.bad_elements], ['Area error', r => r.metrics && `${(r.metrics.area_error*100).toFixed(2)}%`], ['Sharpest corner', r => r.metrics && `${Math.round(r.metrics.min_angle_deg)}°`],
    ['Line edits', r => ((r.params || {}).line_edits || []).length], ['Warnings', r => r.warning_count]];
  return `<table class="mt-tbl"><tr><th></th><th>#${c.a.id}</th><th>#${c.b.id}</th></tr>${rows.map(([n, f]) => `<tr><th>${n}</th><td>${esc(f(c.a) ?? '-')}</td><td>${esc(f(c.b) ?? '-')}</td></tr>`).join('')}</table>`;
}
function copyBody(){
  const src = MT.view.map_sources;
  if(!src.length) return note('No other level has a successful run to copy from.');
  const l = MT.layout;
  let text = '';
  if(l) text = l.same ? `<p class="tk-ok">Same layout as ${esc(l.source_story)} (largest difference ${(+l.max_shift_in || 0).toFixed(3)} in).</p>`
    : `<p class="tk-ng">Different layout from ${esc(l.source_story)}: the mesh cannot be copied.</p><ul class="mt-list">${(l.differences || []).slice(0, 30).map(d => `<li>${esc(typeof d === 'string' ? d : [d.kind, d.uid, d.reason].filter(Boolean).join(' '))}</li>`).join('')}</ul>`;
  return `<div class="rw"><label for="mtCopyFrom">Copy the mesh of</label><select class="col2" id="mtCopyFrom">${src.map(s => `<option value="${s.run_id}"${MT.copyFrom === s.run_id ? ' selected' : ''}>${esc(s.story_label)} · #${s.run_id} (${s.element_count})</option>`).join('')}</select></div>` +
    `<button type="button" class="wide" data-act="layout">Check Layout</button><button type="button" class="wide" data-act="copy">Copy Mesh To This Level</button>${text}`;
}
function meshesBody(){
  if(!MT.view) return note('No floor yet.');
  return reportBody() + `<h4>Runs</h4>` + historyBody() + `<div data-sec="compare"><h4>Compare</h4>${compareBody()}</div><div data-sec="copy"><h4>Copy Mesh From Another Level</h4>${copyBody()}</div>`;
}
function issuesBody(){
  const f = MT.view.floor, li = x => `<li><b>${esc(x.kind)} ${esc(x.uid)}</b> — ${esc(x.reason)}</li>`;
  if(!f.rejections.length && !f.validation_warnings.length && !f.unshaped_openings) return '';
  return (f.unshaped_openings ? note(`<span class="tk-warn">${f.unshaped_openings} opening(s) of the model have no shape in the export.</span>`) : '') +
    `<h4>Not Meshed (${f.rejections.length})</h4><ul class="mt-list">${f.rejections.slice(0, 200).map(li).join('')}</ul><h4>Model Warnings (${f.validation_warnings.length})</h4><ul class="mt-list">${f.validation_warnings.slice(0, 200).map(li).join('')}</ul>`;
}
/* a swatch is 120 x 64 model inches on 30 x 16 px: its hatch looks as on the plan at Fit */
const swatch = (inner, text) => `<div class="lg"><svg class="sw" viewBox="0 0 120 64" width="30" height="16">${inner}</svg><span title="${esc(text)}">${esc(text)}</span></div>`;
const box = (fill, more = '') => `<rect x="2" y="2" width="116" height="60" fill="${fill}" stroke="#33435c" stroke-width="4" ${more}/>`;
/* what the colours, hatches and marks of this floor mean */
function legendBody(){
  if(!MT.view) return note('No floor yet.');
  const off = slabsLeftOut(MT.view.floor), parts = [...MT.parts.values()].filter(p => !(isDummy(p.section) && off.has(p.section)));
  const thick = [...new Set(parts.map(p => p.thick))].filter(t => t != null).sort((a, b) => a - b), here = new Set(parts.map(p => p.name));
  return thick.map(t => swatch(box(thickColour(t)), t + ' in')).join('') +
    MT.loads.sets.filter(n => here.has(n)).map(n => swatch(box('#fff') + (hatchOf(n) < 0 ? '' : box(`url(#mtHatch${hatchOf(n)})`)), n)).join('') +
    swatch('<circle cx="60" cy="32" r="22" fill="none" stroke="#e08a00" stroke-width="9"/>', 'Unfinished place') +
    swatch(box('rgba(224,48,48,.35)', 'style="stroke:#e03030"'), 'Folded element') +
    swatch('<rect x="36" y="8" width="48" height="48" fill="#fff" stroke="#9aa3ae" stroke-width="7" stroke-dasharray="14 9"/>', 'Not used') +
    swatch(box('#fff', 'style="stroke:#7a90a8;stroke-dasharray:16 12"'), 'Left out');
}
/* the running command: title, options, and its Enter button, always at the same place */
function cmdSection(){
  const c = CMD.cur, open = !!MT.open.cmd;
  return `<section class="sec" data-sec="cmd"><button type="button" class="sh run fold" data-fold="cmd"><i>${open ? '▾' : '▸'}</i><b>${c ? esc(c.label) : 'No Command'}</b><span>${c ? esc(c.key) : '-'}</span></button>` +
    (open ? '<div class="cmdbox"><div class="opts" id="mtOpts"></div><button type="button" class="wide pri" id="mtApply" data-act="enter"></button></div>' : '') + '</section>';
}
function fillCmd(){
  const host = $('mtOpts'); if(!host) return;
  const c = CMD.cur;
  host.innerHTML = '';
  if(c && c.panel) c.panel(host);
  if(!c) host.innerHTML = note('Press a command key or a button above.');
  enterButton();
}
/* what Enter does now; the options above it are not touched, so nothing jumps while nodes are picked */
function enterButton(){
  const go = $('mtApply'), c = CMD.cur; if(!go) return;
  const t = c && c.enterText ? c.enterText() : null;
  go.innerHTML = t ? esc(t) + '<kbd>Enter</kbd>' : 'Enter'; go.classList.toggle('dim', !t); go.classList.toggle('pri', !!t);
}
function panel(){
  const side = $('mtSide'), ids = SECTIONS[MT.tab];
  side.hidden = !MT.panel; panelBar();
  if(!MT.project){ side.innerHTML = ''; return; }
  const top = side.scrollTop, all = ids.every(k => MT.open[k]);
  let h = `<div id="mtHead"><button type="button" data-act="expand">${all ? 'Collapse All' : 'Expand All'}</button><div class="verdict">${verdict()}</div></div>`;
  if(MT.tab === 'auto'){
    if(CMD.cur) h += cmdSection();
    const s = MT.project.settings, v = MT.view, off = v ? slabsLeftOut(v.floor) : new Set(), types = slabTypes();
    h += section('settings', 'Mesh Settings', v ? `tolerance ${s.slab_edge_tol} in` : '', settingsBody) +
      section('slab', 'Slab Types', v ? `${types.filter(n => !off.has(n)).length} of ${types.length} meshed` : '', slabBody) +
      section('openings', 'Openings', v ? `${MT.ticked.length + holesOn()} cut` : '', () => openingsBody() + holesBody()) +
      section('cols', 'Columns And Walls', v ? `${v.floor.plan_columns.length - v.floor.plan_columns.filter(onLeftOut(v.floor, {sections:off, uids:MT.doc.floor.out.slab, tol:s.slab_edge_tol})).length} columns` : '', () => goneBody() + columnsBody()) +
      section('vers', 'Meshes Of This Floor', v ? (v.runs.length ? `${v.runs.length} run(s)` : 'none') : '', meshesBody) +
      section('opt', 'Optimize', optHead(), optBody) + section('leg', 'Legend', '', legendBody);
  } else {
    h += cmdSection() + section('un', 'Unfinished Places', unList().length || 'none', unBody) +
      section('leg', 'Legend', '', legendBody);
  }
  side.innerHTML = h;
  if(MT.tab === 'draw' || CMD.cur) fillCmd();
  side.scrollTop = top;
}
function panelBar(){ $('mtPanelBar').innerHTML = `<i>${MT.panel ? '▸' : '◂'}</i><kbd>P</kbd><span>Panel</span>`; }
function togglePanel(){ MT.panel = !MT.panel; panel(); }
async function setNumber(key, v){
  if(await setSetting({[key]:v})) say(`Setting saved.`, false, 'set'); render();
}
function initPanel(){
  const side = $('mtSide');
  $('mtPanelBar').addEventListener('click', e => { e.currentTarget.blur(); togglePanel(); });
  side.addEventListener('change', async e => {
    const t = e.target, d = t.dataset;
    if(t.type === 'checkbox') t.blur();          /* a ticked box must not swallow the next key */
    if(d.set){ let v;
      if(t.type === 'checkbox') v = t.checked; else if(t.tagName === 'SELECT'){ v = t.value; t.blur(); }
      else { try{ v = TK.NumBox.parse(t.value.trim(), t); }catch(err){ say(`"${t.value}" is not a number: the value is kept.`, true); return panel(); } }
      await setNumber(d.set, v); }
    else if(d.slab !== undefined){ const key = isDummy(d.slab) ? 'mesh_dummy_sections' : 'exclude_slab_sections', list = new Set(MT.project.settings[key]);
      (isDummy(d.slab) ? t.checked : !t.checked) ? list.add(d.slab) : list.delete(d.slab); await setSetting({[key]:[...list]}); render(); }
    else if(d.partTick !== undefined) partTick(d.partTick, t.checked);
    else if(d.sus){ await setSetting({column_choices:{[d.sus]:t.checked}}); render(); }
    else if(d.opt) toggleOpening(d.opt);
    else if(d.hole) edit(x => x.holeOn(d.hole, t.checked));
    else if(d.try){ const [k, v] = d.try.split(':'); t.checked ? OPT.pick[k].add(+v) : OPT.pick[k].delete(+v); }
    else if(d.cmp){ const id = +d.cmp; MT.compareIds = t.checked ? [...MT.compareIds.slice(-1), id] : MT.compareIds.filter(x => x !== id); MT.compare = null;
      if(MT.compareIds.length === 2){ const r = await api('run/compare', {a:MT.compareIds[0], b:MT.compareIds[1]}); if(r) MT.compare = r; } panel(); }
    else if(t.id === 'mtCopyFrom'){ t.blur(); MT.copyFrom = +t.value; MT.layout = null; panel(); }
  });
  side.addEventListener('mouseover', e => { if(MT.view && !MT.page) partHover(e); });
  side.addEventListener('mouseleave', e => { if(MT.view && !MT.page && parted){ parted = false; rest(e); } });
  side.addEventListener('keydown', e => { if(e.key === 'Enter' && e.target.matches('input[type=text]')){ e.stopPropagation(); e.target.blur(); } });
  side.addEventListener('click', async e => {
    if(e.target.matches('input,select,label')) return;
    const b = e.target.closest('button'); if(b) b.blur();
    const t = e.target.closest('[data-fold],[data-act],[data-step],[data-line],[data-unline],[data-del],tr[data-run],tr[data-tryrow],li[data-un]'); if(!t) return;
    const d = t.dataset;
    if(d.fold){ MT.open[d.fold] = !MT.open[d.fold]; return panel(); }
    if(d.step){ const i = $('mtS_' + d.step); return setNumber(d.step, +(((+i.value || 0) + STEP[d.step]*(+d.by)).toFixed(4))); }
    if(d.del !== undefined) return deleteRun(+d.del);
    if(d.run !== undefined) return showRun(+d.run);
    if(d.un !== undefined) return goUn(+d.un);
    if(d.tryrow !== undefined) return tryShow(+d.tryrow);
    if(d.line){ const [axis, type] = d.line.split(':'), o = MT.lineTool; CMD.leave(); MT.lineTool = o && o.axis === axis && o.type === type ? null : {axis, type}; return panel(); }
    if(d.unline !== undefined){ MT.pending.splice(+d.unline, 1); plan(); return panel(); }
    const act = d.act;
    if(act === 'expand'){ const ids = SECTIONS[MT.tab], open = !ids.every(k => MT.open[k]); ids.forEach(k => MT.open[k] = open); return panel(); }
    if(act === 'enter') return pressEnter();
    if(act === 'run') return runMesh();
    if(act === 'tryStart') return tryStart();
    if(act === 'tryUse') return tryUse();
    if(act === 'tryStop') return api('tries/stop', {id:OPT.job.id});
    if(act === 'cancel') return cancelRun();
    if(act === 'undomesh') return undoAutoMesh();
    if(act === 'export') return openPage('export');
    const ol = MT.view.opening_list;
    if(act === 'opAll'){ MT.ticked = ol.openings.map(o => o.uid); plan(); return panel(); }
    if(act === 'opNone'){ MT.ticked = []; plan(); return panel(); }
    if(act === 'opDef'){ MT.ticked = defaultTicks(ol); plan(); return panel(); }
    if(act === 'layout' || act === 'copy'){ const from = +$('mtCopyFrom').value; MT.copyFrom = from;
      if(act === 'layout'){ const r = await api('copy/check', {floor_id:MT.floorId, source_run_id:from}); if(r){ MT.layout = r; panel(); } return; }
      await copyMesh(from); }
  });
}
