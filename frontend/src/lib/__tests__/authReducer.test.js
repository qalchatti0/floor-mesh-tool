import { describe, it, expect } from 'vitest'
import { authReducer, initialAuth } from '../../context/authReducer.js'

describe('authReducer', () => {
  it('starts in checking, not anonymous - so the app does not flash the login page', () => {
    expect(initialAuth.status).toBe('checking')
  })
  it('SIGNED_IN stores the user', () => {
    const s = authReducer(initialAuth, { type: 'SIGNED_IN', user: { id: 1, email: 'a@b.c' } })
    expect(s).toEqual({ status: 'signedIn', user: { id: 1, email: 'a@b.c' }, error: null })
  })
  it('FAILED keeps the user out and remembers why', () => {
    const s = authReducer(initialAuth, { type: 'FAILED', error: 'incorrect email or password' })
    expect(s.status).toBe('anonymous')
    expect(s.error).toMatch(/incorrect/)
  })
  it('an unknown action returns the same object (so React skips the render)', () => {
    expect(authReducer(initialAuth, { type: 'NOPE' })).toBe(initialAuth)
  })
})
