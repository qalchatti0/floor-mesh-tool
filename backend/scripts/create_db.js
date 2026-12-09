// Create the database named in DATABASE_URL if it does not exist yet, then
// apply the schema. Used by setup_first_time.bat so no psql command is needed.
import 'dotenv/config'
import pg from 'pg'
import { migrate } from './migrate.js'
import { makePool } from '../src/db.js'

const url = new URL(process.env.DATABASE_URL)
const dbName = url.pathname.replace(/^\//, '')
const admin = new URL(url)
admin.pathname = '/postgres'          // the maintenance database every server has

const client = new pg.Client({ connectionString: admin.toString() })
try {
  await client.connect()
} catch (e) {
  console.error(`Could not connect to PostgreSQL at ${url.host} as "${url.username}": ${e.message}`)
  console.error('Check the user name and password in backend\\.env (DATABASE_URL), and that PostgreSQL is running.')
  process.exit(1)
}
const { rowCount } = await client.query('SELECT 1 FROM pg_database WHERE datname = $1', [dbName])
if (!rowCount) {
  await client.query(`CREATE DATABASE "${dbName.replace(/"/g, '')}"`)
  console.log(`created database ${dbName}`)
} else {
  console.log(`database ${dbName} already exists`)
}
await client.end()
const pool = makePool()
await migrate(pool)
await pool.end()
console.log('schema applied - ready')
