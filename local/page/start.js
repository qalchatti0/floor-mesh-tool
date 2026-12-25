/* start.js - build the bars and open the last project. */
(async function(){
  TK.chrome.build({mount:document.body, main:$('mtMain'), title:'Floor Mesh Tool', sub:'no project open',
    common:{project:{page:'project'}, json:{page:'json'}, import:{page:'import'}, export:{page:'export'}, guide:{page:'guide'}, keys:{page:'keys'}},
    bar2:[{id:'menus', label:'', items:[{id:'menuhost', type:'html', html:''}]},
      {id:'proj', label:'Project', items:[{id:'newp', label:'New Project', key:'F4', fn:() => newProject()}, {id:'openp', label:'Open Project', key:'Ctrl+O', fn:() => openProject()}]},
      {id:'lev', label:'Level', items:[{id:'level', type:'select', options:[{value:'', label:'no level loaded'}], fn:v => { if(v) { TK.chrome.closePage(); showFloor(+v); } }}]},
      {id:'load', label:'Load', items:[{id:'loadmodel', label:'Model', fn:() => TK.chrome.openPage('import')}, {id:'loadp3d', label:'P3D Columns', fn:() => TK.chrome.openPage('import')}, {id:'loadtext', label:'Openings', fn:() => TK.chrome.openPage('import')}]}],
    bar3:[{id:'mesh', label:'Mesh', items:[{id:'run', label:'Run Mesh', key:'R', cls:'run', fn:() => { TK.chrome.closePage(); runMesh(); }}, {id:'cancel', label:'Cancel Run', fn:() => cancelRun()},
      {id:'unmesh', label:'Undo Mesh', fn:() => undoMesh()}, {id:'export2', label:'Export Tables', fn:() => TK.chrome.openPage('export')}]},
      {id:'edits', label:'Edit Mesh', items:[{id:'align', label:'Align', key:'A', fn:() => startEdit('align')}, {id:'split', label:'Split', key:'S', fn:() => startEdit('split')},
        {id:'merge', label:'Merge', key:'M', fn:() => startEdit('merge')}, {id:'undoedit', label:'Undo Edit', key:'Ctrl+Z', fn:() => editStep(-1)}, {id:'redoedit', label:'Redo Edit', key:'Ctrl+Y', fn:() => editStep(1)}]}]});
  const host = TK.chrome.item('menuhost');
  host.appendChild(TKFile.menus({file:{import:() => TK.chrome.openPage('import'), export:() => TK.chrome.openPage('export')}, edit:{undo:() => editStep(-1), redo:() => editStep(1)}}));
  TKFile.install({name:() => '', dir:() => '', setDir:() => {}, dirty:() => false, open:() => openProject(), newProject:() => newProject(), toast:(m, bad) => TK.toast(m, bad)});
  TKPop.install({drawings:'#mtView'});
  TK.chrome.page('project', projectPage()).page('json', jsonPage()).page('import', importPage()).page('export', exportPage()).page('guide', guidePage()).page('keys', TK.pages.keys());
  initPlan(); initPanel(); initEditDrag();
  TK.keys.bind('Enter', () => MT.edit ? editAccept() : false, {show:false});
  TK.keys.bind('Q', () => MT.edit ? editDiscard() : false, {show:false});
  TK.keys.bind('Escape', () => { if(MT.edit){ stopEdit(); render(); return; } const m = $('mtModal'); if(m){ m.tkCancel ? m.tkCancel() : closeModal(); return; } if(MT.lineTool){ MT.lineTool = null; panel(); return; } return false; }, {show:false, field:true});
  const s = await TK.api('/api/state', {});
  if(!s || s.error) return say((s && s.error) || 'The server does not answer: start the tool from its .bat.', true);
  MT.defaults = s.defaults; MT.projectsDir = s.projects_dir;
  if(s.last){ const v = await api('project/open', {folder:s.last}); if(v) await setProject(v); else render(true); } else render(true);
  if(s.job){ MT.job = s.job; watchJob(); }
  document.body.dataset.ready = '1';
})();
