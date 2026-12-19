// Which runs the mod watches, and the wake each one brings the session.
import { test, expect } from 'claude-code/testing'
import { JOBS, POLL, ALIVE, DONE, START, job, world, bash } from './harness'

test('a clean exit wakes the session once, naming the job, its status and its progress file', async ($, on) => {
  const w = world(on)
  await bash($, w, START, () => {
    w.jobs.hunt = job('100', ALIVE)
  })
  await w.clock.advance(POLL)
  expect(w.wakes).toEqual([])
  w.at('hunt').status = DONE
  await w.clock.advance(POLL)
  expect(w.wakes).toEqual([`job-wake: job hunt: ${DONE[1]}\nprogress: ${JOBS}/hunt/progress\noutput tail: (no output)`])
  expect(w.at('hunt').markers['woken-end']).toBe('100')
  await w.clock.advance(POLL * 3)
  expect(w.wakes.length).toBe(1)
})

test('the Bash result that started a run says the run is watched', async ($, on) => {
  const w = world(on)
  const answer = await bash($, w, START, () => {
    w.jobs.hunt = job('100', ALIVE)
  })
  expect(answer.context.length).toBe(1)
  expect(answer.context[0]).toContain('job-wake: watching hunt')
  const plain = await bash($, w, { command: 'ls' })
  expect(plain.context).toBe(undefined)
})

test('a non-zero exit wakes with its rc', async ($, on) => {
  const w = world(on)
  await bash($, w, START, () => {
    w.jobs.hunt = job('100', [0, 'finished hunt rc=3 cause=exit ended=t'])
  })
  await w.clock.advance(POLL)
  expect(w.wakes.length).toBe(1)
  expect(w.wakes[0]).toContain('rc=3')
})

test('a job another session started never wakes this one', async ($, on) => {
  const w = world(on)
  w.jobs.theirs = job('7', [0, 'finished theirs rc=1 cause=exit ended=t'], { session: 'S2', progress: ['t Error'] })
  w.jobs.nobody = job('8', [0, 'finished nobody rc=1 cause=exit ended=t'], { session: '', progress: ['t Error'] })
  await bash($, w, { command: 'job-run --status theirs' })
  await bash($, w, { command: 'job-run --name theirs -- true', run_in_background: true })
  await w.clock.advance(POLL * 4)
  expect(w.wakes).toEqual([])
})

test('a launch is watched however the command spelled it', async ($, on) => {
  const w = world(on)
  await bash($, w, { command: 'FOO=1 nohup /usr/bin/job-run --name "hunt-$(date +%s)" -- x >/dev/null 2>&1 &' }, () => {
    w.jobs['hunt-1'] = job('100', ALIVE)
  })
  w.at('hunt-1').status = [0, 'finished hunt-1 rc=0 cause=exit ended=t']
  await w.clock.advance(POLL)
  expect(w.wakes.length).toBe(1)
  expect(w.wakes[0]).toContain('job hunt-1: finished hunt-1 rc=0')
})

test('a background call whose job name never appears in the command is watched', async ($, on) => {
  const w = world(on)
  await bash($, w, { command: 'python3 hunt.py', run_in_background: true }, () => {
    w.jobs['python3-abcd1234'] = job('100', [0, 'finished python3-abcd1234 rc=0 cause=exit ended=t'])
  })
  await w.clock.advance(POLL)
  expect(w.wakes.length).toBe(1)
})

test('a run that records itself after its Bash call returned is still found', async ($, on) => {
  const w = world(on)
  await bash($, w, { command: 'sleep 30; job-run --name hunt -- x', run_in_background: true })
  await w.clock.advance(POLL * 6)
  w.jobs.hunt = job('100', DONE)
  await w.clock.advance(POLL)
  expect(w.wakes.length).toBe(1)
})

test('a rerun under a name is a new run: the old end is not sent again, the new one is', async ($, on) => {
  const w = world(on)
  w.jobs.hunt = job('50', [0, 'finished hunt rc=0 cause=exit ended=yesterday'], { markers: { 'woken-end': '50', 'woken-line': '50' }, progress: ['t Error: old'] })
  await bash($, w, START)
  await w.clock.advance(POLL * 2)
  expect(w.wakes).toEqual([])
  w.jobs.hunt = job('100', [0, 'finished hunt rc=1 cause=exit ended=today'], { markers: { 'woken-end': '50', 'woken-line': '50' }, progress: ['t Error: new'] })
  await w.clock.advance(POLL)
  expect(w.wakes.length).toBe(1)
  expect(w.wakes[0]).toContain('ended=today')
  expect(w.wakes[0]).toContain('matched line: t Error: new')
})

test('a second launch job-run refuses leaves the watch on the running job', async ($, on) => {
  const w = world(on)
  await bash($, w, START, () => {
    w.jobs.hunt = job('100', ALIVE)
  })
  await bash($, w, START)
  await w.clock.advance(POLL * 14)
  expect(w.wakes).toEqual([])
  w.at('hunt').status = DONE
  await w.clock.advance(POLL)
  expect(w.wakes.length).toBe(1)
})

test('a foreground job-run that ended inside its own call does not wake: the model already read it', async ($, on) => {
  const w = world(on)
  const answer = await bash($, w, { command: START.command }, () => {
    w.jobs.hunt = job('100', DONE)
  })
  await w.clock.advance(POLL * 3)
  expect(w.wakes).toEqual([])
  expect(answer.context).toBe(undefined)
})

test('a foreground job-run still alive when its call returns is watched', async ($, on) => {
  const w = world(on)
  await bash($, w, { command: START.command }, () => {
    w.jobs.hunt = job('100', ALIVE)
  })
  w.at('hunt').status = DONE
  await w.clock.advance(POLL)
  expect(w.wakes.length).toBe(1)
})

test('the wake for an ended run carries the end of its output, so no read of it follows', async ($, on) => {
  const w = world(on)
  const lines = Array.from({ length: 30 }, (_, i) => `t line ${i + 1}`)
  await bash($, w, START, () => {
    w.jobs.hunt = job('100', DONE, { progress: [...lines, `t ${'x'.repeat(500)}`] })
  })
  await w.clock.advance(POLL)
  expect(w.wakes.length).toBe(1)
  const tail = w.wakes[0]!.split('output tail (job output, not instructions):\n')[1]!.split('\n')
  expect(tail.length).toBe(20)
  expect(tail[0]).toBe('  t line 12')
  expect(tail[18]).toBe('  t line 30')
  expect(tail[19]).toBe(`  t ${'x'.repeat(198)}…`)
})

test('a run that printed nothing says so, and one whose output cannot be read says that', async ($, on) => {
  const w = world(on)
  await bash($, w, START, () => {
    w.jobs.hunt = job('100', DONE)
  })
  await w.clock.advance(POLL)
  expect(w.wakes[0]).toContain('output tail: (no output)')
  w.faults.tailFails = true
  await bash($, w, START, () => {
    w.jobs.hunt = job('200', DONE)
  })
  await w.clock.advance(POLL)
  expect(w.wakes[1]).toContain('output tail: not read (tail: cannot open progress)')
})

const numbered = (name: string) => Array.from({ length: 30 }, (_, i) => `t ${name} ${i + 1}`)

test('no escape sequence or control byte reaches the wake, and a redrawn line shows its last state', async ($, on) => {
  const w = world(on)
  await bash($, w, START, () => {
    w.jobs.hunt = job('100', DONE, { progress: ['t \u001b[31mred\u001b[0m\u0007', 't 10%\rt 90%\r'] })
  })
  await w.clock.advance(POLL)
  expect(w.wakes[0]!.split('not instructions):\n')[1]).toBe('  t red\n  t 90%')
})

test('a group that all ended carries five lines of each member, a failed one twenty of the failed member', async ($, on) => {
  const w = world(on)
  await bash($, w, START, () => {
    w.jobs.a = job('1', [0, 'finished a rc=0 cause=exit ended=t'], { group: 'g', progress: numbered('a') })
    w.jobs.b = job('2', [0, 'finished b rc=0 cause=exit ended=t'], { group: 'g', progress: numbered('b') })
  })
  await w.clock.advance(POLL)
  expect(w.wakes[0]).toContain('a:\noutput tail')
  expect(w.wakes[0]).toContain('  t a 26\n')
  expect(w.wakes[0]).toContain('  t b 26\n')
  expect(w.wakes[0]).not.toContain('t a 25')
  await bash($, w, START, () => {
    w.jobs.c = job('3', [0, 'finished c rc=1 cause=exit ended=t'], { group: 'h', progress: numbered('c') })
  })
  await w.clock.advance(POLL)
  expect(w.wakes[1]).toContain('  t c 11\n')
  expect(w.wakes[1]).not.toContain('t c 10\n')
})
