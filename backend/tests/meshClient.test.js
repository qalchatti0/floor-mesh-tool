import http from 'node:http'
import { makeMeshClient } from '../src/services/meshClient.js'

// a small engine of our own: answer(req, body, res)
async function engine(answer) {
  const calls = []
  const server = http.createServer((req, res) => {
    let body = ''
    req.on('data', (d) => { body += d })
    req.on('end', () => { calls.push(req.url); answer(req, body, res) })
  })
  await new Promise((r) => server.listen(0, '127.0.0.1', r))
  return { calls, url: `http://127.0.0.1:${server.address().port}`, stop: () => { server.closeAllConnections(); return new Promise((r) => server.close(r)) } }
}

const before = process.env.MESH_TIMEOUT_MS
afterEach(() => { if (before === undefined) delete process.env.MESH_TIMEOUT_MS; else process.env.MESH_TIMEOUT_MS = before })

test('the mesh request carries the floor and brings back the answer', async () => {
  const e = await engine((req, body, res) => res.end(JSON.stringify({ status: 'SUCCEEDED', got: JSON.parse(body) })))
  const out = await makeMeshClient(e.url).mesh({ name: 'é' }, { a: 1 }, true, 'j1')
  expect(out).toEqual({ status: 'SUCCEEDED', got: { floor: { name: 'é' }, params: { a: 1 }, auto_tune: true, job_id: 'j1' } })
  await e.stop()
})

test('a run over the time limit fails with the limit named, and the engine run is stopped', async () => {
  process.env.MESH_TIMEOUT_MS = '1000'
  const e = await engine((req, body, res) => { if (req.url.includes('/cancel/')) res.end('{}') })          // /mesh never answers
  const out = await makeMeshClient(e.url).mesh({}, {}, false, 'j1')
  expect(out).toMatchObject({ status: 'FAILED', timed_out: true, rejection_reason: 'no answer within the 1 s limit' })
  expect(e.calls).toEqual(['/mesh', '/cancel/j1'])
  await e.stop()
})

test('an engine error and an engine that is not there become a failed run', async () => {
  const e = await engine((req, body, res) => { res.statusCode = 500; res.end('broken') })
  expect(await makeMeshClient(e.url).mesh({}, {}, false)).toMatchObject({ status: 'FAILED', rejection_reason: 'mesh service answered 500: broken' })
  await e.stop()
  const gone = await makeMeshClient(e.url).mesh({}, {}, false)
  expect(gone.status).toBe('FAILED')
  expect(gone.rejection_reason).toMatch(/mesh service unreachable/)
  expect(gone.timed_out).toBeUndefined()
})
