// ---------------------------------------------------------------------------
// AuthContext.jsx - who is logged in, available to every page without prop
// drilling (15.8 useContext + useReducer).
//
// The token itself is in an httpOnly cookie the JavaScript here cannot read -
// on purpose (XSS cannot steal it). So on load the app ASKS the server
// "who am I" (GET /api/auth/me). That call replaces the 19.6 lesson's
// checkUser middleware, which only works for server-rendered EJS pages.
// ---------------------------------------------------------------------------
import { createContext, useContext, useEffect, useMemo, useReducer } from 'react'
import { api } from '../lib/api.js'
import { authReducer, initialAuth } from './authReducer.js'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const [state, dispatch] = useReducer(authReducer, initialAuth)

  useEffect(() => {
    let cancelled = false
    api.me()
      .then((d) => { if (!cancelled) dispatch({ type: 'SIGNED_IN', user: d.user }) })
      .catch(() => { if (!cancelled) dispatch({ type: 'SIGNED_OUT' }) })
    return () => { cancelled = true }
  }, [])

  // useMemo so consumers re-render only when the auth state changes,
  // not every time the provider's parent renders (15.8 §6).
  const value = useMemo(() => ({
    ...state,
    async login(email, password) {
      try {
        const d = await api.login(email, password)
        dispatch({ type: 'SIGNED_IN', user: d.user })
      } catch (e) {
        dispatch({ type: 'FAILED', error: e.message })
        throw e
      }
    },
    async register(email, password) {
      try {
        const d = await api.register(email, password)
        dispatch({ type: 'SIGNED_IN', user: d.user })
      } catch (e) {
        dispatch({ type: 'FAILED', error: e.message })
        throw e
      }
    },
    async logout() {
      await api.logout().catch(() => {})
      dispatch({ type: 'SIGNED_OUT' })
    },
  }), [state])

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth() {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used inside <AuthProvider>')
  return ctx
}
