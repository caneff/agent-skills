// A launch reaches the mod through the `session` file `job-run` writes, so no
// test depends on how the command was spelled.
import { test, expect, mock } from 'claude-code/testing'

const JOBS = '/home/test/.cache/agent-jobs'
const POLL = 5000
const ME = 'S1'

// One run as `job-run` leaves it on disk: who started it, the pid file's
// text, the code and line `job-run --status` answers, the progress lines and
// the mod's own markers.
type Job = { session: string; pid: string; status: [number, string]; progress: string[]; markers: Record<string, string>; group?: string; launcher?: string; serve?: string }
const job = (pid: string, status: [number, string], more: Partial<Job> = {}): Job => ({ session: ME, pid, status, progress: [], markers: {}, ...more })

const ALIVE: [number, string] = [10, 'alive hunt pid=100 last=x']
const DONE: [number, string] = [0, 'finished hunt rc=0 cause=exit ended=2026-10-13T00:00:00Z']

const world = (on: any) => {
  const jobs: Record<string, Job> = {}
  const at = (name: string): Job => jobs[name] ?? (() => { throw new Error(`no job ${name}`) })()
  const wakes: string[] = []
  // The session's agents as `$.agent.list()` gives them, and each message the
  // mod sent one through `$.session.send`. `refuse` names an agent whose inbox
  // turns the message away, with the reason.
  const agents: { id: string; name?: string; status?: string }[] = []
  const sends: { to: string; text: string }[] = []
  const refuse: Record<string, string> = {}
  const logs: string[] = []
  const faults = { statusThrows: false, progressGrepCode: undefined as number | undefined, drop: undefined as string | undefined, agentListDenied: false }
  // `commands` is each Bash command as it reached the tool, after the mod.
  const tool: { run: () => void; deny?: string; commands: string[] } = { run: () => {}, commands: [] }
  const clock = mock.clock(on)
  mock.env(on, { HOME: '/home/test' })
  on('session.id', () => ({ value: ME }))
  on('session.start', (_$: any, e: any) => ({ cwd: e.cwd }))
  on('ui.log', (_$: any, e: any) => {
    logs.push(e.text)
    return { value: undefined }
  })
  const file = (path: string) => new RegExp(`^${JOBS}/([^/]+)/([^/]+)$`).exec(path)
  on('fs.read', (_$: any, e: any) => {
    const m = file(e.path)
    const j = m === null ? undefined : jobs[m[1]!]
    const text = j === undefined ? undefined : m![2] === 'pid' ? j.pid : m![2] === 'group' ? j.group : m![2] === 'launcher' ? j.launcher : m![2] === 'serve' ? j.serve : j.markers[m![2]!]
    return text === undefined ? { deny: `ENOENT ${e.path}` } : { value: `${text}\n` }
  })
  on('fs.write', (_$: any, e: any) => {
    const m = file(e.path)
    const j = m === null ? undefined : jobs[m[1]!]
    if (j === undefined) return { deny: `ENOENT ${e.path}` }
    j.markers[m![2]!] = e.text.trim()
    return { value: undefined }
  })
  on('process.run', (_$: any, e: any) => {
    const [cmd, ...args] = e.argv
    const out = (exitCode: number, stdout: string, stderr = '') => ({ value: { exitCode, stdout, stderr, isStdoutTruncated: false, isStderrTruncated: false } })
    if (cmd === 'job-run' && args[0] === '--status') {
      if (faults.statusThrows) return { deny: 'spawn job-run ENOENT' }
      const j = jobs[args[1]]
      return j === undefined ? out(12, `unknown ${args[1]}: no run directory\n`) : out(j.status[0], `${j.status[1]}\n`)
    }
    if (cmd === 'grep' && args[0] === '-rlx') {
      const id = args[args.indexOf('-e') + 1]
      const hits = Object.keys(jobs).filter(n => jobs[n]!.session === id).map(n => `${JOBS}/${n}/session`)
      return hits.length === 0 ? out(1, '') : out(0, `${hits.join('\n')}\n`)
    }
    if (cmd === 'grep' && args[0] === '-m1') {
      if (faults.progressGrepCode !== undefined) return out(faults.progressGrepCode, '', 'grep: progress: Permission denied\n')
      const name = /agent-jobs\/([^/]+)\/progress$/.exec(args[args.length - 1])?.[1] ?? ''
      const hit = (jobs[name]?.progress ?? []).find(l => new RegExp(args[args.indexOf('-P') + 1]).test(l))
      return hit === undefined ? out(1, '') : out(0, `${hit}\n`)
    }
    return out(127, '')
  })
  on('prompt.submit', (_$: any, e: any) => {
    if (faults.drop !== undefined) return { drop: faults.drop }
    wakes.push(e.text)
    return { text: e.text }
  })
  on('agent.list', () => (faults.agentListDenied ? { deny: 'agent list unavailable' } : { value: agents.map(a => ({ status: 'idle', ...a })) }))
  on('session.send', (_$: any, e: any) => {
    if (refuse[e.to] !== undefined) return { isDelivered: false, reason: refuse[e.to] }
    sends.push({ to: e.to, text: e.text })
    return { isDelivered: true }
  })
  on('tool.call', { tool: 'Bash' }, (_$: any, e: any) => {
    tool.commands.push(e.command)
    tool.run()
    return tool.deny === undefined ? { result: 'ran' } : { deny: tool.deny }
  })
  return { jobs, at, wakes, agents, sends, refuse, logs, faults, clock, tool }
}

// Runs one Bash call through the mod; `during` is what the command did to the
// job directories by the time it returned. The mod's short look for a new run
// sleeps on the mocked clock, so the clock moves one second while it runs.
const bash = async ($: any, w: ReturnType<typeof world>, input: Record<string, unknown>, during: () => void = () => {}) => {
  w.tool.run = during
  const answer = $.tool.call({ tool: 'Bash', ...input })
  await w.clock.advance(1000)
  return answer
}

const START = { command: 'job-run --name hunt -- python3 hunt.py', run_in_background: true }

test('a clean exit wakes the session once, naming the job, its status and its progress file', async ($, on) => {
  const w = world(on)
  await bash($, w, START, () => {
    w.jobs.hunt = job('100', ALIVE)
  })
  await w.clock.advance(POLL)
  expect(w.wakes).toEqual([])
  w.at('hunt').status = DONE
  await w.clock.advance(POLL)
  expect(w.wakes).toEqual([`job-wake: job hunt: ${DONE[1]}\nprogress: ${JOBS}/hunt/progress`])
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
  expect(w.wakes).toEqual([`job-wake: job hunt: ${DONE[1]}\nmatched line: t Traceback (most recent call last):\nprogress: ${JOBS}/hunt/progress`])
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

const shard = ($: any, w: ReturnType<typeof world>, names: string[]) =>
  bash($, w, { command: 'for i in 0 1 2; do job-run --group shards -- hb & done', run_in_background: true }, () => {
    names.forEach((n, i) => {
      w.jobs[n] = job(String(100 + i), ALIVE, { group: 'shards' })
    })
  })
const ended = (n: string, rc = 0): [number, string] => [0, `finished ${n} rc=${rc} cause=exit ended=t`]

test('a group wakes once, when its last member ends, naming the group and every member', async ($, on) => {
  const w = world(on)
  await shard($, w, ['hb0', 'hb1', 'hb2'])
  w.at('hb0').status = ended('hb0')
  w.at('hb1').status = ended('hb1')
  await w.clock.advance(POLL * 2)
  expect(w.wakes).toEqual([])
  w.at('hb2').status = ended('hb2')
  await w.clock.advance(POLL)
  expect(w.wakes.length).toBe(1)
  expect(w.wakes[0]).toContain('job-wake: group shards: all 3 jobs ended')
  for (const n of ['hb0', 'hb1', 'hb2']) expect(w.wakes[0]).toContain(`finished ${n} rc=0`)
  for (const n of ['hb0', 'hb1', 'hb2']) expect(w.at(n).markers['woken-end']).toBe(w.at(n).pid)
  await w.clock.advance(POLL * 3)
  expect(w.wakes.length).toBe(1)
})

test('the first member to fail wakes the group at once, and the rest ending adds no wake', async ($, on) => {
  const w = world(on)
  await shard($, w, ['hb0', 'hb1', 'hb2'])
  w.at('hb1').status = ended('hb1', 3)
  await w.clock.advance(POLL)
  expect(w.wakes.length).toBe(1)
  expect(w.wakes[0]).toContain('job-wake: group shards: hb1 failed (1 of 3 jobs ended)')
  expect(w.wakes[0]).toContain('finished hb1 rc=3')
  expect(w.wakes[0]).toContain(`progress: ${JOBS}/hb1/progress`)
  expect(w.at('hb0').markers['woken-end']).toBe('100')
  w.at('hb0').status = ended('hb0')
  w.at('hb2').status = ended('hb2', 1)
  await w.clock.advance(POLL * 3)
  expect(w.wakes.length).toBe(1)
})

test('a killed member wakes the group', async ($, on) => {
  const w = world(on)
  await shard($, w, ['hb0', 'hb1'])
  w.at('hb0').status = [11, 'killed hb0 pid=100 gone with no exit record; last progress: x']
  await w.clock.advance(POLL)
  expect(w.wakes.length).toBe(1)
  expect(w.wakes[0]).toContain('hb0 failed')
  expect(w.wakes[0]).toContain('killed hb0')
})

test('a failure line in a running member wakes the group, and the group still wakes when its last member ends', async ($, on) => {
  const w = world(on)
  await shard($, w, ['hb0', 'hb1'])
  w.at('hb1').progress.push('t Traceback (most recent call last):')
  await w.clock.advance(POLL)
  expect(w.wakes.length).toBe(1)
  expect(w.wakes[0]).toContain('hb1 failed')
  expect(w.wakes[0]).toContain('matched line: t Traceback (most recent call last):')
  await w.clock.advance(POLL * 3)
  expect(w.wakes.length).toBe(1)
  w.at('hb0').status = ended('hb0')
  await w.clock.advance(POLL)
  expect(w.wakes.length).toBe(1)
  w.at('hb1').status = ended('hb1')
  await w.clock.advance(POLL)
  expect(w.wakes.length).toBe(2)
  expect(w.wakes[1]).toContain('group shards: all 2 jobs ended')
})

test('a group whose runs all ended rc=0 is not failed by a matched line', async ($, on) => {
  const w = world(on)
  await shard($, w, ['hb0', 'hb1'])
  w.at('hb1').progress.push('t Traceback (most recent call last):')
  w.at('hb0').status = ended('hb0')
  w.at('hb1').status = ended('hb1')
  await w.clock.advance(POLL)
  expect(w.wakes.length).toBe(1)
  expect(w.wakes[0]).toStartWith('job-wake: group shards: all 2 jobs ended')
  expect(w.wakes[0]).not.toContain('failed')
})

test('a matched line in a member that ended rc=0 does not wake the group early, nor stop a running member waking it', async ($, on) => {
  const w = world(on)
  await shard($, w, ['hb0', 'hb1'])
  w.at('hb0').progress.push('t Killed')
  w.at('hb0').status = ended('hb0')
  await w.clock.advance(POLL * 2)
  expect(w.wakes).toEqual([])
  w.at('hb1').progress.push('t Traceback (most recent call last):')
  await w.clock.advance(POLL)
  expect(w.wakes.length).toBe(1)
  expect(w.wakes[0]).toContain('hb1 failed')
  expect(w.wakes[0]).toContain('matched line: t Traceback')
})

test('a failure line seen before an ended failure does not hide the failure: it still wakes', async ($, on) => {
  const w = world(on)
  await shard($, w, ['hb0', 'hb1'])
  w.at('hb1').progress.push('t Error: spurious')
  await w.clock.advance(POLL)
  expect(w.wakes.length).toBe(1)
  w.at('hb0').status = ended('hb0', 3)
  await w.clock.advance(POLL)
  expect(w.wakes.length).toBe(2)
  expect(w.wakes[1]).toContain('hb0 failed')
  await w.clock.advance(POLL * 3)
  expect(w.wakes.length).toBe(2)
})

test('two groups, and a run with no group, each wake on their own', async ($, on) => {
  const w = world(on)
  await bash($, w, START, () => {
    w.jobs.a0 = job('100', ALIVE, { group: 'A' })
    w.jobs.a1 = job('101', ALIVE, { group: 'A' })
    w.jobs.b0 = job('102', ALIVE, { group: 'B' })
    w.jobs.hunt = job('103', ALIVE)
  })
  w.at('a0').status = ended('a0')
  w.at('b0').status = ended('b0')
  w.at('hunt').status = DONE
  await w.clock.advance(POLL)
  expect(w.wakes.length).toBe(2)
  expect(w.wakes.some(t => t.startsWith('job-wake: group B: all 1 jobs ended'))).toBe(true)
  expect(w.wakes.some(t => t.startsWith('job-wake: job hunt:'))).toBe(true)
  w.at('a1').status = ended('a1')
  await w.clock.advance(POLL)
  expect(w.wakes.length).toBe(3)
  expect(w.wakes[2]).toContain('group A: all 2 jobs ended')
})

test('a group wake that does not enter the session is sent again, and marks no member until it has', async ($, on) => {
  const w = world(on)
  await shard($, w, ['hb0', 'hb1'])
  w.at('hb0').status = ended('hb0', 2)
  w.faults.drop = 'blocked by a hook'
  await w.clock.advance(POLL * 2)
  expect(w.wakes).toEqual([])
  expect(w.at('hb0').markers['woken-end']).toBe(undefined)
  expect(w.at('hb1').markers['woken-end']).toBe(undefined)
  w.faults.drop = undefined
  await w.clock.advance(POLL)
  expect(w.wakes.length).toBe(1)
  expect(w.at('hb1').markers['woken-end']).toBe('101')
})

test('after a reload a group whose wake was sent stays quiet, and one never sent wakes once', async ($, on) => {
  const w = world(on)
  w.jobs.told0 = job('100', ended('told0'), { group: 'T', markers: { 'woken-end': '100' } })
  w.jobs.told1 = job('101', ended('told1'), { group: 'T', markers: { 'woken-end': '101' } })
  w.jobs.new0 = job('102', ended('new0'), { group: 'N' })
  w.jobs.new1 = job('103', ended('new1'), { group: 'N' })
  await $.session.start({ cwd: '/repo', surface: null, isInteractive: false })
  await w.clock.advance(POLL)
  expect(w.wakes.length).toBe(1)
  expect(w.wakes[0]).toContain('group N: all 2 jobs ended')
})

// A subagent's or teammate's job: its `launcher` file names the agent (#1902).
test('a run whose launcher names a live agent wakes that agent, not the lead', async ($, on) => {
  const w = world(on)
  w.agents.push({ id: 'a-builder', name: 'variant-l' })
  await bash($, w, START, () => {
    w.jobs.hunt = job('100', ALIVE, { launcher: 'a-builder' })
  })
  w.at('hunt').status = DONE
  await w.clock.advance(POLL)
  expect(w.wakes).toEqual([])
  expect(w.sends).toEqual([{ to: 'a-builder', text: `job-wake: job hunt: ${DONE[1]}\nprogress: ${JOBS}/hunt/progress` }])
  expect(w.at('hunt').markers['woken-end']).toBe('100')
  await w.clock.advance(POLL * 3)
  expect(w.sends.length).toBe(1)
})

test('a run whose launcher has gone wakes the lead, naming the launcher', async ($, on) => {
  const w = world(on)
  await bash($, w, START, () => {
    w.jobs.hunt = job('100', DONE, { launcher: 'a-gone' })
  })
  await w.clock.advance(POLL)
  expect(w.sends).toEqual([])
  expect(w.wakes).toEqual([
    `job-wake: job hunt: ${DONE[1]}\nprogress: ${JOBS}/hunt/progress\nlaunched by agent a-gone, which is no longer in this session; the wake comes here instead`,
  ])
  expect(w.at('hunt').markers['woken-end']).toBe('100')
})

test('a launcher that turns the message away is named in the lead wake with its reason', async ($, on) => {
  const w = world(on)
  w.agents.push({ id: 'a-builder' })
  w.refuse['a-builder'] = 'recipient refuses messages'
  await bash($, w, START, () => {
    w.jobs.hunt = job('100', DONE, { launcher: 'a-builder' })
  })
  await w.clock.advance(POLL)
  expect(w.sends).toEqual([])
  expect(w.wakes.length).toBe(1)
  expect(w.wakes[0]).toContain('launched by agent a-builder, which did not take the message (recipient refuses messages)')
})

test('a run with no launcher wakes the lead exactly as before, with no launcher line', async ($, on) => {
  const w = world(on)
  w.agents.push({ id: 'a-builder' })
  await bash($, w, START, () => {
    w.jobs.hunt = job('100', DONE)
  })
  await w.clock.advance(POLL)
  expect(w.sends).toEqual([])
  expect(w.wakes).toEqual([`job-wake: job hunt: ${DONE[1]}\nprogress: ${JOBS}/hunt/progress`])
})

test('a group one agent launched wakes that agent once; a group of mixed launchers wakes the lead naming each', async ($, on) => {
  const w = world(on)
  w.agents.push({ id: 'a-builder' })
  const fin = (n: string): [number, string] => [0, `finished ${n} rc=0 cause=exit ended=t`]
  await bash($, w, { command: 'job-run ...', run_in_background: true }, () => {
    w.jobs.m0 = job('10', fin('m0'), { group: 'mine', launcher: 'a-builder' })
    w.jobs.m1 = job('11', fin('m1'), { group: 'mine', launcher: 'a-builder' })
    w.jobs.x0 = job('20', fin('x0'), { group: 'mixed', launcher: 'a-builder' })
    w.jobs.x1 = job('21', fin('x1'), { group: 'mixed' })
  })
  await w.clock.advance(POLL)
  expect(w.sends.length).toBe(1)
  expect(w.sends[0]!.to).toBe('a-builder')
  expect(w.sends[0]!.text).toContain('group mine: all 2 jobs ended')
  expect(w.wakes.length).toBe(1)
  expect(w.wakes[0]).toContain('group mixed: all 2 jobs ended')
  expect(w.wakes[0]).toContain('launched by: x0 a-builder, x1 this session')
})

test("a subagent's or teammate's job-run launch is named with its agent id; the lead's is left as typed", async ($, on) => {
  const w = world(on)
  await bash($, w, { ...START, agentId: 'a-builder' })
  await bash($, w, { command: 'cd x && job-run --group g --name h1 -- a & job-run --name h2 -- b; job-run --status h1', agentId: 'a-builder' })
  await bash($, w, START)
  await bash($, w, { command: 'grep -r "job-run --name" .', agentId: 'a-builder' })
  expect(w.tool.commands).toEqual([
    "job-run --agent 'a-builder' --name hunt -- python3 hunt.py",
    "cd x && job-run --agent 'a-builder' --group g --name h1 -- a & job-run --agent 'a-builder' --name h2 -- b; job-run --status h1",
    START.command,
    'grep -r "job-run --name" .',
  ])
})

test('an agent id that is not a plain word is left off the command, so the wake falls back to the lead', async ($, on) => {
  const w = world(on)
  await bash($, w, { ...START, agentId: "a'; rm -rf ~; '" })
  expect(w.tool.commands).toEqual([START.command])
})

test('a launcher that has ended in failure or was killed is gone: the lead is woken, naming it', async ($, on) => {
  const w = world(on)
  w.agents.push({ id: 'a-killed', status: 'killed' })
  await bash($, w, START, () => {
    w.jobs.hunt = job('100', DONE, { launcher: 'a-killed' })
  })
  await w.clock.advance(POLL)
  expect(w.sends).toEqual([])
  expect(w.wakes.length).toBe(1)
  expect(w.wakes[0]).toContain('launched by agent a-killed, which has ended (killed)')
})

test('a launcher that ended its turn waiting (completed) is still sent the wake, which resumes it', async ($, on) => {
  const w = world(on)
  w.agents.push({ id: 'a-waiting', status: 'completed' })
  await bash($, w, START, () => {
    w.jobs.hunt = job('100', DONE, { launcher: 'a-waiting' })
  })
  await w.clock.advance(POLL)
  expect(w.wakes).toEqual([])
  expect(w.sends.map(s => s.to)).toEqual(['a-waiting'])
})

test('an agent list the mod cannot read wakes the lead, saying the launcher could not be looked up', async ($, on) => {
  const w = world(on)
  w.faults.agentListDenied = true
  await bash($, w, START, () => {
    w.jobs.hunt = job('100', DONE, { launcher: 'a-builder' })
  })
  await w.clock.advance(POLL)
  expect(w.wakes.length).toBe(1)
  expect(w.wakes[0]).toContain('launched by agent a-builder, which could not be looked up')
  expect(w.at('hunt').markers['woken-end']).toBe('100')
})

test('job-run named only as text, or behind a heredoc, is left as typed; one inside bash -c is named', async ($, on) => {
  const w = world(on)
  const text = [
    'git commit -m "fix: job-run --name x now wakes"',
    'echo use job-run --name x',
    "cat > notes.md <<'EOF'\njob-run --name x -- y\nEOF",
  ]
  for (const command of text) await bash($, w, { command, agentId: 'a-builder' })
  await bash($, w, { command: 'bash -c "job-run --name a -- x"', agentId: 'a-builder' })
  await bash($, w, { command: 'FOO=1 nohup "$HOME/.local/bin/job-run" --stdin --name b -- y', agentId: 'a-builder' })
  expect(w.tool.commands).toEqual([
    ...text,
    `bash -c "job-run --agent 'a-builder' --name a -- x"`,
    `FOO=1 nohup "$HOME/.local/bin/job-run" --agent 'a-builder' --stdin --name b -- y`,
  ])
})

// A serve job (`job-run --serve`, #2150) leaves a `serve` file holding its port.
const SERVE_START = { command: 'job-run --serve 8793 --name hunt -- python3 -m http.server 8793', run_in_background: true }

test('a serve job stopped by --stop ends its watch without a wake', async ($, on) => {
  const w = world(on)
  await bash($, w, SERVE_START, () => {
    w.jobs.hunt = job('100', ALIVE, { serve: '8793' })
  })
  w.at('hunt').status = [0, 'stopped hunt rc=143 cause=stopped ended=t']
  await w.clock.advance(POLL * 3)
  expect(w.wakes).toEqual([])
  expect(w.at('hunt').markers['woken-end']).toBe('100')
})

test('a live serve job is not woken by a failure-looking log line, and wakes when it exits on its own', async ($, on) => {
  const w = world(on)
  await bash($, w, SERVE_START, () => {
    w.jobs.hunt = job('100', ALIVE, { serve: '8793', progress: ['2026-10-13T00:00:00Z Error: favicon not found'] })
  })
  await w.clock.advance(POLL * 3)
  expect(w.wakes).toEqual([])
  w.at('hunt').status = [0, 'finished hunt rc=0 cause=exit ended=t']
  await w.clock.advance(POLL)
  expect(w.wakes).toEqual([`job-wake: job hunt: finished hunt rc=0 cause=exit ended=t\nprogress: ${JOBS}/hunt/progress`])
})

test("a subagent's job-run --stop is left as typed, since --stop takes nothing else", async ($, on) => {
  const w = world(on)
  await bash($, w, { command: 'job-run --stop hunt', agentId: 'a-builder' })
  expect(w.tool.commands).toEqual(['job-run --stop hunt'])
})
