import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../lib/api.js'

export default function ProjectsPage() {
  const [projects, setProjects] = useState(null)
  const [error, setError] = useState(null)
  const [form, setForm] = useState({ name: '', description: '' })

  function load() {
    api.projects().then((d) => setProjects(d.projects)).catch((e) => setError(e.message))
  }
  useEffect(load, [])

  async function create(e) {
    e.preventDefault()
    setError(null)
    try {
      await api.createProject(form.name, form.description)
      setForm({ name: '', description: '' })
      load()
    } catch (err) {
      setError(err.status === 409 ? 'You already have a project with that name.' : err.message)
    }
  }

  async function remove(p) {
    if (!window.confirm(`Delete project "${p.name}" and its ${p.floor_count} floor(s), with every mesh run? This cannot be undone.`)) return
    await api.deleteProject(p.id).catch((e) => setError(e.message))
    load()
  }

  return (
    <div className="page narrow">
      <div className="panel">
        <h3>Your projects</h3>
        {error && <p className="error-inline">{error}</p>}
        {!projects ? <p className="muted">Loading…</p> : projects.length === 0 ? (
          <p className="muted">No projects yet. Create one below, then upload an ETABS Access export into it.</p>
        ) : (
          <table className="list">
            <thead><tr><th>Name</th><th>Floors</th><th>Created</th><th /></tr></thead>
            <tbody>
              {projects.map((p) => (
                <tr key={p.id}>
                  <td><Link to={`/projects/${p.id}`}>{p.name}</Link>{p.description && <div className="muted small">{p.description}</div>}</td>
                  <td>{p.floor_count}</td>
                  <td>{new Date(p.created_at).toLocaleDateString()}</td>
                  <td><button className="link danger" onClick={() => remove(p)}>Delete</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      <form className="panel" onSubmit={create}>
        <h3>New project</h3>
        <label htmlFor="pname">Name</label>
        <input id="pname" value={form.name} required onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="e.g. 218243 Bellevue" />
        <label htmlFor="pdesc">Description (optional)</label>
        <input id="pdesc" value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} />
        <button type="submit">Create project</button>
      </form>
    </div>
  )
}
