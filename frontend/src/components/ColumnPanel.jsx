// ColumnPanel.jsx - where the columns come from, and every column that is left out, with the reason.
import { Link } from 'react-router-dom'
import { countBySection } from '../lib/columns.js'

const NAME = { P3D: 'P3D model', GRAVITY: 'Gravity model' }

export default function ColumnPanel({ floor, list, source, onSource, shown, disabled, children }) {
  const real = shown.leftOut.filter((c) => !c.recorder)
  const recorders = shown.leftOut.length - real.length
  const has = !!list?.has_story
  const cmp = has ? list.compare : null
  return (
    <div className="panel">
      <h3>Columns</h3>
      <label className="check">
        <input type="radio" name="column_source" checked={source === 'P3D'} onChange={() => onSource('P3D')} disabled={disabled || !has} />
        P3D model{has ? ` (${list.columns.length})` : ''}
      </label>
      <label className="check">
        <input type="radio" name="column_source" checked={source === 'GRAVITY'} onChange={() => onSource('GRAVITY')} disabled={disabled} />
        Gravity model ({floor.plan_columns.length})
      </label>
      {!list && <p className="muted small">No P3D export loaded. Load it on the <Link to={`/projects/${floor.project_id}`}>project page</Link>.</p>}
      {list && !has && <p className="error-inline">{list.source_filename} has no columns on {floor.story_label}.</p>}
      {has && <p className="muted small wrap">{list.source_filename}</p>}

      <p className="small">
        <b>{shown.runId ? `Run #${shown.runId}` : 'Next run'}</b> uses {shown.used.length} columns of the {NAME[shown.source]}.
        Left out: {real.length} column(s) and {recorders} DriftRecorder frame(s).
      </p>
      {shown.source === 'P3D' && cmp && !shown.runId && (cmp.moved.length > 0 || cmp.added.length > 0) && (
        <p className="muted small">{cmp.moved.length} stand up to {Math.max(0, ...cmp.moved.map((m) => m.distance_in))} in from their Gravity place, {cmp.added.length} are only in the P3D model.</p>
      )}
      {children}
      {shown.leftOut.length > 0 && (
        <details>
          <summary className="small">Left out, by section</summary>
          <ul className="issues">{countBySection(shown.leftOut).map(([s, n]) => <li key={s}>{n} × {s}</li>)}</ul>
          <details>
            <summary className="small">Every one ({shown.leftOut.length})</summary>
            <ul className="issues">
              {shown.leftOut.map((c, k) => <li key={k}><b>{c.label || c.uid}</b> (UID {c.uid}) at {Math.round(c.x)}, {Math.round(c.y)}: {c.reason}</li>)}
            </ul>
          </details>
        </details>
      )}
      {has && list.rejected.length > 0 && (
        <details>
          <summary className="small">{list.rejected.length} P3D column(s) not used: no slab of this level under them</summary>
          <ul className="issues">{list.rejected.map((r) => <li key={r.uid}><b>UID {r.uid}</b>{r.x !== undefined ? ` at ${Math.round(r.x)}, ${Math.round(r.y)}` : ''}: {r.reason}</li>)}</ul>
        </details>
      )}
    </div>
  )
}
