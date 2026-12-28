// Upload + floors. The upload is the whole Phase 1 pipeline in one request:
//   .accdb bytes -> tables -> plan reduction -> floor JSON per story -> tables in Postgres
import crypto from 'node:crypto'
import { readAccessTables } from '../parser/accessReader.js'
import { buildFloors } from '../parser/buildFloors.js'
import { getOwnedProject } from '../models/projectModel.js'
import { insertFloor, assertFloorOwner, getFloorJson, deleteFloor, listFloors } from '../models/floorModel.js'
import * as Lists from '../models/columnListModel.js'
import * as Openings from '../models/openingListModel.js'
import { parseEtabsText } from '../parser/etabsText.js'
import { entryForFloor as openingsForFloor } from '../services/openingList.js'
import { openingListInfo } from '../services/openingInfo.js'
import { compareColumns, entryForFloor, listEntry } from '../services/columnList.js'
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
      const floor = await getFloorJson(db, req.params.floorId)
      const list = await Lists.currentEntry(db, floor.project_id, floor.story_label)
      // the P3D columns of this level next to its own, or null when no P3D export is loaded
      const column_list = list && {
        id: list.id, source_filename: list.source_filename, uploaded_at: list.uploaded_at, has_story: !!list.entry,
      }
      if (list?.entry) {
        Object.assign(column_list, entryForFloor(list.entry, floor))
        column_list.compare = compareColumns(floor.plan_columns, column_list.columns)
      }
      const openings = await Openings.currentEntry(db, floor.project_id, floor.story_label)
      // the openings of this level from the ETABS text model, or null when none is loaded
      const opening_list = openings && {
        id: openings.id, source_filename: openings.source_filename, uploaded_at: openings.uploaded_at, has_story: !!openings.entry,
        ...(openings.entry ? openingsForFloor(openings.entry, floor) : { openings: [], not_used: [] }),
      }
      res.json({ floor, column_list, opening_list })
    },
    // The ETABS text model as the source of the slab openings: only those are kept, per story.
    async uploadOpenings(req, res) {
      const project = await getOwnedProject(db, req.user.id, req.params.projectId)
      if (!req.file) throw new ExpressError('attach the ETABS text model (.$et or .e2k) as the "file" field', 400)
      if (!/\.(\$et|e2k)$/i.test(req.file.originalname)) throw new ExpressError('the openings come from the ETABS text model: a .$et or .e2k file', 400)
      const buf = req.file.buffer
      const { stories, fileErrors } = parseEtabsText(buf.toString('utf8'))
      if (fileErrors.length) throw new ExpressError('the file is not a usable ETABS text model', 400, fileErrors)
      if (!Object.values(stories).some((e) => e.openings.length)) throw new ExpressError('no slab opening with a shape was found in this file', 400)
      await Openings.insertOpeningList(db, project.id, { source_filename: req.file.originalname,
        source_sha256: crypto.createHash('sha256').update(buf).digest('hex'), stories })
      res.status(201).json({ opening_list: openingListInfo(await Openings.currentList(db, project.id), await listFloors(db, project.id)) })
    },
    // The P3D model export as the source of the column list: only its columns are kept, per story.
    async uploadColumns(req, res) {
      const project = await getOwnedProject(db, req.user.id, req.params.projectId)
      if (!req.file) throw new ExpressError('attach the P3D model .accdb export as the "file" field', 400)
      const buf = req.file.buffer
      const { stories, fileErrors } = buildFloors(readAccessTables(buf), { source_filename: req.file.originalname }, { allColumns: true })
      if (fileErrors.length) throw new ExpressError('the file is not a usable ETABS export', 400, fileErrors)
      const byStory = Object.fromEntries(stories.map((f) => [f.story_label, listEntry(f)]).filter(([, e]) => e.columns.length))
      if (!Object.keys(byStory).length) throw new ExpressError('no level with columns was found in this file', 400)
      await Lists.insertColumnList(db, project.id, { source_filename: req.file.originalname,
        source_sha256: crypto.createHash('sha256').update(buf).digest('hex'), stories: byStory })
      res.status(201).json({ column_list: await Lists.currentListInfo(db, project.id) })
    },
    async destroy(req, res) {
      await assertFloorOwner(db, req.user.id, req.params.floorId)
      await deleteFloor(db, req.params.floorId)
      res.status(204).end()
    },
  }
}
