// ---------------------------------------------------------------------------
// copyMesh.js - the words of the "Copy mesh from level" feature. Pure functions,
// so they are tested without a browser.
// ---------------------------------------------------------------------------
// one line for a copied run: where it came from and how far its nodes moved
export function mappingText(mapping) {
  if (!mapping) return null
  const moved = mapping.nodes_moved === 1 ? '1 node' : `${mapping.nodes_moved} nodes`
  return `Copied from ${mapping.source_story} (run #${mapping.source_run_id}): ${moved} moved, at most ${Number(mapping.max_node_move_in).toFixed(3)} in`
}

// the layout check, in words, for the Copy mesh panel
export function layoutText(check) {
  if (!check) return ''
  if (check.same) return `Same layout as ${check.source_story} (largest difference ${Number(check.max_shift_in).toFixed(3)} in).`
  return `Different layout from ${check.source_story}: the mesh cannot be copied.`
}
