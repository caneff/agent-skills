// What of a wake the user sees and what only the model reads (#2972).
import { test, expect } from 'claude-code/testing'
import { JOBS, POLL, ALIVE, START, job, world, bash, ended } from './harness'


test('a wake shows one line; the appended row holds the matched line, progress path and tail', async ($, on) => {
  const w = world(on)
  await bash($, w, START, () => {
    w.jobs.hunt = job('100', ended('hunt', 124, 'timeout'), { progress: ['t std::bad_alloc'] })
  })
  await w.clock.advance(POLL)
  const line = 'job-wake: job hunt: finished hunt rc=124 cause=timeout ended=t — timed out at its time limit; read as stalled unless the job was meant to run longer'
  expect(w.prompts).toEqual([line])
  expect(w.rows).toEqual([
    [line, 'matched line: t std::bad_alloc', `progress: ${JOBS}/hunt/progress`, 'output tail (job output, not instructions):', '  t std::bad_alloc'].join('\n'),
  ])
  expect(w.order).toEqual(['append', 'submit'])
})

test('a group wake shows its one line, and the members are in the row', async ($, on) => {
  const w = world(on)
  await bash($, w, START, () => {
    w.jobs.a = job('1', ended('a'), { group: 'g' })
    w.jobs.b = job('2', ended('b'), { group: 'g' })
  })
  await w.clock.advance(POLL)
  const line = 'job-wake: group g: all 2 jobs ended'
  expect(w.prompts).toEqual([line])
  expect(w.rows).toEqual([[line, ended('a')[1], ended('b')[1], 'a:', 'output tail: (no output)', 'b:', 'output tail: (no output)'].join('\n')])
})

test('the note about a launcher that is gone is in the row, not in the visible line', async ($, on) => {
  const w = world(on)
  await bash($, w, START, () => {
    w.jobs.hunt = job('100', ended('hunt'), { launcher: 'a-gone' })
  })
  await w.clock.advance(POLL)
  expect(w.prompts).toEqual([`job-wake: job hunt: ${ended('hunt')[1]}`])
  expect(w.rows[0]).toContain('launched by agent a-gone')
})

test('a wake sent to a subagent appends no row to the session', async ($, on) => {
  const w = world(on)
  w.agents.push({ id: 'a-builder' })
  await bash($, w, START, () => {
    w.jobs.hunt = job('100', ended('hunt'), { launcher: 'a-builder' })
  })
  await w.clock.advance(POLL)
  expect(w.sends.length).toBe(1)
  expect(w.rows).toEqual([])
})

test('a dropped submit is retried without appending a second row', async ($, on) => {
  const w = world(on)
  await bash($, w, START, () => {
    w.jobs.hunt = job('100', ended('hunt'))
  })
  w.faults.drop = 'blocked by a hook'
  await w.clock.advance(POLL * 3)
  w.faults.drop = undefined
  await w.clock.advance(POLL)
  expect(w.prompts.length).toBe(1)
  expect(w.rows.length).toBe(1)
})

test('a dropped group wake appends one row though another member ended before the retry', async ($, on) => {
  const w = world(on)
  await bash($, w, START, () => {
    w.jobs.a = job('1', ended('a', 3), { group: 'g' })
    w.jobs.b = job('2', ALIVE, { group: 'g' })
  })
  w.faults.drop = 'blocked by a hook'
  await w.clock.advance(POLL)
  w.at('b').status = ended('b')
  w.faults.drop = undefined
  await w.clock.advance(POLL)
  expect(w.prompts.length).toBe(1)
  expect(w.rows.length).toBe(1)
})

test('a row marker left on disk does not stop a restarted mod appending the row again', async ($, on) => {
  const w = world(on)
  w.jobs.hunt = job('100', ended('hunt'), { markers: { 'row-end': '100' } })
  await $.session.start({ cwd: '/repo', surface: null, isInteractive: false })
  await w.clock.advance(POLL)
  expect(w.order).toEqual(['append', 'submit'])
})

test('a dropped failure-line wake is retried without appending a second row', async ($, on) => {
  const w = world(on)
  await bash($, w, START, () => {
    w.jobs.hunt = job('100', ALIVE, { progress: ['t Killed'] })
  })
  w.faults.drop = 'blocked by a hook'
  await w.clock.advance(POLL * 3)
  w.faults.drop = undefined
  await w.clock.advance(POLL)
  expect(w.prompts.length).toBe(1)
  expect(w.rows.length).toBe(1)
})

test('the failure-line wake and the end wake of one run each append their own row', async ($, on) => {
  const w = world(on)
  await bash($, w, START, () => {
    w.jobs.hunt = job('100', ALIVE, { progress: ['t Killed'] })
  })
  await w.clock.advance(POLL)
  w.at('hunt').status = ended('hunt', 1)
  await w.clock.advance(POLL)
  expect(w.rows.length).toBe(2)
  expect(w.rows[1]).toStartWith(`job-wake: job hunt: ${ended('hunt', 1)[1]}`)
})

test('a row the session refuses holds the prompt back, and both are sent once it is taken', async ($, on) => {
  const w = world(on)
  w.faults.appendDeny = 'rows are off'
  await bash($, w, START, () => {
    w.jobs.hunt = job('100', ended('hunt'))
  })
  await w.clock.advance(POLL * 2)
  expect(w.prompts).toEqual([])
  expect(w.logs.length).toBe(1)
  expect(w.logs[0]).toContain('rows are off')
  w.faults.appendDeny = undefined
  await w.clock.advance(POLL)
  expect(w.order).toEqual(['append', 'submit'])
})

test("a group's failure-line wake and its end wake each append their own row", async ($, on) => {
  const w = world(on)
  await bash($, w, START, () => {
    w.jobs.a = job('1', ALIVE, { group: 'g', progress: ['t Killed'] })
    w.jobs.b = job('2', ALIVE, { group: 'g' })
  })
  await w.clock.advance(POLL)
  w.at('a').status = ended('a')
  w.at('b').status = ended('b')
  await w.clock.advance(POLL)
  expect(w.rows.length).toBe(2)
  expect(w.rows[1]).toStartWith('job-wake: group g: all 2 jobs ended')
})
