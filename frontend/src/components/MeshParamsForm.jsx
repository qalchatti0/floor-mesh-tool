// ---------------------------------------------------------------------------
// MeshParamsForm.jsx - the engine's inputs, as one controlled form.
//
// The form does not run anything itself: it LIFTS its values up to the page
// (15.9 §7) through onChange, and the page's Run button sends them. That is
// what lets the page also send the line edits and the parent run id with the
// same request.
// ---------------------------------------------------------------------------
export const DEFAULT_PARAMS = { target_size: 400, snap_tol: 150, wall_snap_tol: 40, exclude_drift: true }

export default function MeshParamsForm({ value, onChange, autoTune, onAutoTune, disabled }) {
  function handleChange(e) {
    const { name, type, checked } = e.target
    onChange({ ...value, [name]: type === 'checkbox' ? checked : e.target.value })
  }
  const h = Number(value.target_size)
  const s = Number(value.snap_tol)
  const invalid = !(h > 0) || !(s >= 0) || s >= h / 2

  return (
    <div className="panel">
      <h3>Mesh settings</h3>
      <label className="check">
        <input type="checkbox" checked={autoTune} onChange={(e) => onAutoTune(e.target.checked)} disabled={disabled} />
        Pick the density automatically (search 15 settings)
      </label>
      <fieldset disabled={disabled || autoTune} className="params">
        <label htmlFor="target_size">Largest element edge, h (in)</label>
        <input id="target_size" name="target_size" type="number" min="50" step="10" value={value.target_size} onChange={handleChange} />
        <label htmlFor="snap_tol">Column snap distance, s (in)</label>
        <input id="snap_tol" name="snap_tol" type="number" min="0" step="5" value={value.snap_tol} onChange={handleChange} />
        <label htmlFor="wall_snap_tol">Wall/beam snap distance (in)</label>
        <input id="wall_snap_tol" name="wall_snap_tol" type="number" min="0" step="2" value={value.wall_snap_tol} onChange={handleChange} />
      </fieldset>
      <label className="check">
        <input type="checkbox" name="exclude_drift" checked={value.exclude_drift} onChange={handleChange} disabled={disabled} />
        Ignore DriftRecorder frames (not real columns)
      </label>
      {!autoTune && invalid && <p className="error-inline">s must be less than half of h.</p>}
    </div>
  )
}
