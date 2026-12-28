// ---------------------------------------------------------------------------
// make_fixtures.js  -  run the REAL parser over the two ETABS exports and save
// one floor JSON per story. Same code path as the upload route, so the
// fixtures cannot drift from what the app actually produces.
//
//   node scripts/make_fixtures.js <input.accdb> <outDir>
//
// Run on the Gravity model  -> fixtures/gravity/  (the tool's INPUT)
// Run on the P3D Main model -> fixtures/target/   (the EXPECTED OUTPUT)
// ---------------------------------------------------------------------------
import fs from 'node:fs'
import path from 'node:path'
import crypto from 'node:crypto'
import { readAccessTables } from '../src/parser/accessReader.js'
import { buildFloors } from '../src/parser/buildFloors.js'

const [, , inFile, outDir] = process.argv
if (!inFile || !outDir) {
  console.error('usage: node scripts/make_fixtures.js <input.accdb> <outDir>')
  process.exit(1)
}
const buf = fs.readFileSync(inFile)
const sha = crypto.createHash('sha256').update(buf).digest('hex')
const tables = readAccessTables(buf)
const { stories, fileErrors } = buildFloors(tables, { source_filename: path.basename(inFile), source_sha256: sha })
if (fileErrors.length) { console.error(fileErrors.join('\n')); process.exit(1) }
fs.mkdirSync(outDir, { recursive: true })
const index = []
for (const f of stories) {
  const slug = f.story_label.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '')
  const file = `floor_${slug}.json`
  fs.writeFileSync(path.join(outDir, file), JSON.stringify(f, null, 1))
  index.push({ file, story_label: f.story_label, shells: f.shells.length,
    columns: f.plan_columns.length, segments: f.plan_segments.length,
    rejections: f.rejections.length, warnings: f.validation_warnings.length })
  console.log(`${f.story_label.padEnd(12)} shells ${String(f.shells.length).padStart(4)}  cols ${String(f.plan_columns.length).padStart(4)}  segs ${String(f.plan_segments.length).padStart(4)}  rej ${String(f.rejections.length).padStart(4)}  warn ${f.validation_warnings.length}`)
}
fs.writeFileSync(path.join(outDir, 'index.json'), JSON.stringify(index, null, 1))
