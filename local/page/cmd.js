/* cmd.js - the command dispatcher. Later blocks fill it: CMD.add(id, {key, label, tab, group, before, prompt, panel, enterText,
   start, stop, enter, back, hover, down, move, up, click, right}). before:true = also works with no mesh. instant:true = does
   its work at once and is never the running command. keys:{X:fn} = letters that belong to the running command. */
const CMD = {
  all:{}, cur:null, last:null,
  add(id, d){ d.id = id; CMD.all[id] = d; return d; },
  meshOk(){ return !!(MT.run && MT.run.status === 'SUCCEEDED'); },
  start(id){
    const d = CMD.all[id]; if(!d) return;
    if(MT.page) closePage();
    if(!d.before && !CMD.meshOk()) return say('Run Mesh first', true);
    if(d.tab === 'draw' && MT.tab !== 'draw') setTab('draw');
    if(d.instant){ CMD.last = id; return d.start(); }
    if(CMD.cur && CMD.cur.stop) CMD.cur.stop();
    MT.lineTool = null; CMD.cur = d; CMD.last = id; MT.open.cmd = true;
    if(d.start) d.start();
    if(d.todo) say(d.label + ': not built yet');
    render();
  },
  leave(){ if(!CMD.cur) return; const d = CMD.cur; if(d.stop) d.stop(); CMD.cur = null; if($('mtPrompt')) render(); },
  redraw(){ panel(); bars(); prompt_(); }
};
/* registered with prompt and panel text only: built in the later blocks */
const todo = (id, key, label, group, text, extra) => CMD.add(id, Object.assign({key, label, tab:'draw', group, todo:true,
  prompt:() => `${label}: not built yet. ${text}`, panel:h => { h.innerHTML = note(text) + note('Not built yet.'); }, enterText:() => null}, extra || {}));
todo('select', 'V', 'Select Nodes', 'nodes', 'Click nodes or drag a box; right-click takes out.', {before:true});
todo('move', 'M', 'Move', 'nodes', 'Hold a node or a line and drag it.');
todo('line', 'L', 'Draw Line', 'lines', 'Click the start, then the end.');
todo('delline', 'E', 'Delete Line', 'lines', 'Click one piece, the whole line goes.');
todo('even', 'O', 'Even Out', 'elements', 'Drag a box over the area.');
todo('delete', 'D', 'Delete', 'model', 'Columns, walls or slab parts: click or drag a box.', {before:true});
todo('copy', 'C', 'Copy To Floors', 'model', 'Tick the floors, then Enter.');

function pressEnter(){
  const c = CMD.cur;
  if(c){ if(c.enterText && c.enterText() && c.enter) c.enter(); return; }
  if(CMD.last) CMD.start(CMD.last);
}
function pressEsc(){
  if(MT.page) return closePage();
  const c = CMD.cur;
  if(c){ if(c.back && c.back()) return CMD.redraw(), plan(); return CMD.leave(); }
  if(MT.lineTool){ MT.lineTool = null; return panel(); }
}
function initKeys(){
  /* questions of the command line, and letters of the running command, come first */
  TK.keys.early((e, c) => {
    const field = e.target && e.target.closest && e.target.closest('input,textarea,select');
    if(MT.ask){ if(/^(Shift|Control|Alt|Meta)$/.test(e.key)) return false;
      if(c === 'Y') MT.ask.done('y'); else if(c === 'N') MT.ask.done('n'); else if(c === 'Escape') MT.ask.done(null); return true; }
    /* Space: held with a drag = pan (the plan does that); tapped = as Enter */
    if(c === 'Space' && !field && !MT.page){ e.preventDefault(); if(!MOUSE.space){ MOUSE.space = true; MOUSE.spaceUsed = false; } return false; }
    const d = CMD.cur;
    if(d && d.keys && d.keys[c] && !field && !MT.page){ d.keys[c](); return true; }
    return false;
  });
  const onPlan = fn => () => { if(MT.page) return false; fn(); };
  [['V', 'select'], ['A', 'align'], ['M', 'move'], ['L', 'line'], ['E', 'delline'], ['X', 'split'], ['J', 'merge'], ['O', 'even'], ['D', 'delete'], ['C', 'copy'], ['Delete', 'delete']]
    .forEach(([k, id]) => TK.keys.bind(k, () => { CMD.start(id); }, {desc:CMD.all[id].label}));
  TK.keys.bind('Ctrl+Z', () => { CMD.start('undo'); }, {desc:'Undo'});
  TK.keys.bind(['Ctrl+Y', 'Ctrl+Shift+Z'], () => { CMD.start('redo'); }, {desc:'Redo'});
  TK.keys.bind('R', onPlan(() => { if(MT.tab !== 'auto') return say('Run Mesh is on the Auto Mesh tab {Alt+A}'); runMesh(); }), {desc:'Run Mesh'});
  TK.keys.bind('P', onPlan(togglePanel), {desc:'Panel'});
  TK.keys.bind('U', onPlan(() => say('No unfinished places yet (not built yet)')), {desc:'Unfinished places'});
  TK.keys.bind('N', onPlan(() => say('No next unfinished place (not built yet)')), {desc:'Next unfinished place'});
  TK.keys.bind('Alt+A', () => { setTab('auto'); }, {desc:'Auto Mesh'});
  TK.keys.bind('Alt+D', () => { setTab('draw'); }, {desc:'Drawing'});
  TK.keys.bind('F3', () => { MT.snap = !MT.snap; say('Snap ' + (MT.snap ? 'on' : 'off')); bars(); }, {desc:'Snap', field:true});
  TK.keys.bind('F8', () => { MT.ortho = !MT.ortho; say('Ortho ' + (MT.ortho ? 'on' : 'off')); bars(); }, {desc:'Ortho', field:true});
  TK.keys.bind('Ctrl+Shift+I', () => { openPage('import'); }, {desc:'Import', field:true});
  TK.keys.bind('Ctrl+Shift+E', () => { openPage('export'); }, {desc:'Export', field:true});
  TK.keys.bind('Escape', () => { if(TKFile.menuOpen) return false; pressEsc(); }, {show:false, field:true});
  TK.keys.bind('Enter', e => { if(MT.page || TKFile.menuOpen || cad.zwin || e.target.closest('button')) return false; pressEnter(); }, {show:false});
  addEventListener('keyup', e => { if(e.code !== 'Space' || !MOUSE.space) return; MOUSE.space = false; if(!MOUSE.spaceUsed && !MT.page) pressEnter(); });
}
