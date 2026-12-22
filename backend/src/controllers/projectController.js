import * as Projects from '../models/projectModel.js'
import { listFloors } from '../models/floorModel.js'
import { currentListInfo } from '../models/columnListModel.js'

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
      res.json({ project, floors: await listFloors(db, project.id), column_list: await currentListInfo(db, project.id) })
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
