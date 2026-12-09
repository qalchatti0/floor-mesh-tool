// ---------------------------------------------------------------------------
// FloorPicker.jsx
//
// Phase 2 scaffolding only. It reads a static list of fixture files so the
// canvas has something real to draw before the upload/parse route exists.
//
// In Phase 1 this is replaced by a fetch of the user's real floors
// (GET /api/projects/:id/floors) - the component's shape does not change,
// only where the list comes from.
// ---------------------------------------------------------------------------

export default function FloorPicker({ files, value, onChange, meta }) {
  return (
    <div className="panel">
      <h3>Floor</h3>
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        {files.map((f) => (
          <option key={f.file} value={f.file}>{f.label}</option>
        ))}
      </select>
      {meta && (
        <dl className="kv">
          <dt>Story</dt><dd>{meta.story_label}</dd>
          <dt>Elevation</dt><dd>{meta.story_elev_z.toLocaleString()} in</dd>
          <dt>Source</dt><dd className="wrap">{meta.source_filename}</dd>
          <dt>Rejected</dt>
          <dd className={meta.rejections.length ? 'warn' : ''}>
            {meta.rejections.length}
          </dd>
        </dl>
      )}
    </div>
  )
}
