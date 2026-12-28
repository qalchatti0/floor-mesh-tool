// ---------------------------------------------------------------------------
// viewTransform.js
//
// THE ONE PIECE OF MATH THIS WHOLE APP DEPENDS ON.
//
// The problem, in plain English:
// An ETABS floor is described in INCHES, in a coordinate system whose origin
// sits wherever the modeller put it. A real floor here runs from about
// x = -2334 in to x = +1886 in, and y is POSITIVE UPWARDS, the way a plan
// drawing works.
//
// A browser canvas is described in PIXELS, its origin is the TOP-LEFT corner,
// and y is POSITIVE DOWNWARDS.
//
// So three separate things have to happen to every single coordinate:
//   1. SCALE      inches -> pixels
//   2. TRANSLATE  move the model's origin to where it belongs on screen
//   3. FLIP Y     because the two coordinate systems disagree about "up"
//
// Miss the flip and the plan renders upside down. Miss the translate and the
// floor sits off-screen. Miss the scale and 4000 inches of building tries to
// draw inside 800 pixels.
//
// This file holds that transform ONCE, as pure functions with no React and no
// Konva in them. Phase 2 (read-only canvas), Phase 4 (mesh overlay) and
// Phase 7 (editing) all reuse it. It is also the reason those phases can be
// unit-tested without rendering anything.
//
// ANALOGY - ETABS/Perform3D API:
// This is the same job as converting a model coordinate to a plot coordinate
// before writing a keyplan. You establish scale and origin once, then every
// entity you draw goes through the same conversion. If you let each drawing
// routine invent its own scale, the wall lines and the column dots stop
// agreeing with each other. Same rule here.
// ---------------------------------------------------------------------------

/**
 * A "view" is a plain object with three numbers:
 *
 *   { scale, offsetX, offsetY }
 *
 *   scale    pixels per inch  (0.05 means one pixel per 20 inches)
 *   offsetX  pixels           (screen x of world x = 0)
 *   offsetY  pixels           (screen y of world y = 0)
 *
 * Keeping it to three numbers is what makes pan and zoom trivial: pan changes
 * only the offsets, zoom changes the scale and re-derives the offsets.
 */

/**
 * Build the view that fits a whole floor into the viewport, centred.
 *
 * IN:
 *   bbox      { x_min, x_max, y_min, y_max }   world units (inches)
 *   width     number                            viewport width  in pixels
 *   height    number                            viewport height in pixels
 *   padding   number                            pixels of margin on each side
 *
 * OUT:
 *   { scale, offsetX, offsetY }
 */
export function fitToBox(bbox, width, height, padding = 24) {
  const worldW = bbox.x_max - bbox.x_min
  const worldH = bbox.y_max - bbox.y_min

  // Guard against a degenerate floor (all points on one line, or one point).
  // Without this the division below returns Infinity and every later
  // coordinate becomes NaN - which renders as a blank canvas with no error,
  // the worst kind of bug to chase.
  const safeW = worldW > 0 ? worldW : 1
  const safeH = worldH > 0 ? worldH : 1

  const usableW = Math.max(width - 2 * padding, 1)
  const usableH = Math.max(height - 2 * padding, 1)

  // Take the SMALLER of the two scales. Taking the larger would fit one axis
  // and push the other axis off-screen.
  const scale = Math.min(usableW / safeW, usableH / safeH)

  // Centre the floor. worldCx/worldCy is the middle of the model; we want it
  // to land on the middle of the viewport.
  const worldCx = (bbox.x_min + bbox.x_max) / 2
  const worldCy = (bbox.y_min + bbox.y_max) / 2

  //   screenX = worldX * scale + offsetX          -> offsetX = width/2  - worldCx*scale
  //   screenY = -worldY * scale + offsetY         -> offsetY = height/2 + worldCy*scale
  //             ^ the minus sign IS the y-flip
  return {
    scale,
    offsetX: width / 2 - worldCx * scale,
    offsetY: height / 2 + worldCy * scale,
  }
}

/**
 * World (inches, y-up) -> screen (pixels, y-down).
 *
 * IN : x, y  world coordinates ; view  { scale, offsetX, offsetY }
 * OUT: [screenX, screenY]  - an array, because that is the shape Konva's
 *      `points` prop wants and it avoids allocating an object per point.
 */
export function worldToScreen(x, y, view) {
  return [x * view.scale + view.offsetX, -y * view.scale + view.offsetY]
}

/**
 * Screen (pixels, y-down) -> world (inches, y-up).
 *
 * This is the exact algebraic inverse of worldToScreen. It is needed for
 * hover/pick ("what is under the cursor, in inches?") and for zoom-to-cursor.
 *
 * IN : sx, sy  screen pixels ; view
 * OUT: { x, y } world inches
 */
export function screenToWorld(sx, sy, view) {
  return {
    x: (sx - view.offsetX) / view.scale,
    y: -(sy - view.offsetY) / view.scale,
  }
}

/**
 * Zoom about a fixed screen point (the mouse cursor).
 *
 * The rule, in plain English: whatever piece of the building is under the
 * cursor must still be under the cursor after zooming. Any other behaviour
 * feels broken to the user, because the plan slides away while they zoom.
 *
 * The trick is to convert the cursor to world coordinates BEFORE changing the
 * scale, then choose new offsets that put that same world point back on the
 * same screen pixel.
 *
 * WORKING CASE   : zoomAt(view, 400, 300, 1.1) - plan grows, the wall under
 *                  the cursor stays under the cursor.
 * FAILURE CASE   : simply doing `scale *= 1.1` and leaving the offsets alone.
 *                  The plan grows away from the TOP-LEFT corner instead of
 *                  from the cursor, and the user chases the drawing around.
 *
 * IN : view, sx, sy (cursor in screen pixels), factor (>1 zoom in, <1 out)
 * OUT: a NEW view object (the old one is never mutated - see the note below)
 */
export function zoomAt(view, sx, sy, factor, minScale = 1e-4, maxScale = 10) {
  const nextScale = clamp(view.scale * factor, minScale, maxScale)

  // The world point currently under the cursor.
  const w = screenToWorld(sx, sy, view)

  // Solve worldToScreen(w, next) === (sx, sy) for the new offsets.
  return {
    scale: nextScale,
    offsetX: sx - w.x * nextScale,
    offsetY: sy + w.y * nextScale,
  }
}

/**
 * Pan by a screen-pixel delta. Only the offsets move; scale is untouched.
 *
 * IN : view, dx, dy in pixels
 * OUT: a NEW view object
 */
export function panBy(view, dx, dy) {
  return { scale: view.scale, offsetX: view.offsetX + dx, offsetY: view.offsetY + dy }
}

/** Keep a number inside [lo, hi]. */
export function clamp(v, lo, hi) {
  return Math.min(Math.max(v, lo), hi)
}

// WHY EVERY FUNCTION RETURNS A NEW OBJECT INSTEAD OF EDITING THE OLD ONE
//
// React decides whether to re-render by comparing the OLD state value with the
// NEW one using ===. If zoomAt() edited the existing view object in place and
// handed the same object back, the comparison would say "same object, nothing
// changed" and the canvas would not redraw, even though the numbers inside it
// are different.
//
// FAILS SILENTLY:                       WORKS:
//   view.scale = view.scale * 1.1         setView(zoomAt(view, x, y, 1.1))
//   setView(view)                         // new object -> React re-renders
//
// The point is that React compares identity, not contents - not that mutation
// is stylistically frowned upon.
