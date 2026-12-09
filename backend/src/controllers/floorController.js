// Upload + floors. The upload is the whole Phase 1 pipeline in one request:
//   .accdb bytes -> tables -> plan reduction -> floor JSON per story -> tables in Postgres
import crypto from 'node:crypto'
import { readAccessTables } from '../parser/accessReader.js'
import { buildFloors } from '../parser/buildFloors.js'
import { getOwnedProject } from '../models/projectModel.js'
import { insertFloor, assertFloorOwner, getFloorJson, deleteFloor } from '../models/floorModel.js'
import { withTransaction } from '../db.js'
import ExpressError from '../utils/ExpressError.js'

export function makeFloorController(db) {
  return {
    async upload(req, res) {
      const project = await getOwnedProject(db, req.user.id, req.params.projectId)
      if (!req.file) throw new ExpressError('attach the ETABS .accdb export as the "file" field', 400)
      const buf = req.file.buffer
      const sha = crypto.createHash('sha256').update(buf).digest('hex')
      const tables = readAccessTables(buf)
      // optional: only some stories, e.g. stories=P03,L02  (form field)
      const wanted = req.body?.stories ? String(req.body.stories).split(',').map((s) => s.trim()).filter(Boolean) : null
      const { stories, fileErrors } = buildFloors(tables, { source_filename: req.file.originalname, source_sha256: sha },
        wanted ? { stories: wanted } : {})
      if (fileErrors.length) throw new ExpressError('the file is not a usable ETABS export', 400, fileErrors)
      if (!stories.length) throw new ExpressError('no stories with floor objects were found in this file', 400)

      // all stories or none: a failure on story 9 must not leave 8 half-uploaded
      const ids = await withTransaction(db, async (client) => {
        const out = []
        for (let k = 0; k < stories.length; k++) {
          out.push(await insertFloor(client, project.id, stories[k], k))
        }
        return out
      })
      res.status(201).json({
        floors: stories.map((f, k) => ({
          id: ids[k], story_label: f.story_label, shells: f.shells.length, columns: f.plan_columns.length,
          segments: f.plan_segments.length, rejections: f.rejections.length, warnings: f.validation_warnings.length,
        })),
      })
    },
    async show(req, res) {
      await assertFloorOwner(db, req.user.id, req.params.floorId)
      res.json({ floor: await getFloorJson(db, req.params.floorId) })
    },
    async destroy(req, res) {
      await assertFloorOwner(db, req.user.id, req.params.floorId)
      await deleteFloor(db, req.params.floorId)
      res.status(204).end()
    },
  }
}
