// ---------------------------------------------------------------------------
// PlanCanvas.jsx  -  the read-only plan view (Roadmap Phase 2)
//
// Draws one parsed floor: coarse slab shells, wall segments, column points.
// Supports fit / pan / zoom and hover-to-inspect. It draws only - it never
// changes the floor data.
//
// LAYER ORDER MATTERS AND IS NOT COSMETIC.
// Konva paints layers in the order they appear. Shells are painted first
// because they are the background; walls and columns are painted over them
// because they are the constraints the mesh has to honour. Reverse the order
// and the walls disappear under the slab fill - which looks like "the parser
// lost my walls" rather than "I drew them in the wrong order".
// ---------------------------------------------------------------------------

import { useMemo, useRef, useState, useEffect } from 'react'
import { Stage, Layer, Line, Circle, Rect } from 'react-konva'
import {
  fitToBox, worldToScreen, screenToWorld, zoomAt, panBy,
} from '../lib/viewTransform.js'
import { openingAt } from '../lib/openings.js'
import { buildPointIndex, shellToScreenPoints, findShellAt, meshToScreen, sectionColor } from '../lib/floorGeometry.js'

// Colours kept in one object so the mesh overlay in Phase 4 can match them.
const COLOR = {
  shellFill: '#dfe7f0',
  shellStroke: '#7a90a8',
  shellHover: '#ffd9a0',
  wall: '#c0392b',
  beam: '#8e44ad',
  column: '#1a6b1a',
  leftOut: '#d9730d',
  recorder: '#9aa3ae',
  boundary: '#334',
  mesh: '#2b4a6f',
  editAdd: '#0a8f3c',
  editRemove: '#c0392b',
  openingOn: '#223',
  openingOff: '#8a94a6',
  shellOff: '#d4d6da',
}

export default function PlanCanvas({
  floor,          // canonical floor JSON
  width,          // viewport width in pixels
  height,         // viewport height in pixels
  layers,         // { shells, walls, beams, columns } booleans
  onHoverShell,   // callback(shell | null)
  mesh = null,    // Phase 4: a stored mesh run {nodes, elements} drawn over the slab
  editAxis = null,      // 'X' | 'Y' | null - when set, a click proposes a line edit
  editType = 'ADD',
  onPickLine = null,    // callback({ axis, coordinate, edit_type })
  columns = floor.plan_columns,   // the columns the mesh uses (solid dots)
  leftOut = [],         // columns that are not used (hollow rings; grey = recorder frames)
  lineEdits = [],       // pending + stored edits, drawn as dashed full-span lines
  openings = [],        // slab openings of this level {uid, vertices, area}
  ticked = [],          // the uids that the next run cuts out
  onToggleOpening = null,   // callback(uid); null = a click changes nothing
  offShells = new Set(),    // uids of the slabs that are not meshed: faded, never hidden
  onPickShell = null,       // callback(shell) - when set, a click picks a slab part
}) {
  // ---- view state -------------------------------------------------------
  // `view` is the ONLY state that pan and zoom touch. The floor data is never
  // modified, which is what makes this component genuinely read-only.
  const [view, setView] = useState(() => fitToBox(floor.bbox, width, height))

  // Re-fit whenever a different floor is chosen or the window is resized.
  // Without this, switching from a 2000 in floor to a 4000 in floor leaves the
  // old scale in place and the new floor renders half off-screen.
  useEffect(() => {
    setView(fitToBox(floor.bbox, width, height))
  }, [floor, width, height])

  const stageRef = useRef(null)
  const dragRef = useRef(null)          // last mouse position while panning
  const [hovered, setHovered] = useState(null)

  // `panning` duplicates "is dragRef set?" in STATE, on purpose.
  //
  // dragRef is a ref because the mouse position changes on every mouse event
  // and nothing on screen reads the position itself - putting it in state
  // would re-render per event for a value nobody displays.
  //
  // But the CURSOR does need to change, and changing a ref never triggers a
  // re-render. The first version of this file read `dragRef.current` directly
  // in the style prop, so the grabbing cursor never appeared: the value was
  // correct and React was never told to repaint. One boolean in state, flipped
  // twice per drag rather than sixty times a second, is the fix.
  const [panning, setPanning] = useState(false)

  // ---- derived data -----------------------------------------------------
  // useMemo caches the point lookup so it is rebuilt only when the floor
  // changes - not on every pan frame.
  const pointIndex = useMemo(() => buildPointIndex(floor), [floor])

  // Shell outlines in screen pixels. This DOES depend on `view`, so it is
  // recomputed on pan and zoom - which is correct, and cheap at a few hundred
  // shells. If a floor ever had 100k shells this is the line to revisit.
  const shellPolys = useMemo(() => {
    return floor.shells
      .map((s) => ({ shell: s, pts: shellToScreenPoints(s, pointIndex, view) }))
      .filter((r) => r.pts !== null)
  }, [floor, pointIndex, view])

  const segLines = useMemo(() => floor.plan_segments.map((g) => {
    const [x1, y1] = worldToScreen(g.x1, g.y1, view)
    const [x2, y2] = worldToScreen(g.x2, g.y2, view)
    return { seg: g, pts: [x1, y1, x2, y2] }
  }), [floor, view])

  const colDots = useMemo(() => columns.map((c) => {
    const [x, y] = worldToScreen(c.x, c.y, view)
    return { col: c, x, y }
  }), [columns, view])

  const leftDots = useMemo(() => leftOut.map((c) => {
    const [x, y] = worldToScreen(c.x, c.y, view)
    return { col: c, x, y }
  }), [leftOut, view])

  const openingPolys = useMemo(() => openings.map((o) => ({
    uid: o.uid, on: ticked.includes(o.uid), pts: o.vertices.flatMap(([x, y]) => worldToScreen(x, y, view)),
  })), [openings, ticked, view])

  const meshPolys = useMemo(() => meshToScreen(mesh, view), [mesh, view])

  // Line edits are full-span: draw each across the whole floor box.
  const editLines = useMemo(() => lineEdits.map((e, k) => {
    const b = floor.bbox
    const pts = e.axis === 'X'
      ? [...worldToScreen(e.coordinate, b.y_min, view), ...worldToScreen(e.coordinate, b.y_max, view)]
      : [...worldToScreen(b.x_min, e.coordinate, view), ...worldToScreen(b.x_max, e.coordinate, view)]
    return { key: `${e.axis}-${e.coordinate}-${e.edit_type}-${k}`, pts, edit: e }
  }), [lineEdits, floor, view])

  const boundary = useMemo(() => {
    const b = floor.bbox
    const [x1, y1] = worldToScreen(b.x_min, b.y_max, view)   // top-left
    const [x2, y2] = worldToScreen(b.x_max, b.y_min, view)   // bottom-right
    return { x: x1, y: y1, w: x2 - x1, h: y2 - y1 }
  }, [floor, view])

  // ---- interaction ------------------------------------------------------

  // Zoom on wheel, about the cursor. e.evt.preventDefault() stops the browser
  // from scrolling the page at the same time.
  function handleWheel(e) {
    e.evt.preventDefault()
    const stage = stageRef.current
    const pos = stage.getPointerPosition()
    if (!pos) return
    // deltaY is negative when scrolling up (zoom in) on every major browser.
    const factor = e.evt.deltaY < 0 ? 1.12 : 1 / 1.12
    setView((v) => zoomAt(v, pos.x, pos.y, factor))
  }

  // A CLICK and a DRAG both start with mousedown. They are told apart on
  // mouseup by how far the mouse moved: under 4 px is a click (propose a line
  // edit), more is a pan. Without this, every pan would also add a line.
  const downRef = useRef(null)

  function handleMouseDown(e) {
    dragRef.current = { x: e.evt.clientX, y: e.evt.clientY }
    downRef.current = { x: e.evt.clientX, y: e.evt.clientY }
    setPanning(true)
  }

  function handleMouseUp(e) {
    const start = downRef.current
    dragRef.current = null
    downRef.current = null
    setPanning(false)
    const picking = editAxis && onPickLine
    const slab = !editAxis && onPickShell
    const toggling = !editAxis && onToggleOpening && layers.openings && !slab     // picking a line or a slab part wins over ticking an opening
    if (!start || !(picking || toggling || slab)) return
    const moved = Math.hypot(e.evt.clientX - start.x, e.evt.clientY - start.y)
    if (moved > 4) return
    const pos = stageRef.current.getPointerPosition()
    if (!pos) return
    const w = screenToWorld(pos.x, pos.y, view)
    if (slab) {
      const hit = findShellAt(w.x, w.y, floor, pointIndex)
      if (hit) onPickShell(hit)
      return
    }
    if (toggling) {
      const hit = openingAt(openings, w.x, w.y)
      if (hit) onToggleOpening(hit.uid)
      return
    }
    // round to 0.1 in - nobody means 1234.5678 in, and it keeps edits readable
    const coordinate = Math.round((editAxis === 'X' ? w.x : w.y) * 10) / 10
    onPickLine({ axis: editAxis, coordinate, edit_type: editType })
  }

  function handleMouseMove(e) {
    // PANNING takes priority over hovering: while the button is held we are
    // dragging the drawing, not inspecting it.
    if (dragRef.current) {
      const dx = e.evt.clientX - dragRef.current.x
      const dy = e.evt.clientY - dragRef.current.y
      dragRef.current = { x: e.evt.clientX, y: e.evt.clientY }
      setView((v) => panBy(v, dx, dy))
      return
    }

    // HOVER: convert the cursor back to inches, then hit-test in WORLD space.
    // Hit-testing in world space rather than screen space means the result does
    // not change with zoom level, and the same function is reusable by the mesh
    // engine's parent lookup.
    const stage = stageRef.current
    const pos = stage.getPointerPosition()
    if (!pos) return
    const w = screenToWorld(pos.x, pos.y, view)
    const hit = findShellAt(w.x, w.y, floor, pointIndex)
    if ((hit && hit.uid) !== (hovered && hovered.uid)) {
      setHovered(hit)
      if (onHoverShell) onHoverShell(hit)
    }
  }

  function handleMouseLeave() {
    dragRef.current = null
    setPanning(false)
    setHovered(null)
    if (onHoverShell) onHoverShell(null)
  }

  return (
    <Stage
      ref={stageRef}
      width={width}
      height={height}
      onWheel={handleWheel}
      onMouseDown={handleMouseDown}
      onMouseUp={handleMouseUp}
      onMouseMove={handleMouseMove}
      onMouseLeave={handleMouseLeave}
      style={{ cursor: panning ? 'grabbing' : editAxis ? (editAxis === 'X' ? 'col-resize' : 'row-resize') : onPickShell ? 'pointer' : 'crosshair', background: '#fbfbfd' }}
    >
      {/* Layer 1 - the bounding box of the parsed floor. Drawn first so it
          sits behind everything. It is a sanity check as much as a decoration:
          if the plan does not sit inside this rectangle, the parser's cached
          bbox disagrees with its own point list. */}
      <Layer listening={false}>
        <Rect
          x={boundary.x} y={boundary.y} width={boundary.w} height={boundary.h}
          stroke={COLOR.boundary} strokeWidth={1} dash={[6, 4]} opacity={0.5}
        />
      </Layer>

      {/* Layer 2 - coarse slab shells. */}
      {(layers.shells || layers.openings) && (
        <Layer listening={false}>
          {layers.shells && shellPolys.map(({ shell, pts }) => (
            <Line
              key={shell.uid}
              points={pts}
              closed
              fill={hovered && hovered.uid === shell.uid ? COLOR.shellHover : offShells.has(shell.uid) ? COLOR.shellOff : COLOR.shellFill}
              stroke={COLOR.shellStroke}
              dash={offShells.has(shell.uid) ? [4, 4] : undefined}
              strokeWidth={0.8}
              // strokeScaleEnabled is irrelevant here because we transform the
              // points ourselves rather than scaling the layer - line widths
              // are already in true pixels and stay constant at any zoom.
            />
          ))}
          {/* ticked openings are holes in the slab: white, under the mesh */}
          {layers.openings && openingPolys.filter((o) => o.on).map((o) => (
            <Line key={`o${o.uid}`} points={o.pts} closed fill="#fff" />
          ))}
        </Layer>
      )}

      {/* Layer 2b - the refined mesh, filled by inherited section. Above the
          coarse slab (it replaces it) and below the walls and columns (they
          are what the mesh must honour, so they stay visible on top). */}
      {mesh && (
        <Layer listening={false}>
          {meshPolys.map(({ el, pts }) => (
            <Line key={`m${el.local_uid}`} points={pts} closed
                  fill={sectionColor(el.section)} stroke={COLOR.mesh} strokeWidth={0.7} opacity={0.95} />
          ))}
        </Layer>
      )}

      {/* Layer 3 - wall and beam segments: the forced lines the mesh must
          lay an edge along. */}
      <Layer listening={false}>
        {/* opening outlines: above the mesh, under the walls */}
        {layers.openings && openingPolys.map((o) => (
          <Line key={`o${o.uid}`} points={o.pts} closed dash={o.on ? [6, 3] : [3, 3]}
                stroke={o.on ? COLOR.openingOn : COLOR.openingOff} strokeWidth={o.on ? 1.4 : 0.8} />
        ))}
        {segLines.map(({ seg, pts }) => {
          const show = seg.kind === 'WALL' ? layers.walls : layers.beams
          if (!show) return null
          return (
            <Line
              key={`${seg.kind}-${seg.uid}`}
              points={pts}
              stroke={seg.kind === 'WALL' ? COLOR.wall : COLOR.beam}
              strokeWidth={2.5}
              lineCap="round"
            />
          )
        })}
      </Layer>

      {/* Layer 3b - columns that are left out: shown, never dropped silently. */}
      {layers.leftout && leftDots.length > 0 && (
        <Layer listening={false}>
          {leftDots.map(({ col, x, y }, k) => (
            <Circle key={k} x={x} y={y} radius={col.recorder ? 3 : 4.5}
                    stroke={col.recorder ? COLOR.recorder : COLOR.leftOut} strokeWidth={1.6} />
          ))}
        </Layer>
      )}

      {/* Layer 4 - column plan points: forced nodes. Drawn last so they are
          never hidden by a slab fill. */}
      {layers.columns && (
        <Layer listening={false}>
          {colDots.map(({ col, x, y }) => (
            <Circle key={col.uid} x={x} y={y} radius={3.2}
                    fill={COLOR.column} stroke="#fff" strokeWidth={0.6} />
          ))}
        </Layer>
      )}

      {/* Layer 5 - line edits (Phase 4): green = add, red = remove. */}
      {editLines.length > 0 && (
        <Layer listening={false}>
          {editLines.map(({ key, pts, edit }) => (
            <Line key={key} points={pts} dash={[8, 5]} strokeWidth={1.6}
                  stroke={edit.edit_type === 'ADD' ? COLOR.editAdd : COLOR.editRemove} />
          ))}
        </Layer>
      )}
    </Stage>
  )
}
