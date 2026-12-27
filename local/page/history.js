/* history.js - Undo / Redo: the mesh edits of the shown run, then Undo Auto Mesh (server/history.py).
   Block 2 replaces the edit part. */
async function editStep(by){
  const r = await api('edit/step', {run_id:MT.run.id, by}); if(!r) return;
  MT.run = r.run; if(MT.edit) MT.edit = newEdit(MT.edit.op); await refreshRuns(); render(); say(r.said);
}
async function historyStep(by){
  if(!MT.view) return say(by < 0 ? 'Nothing to undo' : 'Nothing to redo', true);
  const run = MT.run;
  if(run && (by < 0 ? run.can_undo : run.can_redo)) return editStep(by);
  say(by < 0 ? 'Nothing to undo' : 'Nothing to redo', true);
}
async function undoAutoMesh(){ say('Undo Auto Mesh: not built yet'); }
