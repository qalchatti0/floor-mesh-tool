// ---------------------------------------------------------------------------
// meshClient.js - the ONLY place the backend talks to the Python mesh service.
//
// IN : floor JSON, params, autoTune flag
// OUT: the service's result JSON, or a FAILED result with a named reason.
//      It never throws for a service problem: a run that could not reach the
//      engine is still recorded (status FAILED) so the history shows it.
// ---------------------------------------------------------------------------
const DEFAULT_TIMEOUT_MS = 120000   // auto-tune on a 300-element floor takes ~3 s; the big podium ~30 s worst case

export function makeMeshClient(rawUrl = process.env.MESH_SERVICE_URL || 'http://localhost:8000') {
  // Render hands one service another's address as "host:port" with no scheme.
  const baseUrl = /^https?:\/\//.test(rawUrl) ? rawUrl : `http://${rawUrl}`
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
      const body = JSON.stringify({ floor, params, auto_tune: !!autoTune })
      let r
      try {
        r = await fetch(`${baseUrl}/mesh`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body,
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
    },
  }
}
