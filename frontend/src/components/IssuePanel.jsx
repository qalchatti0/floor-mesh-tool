// ---------------------------------------------------------------------------
// IssuePanel.jsx
//
// Shows the parser's two output arrays. They are DIFFERENT THINGS and the UI
// has to keep them apart:
//
//   rejections          - geometry that could NOT be used. It is not in the
//                         model, so the mesh will not honour it.
//   validation_warnings - data that WAS used but looks wrong. It is in the
//                         model, and someone should look at it.
//
// Collapsing them into one "errors" list is the mistake this component exists
// to avoid: a reviewing engineer needs to know whether a wall is missing from
// the mesh or merely suspicious.
//
// Every entry carries a named reason. That is the rule the whole tool is built
// on - the engine never guesses and never silently drops geometry - and this
// panel is the half of it the user actually sees.
// ---------------------------------------------------------------------------

export default function IssuePanel({ rejections, warnings }) {
  if (rejections.length === 0 && warnings.length === 0) {
    return (
      <div className="panel">
        <h3>Parse issues</h3>
        <p className="muted">None. Every object reduced cleanly.</p>
      </div>
    )
  }

  return (
    <div className="panel">
      <h3>Parse issues</h3>

      {rejections.length > 0 && (
        <>
          <h4 className="bad">Rejected — not in the model ({rejections.length})</h4>
          <ul className="issues rejected">
            {rejections.map((r, i) => (
              <li key={i}><b>{r.kind} {r.uid}</b> — {r.reason}</li>
            ))}
          </ul>
        </>
      )}

      {warnings.length > 0 && (
        <>
          <h4 className="warn-h">Warnings — used, but check ({warnings.length})</h4>
          <ul className="issues warned">
            {warnings.map((w, i) => (
              <li key={i}>
                <b>{w.kind} {w.uid}</b> — {w.reason}
                {/* Some warnings carry the specific object ids behind a count,
                    e.g. "44 of 63 columns". Show a few so the number is
                    actionable instead of just alarming. */}
                {w.uids && w.uids.length > 0 && (
                  <span className="uids"> ({w.uids.slice(0, 8).join(', ')}
                    {w.uids.length > 8 ? '…' : ''})</span>
                )}
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  )
}
