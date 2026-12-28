// Apply db/001_schema.sql. Every statement is IF NOT EXISTS, so running it
// twice is harmless - that is what lets server.js run it on every start.
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))

export async function migrate(db) {
  const sql = fs.readFileSync(path.join(here, '..', 'db', '001_schema.sql'), 'utf8')
  await db.query(sql)
}

// run directly:  node scripts/migrate.js
if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const { default: dotenv } = await import('dotenv')
  dotenv.config()
  const { makePool } = await import('../src/db.js')
  const db = makePool()
  await migrate(db)
  console.log('schema applied')
  await db.end()
}
