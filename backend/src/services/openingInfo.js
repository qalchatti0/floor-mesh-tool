// The project page's view of the current opening list: how much it holds, and the levels that match nothing.
// Worked out when asked, because floors can be uploaded after the list.
export function openingListInfo(list, floors) {
  if (!list) return null
  const withOpenings = Object.entries(list.stories).filter(([, e]) => e.openings.length || e.unread.length)
  const inProject = new Set(floors.map((f) => f.story_label))
  return {
    id: list.id, source_filename: list.source_filename, uploaded_at: list.uploaded_at,
    levels: withOpenings.length,
    openings: withOpenings.reduce((n, [, e]) => n + e.openings.length, 0),
    unread: withOpenings.flatMap(([story, e]) => e.unread.map((u) => ({ story, ...u }))),
    wall_openings: Object.values(list.stories).reduce((n, e) => n + (e.wall?.length || 0), 0),
    floors_not_in_file: [...inProject].filter((s) => !list.stories[s]),
    file_levels_not_in_project: withOpenings.map(([s]) => s).filter((s) => !inProject.has(s)),
  }
}
