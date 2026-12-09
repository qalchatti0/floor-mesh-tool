// Auth controllers (19.6 §7): register, login, logout, me.
import jwt from 'jsonwebtoken'
import { createUser, authenticate, getUser } from '../models/userModel.js'
import { COOKIE_NAME } from '../middleware/requireAuth.js'
import ExpressError from '../utils/ExpressError.js'

// THE 19.6 TRAP: jwt expiresIn is in SECONDS, cookie maxAge is in MILLISECONDS.
const TOKEN_SECONDS = 3 * 24 * 60 * 60

function setTokenCookie(res, user) {
  const token = jwt.sign({ id: user.id, email: user.email }, process.env.JWT_SECRET, { expiresIn: TOKEN_SECONDS })
  res.cookie(COOKIE_NAME, token, {
    httpOnly: true,                                  // page scripts cannot read it -> XSS cannot steal it
    sameSite: 'lax',                                 // not sent on cross-site POSTs -> CSRF blocked
    secure: process.env.NODE_ENV === 'production',   // HTTPS only in production
    maxAge: TOKEN_SECONDS * 1000,                    // milliseconds
  })
}

export function makeAuthController(db) {
  return {
    async register(req, res) {
      const { email, password } = req.body || {}
      const user = await createUser(db, email, password)
      const out = { id: Number(user.id), email: user.email }
      setTokenCookie(res, out)
      res.status(201).json({ user: out })
    },
    async login(req, res) {
      const { email, password } = req.body || {}
      const user = await authenticate(db, email, password)
      setTokenCookie(res, user)
      res.json({ user })
    },
    // You cannot delete a cookie from the server - you overwrite it with one
    // that has already expired (19.6 §9). The JWT itself stays valid until it
    // expires; that is the known cost of stateless tokens.
    logout(req, res) {
      res.cookie(COOKIE_NAME, '', { httpOnly: true, sameSite: 'lax', maxAge: 1 })
      res.json({ ok: true })
    },
    // The React replacement for the lesson's checkUser: the app asks "who am I".
    async me(req, res) {
      const user = await getUser(db, req.user.id)
      if (!user) throw new ExpressError('user no longer exists', 401)
      res.json({ user: { id: Number(user.id), email: user.email } })
    },
  }
}
