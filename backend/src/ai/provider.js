// ---------------------------------------------------------------------------
// provider.js - the swappable AI seam (Capstone_Implementation.md §6).
//
// IN : { system, prompt, maxTokens }
// OUT: { text, provider, model }   provider = 'anthropic' | 'openai' | 'none'
//
// NEVER throws for a provider failure. A missing key, a rate limit or a
// timeout all come back as { text: null, provider: 'none' } and the caller
// shows the raw reasons instead. An AI outage must not take down a structural
// tool. The key is read here, on the server, and never sent to the browser.
// ---------------------------------------------------------------------------
async function callAnthropic({ system, prompt, maxTokens, timeoutMs }) {
  const model = process.env.AI_MODEL_ANTHROPIC || 'claude-haiku-5-5'
  const r = await fetch('https://api.anthropic.com/v1/messages', {
    method: 'POST',
    headers: {
      'content-type': 'application/json',
      'x-api-key': process.env.ANTHROPIC_API_KEY,
      'anthropic-version': '2023-06-01',
    },
    body: JSON.stringify({ model, max_tokens: maxTokens, system, messages: [{ role: 'user', content: prompt }] }),
    signal: AbortSignal.timeout(timeoutMs),
  })
  if (!r.ok) throw new Error(`anthropic ${r.status}`)
  const data = await r.json()
  const text = (data.content || []).filter((c) => c.type === 'text').map((c) => c.text).join('\n').trim()
  return { text, provider: 'anthropic', model }
}

async function callOpenAI({ system, prompt, maxTokens, timeoutMs }) {
  const model = process.env.AI_MODEL_OPENAI || 'gpt-4o-mini'
  const r = await fetch('https://api.openai.com/v1/chat/completions', {
    method: 'POST',
    headers: { 'content-type': 'application/json', authorization: `Bearer ${process.env.OPENAI_API_KEY}` },
    body: JSON.stringify({ model, max_tokens: maxTokens, messages: [{ role: 'system', content: system }, { role: 'user', content: prompt }] }),
    signal: AbortSignal.timeout(timeoutMs),
  })
  if (!r.ok) throw new Error(`openai ${r.status}`)
  const data = await r.json()
  return { text: (data.choices?.[0]?.message?.content || '').trim(), provider: 'openai', model }
}

export async function complete({ system, prompt, maxTokens = 400 }) {
  const timeoutMs = Number(process.env.AI_TIMEOUT_MS) || 10000
  const attempts = []
  if (process.env.ANTHROPIC_API_KEY) attempts.push(callAnthropic)
  if (process.env.OPENAI_API_KEY) attempts.push(callOpenAI)
  for (const call of attempts) {
    try {
      const out = await call({ system, prompt, maxTokens, timeoutMs })
      if (out.text) return out
    } catch (e) {
      if (process.env.NODE_ENV !== 'test') console.warn('AI provider failed:', e.message)
    }
  }
  return { text: null, provider: 'none', model: null }
}

// Build the prompt for "explain this run". Pure function - unit tested.
export function buildExplainPrompt(floor, run) {
  const m = run.metrics || {}
  const counts = {}
  for (const w of run.validation_warnings || []) counts[w.kind] = (counts[w.kind] || 0) + 1
  const sample = (run.validation_warnings || []).slice(0, 12).map((w) => `- [${w.kind} ${w.uid}] ${w.reason}`).join('\n')
  const rej = {}
  for (const r of floor.rejections || []) rej[r.kind] = (rej[r.kind] || 0) + 1
  return {
    system:
      'You review automatically generated floor meshes for a structural engineer who models high-rise ' +
      'concrete buildings in ETABS and Perform3D. Be brief and concrete. Never invent numbers that are not in the input. ' +
      'You cannot change the mesh; you only explain it.',
    prompt:
`Story ${floor.story_label}. Mesh run status ${run.status}${run.rejection_reason ? ` (${run.rejection_reason})` : ''}.
Elements ${m.element_count ?? '-'}; columns on a node ${m.columns_on_node ?? '-'} of ${m.columns_total ?? '-'};
walls/beams fully on mesh edges ${m.segments_fully_on_edges ?? '-'} of ${m.segments_total ?? '-'};
folded elements ${m.bad_elements ?? '-'}; mesh area vs slab area ${m.area_error != null ? (m.area_error * 100).toFixed(2) + '%' : '-'};
sharpest element corner ${m.min_angle_deg ?? '-'} deg.
Objects the parser left out of the model, by type: ${JSON.stringify(rej)}.
Run warnings by type: ${JSON.stringify(counts)}. First warnings:
${sample || '- none'}

In at most 5 sentences: say whether this mesh is ready to export, what the warnings most likely mean in the ETABS model, and the one or two things to check or change first (for example a smaller snap tolerance, or a line edit).`,
  }
}
