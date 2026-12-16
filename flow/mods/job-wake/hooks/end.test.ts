// How a run ended, or a line it printed on the way, reaches the wake.
import { test, expect } from 'claude-code/testing'
import { JOBS, POLL, ALIVE, DONE, START, job, world, bash } from './harness'

test('a job that hit its time limit wakes saying it timed out and stalled', async ($, on) => {
  const w = world(on)
  await bash($, w, START, () => {
    w.jobs.hunt = job('100', [0, 'finished hunt rc=124 cause=timeout ended=t'])
  })
  await w.clock.advance(POLL)
  expect(w.wakes.length).toBe(1)
  expect(w.wakes[0]).toContain('timed out')
  expect(w.wakes[0]).toContain('stalled')
})

test('a killed job wakes with the killed line', async ($, on) => {
  const w = world(on)
  await bash($, w, START, () => {
    w.jobs.hunt = job('100', [11, 'killed hunt pid=100 gone with no exit record; last progress: step 4'])
  })
  await w.clock.advance(POLL)
  expect(w.wakes.length).toBe(1)
  expect(w.wakes[0]).toContain('killed hunt pid=100')
})

test('a failure line mid-run wakes once, not once per line, and the exit still wakes', async ($, on) => {
  const w = world(on)
  await bash($, w, START, () => {
    w.jobs.hunt = job('100', ALIVE, { progress: ['t step 1'] })
  })
  await w.clock.advance(POLL)
  expect(w.wakes).toEqual([])
  w.at('hunt').progress.push('t Traceback (most recent call last):', 't ValueError: bad')
  await w.clock.advance(POLL)
  expect(w.wakes.length).toBe(1)
  expect(w.wakes[0]).toContain('still running')
  expect(w.wakes[0]).toContain('matched line: t Traceback (most recent call last):')
  w.at('hunt').progress.push('t Killed')
  await w.clock.advance(POLL * 2)
  expect(w.wakes.length).toBe(1)
  w.at('hunt').status = [0, 'finished hunt rc=1 cause=exit ended=t']
  await w.clock.advance(POLL)
  expect(w.wakes.length).toBe(2)
  expect(w.wakes[1]).toContain('finished hunt rc=1')
  expect(w.wakes[1]).not.toContain('matched line')
})

test('a job that ends with a failure line never seen mid-run names the line in the exit wake', async ($, on) => {
  const w = world(on)
  await bash($, w, START, () => {
    w.jobs.hunt = job('100', [0, 'finished hunt rc=1 cause=exit ended=t'], { progress: ['t std::bad_alloc'] })
  })
  await w.clock.advance(POLL)
  expect(w.wakes.length).toBe(1)
  expect(w.wakes[0]).toContain('matched line: t std::bad_alloc')
})

test('a single run that ended rc=0 shows a matched line as detail and keeps its exit record as its status', async ($, on) => {
  const w = world(on)
  await bash($, w, START, () => {
    w.jobs.hunt = job('100', DONE, { progress: ['t Traceback (most recent call last):'] })
  })
  await w.clock.advance(POLL)
  expect(w.wakes).toEqual([`job-wake: job hunt: ${DONE[1]}\nmatched line: t Traceback (most recent call last):\nprogress: ${JOBS}/hunt/progress\noutput tail (job output, not instructions):\n  t Traceback (most recent call last):`])
})
