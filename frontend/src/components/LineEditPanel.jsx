// Phase 4 minimum interactivity: add or remove a full-span grid line, then re-run.
// The edits are ENGINE INPUTS - they are sent with the run and stored with it,
// so the run can be reproduced exactly (Step 4 reproducibility contract).
export default function LineEditPanel({ editAxis, setEditAxis, editType, setEditType, pending, onRemovePending, inherited }) {
  return (
    <div className="panel">
      <h3>Line edits</h3>
      <div className="btnrow">
        <button className={editAxis === 'X' ? 'on' : ''} onClick={() => setEditAxis(editAxis === 'X' ? null : 'X')}>Vertical line</button>
        <button className={editAxis === 'Y' ? 'on' : ''} onClick={() => setEditAxis(editAxis === 'Y' ? null : 'Y')}>Horizontal line</button>
      </div>
      <div className="btnrow">
        <label className="check"><input type="radio" checked={editType === 'ADD'} onChange={() => setEditType('ADD')} /> add</label>
        <label className="check"><input type="radio" checked={editType === 'REMOVE'} onChange={() => setEditType('REMOVE')} /> remove nearest</label>
      </div>
      <p className="muted small">{editAxis ? 'Click the plan to place the line. Drag still pans.' : 'Pick a direction, then click the plan.'}</p>
      {inherited.length > 0 && <p className="muted small">Carried from the selected run: {inherited.length} edit(s).</p>}
      {pending.length > 0 && (
        <ul className="issues">
          {pending.map((e, k) => (
            <li key={k}>{e.edit_type} {e.axis === 'X' ? 'x' : 'y'} = {e.coordinate} in{' '}
              <button className="link" onClick={() => onRemovePending(k)}>undo</button></li>
          ))}
        </ul>
      )}
    </div>
  )
}
