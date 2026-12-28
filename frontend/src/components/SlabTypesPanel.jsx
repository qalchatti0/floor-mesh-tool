// SlabTypesPanel.jsx - which slabs the next run meshes: tick a section, or pick single slab parts on the plan.
import { leftOutParts, slabTypes, toggle } from '../lib/slabTypes.js'

const area = (sqft) => `${Math.round(sqft).toLocaleString('en-US')} sq ft`

export default function SlabTypesPanel({ floor, value, onChange, picking, onPicking, run, disabled }) {
  const parts = leftOutParts(floor, value.uids)
  const ran = run?.status === 'SUCCEEDED' ? run.params : null
  return (
    <div className="panel">
      <h3>Slab types</h3>
      {slabTypes(floor).map((t) => (
        <label key={t.section} className="check">
          <input type="checkbox" checked={!value.sections.includes(t.section)} disabled={disabled}
                 onChange={() => onChange({ ...value, sections: toggle(value.sections, t.section) })} />
          <span className="layer-label">{t.section}</span>
          <span className="count">{t.count} · {area(t.sqft)}</span>
        </label>
      ))}
      <button className={picking ? 'on' : ''} onClick={() => onPicking(!picking)} disabled={disabled}
              title="Then click a slab on the plan to leave it out, click it again to mesh it.">
        Leave out a slab part
      </button>
      {picking && <p className="muted small">Click a slab on the plan. Click the button again when done.</p>}
      {parts.length > 0 && (
        <ul className="issues">
          {parts.map((p) => (
            <li key={p.uid}>
              <b>{p.label || p.uid}</b> {p.section}, {area(p.sqft)}{' '}
              <button className="link" disabled={disabled} onClick={() => onChange({ ...value, uids: toggle(value.uids, p.uid) })}>undo</button>
            </li>
          ))}
        </ul>
      )}
      {ran && (ran.exclude_sections?.length > 0 || ran.exclude_slab_uids?.length > 0) && (
        <p className="muted small wrap">Run #{run.id} left out: {[...(ran.exclude_sections || []),
          ...(ran.exclude_slab_uids?.length ? [`${ran.exclude_slab_uids.length} slab part(s)`] : [])].join(', ')}.</p>
      )}
    </div>
  )
}
