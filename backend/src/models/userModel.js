// Users. The password is hashed here and nowhere else (19.6 §3 / §5).
import bcrypt from 'bcryptjs'
import ExpressError from '../utils/ExpressError.js'

const BCRYPT_ROUNDS = 12

export async function createUser(db, email, password) {
  if (!email || !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) throw new ExpressError('a valid email is required', 400)
  if (!password || password.length < 8) throw new ExpressError('password must be at least 8 characters', 400)
  const hash = await bcrypt.hash(password, BCRYPT_ROUNDS)    // salt is generated and stored inside the hash
  const { rows } = await db.query(
    'INSERT INTO users (email, password_hash) VALUES ($1, $2) RETURNING id, email, created_at',
    [email, hash],
  )
  return rows[0]
}

// The 19.6 "static login" idea: one function that either returns the user or throws.
// One message for both failures, so the API does not reveal which emails exist
// (the gap the 19.6 guide flagged in the lesson code).
export async function authenticate(db, email, password) {
  const { rows } = await db.query('SELECT id, email, password_hash FROM users WHERE email = $1', [email || ''])
  const user = rows[0]
  const ok = user ? await bcrypt.compare(password || '', user.password_hash) : false
  if (!ok) throw new ExpressError('incorrect email or password', 401)
  return { id: Number(user.id), email: user.email }
}

export async function getUser(db, id) {
  const { rows } = await db.query('SELECT id, email, created_at FROM users WHERE id = $1', [id])
  return rows[0] || null
}
