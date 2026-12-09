// ---------------------------------------------------------------------------
// useElementSize.js
//
// Reports the live pixel size of a DOM element.
//
// WHY THIS EXISTS
// The first version of the canvas was hard-coded to 980 x 660 px. Add the
// 290 px sidebar and the gaps and the page needs about 1,300 px of width;
// below that the layout overflows sideways, and above it the canvas leaves a
// band of dead white space. Neither is acceptable for a tool whose whole job
// is looking at a drawing.
//
// A canvas cannot be sized with CSS the way a div can - Konva needs real
// numbers for width and height, so something has to measure the container and
// hand those numbers down.
//
// IN : nothing
// OUT: [ref, { width, height }]
//        ref    - attach to the element you want measured
//        width  - its current content width in pixels  (0 before first measure)
//        height - its current content height in pixels
//
// ResizeObserver fires on ANY size change of that element, not just a window
// resize - so this also works when the sidebar wraps or a panel grows.
// ---------------------------------------------------------------------------

import { useLayoutEffect, useState } from 'react'

// THE BUG THIS VERSION FIXES (2026-10-16): the Phase 2 version used a plain
// useRef plus an effect with [] dependencies. That measures the element that
// exists on the FIRST render only. On the floor page the <main> element does
// not exist on the first render - it appears after the floor has loaded - so
// the effect saw null, gave up, and never ran again: blank canvas.
//
// A CALLBACK REF fixes it. React calls `setEl(node)` whenever the element is
// attached (or detached), that changes state, and the effect re-runs with the
// real element. useRef cannot do this: changing ref.current never re-renders.
export default function useElementSize() {
  const [el, setEl] = useState(null)
  const [size, setSize] = useState({ width: 0, height: 0 })

  useLayoutEffect(() => {
    if (!el) return undefined

    // Older browsers and jsdom have no ResizeObserver. Fall back to a single
    // measurement rather than crashing - a static canvas beats a blank page.
    if (typeof ResizeObserver === 'undefined') {
      const r = el.getBoundingClientRect()
      setSize({ width: Math.round(r.width), height: Math.round(r.height) })
      return undefined
    }

    const ro = new ResizeObserver((entries) => {
      const r = entries[0].contentRect
      // Round, and only set state when the integer size actually changed.
      // Sub-pixel jitter would otherwise re-render the canvas continuously.
      const w = Math.round(r.width)
      const h = Math.round(r.height)
      setSize((prev) => (prev.width === w && prev.height === h ? prev : { width: w, height: h }))
    })

    ro.observe(el)
    return () => ro.disconnect()   // never leave an observer attached
  }, [el])

  return [setEl, size]
}
