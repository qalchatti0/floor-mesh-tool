// OpeningPanel.jsx - the slab openings of this level: which are cut out of the next run, and the ones not used, with the reason.
import { Link } from 'react-router-dom'
import { allTicks, defaultTicks, offered, openingsHint, sizeText, toggleTick } from '../lib/openings.js'

export default function OpeningPanel({ floor, list, ticked, onTicked, run, disabled }) {
  const openings = offered(list)
  const hint = openingsHint(floor, list)
  const of = run?.params?.openings
  const used = run?.status === 'SUCCEEDED' ? of?.uids || [] : null
  const solid = of?.not_cut || [], partly = of?.partly || []
  const differs = used && list?.has_story && (used.length !== ticked.length || used.some((u) => !ticked.includes(u)))
  return (
    <div className="panel">
      <h3>Openings</h3>
      {list && !list.has_story && <p className="error-inline">{list.source_filename} has no level {floor.story_label}.</p>}
      {hint && <p className={floor.unshaped_openings > 0 ? 'error-inline' : 'muted small'}>{hint} <Link to={`/projects/${floor.project_id}`}>Project page</Link></p>}
      {list?.has_story && (
        <>
          <p className="muted small wrap">{list.source_filename}</p>
          <p className="small"><b>Next run</b> cuts out {ticked.length} of {openings.length} opening(s).</p>
          {openings.length > 0 && (
            <fieldset disabled={disabled} className="params">
              <div className="btnrow">
                <button type="button" onClick={() => onTicked(allTicks(list))}>All</button>
                <button type="button" onClick={() => onTicked([])}>None</button>
                <button type="button" onClick={() => onTicked(defaultTicks(list))}>Default</button>
              </div>
              <div style={{ maxHeight: 220, overflowY: 'auto' }}>
                {openings.map((o) => (
                  <label key={o.uid} className="check small">
                    <input type="checkbox" checked={ticked.includes(o.uid)} onChange={() => onTicked(toggleTick(ticked, o.uid))} />
                    <span><b>{o.uid}</b> · {sizeText(o)}</span>
                  </label>
                ))}
              </div>
              {openings.some((o) => o.in_open_core) && (
                <p className="muted small wrap">{openings.filter((o) => o.in_open_core).map((o) => o.uid).join(', ')} start unticked: the openings take up more than a third of that wall core.</p>
              )}
              {openings.filter((o) => o.columns_inside?.length).map((o) => (
                <p key={o.uid} className="muted small wrap">{o.uid} starts unticked: column {o.columns_inside.join(', ')} stands in it and would have no slab around it.</p>
              ))}
            </fieldset>
          )}
        </>
      )}
      {used && <p className="muted small wrap">Run #{run.id} was made with {used.length ? `${used.length} opening(s): ${used.join(', ')}` : 'no openings cut out'}.{differs ? ' The next run uses the ticks above, not these.' : ''}</p>}
      {used && solid.length > 0 && <p className="error-inline">Not cut in run #{run.id}: {solid.join(', ')}. See the warnings.</p>}
      {used && partly.length > 0 && <p className="error-inline">Only partly open in run #{run.id}: {partly.join(', ')}.</p>}
      {list?.has_story && list.not_used.length > 0 && (
        <details>
          <summary className="small">{list.not_used.length} opening(s) not used</summary>
          <ul className="issues">{list.not_used.map((r) => <li key={r.uid}><b>{r.uid}</b>: {r.reason}</li>)}</ul>
        </details>
      )}
    </div>
  )
}
