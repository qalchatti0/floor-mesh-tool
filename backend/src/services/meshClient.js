// ---------------------------------------------------------------------------
// meshClient.js - the ONLY place the backend talks to the Python mesh service.
//
// IN : floor JSON, params, autoTune flag (mesh); two floors and a stored mesh (map, layout)
// OUT: the service's result JSON, or a FAILED result with a named reason.
//      It never throws for a service problem: a run that could not reach the
//      engine is still recorded (status FAILED) so the history shows it.
// ---------------------------------------------------------------------------
import http from 'node:http'
import https from 'node:https'

const DEFAULT_TIMEOUT_MS = 600000   // auto-tune takes 1-2 min on a small level and 4-5 min on the largest, longer when the PC is busy

// POST a JSON text and wait up to `limit` ms for the whole answer: {status, text}. Not fetch: that gives up by itself after 300 s without headers.
function postText(url, body, limit) {
  return new Promise((resolve, reject) => {
    const late = () => Object.assign(new Error(`no answer within ${limit} ms`), { name: 'TimeoutError' })
    const req = (url.startsWith('https:') ? https : http).request(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(body) },
    }, (res) => {
      const parts = []
      res.on('data', (d) => parts.push(d))
      res.on('error', (e) => { clearTimeout(timer); reject(e) })
      res.on('end', () => { clearTimeout(timer); resolve({ status: res.statusCode, text: Buffer.concat(parts).toString('utf8') }) })
    })
    const timer = setTimeout(() => req.destroy(late()), limit)
    req.on('error', (e) => { clearTimeout(timer); reject(e) })
    req.end(body)
  })
}

export function makeMeshClient(rawUrl = process.env.MESH_SERVICE_URL || 'http://localhost:8000') {
  // Render hands one service another's address as "host:port" with no scheme.
  const baseUrl = /^https?:\/\//.test(rawUrl) ? rawUrl : `http://${rawUrl}`

  // POST one JSON body to the service; a service problem becomes a FAILED result, never a throw.
  async function post(path, payload) {
    let r
    const limit = Number(process.env.MESH_TIMEOUT_MS) || DEFAULT_TIMEOUT_MS
    try {
      r = await postText(`${baseUrl}${path}`, JSON.stringify(payload), limit)
    } catch (e) {
      if (e.name === 'TimeoutError') {
        return { status: 'FAILED', rejection_reason: `no answer within the ${Math.round(limit / 1000)} s limit`, engine_version: 'unknown', timed_out: true }
      }
      return { status: 'FAILED', rejection_reason: `mesh service unreachable at ${baseUrl}: ${e.message || e.code}`, engine_version: 'unknown' }
    }
    const { status, text } = r
    if (status < 200 || status > 299) {
      return { status: 'FAILED', rejection_reason: `mesh service answered ${status}: ${text.slice(0, 300)}`, engine_version: 'unknown' }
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
