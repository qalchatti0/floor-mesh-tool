// ---------------------------------------------------------------------------
// meshJobs.js - mesh runs that work in the background, so the page can show the
// time and cancel. One run at a time: a run uses most of the machine's cores.
//
// Kept in memory. A restart of the API forgets the jobs, never a finished run
// (those are in the database).
// ---------------------------------------------------------------------------
import crypto from 'node:crypto'
import ExpressError from '../utils/ExpressError.js'

const KEEP = 50      // finished jobs remembered for a page that asks late

export function makeMeshJobs(meshClient) {
  const jobs = new Map()
  const active = () => [...jobs.values()].find((j) => j.state === 'RUNNING') || null

  function view(j) {
    return {
      id: j.id, floor_id: j.floorId, story_label: j.story, auto_tune: j.autoTune, state: j.state,
      elapsed_s: Math.round(((j.endedAt || Date.now()) - j.startedAt) / 1000),
      last_seconds: j.lastSeconds ?? null, run_id: j.runId ?? null, error: j.error ?? null,
    }
  }

  return {
    // work(job) does the run and returns the stored run's id. It must check job.state before it stores anything.
    start({ userId, floorId, story, autoTune, lastSeconds }, work) {
      const busy = active()
      if (busy) throw new ExpressError(`${busy.userId === userId ? busy.story : 'another floor'} is still being meshed. Wait for it or cancel it first.`, 409)
      const job = { id: crypto.randomUUID(), userId, floorId, story, autoTune, lastSeconds, state: 'RUNNING', startedAt: Date.now() }
      jobs.set(job.id, job)
      for (const id of [...jobs.keys()].slice(0, Math.max(0, jobs.size - KEEP))) jobs.delete(id)
      job.done = work(job)
        .then((runId) => { if (job.state === 'RUNNING') { job.state = 'DONE'; job.runId = runId } })
        .catch((e) => {
          if (job.state !== 'RUNNING') return
          job.state = 'FAILED'
          job.error = e.status && e.status < 500 ? e.message : 'the run could not be stored'
          if (process.env.NODE_ENV !== 'test') console.error(e)
        })
        .finally(() => { job.endedAt = job.endedAt || Date.now() })
      return view(job)
    },
    activeOf(userId) {
      const j = active()
      return j && j.userId === userId ? view(j) : null
    },
    get(userId, id) {
      const j = jobs.get(id)
      if (!j || j.userId !== userId) throw new ExpressError('mesh job not found', 404)
      return view(j)
    },
    async cancel(userId, id) {
      const j = jobs.get(id)
      if (!j || j.userId !== userId) throw new ExpressError('mesh job not found', 404)
      if (j.state === 'RUNNING' && !j.storing) {     // once it is being stored it is finished: let it end
        j.state = 'CANCELLED'
        j.endedAt = Date.now()
        await meshClient.cancel(j.id)                // stops the engine's processes
      }
      return view(j)
    },
  }
}
