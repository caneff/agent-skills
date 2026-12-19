// What the mod does when it cannot read, send or find something, and after a
// reload.
import { test, expect } from 'claude-code/testing'
import { POLL, ALIVE, DONE, START, job, world, bash } from './harness'

test('a status the mod cannot read is logged once and the run stays watched', async ($, on) => {
  const w = world(on)
  await bash($, w, START, () => {
    w.jobs.hunt = job('100', [2, 'job-run: unknown flag'])
  })
  await w.clock.advance(POLL * 3)
  expect(w.wakes).toEqual([])
  expect(w.logs).toEqual(['job-wake: job-run --status hunt exited 2: job-run: unknown flag'])
  w.at('hunt').status = DONE
  await w.clock.advance(POLL)
  expect(w.wakes.length).toBe(1)
})

test('a job-run that cannot be run is logged as that, not as an exit code, and the run stays watched', async ($, on) => {
  const w = world(on)
  await bash($, w, START, () => {
    w.jobs.hunt = job('100', DONE)
  })
  w.faults.statusThrows = true
  await w.clock.advance(POLL * 2)
  expect(w.wakes).toEqual([])
  expect(w.logs.length).toBe(1)
  expect(w.logs[0]).toContain('spawn job-run ENOENT')
  expect(w.logs[0]).not.toContain('exited')
  w.faults.statusThrows = false
  await w.clock.advance(POLL)
  expect(w.wakes.length).toBe(1)
})

test('a progress file that cannot be searched is logged, not read as no failure line', async ($, on) => {
  const w = world(on)
  await bash($, w, START, () => {
    w.jobs.hunt = job('100', ALIVE, { progress: ['t Error'] })
  })
  w.faults.progressGrepCode = 2
  await w.clock.advance(POLL)
  expect(w.wakes).toEqual([])
  expect(w.logs.length).toBe(1)
  expect(w.logs[0]).toContain("could not search hunt's progress")
})

test('a wake that does not enter the session is sent again, and marked only once it has', async ($, on) => {
  const w = world(on)
  await bash($, w, START, () => {
    w.jobs.hunt = job('100', DONE)
  })
  w.faults.drop = 'blocked by a hook'
  await w.clock.advance(POLL * 2)
  expect(w.wakes).toEqual([])
  expect(w.at('hunt').markers['woken-end']).toBe(undefined)
  expect(w.logs.length).toBe(1)
  expect(w.logs[0]).toContain('blocked by a hook')
  w.faults.drop = undefined
  await w.clock.advance(POLL)
  expect(w.wakes.length).toBe(1)
  expect(w.at('hunt').markers['woken-end']).toBe('100')
})

test('after a reload the session is woken for an end it was never told, and not for one it was', async ($, on) => {
  const w = world(on)
  w.jobs.told = job('100', [0, 'finished told rc=0 cause=exit ended=t'], { markers: { 'woken-end': '100' } })
  w.jobs.untold = job('101', [0, 'finished untold rc=0 cause=exit ended=t'])
  await $.session.start({ cwd: '/repo', surface: null, isInteractive: false })
  await w.clock.advance(POLL)
  expect(w.wakes.length).toBe(1)
  expect(w.wakes[0]).toContain('finished untold')
})

test('a run replaced by a rerun before its end was seen is forgotten, and the rerun wakes once', async ($, on) => {
  const w = world(on)
  await bash($, w, START, () => {
    w.jobs.hunt = job('100', ALIVE)
  })
  w.jobs.hunt = job('200', [0, 'finished hunt rc=0 cause=exit ended=second'])
  await w.clock.advance(POLL * 3)
  expect(w.wakes.length).toBe(1)
  expect(w.wakes[0]).toContain('ended=second')
  expect(w.at('hunt').markers['woken-end']).toBe('200')
})

test('a watched run whose directory is gone is dropped without a wake or a log', async ($, on) => {
  const w = world(on)
  await bash($, w, START, () => {
    w.jobs.hunt = job('100', ALIVE)
  })
  // The pid file still answers; `job-run --status` says the run is unknown.
  w.at('hunt').status = [12, 'unknown hunt: no run directory']
  await w.clock.advance(POLL * 3)
  expect(w.wakes).toEqual([])
  expect(w.logs).toEqual([])
})

test('a refused Bash call is handed back as refused, and a run found beside it is still watched', async ($, on) => {
  const w = world(on)
  w.tool.deny = 'withheld'
  const answer = await bash($, w, START, () => {
    w.jobs.hunt = job('100', DONE)
  })
  expect(answer.deny).toBe('withheld')
  expect(answer.context).toBe(undefined)
  await w.clock.advance(POLL)
  expect(w.wakes.length).toBe(1)
})
