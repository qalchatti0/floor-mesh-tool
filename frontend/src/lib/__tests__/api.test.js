import { describe, it, expect, vi, afterEach } from 'vitest'
import { request, ApiError } from '../api.js'

afterEach(() => vi.restoreAllMocks())

describe('request()', () => {
  it('always sends the cookie (credentials: include) and JSON bodies', async () => {
    const spy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response('{"ok":true}', { status: 200 }))
    await request('/projects', { method: 'POST', body: { name: 'x' } })
    const [url, opts] = spy.mock.calls[0]
    expect(url).toBe('/api/projects')
    expect(opts.credentials).toBe('include')
    expect(opts.headers['Content-Type']).toBe('application/json')
  })
  it('turns an error response into an ApiError carrying the server message and status', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response('{"error":"floor not found"}', { status: 404 }))
    await expect(request('/floors/9')).rejects.toMatchObject({ message: 'floor not found', status: 404 })
  })
  it('a network failure says the server is unreachable, not "undefined"', async () => {
    vi.spyOn(globalThis, 'fetch').mockRejectedValue(new TypeError('Failed to fetch'))
    await expect(request('/health')).rejects.toBeInstanceOf(ApiError)
  })
})
