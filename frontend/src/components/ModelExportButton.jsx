// The csi-model/1 file of a run, for the CSI bridge. When the run cannot be
// exported, every reason is listed here instead of a download.
import { useState } from 'react'
import { api } from '../lib/api.js'

const SHOWN = 30

export default function ModelExportButton({ run }) {
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(null)      // { message, reasons }

  async function download() {
    setBusy(true)
    setFailed(null)
    try {
      const model = await api.etabsModel(run.id)
      const url = URL.createObjectURL(new Blob([JSON.stringify(model, null, 1)], { type: 'application/json' }))
      const a = document.createElement('a')
      a.href = url
      const story = (model.areas[0]?.story || 'floor').replace(/[^A-Za-z0-9]+/g, '_')
      a.download = `mesh_${story}_run${run.id}.csi.json`
      a.click()
      URL.revokeObjectURL(url)
    } catch (e) {
      setFailed({ message: e.message, reasons: Array.isArray(e.details) ? e.details : [] })
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <button onClick={download} disabled={busy} title="A file for the CSI bridge. Not tested in ETABS.">
        {busy ? 'Checking…' : 'Export ETABS model (.json)'}
      </button>
      {failed && (
        <div role="alert" style={{ flexBasis: '100%' }}>
          <p>{failed.message}</p>
          <ul className="issues warned">
            {failed.reasons.slice(0, SHOWN).map((r) => <li key={r}>{r}</li>)}
            {failed.reasons.length > SHOWN && <li>… and {failed.reasons.length - SHOWN} more</li>}
          </ul>
        </div>
      )}
    </>
  )
}
