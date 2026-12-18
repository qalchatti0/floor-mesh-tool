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
    try {
      r = await fetch(`${baseUrl}${path}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
        signal: AbortSignal.timeout(Number(process.env.MESH_TIMEOUT_MS) || DEFAULT_TIMEOUT_MS),
      })
    } catch (e) {
      return { status: 'FAILED', rejection_reason: `mesh service unreachable at ${baseUrl}: ${e.message}`, engine_version: 'unknown' }
    }
    const text = await r.text()
    if (!r.ok) {
      return { status: 'FAILED', rejection_reason: `mesh service answered ${r.status}: ${text.slice(0, 300)}`, engine_version: 'unknown' }
    }
    return JSON.parse(text)
  }

  return {
    async health() {
      try {
        const r = await fetch(`${baseUrl}/health`, { signal: AbortSignal.timeout(3000) })
        return r.ok ? await r.json() : { ok: false }
      } catch {
        return { ok: false }
      }
    },
    async mesh(floor, params, autoTune) {
      // Send only what the engine reads - the service validates the rest.
      return post('/mesh', { floor, params, auto_tune: !!autoTune })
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
