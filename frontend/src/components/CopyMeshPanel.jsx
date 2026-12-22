// ---------------------------------------------------------------------------
// CopyMeshPanel.jsx - "Copy mesh from level": the same layout gets the same
// mesh. Pick another level of this project that has a successful run, see
// whether its layout matches this floor, and copy the mesh across.
//
// The copy keeps every node id and element; only node positions move, by the
// difference between the two layouts. The check below is read-only; the copy
// itself is refused again by the server if the layout differs.
// ---------------------------------------------------------------------------
import { useEffect, useRef, useState } from 'react'
import { api } from '../lib/api.js'
import { layoutText, mappingText } from '../lib/copyMesh.js'

export default function CopyMeshPanel({ floorId, onCopied, disabled }) {
  const [sources, setSources] = useState([])
  const [sourceFloorId, setSourceFloorId] = useState('')
  const [check, setCheck] = useState(null)
  const [copied, setCopied] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const picked = useRef('')       // the level the user chose last: an older answer for another level is dropped

  // the levels that can be copied from, once per floor
  useEffect(() => {
    let cancelled = false
    setSources([]); setSourceFloorId(''); setCheck(null); setCopied(null); setError(null)
    api.mapSources(floorId)
      .then((d) => { if (!cancelled) setSources(d.sources) })
      .catch((e) => { if (!cancelled) setError(e.message) })
    return () => { cancelled = true }
  }, [floorId])

  async function pick(id) {
    picked.current = id
    setSourceFloorId(id); setCheck(null); setCopied(null); setError(null)
    if (!id) return
    setBusy(true)
    try {
      const c = await api.layoutCheck(floorId, id, sources.find((s) => String(s.floor_id) === id).run_id)
      if (picked.current === id) setCheck(c)
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  async function copy() {
    const src = sources.find((s) => String(s.floor_id) === sourceFloorId)
    setBusy(true); setError(null)
    try {
      const d = await api.copyMesh(floorId, src.run_id)
      setCopied(d.run.params.mapping)
      onCopied(d.run)
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="panel">
      <h3>Copy mesh from level</h3>
      {sources.length === 0 ? (
        <p className="muted small">No other level of this project has a successful run yet.</p>
      ) : (
        <>
          <select value={sourceFloorId} onChange={(e) => pick(e.target.value)} disabled={disabled || busy} aria-label="Level to copy from">
            <option value="">Pick a level…</option>
            {sources.map((s) => (
              <option key={s.floor_id} value={s.floor_id}>{s.story_label} (run #{s.run_id}, {s.element_count} elements)</option>
            ))}
          </select>
          {check && (
            <>
              <p className={check.same ? 'pass' : 'error-inline'}>{layoutText(check)}</p>
              {(check.notes || []).map((n, k) => <p key={k} className="muted small">{n}</p>)}
              {!check.same && (
                <ul className="issues warned">
                  {check.differences.slice(0, 8).map((d, k) => <li key={k}>{d}</li>)}
                  {check.differences.length > 8 && <li>… and {check.differences.length - 8} more</li>}
                </ul>
              )}
            </>
          )}
          <button onClick={copy} disabled={disabled || busy || !check || !check.same}
                  title="Same nodes and elements as the other level. Only node positions move, by the difference between the two layouts.">
            {busy ? 'Working…' : 'Copy mesh'}
          </button>
          {copied && <p className="muted small">{mappingText(copied)}</p>}
        </>
      )}
      {error && <p className="error-inline">{error}</p>}
    </div>
  )
}
