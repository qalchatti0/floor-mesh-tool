// ---------------------------------------------------------------------------
// requireAuth - the GATE (19.6 §8). Blocks the route unless the request
// carries a valid JWT in the httpOnly cookie.
//
// Difference from the 19.6 lesson, on purpose: the lesson redirects to
// /login because it serves EJS pages. This is a JSON API consumed by React,
// so a failed check answers 401 and the React app decides where to go.
//
// IN : req.cookies.jwt                (filled by cookie-parser)
// OUT: req.user = { id, email } and next()   - or a 401, chain stops
// ---------------------------------------------------------------------------
import jwt from 'jsonwebtoken'
import ExpressError from '../utils/ExpressError.js'

export const COOKIE_NAME = 'jwt'

export default function requireAuth(req, res, next) {
  const token = req.cookies?.[COOKIE_NAME]
  if (!token) return next(new ExpressError('not logged in', 401))
  try {
    const decoded = jwt.verify(token, process.env.JWT_SECRET)
    req.user = { id: Number(decoded.id), email: decoded.email }
    return next()
  } catch (e) {
    // expired or tampered - same answer, no detail leaked
    return next(new ExpressError('session expired - log in again', 401))
  }
}
