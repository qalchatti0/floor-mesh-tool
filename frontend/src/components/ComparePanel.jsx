// Compare two runs of the same floor, metric by metric.
const ROWS = [
  ['Elements', (r) => r.metrics?.element_count],
  ['h / s (in)', (r) => `${r.params?.target_size} / ${r.params?.snap_tol}`],
  ['Columns on node', (r) => r.metrics && `${r.metrics.columns_on_node}/${r.metrics.columns_total}`],
  ['Walls on edges', (r) => r.metrics && `${r.metrics.segments_fully_on_edges}/${r.metrics.segments_total}`],
  ['Folded', (r) => r.metrics?.bad_elements],
  ['Area error', (r) => r.metrics && `${(r.metrics.area_error * 100).toFixed(2)}%`],
  ['Sharpest corner', (r) => r.metrics && `${Math.round(r.metrics.min_angle_deg)}°`],
  ['Line edits', (r) => (r.params?.line_edits || []).length],
  ['Warnings', (r) => r.warning_count],
]

export default function ComparePanel({ data, onClose }) {
  if (!data) return null
  return (
    <div className="panel">
      <h3>Compare #{data.a.id} vs #{data.b.id} <button className="link" onClick={onClose}>close</button></h3>
      <table className="list">
        <thead><tr><th /><th>#{data.a.id}</th><th>#{data.b.id}</th></tr></thead>
        <tbody>
          {ROWS.map(([label, f]) => (
            <tr key={label}><td>{label}</td><td>{f(data.a) ?? '-'}</td><td>{f(data.b) ?? '-'}</td></tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
