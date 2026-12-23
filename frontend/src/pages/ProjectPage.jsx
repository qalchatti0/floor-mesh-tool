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
  const [colFile, setColFile] = useState(null)
  const [colBusy, setColBusy] = useState(false)
  const [colError, setColError] = useState(null)
  const [openFile, setOpenFile] = useState(null)
  const [openBusy, setOpenBusy] = useState(false)
  const [openError, setOpenError] = useState(null)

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

  async function uploadColumns(e) {
    e.preventDefault()
    if (!colFile) return
    setColBusy(true); setColError(null)
    try {
      await api.uploadColumns(projectId, colFile)
      load()
    } catch (err) {
      setColError(err.details ? `${err.message}: ${[].concat(err.details).join('; ')}` : err.message)
    } finally {
      setColBusy(false)
    }
  }

  async function uploadOpenings(e) {
    e.preventDefault()
    if (!openFile) return
    setOpenBusy(true); setOpenError(null)
    try {
      await api.uploadOpenings(projectId, openFile)
      load()
    } catch (err) {
      setOpenError(err.details ? `${err.message}: ${[].concat(err.details).join('; ')}` : err.message)
    } finally {
      setOpenBusy(false)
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
  const openings = data.opening_list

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

      <form className="panel" onSubmit={uploadColumns}>
        <h3>Column list from the P3D model</h3>
        <p className="muted">
          The P3D model export (.accdb). Only its columns are used: each level then meshes with the P3D columns, and the plan
          shows every Gravity column that is left out. Slabs, walls and beams stay those of the export above.
        </p>
        <input type="file" accept=".accdb,.mdb" aria-label="P3D model export" onChange={(e) => setColFile(e.target.files[0] || null)} />
        <button type="submit" disabled={!colFile || colBusy}>{colBusy ? 'Reading the file…' : 'Load column list'}</button>
        {colError && <p className="error-inline">{colError}</p>}
        {data.column_list
          ? <p className="ok-inline wrap">In use: {data.column_list.source_filename}, {data.column_list.levels} levels with columns.</p>
          : <p className="muted small">None loaded: every level meshes with its Gravity columns.</p>}
      </form>

      <form className="panel" onSubmit={uploadOpenings}>
        <h3>Slab openings from the ETABS text model</h3>
        <p className="muted">
          The text model of the export above (.$et or .e2k). The Access export names the openings but holds no shape for them.
          Only the slab openings are used; each floor page lets you tick which ones to cut out.
        </p>
        <input type="file" accept=".$et,.e2k" aria-label="ETABS text model" onChange={(e) => setOpenFile(e.target.files[0] || null)} />
        <button type="submit" disabled={!openFile || openBusy}>{openBusy ? 'Reading the file…' : 'Load openings'}</button>
        {openError && <p className="error-inline">{openError}</p>}
        {openings
          ? <p className="ok-inline wrap">In use: {openings.source_filename}, {openings.openings} openings on {openings.levels} levels.</p>
          : <p className="muted small">None loaded: every level is meshed with a solid slab.</p>}
        {openings && openings.wall_openings > 0 && <p className="muted small">{openings.wall_openings} wall opening(s) in the file are not used.</p>}
        {openings && openings.floors_not_in_file.length > 0 && (
          <p className="error-inline">These floors match no level name in the file: {openings.floors_not_in_file.join(', ')}.</p>
        )}
        {openings && openings.file_levels_not_in_project.length > 0 && (
          <details>
            <summary className="small">{openings.file_levels_not_in_project.length} level(s) of the file with openings are not in this project</summary>
            <p className="muted small wrap">{openings.file_levels_not_in_project.join(', ')}</p>
          </details>
        )}
        {openings && openings.unread.length > 0 && (
          <details>
            <summary className="small">{openings.unread.length} opening(s) whose shape could not be read</summary>
            <ul className="issues">{openings.unread.map((u) => <li key={`${u.story}-${u.uid}`}><b>{u.story} {u.uid}</b>: {u.reason}</li>)}</ul>
          </details>
        )}
      </form>

      <div className="panel">
        <h3>Floors</h3>
        {data.floors.length === 0 ? <p className="muted">No floors yet.</p> : (
          <table className="list">
            <thead><tr><th>Story</th><th>Slabs</th><th>Columns</th><th>P3D columns</th><th>Openings</th><th>Walls/beams</th><th>Rejected</th><th>Runs</th><th>Source</th><th /></tr></thead>
            <tbody>
              {data.floors.map((f) => (
                <tr key={f.id}>
                  <td><Link to={`/floors/${f.id}`}>{f.story_label}</Link></td>
                  <td>{f.shell_count}</td>
                  <td>{f.column_count}</td>
                  <td>{f.p3d_column_count ?? '-'}</td>
                  <td>{f.opening_count ?? '-'}</td>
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
