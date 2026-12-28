// RunProgress.jsx - a run that is working: which level, for how long, and Cancel.
import { useEffect, useState } from 'react'
import { clock } from '../lib/columns.js'

export default function RunProgress({ job, onCancel, cancelling }) {
  // the server's time, counted on here between two answers
  const [now, setNow] = useState(0)
  useEffect(() => {
    const t0 = Date.now()
    setNow(0)
    const t = setInterval(() => setNow((Date.now() - t0) / 1000), 500)
    return () => clearInterval(t)
  }, [job])
  const s = job.elapsed_s + now
  return (
    <div className="progress" role="status">
      <div className="bar"><span /></div>
      <p><b>Meshing {job.story_label}</b> · {clock(s)}{job.last_seconds ? <span className="muted"> · last time {clock(job.last_seconds)}</span> : null}</p>
      <button onClick={onCancel} disabled={cancelling}>{cancelling ? 'Stopping…' : 'Cancel run'}</button>
    </div>
  )
}
