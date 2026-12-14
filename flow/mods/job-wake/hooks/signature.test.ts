// Which progress lines the mod reads as a failure.
import { test, expect } from 'claude-code/testing'
import { POLL, ALIVE, START, job, world, bash } from './harness'

test('passing test titles and coverage listings that merely contain Error do not match; failure markers do', async ($, on) => {
  const w = world(on)
  await bash($, w, START, () => {
    w.jobs.hunt = job('100', ALIVE, {
      progress: [
        't ✔ rulesDialogStuckError: stays open (2ms)',
        't ✔ attack 73: scroll → QuotaExceededError',
        't ok 4 - handles Error objects',
        't readErrorLog (line 495, column 3)',
        't     ✔ nested handles Killed child',
        't   ok 3 - REJECTED promise is caught',
        't ✔ handles REJECTED promise',
      ],
    })
  })
  await w.clock.advance(POLL * 2)
  expect(w.wakes).toEqual([])
  w.at('hunt').progress.push('t ✖ rulesDialog stays open (3ms)')
  await w.clock.advance(POLL)
  expect(w.wakes.length).toBe(1)
  expect(w.wakes[0]).toContain('matched line: t ✖ rulesDialog stays open (3ms)')
})

for (const line of ['t not ok 3 - fails', 't [shard 2] not ok 5 - fails', 't Error: x', 't Error', 't TypeError: x', 't     TypeError: x is undefined', 't ✖ some test (3ms)', 't ✖ failing tests: 2', 't bash: line 1: 77 Killed', 't [shard 2] Traceback (most recent call last):', 't terminate called after throwing std::bad_alloc', 't run 4 REJECTED'])
  test(`the failure marker ${line} wakes a running job`, async ($, on) => {
    const w = world(on)
    await bash($, w, START, () => {
      w.jobs.hunt = job('100', ALIVE, { progress: [line] })
    })
    await w.clock.advance(POLL)
    expect(w.wakes.length).toBe(1)
    expect(w.wakes[0]).toContain(`matched line: ${line}`)
  })

// Lines from the progress logs of green runs (#2148: merge-1123,
// seam-spec-1071, merge-1082-live2, live967-cover), and the shapes ruled out
// with them: a mid-line Error, an echoed rc= and a bare summary header.
for (const line of [
  '2026-11-22T05:08:57Z pen-tool-extras: colors skipped because SudokuPad changed: Error: same',
  '2026-11-22T05:16:07Z ✖ failing tests:',
  '2026-11-22T05:16:07Z   AssertionError [ERR_ASSERTION]: Expected values to be strictly deep-equal:',
  't ✖ failing tests:  ',
  't ✖',
  't rc=1',
  't rc=124 from the probe',
  't Uncaught TypeError: z',
  't FAILED test_a - ValueError: y',
])
  test(`the benign line ${line} does not wake a running job`, async ($, on) => {
    const w = world(on)
    await bash($, w, START, () => {
      w.jobs.hunt = job('100', ALIVE, { progress: [line] })
    })
    await w.clock.advance(POLL * 2)
    expect(w.wakes).toEqual([])
  })

test('a bare failing-tests header is passed over for the failed test line after it', async ($, on) => {
  const w = world(on)
  await bash($, w, START, () => {
    w.jobs.hunt = job('100', ALIVE, { progress: ['t ✖ failing tests:', 't ✖ rulesDialog stays open (3ms)'] })
  })
  await w.clock.advance(POLL)
  expect(w.wakes.length).toBe(1)
  expect(w.wakes[0]).toContain('matched line: t ✖ rulesDialog stays open (3ms)')
})

test('echoed source is passed over, and a later unindented Traceback wakes early', async ($, on) => {
  const w = world(on)
  await bash($, w, START, () => {
    w.jobs.hunt = job('100', ALIVE, {
      progress: ['t     except Exception:  # Traceback is printed below', 't         print("Killed by signal")', 't >       raise ValueError("Killed")'],
    })
  })
  await w.clock.advance(POLL * 2)
  expect(w.wakes).toEqual([])
  w.at('hunt').progress.push('t Traceback (most recent call last):')
  await w.clock.advance(POLL)
  expect(w.wakes.length).toBe(1)
  expect(w.wakes[0]).toContain('matched line: t Traceback (most recent call last):')
})

test('an indented not ok still wakes: TAP subtests indent a real failure', async ($, on) => {
  const w = world(on)
  await bash($, w, START, () => {
    w.jobs.hunt = job('100', ALIVE, { progress: ['t     not ok 3 - subtest'] })
  })
  await w.clock.advance(POLL)
  expect(w.wakes.length).toBe(1)
})
