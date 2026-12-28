/* plan.js - what is left out of the mesh, and the pointer on the plan. The drawing is in draw.js. */
const isDummy = s => /dummy/i.test(s || '');
/* the slab types of this level that are not meshed: unticked ones, and every Dummy type not ticked in (as the server does it) */
function slabsLeftOut(floor){
  const s = MT.project.settings;
  return new Set([...s.exclude_slab_sections, ...floor.shells.map(x => x.section).filter(n => isDummy(n) && !s.mesh_dummy_sections.includes(n))]);
}
/* what is left out: the mesh on the plan says what its run left out (also after a reload), a floor without a mesh what the next run will */
function leftNow(floor){
  const p = MT.doc && MT.doc.mesh && MT.run && MT.run.params;
  return p ? {sections:new Set(p.exclude_sections || []), uids:new Set((p.exclude_slab_uids || []).map(String)), tol:p.slab_edge_tol != null ? p.slab_edge_tol : p.edge_tol || 0}
    : {sections:slabsLeftOut(floor), uids:MT.doc ? MT.doc.floor.out.slab : new Set(), tol:MT.project.settings.slab_edge_tol};
}
/* does this column stand only on left-out slab? (service.on_left_out is the rule: the edge may still go out to one this near) */
function onLeftOut(floor, left = leftNow(floor)){
  const pts = {}; floor.points.forEach(q => pts[q.uid] = [+q.x, +q.y]);
  const gone = [], kept = [];
  floor.shells.forEach(s => { const r = (s.vertices || s.corners || []).map(u => pts[u]).filter(Boolean); if(r.length > 2) (left.sections.has(s.section) || left.uids.has(String(s.uid)) ? gone : kept).push(r); });
  if(!gone.length) return () => false;
  const near = left.tol ? Math.max(1, left.tol, 24) : 1;                  /* 24 = slab.REACH */
  const dist = (r, p) => MeshDoc.G.inside(p, r) ? 0 : Math.min(...r.map((a, i) => MeshDoc.G.segD(p, a, r[(i + 1) % r.length]).d));
  return c => { const p = [+c.x, +c.y]; return gone.some(r => dist(r, p) <= 1) && !kept.some(r => dist(r, p) <= near); };
}
/* is this column only on a dummy slab that is not meshed? (service.columns_on_dummy_only is the rule; this draws it) */
function dummyOnly(floor){
  const off = slabsLeftOut(floor), pts = {}; floor.points.forEach(q => pts[q.uid] = [q.x, q.y]);
  const polys = floor.shells.map(s => ({s, xy:(s.vertices || s.corners || []).map(u => pts[u]).filter(Boolean)})).filter(o => o.xy.length > 2);
  const gone = polys.filter(o => off.has(o.s.section) && isDummy(o.s.section)), kept = polys.filter(o => !off.has(o.s.section));
  const on = (o, c) => { let inside = false;
    for(let i = 0, j = o.xy.length - 1; i < o.xy.length; j = i++){
      const [ax, ay] = o.xy[j], [bx, by] = o.xy[i], dx = bx - ax, dy = by - ay;
      const t = Math.max(0, Math.min(1, ((c.x - ax)*dx + (c.y - ay)*dy)/(dx*dx + dy*dy || 1)));
      if(Math.hypot(c.x - ax - t*dx, c.y - ay - t*dy) <= 1) return true;
      if((ay > c.y) !== (by > c.y) && c.x < ax + (c.y - ay)*dx/dy) inside = !inside; }
    return inside; };
  return c => gone.some(o => on(o, c)) && !kept.some(o => on(o, c));
}
function toggleOpening(uid){ MT.ticked = MT.ticked.includes(uid) ? MT.ticked.filter(u => u !== uid) : [...MT.ticked, uid]; plan(); panel(); }

/* ---------- the pointer ----------
   A command gets p = [x, y] in model inches. A drag begins after 4 px: the command's own (down gives true), or a box when it has box().
   hover and move run at most once per frame. Wheel zooms, middle drag and Space drag pan, always (cadview). Right-click never opens the browser menu. */
const MOUSE = {down:null, spaceUsed:false, space:false, frame:0, last:null};
const world = ev => { const w = cad.toWorld(ev.clientX, ev.clientY); return [w.x, -w.y]; };
/* the running command, or Select on the Drawing tab */
const active = () => CMD.cur || (MT.tab === 'draw' && CMD.meshOk() ? CMD.all.select : null);
function frame(){
  MOUSE.frame = 0; const ev = MOUSE.last, c = active(), d = MOUSE.down; if(!ev || !MT.view || MT.page || MOUSE.space) return;
  if(!c || (!CMD.meshOk() && !c.before)) return over('');
  if(d && d.moved && d.mine){ if(c.move) c.move(world(ev), ev); }
  else if(d && d.moved && c.box) over(DR.box(d.p, world(ev), world(ev)[0] < d.p[0] ? 'bx cross' : 'bx'));
  else if(!d && c.hover) c.hover(world(ev), ev);
}
/* what the plan shows with the pointer off it: the picks and shades of the running command, no hover marks */
function rest(ev){ const c = active(); if(!c || !c.hover || c === CMD.all.line || !CMD.meshOk() && !c.before) return over(''); c.hover([1e9, 1e9], ev); }
const rehover = () => { if(!MOUSE.frame) MOUSE.frame = requestAnimationFrame(frame); };
function initPointer(){
  const v = $('mtView');
  v.addEventListener('contextmenu', ev => ev.preventDefault());
  v.addEventListener('pointerdown', ev => {
    if(MOUSE.space){ MOUSE.spaceUsed = true; return; }
    if(ev.button !== 0 || !MT.view) return; const c = active(), p = world(ev);
    MOUSE.down = {x:ev.clientX, y:ev.clientY, p, moved:false, mine:!!(c && c.down && CMD.meshOk() && c.down(p, ev) === true), target:ev.target};
    if(c && (MOUSE.down.mine || c.box)){ ev.stopImmediatePropagation(); ev.preventDefault(); v.setPointerCapture(ev.pointerId); }
  }, true);
  v.addEventListener('pointerdown', ev => { if(ev.button !== 2) return; const c = active(); if(!c || (c.right && CMD.ready(c) && c.right(world(ev), ev) === true)) return; if(MOUSE.down){ MOUSE.down = null; if(c.back) c.back(); } CMD.leave(); });
  v.addEventListener('pointermove', ev => { const d = MOUSE.down; if(d && !d.moved && Math.hypot(ev.clientX - d.x, ev.clientY - d.y) > 4) d.moved = true; MOUSE.last = ev; rehover(); });
  v.addEventListener('pointerleave', ev => { if(!MOUSE.down){ MOUSE.last = null; if(MT.view) rest(ev); else over(''); $('mtAt').textContent = ''; } });
  v.addEventListener('pointercancel', () => { const c = active(); MOUSE.down = null; if(c && c.back) c.back(); over(''); });
  v.addEventListener('pointerup', ev => {
    const d = MOUSE.down; if(!d || ev.button !== 0) return; MOUSE.down = null; const c = active(), p = world(ev);
    if(d.moved && d.mine){ if(c && c.up) c.up(p, ev); }
    else if(d.moved){ if(c && c.box && CMD.ready(c)) c.box(d.p, p); }
    else { if(d.mine && c && c.back) c.back(); planClick(ev, d.target); }
    rehover();
  });
}
function planClick(ev, target){
  if(!MT.view) return; const p = world(ev), c = active();
  if(c){ if(c.click && CMD.ready(c)) c.click(p, ev); return; }
  if(MT.lineTool){ const t = MT.lineTool; MT.pending.push({axis:t.axis, edit_type:t.type, coordinate:Math.round((t.axis === 'X' ? p[0] : p[1])*10)/10}); plan(); panel(); return; }
  const op = target && target.dataset && target.dataset.op; if(op) toggleOpening(op);
}
