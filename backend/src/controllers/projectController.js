import * as Projects from '../models/projectModel.js'
import { getFloorJson, listFloors } from '../models/floorModel.js'
import { currentEntry, currentListInfo } from '../models/columnListModel.js'

import { entryForFloor } from '../services/columnList.js'

export function makeProjectController(db) {
  return {
    async index(req, res) {
      res.json({ projects: await Projects.listProjects(db, req.user.id) })
    },
    async create(req, res) {
      res.status(201).json({ project: await Projects.createProject(db, req.user.id, req.body || {}) })
    },
    async show(req, res) {
      const project = await Projects.getOwnedProject(db, req.user.id, req.params.projectId)
      const [floors, column_list] = [await listFloors(db, project.id), await currentListInfo(db, project.id)]
      if (column_list) {          // how many P3D columns each level would mesh with
        for (const f of floors) {
          const { entry } = await currentEntry(db, project.id, f.story_label)
          f.p3d_column_count = entry ? entryForFloor(entry, await getFloorJson(db, f.id)).columns.length : null
        }
      }
      res.json({ project, floors, column_list })
    },
    async update(req, res) {
      res.json({ project: await Projects.updateProject(db, req.user.id, req.params.projectId, req.body || {}) })
    },
    async destroy(req, res) {
      await Projects.deleteProject(db, req.user.id, req.params.projectId)
      res.status(204).end()
    },
  }
}
