/* optimize.js - the Optimize section of the Panel: the auto mesh tried with other settings, one after another, behind the page.
   A click on a try shows its mesh (peek); nothing changes until Use. Any command, or another mesh, ends the peek. */
const OPT = {pick:{slab_edge_tol:new Set([12, 60]), opening_snap:new Set()}, job:null, back:null, i:null};
const OPTS = {slab_edge_tol:['Edge tolerance', [12, 24, 60]], opening_snap:['Opening edges out to a column or wall', [0, 60]]};
const trying = () => !!(OPT.job && OPT.job.state === 'RUNNING');
function optHead(){ const j = OPT.job; return j && trying() ? `${words(j.left, 'try').replace('trys', 'tries')} left` : j ? j.story_label : 'tries several settings'; }
function optBody(){
  const j = OPT.job, s = MT.project.settings; if(!MT.view) return note('Load a model first: File, Import.'); if(!MT.doc.mesh && !OPT.back && !j) return note('Run Mesh first.');
  const rows = Object.entries(OPTS).map(([k, [t, L]]) => `<h4>${t}</h4><div class="rw tk opt">${L.map(v => `<label><input type="checkbox" data-try="${k}:${v}"${OPT.pick[k].has(v) || v === s[k] ? ' checked' : ''}${v === s[k] || trying() ? ' disabled' : ''}> ${v} in</label>`).join('')}</div>`).join('');
  return rows + note('Each try is a new auto mesh. Your drawn edits are not in these tries.') +
    (j ? tryTable(j) : '') + (trying() ? `<button type="button" class="wide" data-act="tryStop">Stop, ${j.left} left · ${clock(j.elapsed_s)}</button>` : `<button type="button" class="wide pri" data-act="tryStart">Try These</button>`);
}
function tryTable(j){
  const c = [['elements', 'Elem.'], ['split_bays', 'Split bays'], ['bad_corners', 'Bad corn.'], ['thin_strips', 'Thin'], ['not_meshed', 'No mesh sq ft']];
  return `<h4>${esc(j.story_label)}</h4><table class="mt-tbl tries"><tr><th>Edge</th><th>Open.</th>${c.map(x => `<th>${x[1]}</th>`).join('')}</tr>` + j.tries.map((t, i) => { const r = j.rows[i];
    return `<tr${r && r.ok ? ` data-tryrow="${i}"` : ''} class="${OPT.i === i ? 'on' : ''}${j.best === i && !trying() ? ' best' : ''}"><td>${t.slab_edge_tol}</td><td>${t.opening_snap}</td>` + (!r ? `<td colspan="5">${trying() && j.at === i ? 'working' : trying() ? 'waits' : 'not tried'}</td>` : !r.ok ? `<td colspan="5" class="tk-ng">${esc(r.why)}</td>` : c.map(x => `<td>${r[x[0]].toLocaleString('en-US')}</td>`).join('')) + '</tr>'; }).join('') + '</table>' +
    (j.best != null && !trying() ? note(`Recommended: edge ${j.tries[j.best].slab_edge_tol} in, openings ${j.tries[j.best].opening_snap} in. ${esc(j.why)}`) : '') + (j.error ? note(`<span class="tk-ng">${esc(j.error)}</span>`) : '') +
    (OPT.i != null ? `<button type="button" class="wide pri" data-act="tryUse">Use This Mesh</button>` : '');
}
async function tryStart(){
  if(busy() || !await flush()) return; const s = MT.project.settings, change = {}; Object.keys(OPTS).forEach(k => { const L = [...new Set([...OPT.pick[k], s[k]])]; if(L.length > 1) change[k] = L; });
  endPeek(); OPT.i = null; const r = await api('tries/start', {floor_id:MT.floorId, change, request:inputs()}, true); if(!r) return; if(r.suspects) return askSuspects(r.suspects, tryStart); if(r.error) return say(r.error, true); OPT.job = r; say(`Optimize ${r.story_label}: ${r.tries.length} tries, one after another. You can go on working.`); render(); tryWatch(r.id);
}
async function tryWatch(id){
  const r = await TK.api('/api/tries/view', {id, project:MT.project && MT.project.folder}); if(!OPT.job || OPT.job.id !== id) return; if(!r || r.error){ say((r && r.error) || 'the server does not answer', true); OPT.job = null; return panel(); }
  const was = OPT.job.left; OPT.job = r; if(r.state === 'RUNNING'){ if(r.left !== was) say(`Optimize ${r.story_label}: ${words(r.left, 'try').replace('trys', 'tries')} left`, false, 'tries'); if(MT.tab === 'auto' && MT.open.opt) optDraw(); else if(r.left !== was) panel(); return setTimeout(() => tryWatch(id), 1000); }
  say(r.state === 'DONE' && r.best != null ? `Optimize ${r.story_label}: ${r.best === 0 ? 'the settings now are the best' : 'recommended, edge ' + r.tries[r.best].slab_edge_tol + ' in, openings ' + r.tries[r.best].opening_snap + ' in'}. ${r.why}` : r.state === 'CANCELLED' ? 'Optimize stopped; the finished tries stay in the table' : r.error || 'Optimize: no try gave a mesh', r.state === 'FAILED'); render();
}
/* only this section, so a box in another one keeps what is being typed */
function optDraw(){ const b = document.querySelector('[data-sec=opt] .sb'); if(b) b.innerHTML = optBody(); const h = document.querySelector('[data-sec=opt] .sh span'); if(h) h.textContent = optHead(); }
async function tryShow(i){
  const j = OPT.job; if(!j) return; if(OPT.i === i){ endPeek(); return render(); } if(j.floor_id !== MT.floorId){ await showFloor(j.floor_id); if(MT.floorId !== j.floor_id) return; }
  const r = await api('tries/show', {id:j.id, i}); if(!r || OPT.job !== j && OPT.job.id !== j.id) return; const cols = columnsShown(); CMD.leave(); const d = OPT.back ? OPT.back.doc : MT.doc; if(!OPT.back) OPT.back = {doc:d, run:MT.run};
  const run = r.run, t = new MeshDoc.Doc(d.floor, {ver:'try', out:d.out}); t.keep('try', MeshDoc.Mesh.ofRun(t.floor, run)); t.left = d.left; MT.doc = t; MT.run = Object.assign(metaOf(run), {id:null, plan_columns:cols, peek:`Try ${i + 1}, edge ${j.tries[i].slab_edge_tol} in, not taken yet`}); OPT.i = i;
  render(); say(`Try ${i + 1} on the plan. Use takes it, a second click goes back.`);
}
function endPeek(){ if(!OPT.back) return; MT.doc = OPT.back.doc; MT.run = OPT.back.run; OPT.back = null; OPT.i = null; }
async function tryUse(){ const j = OPT.job, i = OPT.i; if(!j || i == null) return; endPeek(); const r = await api('tries/use', {id:j.id, i}); if(!r) return render(); await refreshRuns(); await showMesh('Optimize', r.run_id, true); say(`Mesh #${r.run_id} from Optimize. Ctrl+Z brings the one before back.`); }
/* anything that works on the user's own mesh puts it back first */
function unpeek(){ if(!OPT.back) return; endPeek(); render(); if(MT.doc.drawn && DRAWN.at !== MT.doc.no) later_(); }
