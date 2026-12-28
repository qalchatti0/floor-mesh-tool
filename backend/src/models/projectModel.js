// Projects. Every query is scoped by user_id - that scoping IS the authorization.
import ExpressError from '../utils/ExpressError.js'

export async function listProjects(db, userId) {
  const { rows } = await db.query(
    `SELECT p.id, p.name, p.description, p.created_at,
            COUNT(f.id)::int AS floor_count
       FROM projects p LEFT JOIN floors f ON f.project_id = p.id
      WHERE p.user_id = $1
      GROUP BY p.id
      ORDER BY p.created_at DESC`, [userId])
  return rows
}

export async function createProject(db, userId, { name, description }) {
  if (!name || !String(name).trim()) throw new ExpressError('project name is required', 400)
  const { rows } = await db.query(
    'INSERT INTO projects (user_id, name, description) VALUES ($1, $2, $3) RETURNING id, name, description, created_at',
    [userId, String(name).trim(), description || null])
  return rows[0]
}

// 404 - not 403 - when the project belongs to someone else: the API must not
// reveal that it exists (Step 4 §4.3).
export async function getOwnedProject(db, userId, projectId) {
  const { rows } = await db.query(
    'SELECT id, name, description, created_at FROM projects WHERE id = $1 AND user_id = $2', [projectId, userId])
  if (!rows[0]) throw new ExpressError('project not found', 404)
  return rows[0]
}

export async function updateProject(db, userId, projectId, { name, description }) {
  await getOwnedProject(db, userId, projectId)
  const { rows } = await db.query(
    `UPDATE projects SET name = COALESCE($3, name), description = COALESCE($4, description)
      WHERE id = $1 AND user_id = $2 RETURNING id, name, description, created_at`,
    [projectId, userId, name ? String(name).trim() : null, description ?? null])
  return rows[0]
}

export async function deleteProject(db, userId, projectId) {
  const { rowCount } = await db.query('DELETE FROM projects WHERE id = $1 AND user_id = $2', [projectId, userId])
  if (!rowCount) throw new ExpressError('project not found', 404)
}
