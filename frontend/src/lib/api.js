// ---------------------------------------------------------------------------
// api.js - every call to the backend goes through request().
//
// credentials: 'include' is what makes the browser send the httpOnly jwt
// cookie. Leave it out and every protected call comes back 401 even though
// the user just logged in - the cookie exists, the browser just won't send it.
//
// In development Vite proxies /api to the Express server (vite.config.js), so
// the browser sees one origin and the cookie behaves exactly as in production.
// ---------------------------------------------------------------------------
export class ApiError extends Error {
  constructor(message, status, details) {
    super(message)
    this.status = status
    this.details = details
  }
}

export async function request(path, { method = 'GET', body, form } = {}) {
  const opts = { method, credentials: 'include', headers: {} }
  if (form) {
    opts.body = form                       // FormData: the browser sets the multipart boundary itself
  } else if (body !== undefined) {
    opts.headers['Content-Type'] = 'application/json'
    opts.body = JSON.stringify(body)
  }
  let r
  try {
    r = await fetch(`/api${path}`, opts)
  } catch (e) {
    throw new ApiError('cannot reach the server - is the backend running?', 0)
  }
  if (r.status === 204) return null
  const text = await r.text()
  let data = null
  try { data = text ? JSON.parse(text) : null } catch { data = { error: text } }
  if (!r.ok) throw new ApiError((data && data.error) || `HTTP ${r.status}`, r.status, data && data.details)
  return data
}

export const api = {
  me: () => request('/auth/me'),
  login: (email, password) => request('/auth/login', { method: 'POST', body: { email, password } }),
  register: (email, password) => request('/auth/register', { method: 'POST', body: { email, password } }),
  logout: () => request('/auth/logout', { method: 'POST' }),
  health: () => request('/health'),

  projects: () => request('/projects'),
  createProject: (name, description) => request('/projects', { method: 'POST', body: { name, description } }),
  project: (id) => request(`/projects/${id}`),
  deleteProject: (id) => request(`/projects/${id}`, { method: 'DELETE' }),
  upload: (projectId, file, stories) => {
    const form = new FormData()
    form.append('file', file)
    if (stories) form.append('stories', stories)
    return request(`/projects/${projectId}/uploads`, { method: 'POST', form })
  },

  uploadColumns: (projectId, file) => {
    const form = new FormData()
    form.append('file', file)
    return request(`/projects/${projectId}/column-list`, { method: 'POST', form })
  },

  uploadOpenings: (projectId, file) => {
    const form = new FormData()
    form.append('file', file)
    return request(`/projects/${projectId}/openings`, { method: 'POST', form })
  },

  floor: (id) => request(`/floors/${id}`),
  deleteFloor: (id) => request(`/floors/${id}`, { method: 'DELETE' }),
  runs: (floorId, page = 0) => request(`/floors/${floorId}/mesh-runs?page=${page}`),
  startJob: (floorId, body) => request(`/floors/${floorId}/mesh-jobs`, { method: 'POST', body }),
  activeJob: () => request('/mesh-jobs/active'),
  job: (id) => request(`/mesh-jobs/${id}`),
  cancelJob: (id) => request(`/mesh-jobs/${id}`, { method: 'DELETE' }),
  mapSources: (floorId) => request(`/floors/${floorId}/map-sources`),
  layoutCheck: (floorId, sourceFloorId, sourceRunId) => request(`/floors/${floorId}/layout-check?source_floor_id=${sourceFloorId}&source_run_id=${sourceRunId}`),
  copyMesh: (floorId, sourceRunId) => request(`/floors/${floorId}/runs/map`, { method: 'POST', body: { source_run_id: sourceRunId } }),
  run: (id) => request(`/mesh-runs/${id}`),
  deleteRun: (id) => request(`/mesh-runs/${id}`, { method: 'DELETE' }),
  compare: (a, b) => request(`/mesh-runs/compare?a=${a}&b=${b}`),
  explain: (id) => request(`/mesh-runs/${id}/explain`, { method: 'POST' }),
  exportUrl: (id) => `/api/mesh-runs/${id}/export.xlsx`,
  etabsModel: (id) => request(`/mesh-runs/${id}/export.etabs.json`),
}
