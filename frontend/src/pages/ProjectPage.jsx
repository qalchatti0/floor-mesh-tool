// One project: its floors, and the upload of an ETABS Access export.
import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api } from '../lib/api.js'

export default function ProjectPage() {
  const { projectId } = useParams()
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [file, setFile] = useState(null)       // a File object - uncontrolled by nature (15.9 §9)
  const [stories, setStories] = useState('')
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState(null)

  function load() {
    api.project(projectId).then(setData).catch((e) => setError(e.message))
  }
  useEffect(load, [projectId])

  async function upload(e) {
    e.preventDefault()
    if (!file) return
    setBusy(true); setError(null); setResult(null)
    try {
      const r = await api.upload(projectId, file, stories.trim() || null)
      setResult(r.floors)
      load()
    } catch (err) {
      setError(err.details ? `${err.message}: ${[].concat(err.details).join('; ')}` : err.message)
    } finally {
      setBusy(false)
    }
  }

  async function removeFloor(f) {
    const msg = f.run_count
      ? `Delete floor ${f.story_label} and its ${f.run_count} mesh run(s)? This cannot be undone.`
      : `Delete floor ${f.story_label}?`
    if (!window.confirm(msg)) return
    await api.deleteFloor(f.id).catch((e2) => setError(e2.message))
    load()
  }

  if (error && !data) return <div className="error">{error}</div>
  if (!data) return <div className="loading">Loading project…</div>

  return (
    <div className="page narrow">
      <p className="crumbs"><Link to="/">Projects</Link> / {data.project.name}</p>
      <form className="panel" onSubmit={upload}>
        <h3>Upload an ETABS export</h3>
        <p className="muted">
          In ETABS: <i>File → Export → ETABS tables to Access</i>, with these tables ticked: Story Definitions,
          Point / Floor / Wall / Column / Beam Object Connectivity, Area Assignments (Section Properties, Summary),
          Area Load Assignments - Uniform, Slab Property Definitions, Frame Assignments - Section Properties.
        </p>
        <input type="file" accept=".accdb,.mdb" onChange={(e) => setFile(e.target.files[0] || null)} />
        <label htmlFor="stories">Only these stories (optional, comma separated)</label>
        <input id="stories" value={stories} onChange={(e) => setStories(e.target.value)} placeholder="e.g. P03, L02, L06 (T3)  - blank = every story" />
        <button type="submit" disabled={!file || busy}>{busy ? 'Reading the file…' : 'Upload and parse'}</button>
        {error && <p className="error-inline">{error}</p>}
        {result && <p className="ok-inline">Parsed {result.length} stor{result.length === 1 ? 'y' : 'ies'}.</p>}
      </form>

      <div className="panel">
        <h3>Floors</h3>
        {data.floors.length === 0 ? <p className="muted">No floors yet.</p> : (
          <table className="list">
            <thead><tr><th>Story</th><th>Slabs</th><th>Columns</th><th>Walls/beams</th><th>Rejected</th><th>Runs</th><th>Source</th><th /></tr></thead>
            <tbody>
              {data.floors.map((f) => (
                <tr key={f.id}>
                  <td><Link to={`/floors/${f.id}`}>{f.story_label}</Link></td>
                  <td>{f.shell_count}</td>
                  <td>{f.column_count}</td>
                  <td>{f.segment_count}</td>
                  <td className={f.rejection_count ? 'warn' : ''}>{f.rejection_count}</td>
                  <td>{f.run_count}</td>
                  <td className="small wrap">{f.source_filename}</td>
                  <td><button className="link danger" onClick={() => removeFloor(f)}>Delete</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  )
}
