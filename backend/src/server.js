// ---------------------------------------------------------------------------
// server.js - connection-first startup (19.5 §10): prove the database answers,
// apply the schema if it is missing, THEN start listening. A server that
// accepts requests before its database is reachable answers the first few
// with 500s.
// ---------------------------------------------------------------------------
import 'dotenv/config'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { makePool } from './db.js'
import { makeMeshClient } from './services/meshClient.js'
import { buildApp } from './app.js'
import { migrate } from '../scripts/migrate.js'

const here = path.dirname(fileURLToPath(import.meta.url))
const PORT = Number(process.env.PORT) || 3001

if (!process.env.JWT_SECRET) {
  console.error('JWT_SECRET is not set - copy .env.example to .env and fill it in')
  process.exit(1)
}

const db = makePool()
db.query('SELECT 1')
  .then(() => migrate(db))
  .then(() => {
    const app = buildApp({
      db,
      meshClient: makeMeshClient(),
      staticDir: process.env.STATIC_DIR || path.join(here, '..', '..', 'frontend', 'dist'),
    })
    app.listen(PORT, () => console.log(`Floor Mesh Tool API listening on http://localhost:${PORT}`))
  })
  .catch((e) => {
    console.error('Could not start - database not reachable or schema failed:', e.message)
    process.exit(1)
  })
