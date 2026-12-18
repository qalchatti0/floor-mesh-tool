// ---------------------------------------------------------------------------
// FloorPage.jsx - the workspace for one floor: run the mesher, review the
// result on the plan, edit lines, re-run, compare, explain, export.
//
// STATE OWNERSHIP
//   this page : the floor, the run list, which run is shown, the form values,
//               the pending line edits, which layers are on
//   PlanCanvas: pan/zoom only (unchanged from Phase 2)
//
// THE RE-RUN RULE
//   A new run started while a run is selected inherits that run's line edits
//   plus the pending ones, and records the selected run as its PARENT. That
//   lineage is what "add a line and re-run" means in the data model.
// ---------------------------------------------------------------------------
import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api } from '../lib/api.js'
import useElementSize from '../lib/useElementSize.js'
import PlanCanvas from '../components/PlanCanvas.jsx'
import LayerTogglePanel from '../components/LayerTogglePanel.jsx'
import ShellInfoPanel from '../components/ShellInfoPanel.jsx'
import IssuePanel from '../components/IssuePanel.jsx'
import MeshParamsForm, { DEFAULT_PARAMS } from '../components/MeshParamsForm.jsx'
import CopyMeshPanel from '../components/CopyMeshPanel.jsx'
import LineEditPanel from '../components/LineEditPanel.jsx'
import RunHistory from '../components/RunHistory.jsx'
import RunReport from '../components/RunReport.jsx'
import ComparePanel from '../components/ComparePanel.jsx'

export default function FloorPage() {
  const { floorId } = useParams()
  const [floor, setFloor] = useState(null)
  const [runs, setRuns] = useState([])
  const [selectedId, setSelectedId] = useState(null)
  const [run, setRun] = useState(null)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const [params, setParams] = useState(DEFAULT_PARAMS)
  const [autoTune, setAutoTune] = useState(true)
  const [pending, setPending] = useState([])
  const [editAxis, setEditAxis] = useState(null)
  const [editType, setEditType] = useState('ADD')
  const [compareIds, setCompareIds] = useState([])
  const [compare, setCompare] = useState(null)
  const [hovered, setHovered] = useState(null)
  const [layers, setLayers] = useState({ shells: true, walls: true, beams: true, columns: true, mesh: true })
  const [mainRef, mainSize] = useElementSize()

  const loadRuns = useCallback(() => api.runs(floorId).then((d) => { setRuns(d.runs); return d.runs }), [floorId])

  // floor + history on entry; same stale-response guard as the Phase 2 viewer
  useEffect(() => {
    let cancelled = false
    setFloor(null); setRun(null); setSelectedId(null); setError(null)
    Promise.all([api.floor(floorId), api.runs(floorId)])
      .then(([f, r]) => {
        if (cancelled) return
        setFloor(f.floor)
        setRuns(r.runs)
        const firstOk = r.runs.find((x) => x.status === 'SUCCEEDED')
        if (firstOk) setSelectedId(firstOk.id)
      })
      .catch((e) => { if (!cancelled) setError(e.message) })
    return () => { cancelled = true }
  }, [floorId])

  // full run (nodes + elements) whenever the selection changes
  useEffect(() => {
    if (!selectedId) { setRun(null); return undefined }
    let cancelled = false
    api.run(selectedId).then((d) => { if (!cancelled) setRun(d.run) }).catch((e) => { if (!cancelled) setError(e.message) })
    return () => { cancelled = true }
  }, [selectedId])

  const inherited = useMemo(() => (run && run.line_edits) || [], [run])
  const allEdits = useMemo(() => [...inherited, ...pending], [inherited, pending])

  async function startRun() {
    setBusy(true); setError(null)
    try {
      const body = {
        auto_tune: autoTune,
        parent_run_id: allEdits.length && run ? run.id : null,
        params: {
          target_size: Number(params.target_size),
          snap_tol: Number(params.snap_tol),
          wall_snap_tol: Number(params.wall_snap_tol),
          opening_growth: Number(params.opening_growth) || 0,
          exclude_column_sections: params.exclude_drift ? ['DriftRecorder'] : [],
          line_edits: allEdits,
        },
      }
      const d = await api.createRun(floorId, body)
      setPending([])
      setEditAxis(null)
      await loadRuns()
      setSelectedId(d.run.id)
      setRun(d.run)
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  // a mesh copied from another level arrives as a normal run: show it like one
  async function meshCopied(newRun) {
    setPending([]); setEditAxis(null)
    await loadRuns()
    setSelectedId(newRun.id)
    setRun(newRun)
  }

  // Undo mesh: back to the bare floor. Nothing is deleted - the runs stay in the history and can be
  // selected again; with no run selected the next Run mesh has no parent and no inherited line edits.
  function undoMesh() {
    setSelectedId(null)
    setRun(null)
    setPending([])
    setEditAxis(null)
    setCompare(null)
    setCompareIds([])
  }

  async function deleteRun(r) {
    if (!window.confirm(`Delete run #${r.id}?`)) return
    await api.deleteRun(r.id).catch((e) => setError(e.message))
    const list = await loadRuns()
    if (r.id === selectedId) setSelectedId(list.find((x) => x.status === 'SUCCEEDED')?.id || null)
    setCompareIds((ids) => ids.filter((id) => id !== r.id))
  }

  function toggleCompare(id) {
    setCompareIds((ids) => {
      const next = ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id].slice(-2)
      if (next.length === 2) api.compare(next[0], next[1]).then(setCompare).catch((e) => setError(e.message))
      else setCompare(null)
      return next
    })
  }

  if (error && !floor) return <div className="error">{error}</div>
  if (!floor) return <div className="loading">Loading floor…</div>

  const counts = {
    shells: floor.shells.length,
    walls: floor.plan_segments.filter((s) => s.kind === 'WALL').length,
    beams: floor.plan_segments.filter((s) => s.kind === 'BEAM').length,
    columns: floor.plan_columns.length,
    mesh: run && run.elements ? run.elements.length : 0,
  }
  const showMesh = layers.mesh && run && run.status === 'SUCCEEDED'

  return (
    <div className="page">
      <p className="crumbs"><Link to="/">Projects</Link> / <Link to={`/projects/${floor.project_id}`}>project</Link> / {floor.story_label}
        <span className="muted"> · {floor.source_filename}</span></p>
      <div className="layout wide">
        <aside>
          <MeshParamsForm value={params} onChange={setParams} autoTune={autoTune} onAutoTune={setAutoTune} disabled={busy} />
          <LineEditPanel editAxis={editAxis} setEditAxis={setEditAxis} editType={editType} setEditType={setEditType}
                         pending={pending} onRemovePending={(k) => setPending((p) => p.filter((_, i) => i !== k))}
                         inherited={inherited} />
          <button className="primary" onClick={startRun} disabled={busy}>
            {busy ? (autoTune ? 'Searching settings…' : 'Meshing…') : allEdits.length ? `Re-run with ${allEdits.length} line edit(s)` : 'Run mesh'}
          </button>
          <button onClick={undoMesh} disabled={busy || !run} title="Show the floor without any mesh. Runs stay in the history; the next Run mesh starts fresh (no line edits, no parent run).">
            Undo mesh (start fresh)
          </button>
          {error && <p className="error-inline">{error}</p>}
          <CopyMeshPanel floorId={floorId} onCopied={meshCopied} disabled={busy} />
          <RunHistory runs={runs} selectedId={selectedId} onSelect={setSelectedId}
                      compareIds={compareIds} onToggleCompare={toggleCompare} onDelete={deleteRun} />
          <ComparePanel data={compare} onClose={() => { setCompare(null); setCompareIds([]) }} />
          <LayerTogglePanel layers={layers} onChange={setLayers} counts={counts} />
          <ShellInfoPanel shell={hovered} floor={floor} />
          <IssuePanel rejections={floor.rejections || []} warnings={floor.validation_warnings || []} />
        </aside>
        <div className="workcol">
          <main ref={mainRef}>
            {mainSize.width > 0 && mainSize.height > 0 && (
              <PlanCanvas
                key={floor.id}
                floor={floor}
                width={Math.max(mainSize.width, 320)}
                height={Math.max(mainSize.height, 360)}
                layers={{ ...layers, shells: layers.shells && !showMesh }}  /* the mesh replaces the coarse fill */
                onHoverShell={setHovered}
                mesh={showMesh ? run : null}
                editAxis={editAxis}
                editType={editType}
                onPickLine={(e) => setPending((p) => [...p, e])}
                lineEdits={allEdits}
              />
            )}
          </main>
          {run && <RunReport key={run.id} run={run} />}
        </div>
      </div>
    </div>
  )
}
