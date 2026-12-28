// ---------------------------------------------------------------------------
// ShellInfoPanel.jsx
//
// Shows what is under the cursor. Renders a placeholder when nothing is
// hovered rather than disappearing, so the layout does not jump around as the
// mouse moves - a small thing that makes the canvas feel stable.
// ---------------------------------------------------------------------------

import { describeShell } from '../lib/floorGeometry.js'

export default function ShellInfoPanel({ shell, floor }) {
  if (!shell) {
    return (
      <div className="panel">
        <h3>Shell</h3>
        <p className="muted">Hover a slab shell to inspect it.</p>
      </div>
    )
  }

  // describeShell does the two joins - loads by shell uid, thickness and
  // material by section name. See floorGeometry.js for why that second join
  // is the same lookup the mesh engine will do for every generated cell.
  const d = describeShell(shell, floor)

  return (
    <div className="panel">
      <h3>Shell {d.label}</h3>
      <dl className="kv">
        <dt>ETABS UID</dt><dd>{d.uid}</dd>
        <dt>Section</dt><dd>{d.section ?? '—'}</dd>
        <dt>Thickness</dt><dd>{d.thickness_in != null ? `${d.thickness_in} in` : '—'}</dd>
        <dt>Material</dt><dd>{d.material ?? '—'}</dd>
        <dt>Area</dt><dd>{d.area.toLocaleString(undefined, { maximumFractionDigits: 0 })} in²</dd>
        <dt>Perimeter</dt><dd>{d.perimeter.toLocaleString(undefined, { maximumFractionDigits: 0 })} in</dd>
      </dl>
      <h4>Uniform loads</h4>
      {d.loads.length === 0 ? (
        <p className="muted">None on this shell.</p>
      ) : (
        <table className="loads">
          <thead><tr><th>Pattern</th><th>Dir</th><th>ksi</th></tr></thead>
          <tbody>
            {d.loads.map((l, i) => (
              <tr key={i}>
                <td>{l.pattern}</td>
                <td>{l.direction}</td>
                <td>{l.load_ksi.toFixed(6)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  )
}
