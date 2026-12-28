// ---------------------------------------------------------------------------
// LayerTogglePanel.jsx
//
// Checkboxes for which layers are visible.
//
// The one idea worth noticing here: this component owns NO state. It receives
// the current `layers` object and an `onChange` callback from its parent, and
// the parent holds the truth. That is "lifting state up" - and the reason it
// matters here specifically is that Phase 4 puts a SECOND canvas (the mesh
// overlay) on screen beside this one. Both need to agree about which layers
// are on. If this panel kept its own copy, the two views would drift apart.
// ---------------------------------------------------------------------------

const ROWS = [
  { key: 'shells',  label: 'Slab shells',   swatch: '#dfe7f0', border: '#7a90a8' },
  { key: 'walls',   label: 'Walls',         swatch: '#c0392b', border: '#c0392b' },
  { key: 'beams',   label: 'Beams',         swatch: '#8e44ad', border: '#8e44ad' },
  { key: 'columns', label: 'Columns',       swatch: '#1a6b1a', border: '#1a6b1a' },
  { key: 'leftout', label: 'Columns left out', swatch: '#fff', border: '#d9730d', optional: true },
  { key: 'openings', label: 'Openings',   swatch: '#fff', border: '#445', optional: true },
  { key: 'mesh',    label: 'Refined mesh',  swatch: '#cfe3f7', border: '#2b4a6f', optional: true },
]

export default function LayerTogglePanel({ layers, onChange, counts }) {
  return (
    <div className="panel">
      <h3>Layers</h3>
      {ROWS.filter((row) => !row.optional || row.key in layers).map((row) => (
        <label key={row.key} className="layer-row">
          <input
            type="checkbox"
            checked={layers[row.key]}
            // Spread the existing object, then override the one key that
            // changed. A new object is handed back, so React sees a change.
            onChange={(e) => onChange({ ...layers, [row.key]: e.target.checked })}
          />
          <span className="swatch"
                style={{ background: row.swatch, borderColor: row.border }} />
          <span className="layer-label">{row.label}</span>
          <span className="count">{counts[row.key]}</span>
        </label>
      ))}
    </div>
  )
}
