// ---------------------------------------------------------------------------
// meshClient.js - the ONLY place the backend talks to the Python mesh service.
//
// IN : floor JSON, params, autoTune flag (mesh); two floors and a stored mesh (map, layout)
// OUT: the service's result JSON, or a FAILED result with a named reason.
//      It never throws for a service problem: a run that could not reach the
//      engine is still recorded (status FAILED) so the history shows it.
// ---------------------------------------------------------------------------
const DEFAULT_TIMEOUT_MS = 290000   // auto-tune takes about 1 min on a parking level and 2-4 min on the largest; fetch itself gives up at 300 s

export function makeMeshClient(rawUrl = process.env.MESH_SERVICE_URL || 'http://localhost:8000') {
  // Render hands one service another's address as "host:port" with no scheme.
  const baseUrl = /^https?:\/\//.test(rawUrl) ? rawUrl : `http://${rawUrl}`

  // POST one JSON body to the service; a service problem becomes a FAILED result, never a throw.
  async function post(path, payload) {
    let r
    const limit = Number(process.env.MESH_TIMEOUT_MS) || DEFAULT_TIMEOUT_MS
    try {
      r = await fetch(`${baseUrl}${path}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
        signal: AbortSignal.timeout(limit),
      })
    } catch (e) {
      if (e.name === 'TimeoutError') {
        return { status: 'FAILED', rejection_reason: `the run passed the ${Math.round(limit / 1000)} s limit and was stopped`, engine_version: 'unknown', timed_out: true }
      }
      return { status: 'FAILED', rejection_reason: `mesh service unreachable at ${baseUrl}: ${e.message}`, engine_version: 'unknown' }
    }
    const text = await r.text()
    if (!r.ok) {
      return { status: 'FAILED', rejection_reason: `mesh service answered ${r.status}: ${text.slice(0, 300)}`, engine_version: 'unknown' }
    }
    return JSON.parse(text)
  }

  // Stop a run that was started with this job id. Never throws: true when the service was reached.
  async function cancel(jobId) {
    try {
      const r = await fetch(`${baseUrl}/cancel/${encodeURIComponent(jobId)}`, { method: 'POST', signal: AbortSignal.timeout(10000) })
      return r.ok
    } catch {
      return false
    }
  }

  return {
    cancel,
    async health() {
      try {
        const r = await fetch(`${baseUrl}/health`, { signal: AbortSignal.timeout(3000) })
        return r.ok ? await r.json() : { ok: false }
      } catch {
        return { ok: false }
      }
    },
    // jobId (optional) makes the run one that cancel(jobId) can stop.
    async mesh(floor, params, autoTune, jobId = null) {
      // Send only what the engine reads - the service validates the rest.
      const out = await post('/mesh', { floor, params, auto_tune: !!autoTune, job_id: jobId })
      if (out.timed_out && jobId) await cancel(jobId)      // do not leave the engine working on a run nobody waits for
      return out
    },
    // Copy the mesh of floorA (nodes + elements of a stored run) onto floorB. A different layout comes back as status REJECTED.
    async map(floorA, meshA, floorB, params) {
      return post('/map', { source_floor: floorA, source_mesh: meshA, target_floor: floorB, params })
    },
    // Read-only: is floorB's layout the same as floorA's? -> {same, differences, max_shift_in}
    async layout(floorA, floorB) {
      return post('/layout', { floor_a: floorA, floor_b: floorB })
    },
  }
}
