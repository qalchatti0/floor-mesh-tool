// Opening lists: the slab openings of an ETABS text model (.$et / .e2k), per story, kept with a project. Same rules as
// the column lists: the newest upload is the one new runs use; older lists stay, because a stored run points at its own.
// Part of the key: a file loaded again after the reading of it changed is read afresh. Raise it with etabsText.js.
const FORMAT = ':openings-1'

export async function insertOpeningList(db, projectId, { source_filename, source_sha256, stories }) {
  const { rows: [r] } = await db.query(
    `INSERT INTO opening_lists (project_id, source_filename, source_sha256, stories) VALUES ($1,$2,$3,$4)
     ON CONFLICT (project_id, source_sha256) DO UPDATE SET uploaded_at = clock_timestamp(), source_filename = EXCLUDED.source_filename
     RETURNING id`, [projectId, source_filename, source_sha256 + FORMAT, JSON.stringify(stories)])
  return r.id
}

// The project's current list, all stories, or null.
export async function currentList(db, projectId) {
  const { rows } = await db.query(
    'SELECT id, source_filename, uploaded_at, stories FROM opening_lists WHERE project_id = $1 ORDER BY uploaded_at DESC, id DESC LIMIT 1', [projectId])
  return rows[0] || null
}

// The current list's entry for one story: { id, source_filename, uploaded_at, entry } - entry is null when the
// file has no such story. null when the project has no list.
export async function currentEntry(db, projectId, story) {
  const { rows } = await db.query(
    `SELECT id, source_filename, uploaded_at, stories->$2 AS entry
       FROM opening_lists WHERE project_id = $1 ORDER BY uploaded_at DESC, id DESC LIMIT 1`, [projectId, story])
  return rows[0] || null
}

// The entry a stored run was made with (the project id is part of the key on purpose).
export async function entryOfList(db, projectId, listId, story) {
  const { rows } = await db.query('SELECT stories->$3 AS entry FROM opening_lists WHERE id = $1 AND project_id = $2', [listId, projectId, story])
  return rows[0]?.entry || null
}
