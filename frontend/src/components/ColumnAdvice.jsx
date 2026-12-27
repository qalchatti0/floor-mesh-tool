// ColumnAdvice.jsx - DriftRecorder and dummy columns, a tick per section = leave out. Advice only, nothing blocks.
import { toggle } from '../lib/slabTypes.js'

const names = (labels) => labels.slice(0, 6).join(', ') + (labels.length > 6 ? ', …' : '')

export default function ColumnAdvice({ groups, excludeDrift, onExcludeDrift, kept, onKept, disabled }) {
  return groups.map((g) => (
    <label key={g.section} className="check" title={g.labels.join(', ')}>
      <input type="checkbox" disabled={disabled}
             checked={g.drift ? excludeDrift : !kept.includes(g.section)}
             onChange={(e) => (g.drift ? onExcludeDrift(e.target.checked) : onKept(toggle(kept, g.section)))} />
      <span className="layer-label wrap">{g.section} <span className="muted">({names(g.labels)})</span></span>
      <span className="count">{g.count}</span>
    </label>
  ))
}
