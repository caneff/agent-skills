import type { EngineInterface, Register } from 'claude-code'

// The failure signature ADR 0003 rules a watch on a still-running job matches:
// the early wake. What a match means once the run has ended is that ADR's rule.
// Matched against a progress line (`<timestamp> <text>`) with `grep -P` (#1894).
// A line whose text opens, indentation aside, with a pass mark (✔ ✓ ok) never
// matches, whatever it names: a passing test title may say Error or Killed. The
// `(?![ \t])` after the blanks stops them backing off one, which would hide an
// indented mark from the lookahead. Any other line matches on:
//   - Traceback, REJECTED, bad_alloc, Killed or `not ok`, anywhere in it;
//   - `Error` or a `<name>Error:` (`TypeError: x`) that opens its text. Mid-line
//     it is often benign log text (`skipped because it changed: Error: same`);
//   - a ✖ that opens its text and names something, which the bare summary
//     header `✖ failing tests:` does not.
// An `rc=` never matches: job-run's own exit comes from `job-run --status`, so
// one in the output is an echo about some other command.
const SIGNATURE =
  '^\\S+[ \\t]+(?![ \\t])(?!✔|✓|ok )(?:.*(?:Traceback|REJECTED|bad_alloc|Killed|not ok)\\b|Error\\b|\\w+Error:|✖(?!\\s*(?:failing tests:)?\\s*$))'
const POLL_MS = 5000
// How long after a Bash call the mod keeps looking for a run that call
// started: a job launched behind a slow step records itself late.
const SCAN_WINDOW_MS = 120000
// The post-call look for a new run, so the Bash result can say it is watched:
// a background launch returns before `job-run` has written its pid.
const ANNOUNCE_TRIES = 4
const ANNOUNCE_GAP_MS = 250

// `job-run --status` exit codes (flow/bin/job-run).
const FINISHED = 0
const ALIVE = 10
const KILLED = 11
const NO_RUN = 12

// One run of a job this session started: `job-run` wrote this session's id to
// the run directory's `session` file. A rerun under the same name has another
// pid, so it is another run. `group` is what `job-run --group` recorded: the
// session is woken once for all the runs of a group, not once per run.
type Run = { name: string; pid: string; group?: string }

// Per-repo expected lines (#2373): a repo declares harmless signature-like
// output it knows its jobs print, one plain substring per line in
// `<cwd>/.job-wake-expected` (`#` comments and blanks ignored). A matched
// line containing any declared substring never wakes. Absent file = the
// pre-#2373 behaviour, unchanged. Read fresh each tick (cheap, small file)
// so editing it takes effect without a reload.
const EXPECTED_FILE = '.job-wake-expected'

// An echoed source line (pytest echoes the failing source with its path):
// text like `tests/test_x.py:42: assert ...` or a quoted `>` frame carries
// the signature as *code being shown*, not as output. Such lines never wake.
const ECHOED_SOURCE = /^(?:[\w./-]+\.(?:py|js|ts|tsx|jsx):\d+:|>\s)/

const expectedLines = async ($: EngineInterface): Promise<string[]> => {
  if (repoCwd === undefined) return []
  const text = await $.fs.read(`${repoCwd}/${EXPECTED_FILE}`).catch(() => undefined)
  if (typeof text !== 'string') return []
  return text
    .split('\n')
    .map((l) => l.trim())
    .filter((l) => l !== '' && !l.startsWith('#'))
}

const isExpectedOrEchoed = (line: string, expected: string[]): boolean => {
  const text = line.replace(/^\S+[ \t]+/, '')
  if (ECHOED_SOURCE.test(text)) return true
  return expected.some((needle) => text.includes(needle))
}

// Module state: a reload starts it over, and the next scan refills it from
// the job directories, where the `woken-*` markers say what was already sent.
let repoCwd: string | undefined
const runs = new Map<string, Run>()
const logged = new Set<string>()
let timer: { cancel: () => void } | undefined
let scanUntil = 0
let isTicking = false

const jobsDir = async ($: EngineInterface) => `${(await $.env.get('HOME')) ?? ''}/.cache/agent-jobs`

// Says a failure once: a tick repeats every few seconds.
const logOnce = async ($: EngineInterface, text: string) => {
  if (logged.has(text)) return
  logged.add(text)
  await $.ui.log(`job-wake: ${text}`)
}

const firstLine = async ($: EngineInterface, path: string): Promise<string | undefined> => {
  const text = await $.fs.read(path).catch(() => undefined)
  return typeof text === 'string' && text.trim() !== '' ? text.trim().split('\n')[0] : undefined
}

// A marker holds the pid of the run it was written for, so one left by an
// earlier run under the same name does not count.
const isMarked = async ($: EngineInterface, run: Run, marker: string) =>
  (await firstLine($, `${await jobsDir($)}/${run.name}/${marker}`)) === run.pid
const mark = async ($: EngineInterface, run: Run, marker: string) =>
  $.fs.write(`${await jobsDir($)}/${run.name}/${marker}`, `${run.pid}\n`)

// Finds this session's runs that have not had their end reported, and returns
// the ones it had not seen before.
const scan = async ($: EngineInterface): Promise<Run[]> => {
  const dir = await jobsDir($)
  const found = await $.process.run(['grep', '-rlx', '--include=session', '-e', await $.session.id(), dir])
  // grep answers 1 for no match; anything else is a search that did not run.
  if (found.exitCode !== 0 && found.exitCode !== 1) throw new Error(`could not list ${dir}: ${found.stderr.trim()}`)
  const fresh: Run[] = []
  for (const path of found.stdout.split('\n')) {
    const name = /\/([^/]+)\/session$/.exec(path)?.[1]
    if (name === undefined) continue
    const pid = await firstLine($, `${dir}/${name}/pid`)
    if (pid === undefined || runs.has(runKey({ name, pid }))) continue
    const run: Run = { name, pid, group: await firstLine($, `${dir}/${name}/group`) }
    if (await isMarked($, run, 'woken-end')) continue
    runs.set(runKey(run), run)
    fresh.push(run)
  }
  return fresh
}

const statusOf = async ($: EngineInterface, run: Run): Promise<{ code: number; line: string }> => {
  const out = await $.process.run(['job-run', '--status', run.name])
  return { code: out.exitCode, line: (out.stdout || out.stderr).trim() }
}

const failureLine = async ($: EngineInterface, run: Run): Promise<string | undefined> => {
  const progressPath = `${await jobsDir($)}/${run.name}/progress`
  const expected = await expectedLines($)
  if (expected.length === 0 && repoCwd === undefined) {
    const out = await $.process.run(['grep', '-m1', '-P', SIGNATURE, progressPath])
    if (out.exitCode === 0) return out.stdout.trim()
    if (out.exitCode === 1) return undefined
    throw new Error(`could not search ${run.name}'s progress: ${out.stderr.trim()}`)
  }
  // #2373: with expectations (or a known cwd) scan every match and return
  // the first that is neither declared-expected nor echoed source.
  const out = await $.process.run(['grep', '-P', SIGNATURE, progressPath])
  if (out.exitCode === 1) return undefined
  if (out.exitCode !== 0) throw new Error(`could not search ${run.name}'s progress: ${out.stderr.trim()}`)
  for (const line of out.stdout.split('\n')) {
    if (line.trim() !== '' && !isExpectedOrEchoed(line, expected)) return line.trim()
  }
  return undefined
}

// True when the prompt entered the session. A wake that did not is left
// unmarked, so the next tick sends it again.
const wake = async ($: EngineInterface, run: Run, status: string, matched?: string): Promise<boolean> => {
  // A run job-run killed at its time limit is a stalled job: say so.
  const stalled = / cause=timeout( |$)/.test(status) ? ' — timed out at its time limit; read as stalled unless the job was meant to run longer' : ''
  const lines = [`job-wake: job ${run.name}: ${status}${stalled}`]
  if (matched !== undefined) lines.push(`matched line: ${matched}`)
  lines.push(`progress: ${await jobsDir($)}/${run.name}/progress`)
  const sent = await $.prompt.submit({ text: lines.join('\n') })
  if (sent.drop === undefined) return true
  await logOnce($, `the wake for ${run.name} did not enter the session (${sent.drop}); it will be sent again`)
  return false
}

const runKey = (run: Run) => `${run.name}:${run.pid}`

// A run's state now, or undefined (and the run forgotten) when a rerun under
// its name replaced it or its directory is gone: its end can no longer be read.
const readState = async ($: EngineInterface, run: Run) => {
  if ((await firstLine($, `${await jobsDir($)}/${run.name}/pid`)) !== run.pid) return void runs.delete(runKey(run))
  const { code, line } = await statusOf($, run)
  if (code === NO_RUN) return void runs.delete(runKey(run))
  const hasEnded = code === FINISHED || code === KILLED
  if (!hasEnded && code !== ALIVE) throw new Error(`job-run --status ${run.name} exited ${code}: ${line}`)
  return { code, line, hasEnded }
}

const check = async ($: EngineInterface, run: Run) => {
  const key = runKey(run)
  const state = await readState($, run)
  if (state === undefined) return
  const { line, hasEnded } = state
  const matched = (await isMarked($, run, 'woken-line')) ? undefined : await failureLine($, run)
  if (!hasEnded && matched === undefined) return
  const status = hasEnded ? line : 'still running, and its output matched a failure signature'
  if (!(await wake($, run, status, matched))) return
  if (matched !== undefined) await mark($, run, 'woken-line')
  if (!hasEnded) return
  await mark($, run, 'woken-end')
  runs.delete(key)
}

// One wake for a group (the rule is in flow/bin/job-run's header). A failure
// line alone, in a member still running, wakes but ends no watch: the group
// still wakes at its last end or an ended failure, as a run with no group does.
// A matched line fails only a running member (ADR 0003).
// Marking every member, a running one included, is what silences the rest; a
// wake that did not enter the session marks none, so it is sent again.
const checkGroup = async ($: EngineInterface, group: string, members: Run[]) => {
  const rows: { run: Run; line: string; hasEnded: boolean; hasFailed: boolean; matched?: string }[] = []
  for (const run of members) {
    const state = await readState($, run)
    if (state === undefined) continue
    const { code, line, hasEnded } = state
    rows.push({ run, line, hasEnded, hasFailed: code === KILLED || (code === FINISHED && !/ rc=0 /.test(line)) })
  }
  let isLineWoken = false
  for (const r of rows) isLineWoken ||= await isMarked($, r.run, 'woken-line')
  if (!isLineWoken) for (const r of rows) r.matched = await failureLine($, r.run)
  const failed = rows.find(r => r.hasFailed) ?? rows.find(r => !r.hasEnded && r.matched !== undefined)
  const endedCount = rows.filter(r => r.hasEnded).length
  const isDone = rows.length > 0 && endedCount === rows.length
  if (failed === undefined && !isDone) return
  const lines = [
    failed === undefined
      ? `job-wake: group ${group}: all ${rows.length} jobs ended`
      : `job-wake: group ${group}: ${failed.run.name} failed (${endedCount} of ${rows.length} jobs ended)`,
  ]
  for (const r of failed === undefined ? rows : [failed]) lines.push(r.line)
  if (failed?.matched !== undefined) lines.push(`matched line: ${failed.matched}`)
  if (failed !== undefined) lines.push(`progress: ${await jobsDir($)}/${failed.run.name}/progress`)
  const sent = await $.prompt.submit({ text: lines.join('\n') })
  if (sent.drop !== undefined) {
    await logOnce($, `the wake for group ${group} did not enter the session (${sent.drop}); it will be sent again`)
    return
  }
  const isLineOnly = !isDone && !rows.some(r => r.hasFailed)
  for (const { run } of rows) {
    await mark($, run, isLineOnly ? 'woken-line' : 'woken-end')
    if (!isLineOnly) runs.delete(runKey(run))
  }
}

const tick = async ($: EngineInterface) => {
  if (isTicking) return
  isTicking = true
  try {
    const now = await $.clock.now()
    if (now < scanUntil) await scan($).catch(err => logOnce($, String((err as Error)?.message ?? err)))
    const all = [...runs.values()]
    for (const run of all.filter(r => r.group === undefined)) await check($, run).catch(err => logOnce($, String((err as Error)?.message ?? err)))
    for (const group of new Set(all.flatMap(r => (r.group === undefined ? [] : [r.group]))))
      await checkGroup($, group, all.filter(r => r.group === group)).catch(err => logOnce($, String((err as Error)?.message ?? err)))
    if (runs.size === 0 && now >= scanUntil) {
      timer?.cancel()
      timer = undefined
    }
  } finally {
    isTicking = false
  }
}

const arm = ($: EngineInterface) => {
  if (timer === undefined) timer = $.clock.every(POLL_MS, () => void tick($))
}

export const register: Register = on => {
  // A reload, or a session picked up again, finds its unreported runs here.
  on('session.start', async ($, e, next) => {
    const result = await next(e)
    // #2373: remember the repo root so `.job-wake-expected` resolves there.
    repoCwd = (e as { cwd?: string }).cwd ?? repoCwd
    scanUntil = (await $.clock.now()) + SCAN_WINDOW_MS
    arm($)
    return result
  })

  on('tool.call', { tool: 'Bash' }, async ($, e, next) => {
    const result = await next(e)
    scanUntil = (await $.clock.now()) + SCAN_WINDOW_MS
    arm($)
    const mayLaunch = e.run_in_background === true || /job-run/.test(e.command)
    let fresh: Run[] = []
    for (let i = 0; i < (mayLaunch ? ANNOUNCE_TRIES : 1) && fresh.length === 0; i++) {
      if (i > 0) await $.clock.sleep(ANNOUNCE_GAP_MS)
      fresh = await scan($).catch(async err => {
        await logOnce($, String((err as Error)?.message ?? err))
        return []
      })
    }
    const watched: string[] = []
    for (const run of fresh) {
      // A foreground run that ended inside this call is in the result the
      // model is about to read; waking it again would say nothing new.
      const hasEndedHere =
        e.run_in_background !== true && [FINISHED, KILLED].includes((await statusOf($, run).catch(() => ({ code: ALIVE }))).code)
      if (hasEndedHere) {
        await mark($, run, 'woken-end')
        runs.delete(runKey(run))
      } else watched.push(run.name)
    }
    // A refused call has no result to add the note to; its runs are watched all the same.
    if (watched.length === 0 || result.deny !== undefined) return result
    const note = `job-wake: watching ${watched.join(', ')}; end the turn, and a prompt arrives when it ends or prints a failure line.`
    return { ...result, context: [...(result.context ?? []), note] }
  })
}
