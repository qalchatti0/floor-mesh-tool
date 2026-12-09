// ---------------------------------------------------------------------------
// db.js - one connection pool for the whole app.
//
// A Pool keeps a few open connections and lends one per query. Opening a new
// connection per request costs a TCP + TLS + auth round trip every time.
// ---------------------------------------------------------------------------
import pg from 'pg'

// Postgres BIGINT (type 20) arrives as a STRING by default, because JS numbers
// lose precision past 2^53. Our ids and counts never get near that, so read
// them as numbers - otherwise id 7 comes back as "7" and 7 !== "7".
pg.types.setTypeParser(20, (v) => Number(v))

export function makePool(connectionString = process.env.DATABASE_URL) {
  if (!connectionString) throw new Error('DATABASE_URL is not set - copy .env.example to .env and fill it in')
  const ssl = /sslmode=require|render\.com/.test(connectionString) ? { rejectUnauthorized: false } : false
  return new pg.Pool({ connectionString, ssl, max: 10 })
}

// Run fn(client) inside one transaction. Everything commits together or not
// at all - an upload that fails on story 9 of 13 leaves NO half-saved floors.
export async function withTransaction(pool, fn) {
  const client = await pool.connect()
  try {
    await client.query('BEGIN')
    const out = await fn(client)
    await client.query('COMMIT')
    return out
  } catch (e) {
    await client.query('ROLLBACK')
    throw e
  } finally {
    client.release()
  }
}
