// ---------------------------------------------------------------------------
// DemoPage.jsx  -  the no-login, no-backend viewer (was App.jsx in Phase 2).
// Reads static fixture files from public/fixtures so the canvas can be shown
// without a database. The real app is the floor workspace (FloorPage.jsx).
//
// STATE OWNERSHIP, stated once so the rest of the app can be read quickly:
//
//   App owns   : which floor file is selected, the floor data itself,
//                which layers are visible, which shell is hovered.
//   PlanCanvas owns : the pan/zoom view, and nothing else.
//
// The split is deliberate. Layer visibility and hover are needed by the side
// panels as well as the canvas, so they live above both. Pan/zoom is needed
// only inside the canvas, so pushing it up to App would make every mouse-move
// re-render the panels for no reason.
// ---------------------------------------------------------------------------

import { useEffect, useState } from 'react'
import PlanCanvas from '../components/PlanCanvas.jsx'
import LayerTogglePanel from '../components/LayerTogglePanel.jsx'
import ShellInfoPanel from '../components/ShellInfoPanel.jsx'
import FloorPicker from '../components/FloorPicker.jsx'
import IssuePanel from '../components/IssuePanel.jsx'
import useElementSize from '../lib/useElementSize.js'

// Phase 2 scaffolding: a hard-coded list of the fixture files in public/.
// Replaced by a real API call in Phase 1/5.
const FILES = [
  { file: 'gravity_p03.json',    label: 'P03 - Gravity model (INPUT, 13 slabs)' },
  { file: 'target_p03.json',     label: 'P03 - P3D model (hand-made mesh, 295)' },
  { file: 'gravity_l02.json',    label: 'L02 - Gravity model (INPUT, 10 slabs)' },
  { file: 'target_l02.json',     label: 'L02 - P3D model (hand-made mesh, 196)' },
  { file: 'gravity_l06_t3.json', label: 'L06 (T3) - Gravity model (INPUT, 3 slabs)' },
  { file: 'target_l06_t3.json',  label: 'L06 (T3) - P3D model (hand-made mesh, 64)' },
]

// The canvas no longer has a fixed size - it fills whatever the <main> element
// gives it. These are only floors, so a very narrow window still gets a usable
// drawing instead of a sliver.
const MIN_W = 320
const MIN_H = 360

export default function DemoPage() {
  const [selected, setSelected] = useState(FILES[0].file)
  const [floor, setFloor] = useState(null)
  const [error, setError] = useState(null)
  const [hovered, setHovered] = useState(null)
  const [layers, setLayers] = useState({
    shells: true, walls: true, beams: true, columns: true,
  })

  // Measure <main> and hand its size to the canvas. See useElementSize.js for
  // why a canvas cannot just be sized with CSS.
  const [mainRef, mainSize] = useElementSize()
  const canvasW = Math.max(mainSize.width, MIN_W)
  const canvasH = Math.max(mainSize.height, MIN_H)
  const measured = mainSize.width > 0 && mainSize.height > 0

  // Load the selected fixture.
  //
  // `cancelled` is the guard against a race: if the user switches floors twice
  // quickly, the FIRST fetch can resolve AFTER the second and overwrite the
  // newer floor with the older one. The cleanup function flips the flag so a
  // stale response is discarded instead of applied.
  //
  // WITHOUT the guard:  pick L02, pick P04, slow network -> P04 renders, then
  //                     L02 arrives late and replaces it. Looks like a random
  //                     bug and is very hard to reproduce.
  // WITH the guard:     the late response is dropped.
  useEffect(() => {
    let cancelled = false
    setFloor(null)
    setError(null)
    setHovered(null)

    fetch(`fixtures/${selected}`)
      .then((r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status} loading ${selected}`)
        return r.json()
      })
      .then((data) => { if (!cancelled) setFloor(data) })
      .catch((e) => { if (!cancelled) setError(e.message) })

    return () => { cancelled = true }
  }, [selected])

  const meta = floor && {
    story_label: floor.story_label,
    story_elev_z: floor.story_elev_z,
    source_filename: floor.source_filename,
    rejections: floor.rejections,
  }

  const counts = floor
    ? {
        shells: floor.shells.length,
        walls: floor.plan_segments.filter((s) => s.kind === 'WALL').length,
        beams: floor.plan_segments.filter((s) => s.kind === 'BEAM').length,
        columns: floor.plan_columns.length,
      }
    : { shells: 0, walls: 0, beams: 0, columns: 0 }

  return (
    <div className="page">
      <p className="sub">Demo viewer · static fixtures, no login · scroll to zoom, drag to pan</p>

      <div className="layout">
        <aside>
          <FloorPicker files={FILES} value={selected} onChange={setSelected} meta={meta} />
          <LayerTogglePanel layers={layers} onChange={setLayers} counts={counts} />
          {floor && <ShellInfoPanel shell={hovered} floor={floor} />}
          {floor && (
            <IssuePanel
              rejections={floor.rejections || []}
              /* `|| []` because schema_version 1.0 fixtures had no
                 validation_warnings key. A viewer that crashes on an older
                 file is worse than one that shows an empty list. */
              warnings={floor.validation_warnings || []}
            />
          )}
        </aside>

        <main ref={mainRef}>
          {error && <div className="error">Could not load floor: {error}</div>}
          {!floor && !error && <div className="loading">Loading floor…</div>}
          {/* Wait for the first measurement. Rendering at 0 x 0 and then
              resizing makes the fit calculation run twice and the plan visibly
              jump on load. */}
          {floor && measured && (
            <PlanCanvas
              key={selected}       /* force a fresh canvas per floor */
              floor={floor}
              width={canvasW}
              height={canvasH}
              layers={layers}
              onHoverShell={setHovered}
            />
          )}
        </main>
      </div>
    </div>
  )
}
