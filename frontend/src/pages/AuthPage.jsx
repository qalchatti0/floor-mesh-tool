// Log in / register. One controlled form, two modes (15.9 controlled inputs).
import { useState } from 'react'
import { Link, useLocation, useNavigate, Navigate } from 'react-router-dom'
import { useAuth } from '../context/AuthContext.jsx'

export default function AuthPage({ mode }) {
  const { login, register, status } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [form, setForm] = useState({ email: '', password: '' })
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  if (status === 'signedIn') return <Navigate to={location.state?.from || '/'} replace />

  // one handler for every input, keyed by the input's name (15.9 §6)
  function handleChange(e) {
    setForm((f) => ({ ...f, [e.target.name]: e.target.value }))
  }

  async function handleSubmit(e) {
    e.preventDefault()          // stop the browser's own full-page form submit
    setBusy(true)
    setError(null)
    try {
      if (mode === 'login') await login(form.email, form.password)
      else await register(form.email, form.password)
      navigate(location.state?.from || '/', { replace: true })
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  const isLogin = mode === 'login'
  return (
    <div className="auth-wrap">
      <form className="panel auth" onSubmit={handleSubmit}>
        <h3>{isLogin ? 'Log in' : 'Create an account'}</h3>
        <label htmlFor="email">Email</label>
        <input id="email" name="email" type="email" autoComplete="email" required
               value={form.email} onChange={handleChange} />
        <label htmlFor="password">Password {isLogin ? '' : '(8+ characters)'}</label>
        <input id="password" name="password" type="password" required minLength={isLogin ? undefined : 8}
               autoComplete={isLogin ? 'current-password' : 'new-password'}
               value={form.password} onChange={handleChange} />
        {error && <p className="error-inline">{error}</p>}
        <button type="submit" disabled={busy}>{busy ? 'Please wait…' : isLogin ? 'Log in' : 'Register'}</button>
        <p className="muted">
          {isLogin ? <>No account? <Link to="/register">Register</Link></> : <>Have an account? <Link to="/login">Log in</Link></>}
          {' · '}<Link to="/demo">Try the demo viewer</Link>
        </p>
      </form>
    </div>
  )
}
