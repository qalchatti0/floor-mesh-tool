// Column lists: the columns of a P3D model export, per story, kept with a project. The newest upload is the
// one new runs use. Older lists stay, because a stored run points at the list it was made with.
// The way a list is stored. It is part of the file's key, so the same file loaded again after a change gives a new
// list (old runs keep theirs), and only lists of the present format are offered for new runs.
const FORMAT = ':all-columns'

export async function insertColumnList(db, projectId, { source_filename, source_sha256, stories }) {
  const { rows: [r] } = await db.query(
    `INSERT INTO column_lists (project_id, source_filename, source_sha256, stories) VALUES ($1,$2,$3,$4)
     ON CONFLICT (project_id, source_sha256) DO UPDATE SET uploaded_at = clock_timestamp(), source_filename = EXCLUDED.source_filename
     RETURNING id`, [projectId, source_filename, source_sha256 + FORMAT, JSON.stringify(stories)])
  return r.id
}

// The project's current list without its columns, or null.
export async function currentListInfo(db, projectId) {
  const { rows } = await db.query(
    `SELECT id, source_filename, uploaded_at, (SELECT count(*)::int FROM jsonb_object_keys(stories)) AS levels
       FROM column_lists WHERE project_id = $1 AND source_sha256 LIKE '%' || $2 ORDER BY uploaded_at DESC, id DESC LIMIT 1`, [projectId, FORMAT])
  return rows[0] || null
}

// The current list's entry for one story: { id, source_filename, uploaded_at, entry } - entry is null when the
// file has no such story. null when the project has no list.
export async function currentEntry(db, projectId, story) {
  const { rows } = await db.query(
    `SELECT id, source_filename, uploaded_at, stories->$2 AS entry
       FROM column_lists WHERE project_id = $1 AND source_sha256 LIKE '%' || $3 ORDER BY uploaded_at DESC, id DESC LIMIT 1`, [projectId, story, FORMAT])
  return rows[0] || null
}

// The entry a stored run was made with (the project id is part of the key on purpose).
export async function entryOfList(db, projectId, listId, story) {
  const { rows } = await db.query('SELECT stories->$3 AS entry FROM column_lists WHERE id = $1 AND project_id = $2', [listId, projectId, story])
  return rows[0]?.entry || null
}
