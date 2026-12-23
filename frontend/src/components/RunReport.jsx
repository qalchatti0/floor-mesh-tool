// ---------------------------------------------------------------------------
// RunReport.jsx - what the engine measured about one run, and the two things
// you can do with it: ask for a plain-English explanation, or export it.
//
// Every number here is MEASURED on the output by the engine, not assumed -
// "columns on a node" is counted by looking for a node at each column.
// ---------------------------------------------------------------------------
import { useState } from 'react'
import { api } from '../lib/api.js'
import { clock } from '../lib/columns.js'
import { mappingText } from '../lib/copyMesh.js'
import ModelExportButton from './ModelExportButton.jsx'

function Check({ ok, children }) {
  return <li className={ok ? 'pass' : 'fail'}>{ok ? '✓' : '✗'} {children}</li>
}

export default function RunReport({ run }) {
  const [explain, setExplain] = useState({ busy: false, text: run.explanation || null, provider: run.explanation_provider || null })
  if (run.status !== 'SUCCEEDED') {
    return (
      <div className="panel">
        <h3>Run #{run.id}</h3>
        <p className="error-inline">{run.status}: {run.rejection_reason}</p>
      </div>
    )
  }
  const m = run.metrics
  const warns = run.validation_warnings || []

  async function askAI() {
    setExplain({ busy: true, text: null, provider: null })
    try {
      const d = await api.explain(run.id)
      setExplain({ busy: false, text: d.explanation, provider: d.provider })
    } catch (e) {
      setExplain({ busy: false, text: null, provider: 'error: ' + e.message })
    }
  }

  return (
    <div className="panel">
      <h3>Run #{run.id} · {m.element_count} elements</h3>
      <ul className="checks">
        <Check ok={m.columns_on_node === m.columns_total}>columns on a node: {m.columns_on_node} of {m.columns_total}</Check>
        <Check ok={m.segments_fully_on_edges === m.segments_total}>walls/beams along mesh edges: {m.segments_fully_on_edges} of {m.segments_total}</Check>
        <Check ok={m.bad_elements === 0}>folded elements: {m.bad_elements}</Check>
        <Check ok={Math.abs(m.area_error) <= 0.03}>mesh area vs slab: {(m.area_error * 100).toFixed(2)}%</Check>
        <Check ok={m.min_angle_deg >= 12}>sharpest corner: {Math.round(m.min_angle_deg)}°</Check>
      </ul>
      {m.broken_rules && (m.broken_rules.length === 0
        ? <p className="ok-inline"><b>Every mesh rule passes.</b></p>
        : <><h4 className="bad">Rules broken ({m.broken_rules.length})</h4><ul className="issues rejected">{m.broken_rules.map((t) => <li key={t}>{t}</li>)}</ul></>)}
      <dl className="kv">
        {m.column_bays > 0 && <><dt>Bays</dt><dd>{m.split_bays} of {m.column_bays} column bays are split</dd></>}
        {run.params.columns && <><dt>Columns</dt><dd className="wrap">{run.params.columns.source === 'P3D' ? `P3D model: ${run.params.columns.source_filename}` : 'Gravity model'}</dd></>}
        {run.params.run_seconds && <><dt>Time</dt><dd>{clock(run.params.run_seconds)}</dd></>}
        <dt>Settings</dt><dd>h {run.params.target_size} in · s {run.params.snap_tol} in · wall {run.params.wall_snap_tol} in</dd>
        <dt>Engine</dt><dd>{run.engine_version}{run.auto_tuned ? ' · auto-tuned' : ''}</dd>
        {run.tuning && <><dt>Search</dt><dd>{run.tuning.trials.length} settings tried, {run.tuning.passed_all_rules ? 'best one passes every rule' : 'none passed every rule - least-bad shown'}</dd></>}
      </dl>
      <div className="btnrow">
        <a className="button" href={api.exportUrl(run.id)}>Export ETABS tables (.xlsx)</a>
        <ModelExportButton key={run.id} run={run} />
        <button onClick={askAI} disabled={explain.busy}>{explain.busy ? 'Asking…' : 'Explain in plain English'}</button>
      </div>
      {explain.text && <p className="ai">{explain.text}<span className="muted small"> — {explain.provider}</span></p>}
      {!explain.text && explain.provider && <p className="muted small">No AI answer ({explain.provider}). The warnings below are the full story.</p>}
      <h4>{warns.length} warning(s)</h4>
      {warns.length > 0 && (
        <ul className="issues warned">
          {warns.slice(0, 40).map((w, k) => <li key={k}><b>{w.kind} {w.uid}</b> — {w.reason}</li>)}
          {warns.length > 40 && <li>… and {warns.length - 40} more</li>}
        </ul>
      )}
    </div>
  )
}
