// Mesh Run History - newest first. Select one to view it; tick two to compare.
export default function RunHistory({ runs, selectedId, onSelect, compareIds, onToggleCompare, onDelete, locked }) {
  if (!runs.length) return <div className="panel"><h3>Run history</h3><p className="muted">No runs yet.</p></div>
  return (
    <div className="panel">
      <h3>Run history</h3>
      <table className="list runs">
        <thead><tr><th>Cmp</th><th>Run</th><th>Status</th><th>Elems</th><th>h / s</th><th /></tr></thead>
        <tbody>
          {runs.map((r) => (
            <tr key={r.id} className={r.id === selectedId ? 'sel' : ''} onClick={() => onSelect(r.id)}>
              <td onClick={(e) => e.stopPropagation()}>
                <input type="checkbox" checked={compareIds.includes(r.id)} onChange={() => onToggleCompare(r.id)} />
              </td>
              <td>#{r.id}{r.parent_run_id ? <span className="muted small"> ← #{r.parent_run_id}</span> : null}{r.auto_tuned ? <span className="tag">auto</span> : null}</td>
              <td className={r.status === 'SUCCEEDED' ? '' : 'warn'}>{r.status === 'SUCCEEDED' ? 'ok' : r.status.toLowerCase()}</td>
              <td>{r.element_count ?? '-'}</td>
              <td className="small">{Math.round(r.target_size_in)} / {Math.round(r.tolerance_t)}</td>
              <td onClick={(e) => e.stopPropagation()}><button className="link danger" disabled={locked} onClick={() => onDelete(r)}>×</button></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
