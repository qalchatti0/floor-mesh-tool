// ---------------------------------------------------------------------------
// MeshParamsForm.jsx - the engine's inputs, as one controlled form.
//
// The form does not run anything itself: it LIFTS its values up to the page
// (15.9 §7) through onChange, and the page's Run button sends them. That is
// what lets the page also send the line edits and the parent run id with the
// same request.
// ---------------------------------------------------------------------------
import { DEFAULT_PARAMS, inRange } from '../lib/meshParams.js'

export { DEFAULT_PARAMS }     // FloorPage and the tests import the defaults from here

export default function MeshParamsForm({ value, onChange, autoTune, onAutoTune, disabled }) {
  function handleChange(e) {
    const { name, type, checked } = e.target
    onChange({ ...value, [name]: type === 'checkbox' ? checked : e.target.value })
  }
  const h = Number(value.target_size)
  const s = Number(value.snap_tol)
  const invalid = !(h > 0) || !(s >= 0) || s >= h / 2
  const badGrowth = value.opening_growth !== '' && !inRange(value.opening_growth, 'opening_growth')   // empty = 0
  const badSnap = value.opening_snap !== '' && !inRange(value.opening_snap, 'opening_snap')   // empty = 0 = off
  const badEdge = !inRange(value.edge_max_side, 'edge_max_side')
  const badStrip = !inRange(value.min_strip, 'min_strip')
  const badTol = value.edge_tol !== '' && !inRange(value.edge_tol, 'edge_tol')   // empty = 12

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
      {/* not part of the density search: the engine keeps this value whether or not auto-tune is on */}
      <fieldset disabled={disabled} className="params">
        <label htmlFor="opening_growth">Opening tolerance (%)</label>
        <input id="opening_growth" name="opening_growth" type="number" min="0" max="20" step="1" value={value.opening_growth} onChange={handleChange}
               title="How far a bare opening side may move outward (% of the opening width / depth) so an existing grid line can form its edge. 0 = openings exactly as drawn." />
        <small className="muted">0 = openings exactly as drawn. Up to 20 % larger lets a grid line form the edge. Only for holes between slab objects, not for the ticked openings.</small>
        <label htmlFor="opening_snap">Move opening edges out to a column or wall within (in)</label>
        <input id="opening_snap" name="opening_snap" type="number" min="0" max="60" step="1" value={value.opening_snap} onChange={handleChange}
               title="A straight opening side moves outward to the nearest column, wall or beam line within this distance. 0 = off, at most 60." />
        <small className="muted">60 in as standard, 0 = off. The opening can be drawn larger than modelled.</small>
      </fieldset>
      {/* user settings, kept whether or not auto-tune is on */}
      <fieldset disabled={disabled} className="params">
        <label className="check">
          <input type="checkbox" name="mesh_core_slab" checked={value.mesh_core_slab} onChange={handleChange} />
          Mesh slab inside cores
        </label>
        <small className="muted">Off removes the slab inside a wall core that holds no wall, beam or column.</small>
        <label htmlFor="edge_max_side">Max side at slab edge (in)</label>
        <input id="edge_max_side" name="edge_max_side" type="number" min="300" max="1000" step="5" value={value.edge_max_side} onChange={handleChange}
               title="Longest side allowed for an element on the edge of the mesh. 300 to 1000, default 565." />
        <label htmlFor="edge_tol">Slab edge tolerance (in)</label>
        <input id="edge_tol" name="edge_tol" type="number" min="0" max="120" step="1" value={value.edge_tol} onChange={handleChange}
               title="0 to 120, default 12." />
        <small className="muted">How far the mesh edge may stop short of the slab edge or go past it. A slab edge this close to a column or wall line moves onto that line.</small>
        <label htmlFor="min_strip">Min strip width (in)</label>
        <input id="min_strip" name="min_strip" type="number" min="50" max="400" step="10" value={value.min_strip} onChange={handleChange}
               title="A strip of elements narrower than this is a thin strip the mesher widens or merges. 50 to 400, default 200." />
      </fieldset>
      <label className="check">
        <input type="checkbox" name="exclude_drift" checked={value.exclude_drift} onChange={handleChange} disabled={disabled} />
        Ignore DriftRecorder frames (not real columns)
      </label>
      {!autoTune && invalid && <p className="error-inline">s must be less than half of h.</p>}
      {badGrowth && <p className="error-inline">Opening tolerance must be between 0 and 20 %.</p>}
      {badSnap && <p className="error-inline">The opening edge distance must be between 0 and 60 in.</p>}
      {badEdge && <p className="error-inline">Max side at slab edge must be between 300 and 1000 in.</p>}
      {badTol && <p className="error-inline">Slab edge tolerance must be between 0 and 120 in.</p>}
      {badStrip && <p className="error-inline">Min strip width must be between 50 and 400 in.</p>}
    </div>
  )
}
