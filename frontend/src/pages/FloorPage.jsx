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
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api } from '../lib/api.js'
import useElementSize from '../lib/useElementSize.js'
import PlanCanvas from '../components/PlanCanvas.jsx'
import LayerTogglePanel from '../components/LayerTogglePanel.jsx'
import ShellInfoPanel from '../components/ShellInfoPanel.jsx'
import IssuePanel from '../components/IssuePanel.jsx'
import MeshParamsForm, { DEFAULT_PARAMS } from '../components/MeshParamsForm.jsx'
import CopyMeshPanel from '../components/CopyMeshPanel.jsx'
import { runParams } from '../lib/meshParams.js'
import ColumnPanel from '../components/ColumnPanel.jsx'
import OpeningPanel from '../components/OpeningPanel.jsx'
import { defaultTicks, offered, toggleTick } from '../lib/openings.js'
import RunProgress from '../components/RunProgress.jsx'
import ColumnAdvice from '../components/ColumnAdvice.jsx'
import SlabTypesPanel from '../components/SlabTypesPanel.jsx'
import { columnExclusions, shownColumns, suspectColumns } from '../lib/columns.js'
import { defaultOffSections, leftOutUids, nothingToMesh, offOfRun, slabExclusions, toggle } from '../lib/slabTypes.js'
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
  const [columnList, setColumnList] = useState(null)      // the P3D columns of this level, when a P3D export is loaded
  const [columnSource, setColumnSource] = useState('GRAVITY')
  const [openingList, setOpeningList] = useState(null)    // the openings of this level, when an ETABS text model is loaded
  const [ticked, setTicked] = useState([])                // the openings the next run cuts out (not taken from the shown run)
  const [slabOff, setSlabOff] = useState({ sections: [], uids: [] })   // slabs the next run does not mesh
  const [pickingSlab, setPickingSlab] = useState(false)
  const [keptColumns, setKeptColumns] = useState([])      // dummy column sections he unticked
  const [job, setJob] = useState(null)                    // the run that is working now (it can be on another level)
  const [starting, setStarting] = useState(false)
  const [cancelling, setCancelling] = useState(false)
  const [note, setNote] = useState(null)
  const busy = starting || !!job
  const [params, setParams] = useState(DEFAULT_PARAMS)
  const [autoTune, setAutoTune] = useState(true)
  const [pending, setPending] = useState([])
  const [editAxis, setEditAxis] = useState(null)
  const [editType, setEditType] = useState('ADD')
  const [compareIds, setCompareIds] = useState([])
  const [compare, setCompare] = useState(null)
  const [hovered, setHovered] = useState(null)
  const [layers, setLayers] = useState({ shells: true, walls: true, beams: true, columns: true, leftout: true, openings: true, mesh: true })
  const sentEdits = useRef([])       // the line edits the working run was started with
  const [mainRef, mainSize] = useElementSize()

  const loadRuns = useCallback(() => api.runs(floorId).then((d) => { setRuns(d.runs); return d.runs }), [floorId])

  // floor + history on entry; same stale-response guard as the Phase 2 viewer
  useEffect(() => {
    let cancelled = false
    setFloor(null); setOpeningList(null); setTicked([]); setRun(null); setSelectedId(null); setError(null); setNote(null); setJob(null); setCancelling(false); setPending([]); setCompare(null); setCompareIds([])
    setPickingSlab(false); setKeptColumns([])
    Promise.all([api.floor(floorId), api.runs(floorId), api.activeJob()])
      .then(([f, r, j]) => {
        if (cancelled) return
        setFloor(f.floor)
        setColumnList(f.column_list)
        setOpeningList(f.opening_list)
        setTicked(defaultTicks(f.opening_list))
        setColumnSource(f.column_list?.has_story ? 'P3D' : 'GRAVITY')
        setJob(j.job)          // a run started before this page was opened
        setRuns(r.runs)
        const firstOk = r.runs.find((x) => x.status === 'SUCCEEDED')
        setSlabOff(offOfRun(firstOk?.params) || { sections: defaultOffSections(f.floor), uids: [] })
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

  // ask for the job's state until it ends, then show its run
  const jobId = job?.id
  useEffect(() => {
    if (!jobId) return undefined
    let stopped = false
    let timer = null
    async function ask() {
      try {
        const { job: j } = await api.job(jobId)
        if (stopped) return
        if (j.state === 'RUNNING') { setJob(j); timer = setTimeout(ask, 2000); return }
        await finished(j)
      } catch (e) {
        if (stopped) return
        if (e.status === 0) { setError(e.message); timer = setTimeout(ask, 4000); return }      // server away for a moment: keep asking
        setError(e.status === 404 ? 'The server was restarted and the run was lost. Start it again.' : e.message)
        setJob(null); setCancelling(false)
      }
    }
    async function finished(j) {
      setError(null)
      if (j.state === 'FAILED') setError(j.error)
      if (j.state === 'CANCELLED') setNote(`Run on ${j.story_label} cancelled.`)
      if (j.state === 'DONE' && j.floor_id === Number(floorId)) {
        await loadRuns()
        if (stopped) return
        setPending((p) => p.filter((e) => !sentEdits.current.includes(e)))      // edits picked while it worked stay
        setSelectedId(j.run_id)
      }
      if (!stopped) { setJob(null); setCancelling(false) }
    }
    timer = setTimeout(ask, 1000)
    return () => { stopped = true; clearTimeout(timer) }
  }, [jobId, floorId, loadRuns])

  const shown = useMemo(() => floor && shownColumns({ floor, list: columnList, source: columnSource, excludeDrift: params.exclude_drift, kept: keptColumns, run }),
    [floor, columnList, columnSource, params.exclude_drift, keptColumns, run])

  // the columns of the chosen source, and which slabs the next run leaves out
  const sourceColumns = useMemo(() => (columnSource === 'P3D' && columnList?.has_story ? columnList.columns : floor?.plan_columns) || [],
    [floor, columnList, columnSource])
  const suspects = useMemo(() => suspectColumns(sourceColumns), [sourceColumns])
  const offShells = useMemo(() => (floor ? leftOutUids(floor, slabOff.sections, slabOff.uids) : new Set()), [floor, slabOff])

  const inherited = useMemo(() => (run && run.line_edits) || [], [run])
  const allEdits = useMemo(() => [...inherited, ...pending], [inherited, pending])

  async function startRun() {
    setStarting(true); setError(null); setNote(null)
    sentEdits.current = pending
    try {
      const body = {
        auto_tune: autoTune,
        column_source: columnSource,
        openings: ticked,
        opening_list_id: openingList?.id ?? null,
        parent_run_id: allEdits.length && run ? run.id : null,
        params: runParams(params, allEdits, { ...slabExclusions(floor, slabOff.sections, slabOff.uids),
          columns: columnExclusions(sourceColumns, { excludeDrift: params.exclude_drift, kept: keptColumns }) }),
      }
      const d = await api.startJob(floorId, body)
      setJob(d.job)        // also when another level was opened meanwhile: the page shows a run of any level
    } catch (e) {
      setError(e.message)
    } finally {
      setStarting(false)
    }
  }

  async function cancelRun() {
    setCancelling(true)
    try {
      await api.cancelJob(job.id)          // the next answer of the job says CANCELLED
    } catch (e) {
      setError(e.message)
      setCancelling(false)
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
    columns: shown.used.length,
    leftout: shown.leftOut.length,
    openings: offered(openingList).length,
    mesh: run && run.elements ? run.elements.length : 0,
  }
  const showMesh = layers.mesh && run && run.status === 'SUCCEEDED'
  const noSlab = nothingToMesh(floor, slabOff.sections, slabOff.uids)
  const advice = suspects.length > 0 && (
    <ColumnAdvice groups={suspects} excludeDrift={params.exclude_drift} onExcludeDrift={(v) => setParams({ ...params, exclude_drift: v })}
                  kept={keptColumns} onKept={setKeptColumns} disabled={busy} />
  )
  const suspectCount = suspects.reduce((n, g) => n + g.count, 0)

  return (
    <div className="page">
      <p className="crumbs"><Link to="/">Projects</Link> / <Link to={`/projects/${floor.project_id}`}>project</Link> / {floor.story_label}
        <span className="muted"> · {floor.source_filename}</span></p>
      <div className="layout wide">
        <aside>
          <ColumnPanel floor={floor} list={columnList} source={columnSource} onSource={setColumnSource} shown={shown} disabled={busy}>
            {runs.length > 0 && advice && (
              <details>
                <summary className="small">DriftRecorder / dummy columns: tick = leave out ({suspectCount})</summary>
                {advice}
              </details>
            )}
          </ColumnPanel>
          <SlabTypesPanel floor={floor} value={slabOff} onChange={setSlabOff} run={run} disabled={busy}
                          picking={pickingSlab} onPicking={(on) => { setPickingSlab(on); if (on) setEditAxis(null) }} />
          <OpeningPanel floor={floor} list={openingList} ticked={ticked} onTicked={setTicked} run={run} disabled={busy} />
          <div className="panel runbox">
            {runs.length === 0 && advice && (
              <>
                <p className="small">{suspectCount} column(s) look like DriftRecorder or dummy columns. Remove them before you mesh: the ticked ones are left out.</p>
                {advice}
              </>
            )}
            <button className="primary" onClick={startRun} disabled={busy || noSlab}>
              {allEdits.length ? `Re-run with ${allEdits.length} line edit(s)` : 'Run mesh'}
            </button>
            {noSlab && <p className="error-inline">Every slab is left out: tick at least one to mesh.</p>}
            {job && <RunProgress job={job} onCancel={cancelRun} cancelling={cancelling} />}
            {note && !job && <p className="muted small">{note}</p>}
            {error && <p className="error-inline">{error}</p>}
            <button onClick={undoMesh} disabled={busy || !run} title="Show the floor without any mesh. Runs stay in the history; the next Run mesh starts fresh (no line edits, no parent run).">
              Undo mesh (start fresh)
            </button>
          </div>
          <MeshParamsForm value={params} onChange={setParams} autoTune={autoTune} onAutoTune={setAutoTune} disabled={busy} />
          <LineEditPanel editAxis={editAxis} setEditAxis={(a) => { setEditAxis(a); if (a) setPickingSlab(false) }} editType={editType} setEditType={setEditType}
                         pending={pending} onRemovePending={(k) => setPending((p) => p.filter((_, i) => i !== k))}
                         inherited={inherited} />
          <CopyMeshPanel floorId={floorId} onCopied={meshCopied} disabled={busy} />
          <RunHistory runs={runs} selectedId={selectedId} onSelect={setSelectedId}
                      compareIds={compareIds} onToggleCompare={toggleCompare} onDelete={deleteRun} locked={busy} />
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
                layers={layers}      /* the slab stays under the mesh: where it shows, the slab is not meshed */
                onHoverShell={setHovered}
                mesh={showMesh ? run : null}
                columns={shown.used}
                leftOut={shown.leftOut}
                editAxis={editAxis}
                editType={editType}
                onPickLine={(e) => setPending((p) => [...p, e])}
                lineEdits={allEdits}
                openings={offered(openingList)}
                ticked={ticked}
                onToggleOpening={busy ? null : (uid) => setTicked((t) => toggleTick(t, uid))}
                offShells={offShells}
                onPickShell={pickingSlab && !busy ? (shell) => {
                  if (!slabOff.sections.includes(shell.section || 'no section')) setSlabOff((v) => ({ ...v, uids: toggle(v.uids, String(shell.uid)) }))
                } : null}
              />
            )}
          </main>
          {run && <RunReport key={run.id} run={run} />}
        </div>
      </div>
    </div>
  )
}
