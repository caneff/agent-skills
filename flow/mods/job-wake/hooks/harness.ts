// The world the job-wake tests share. A launch reaches the mod through the
// `session` file `job-run` writes, so no test depends on how the command was
// spelled.
import type { AgentInfo, AgentStatus, On } from 'claude-code'
import { mock } from 'claude-code/testing'
import type { Engine } from 'claude-code/testing'

export const JOBS = '/home/test/.cache/agent-jobs'
export const POLL = 5000
const ME = 'S1'

// One run as `job-run` leaves it on disk: who started it, the pid file's
// text, the code and line `job-run --status` answers, the progress lines and
// the mod's own markers.
export type Job = { session: string; pid: string; status: [number, string]; progress: string[]; markers: Record<string, string>; group?: string; launcher?: string; serve?: string }
export const job = (pid: string, status: [number, string], more: Partial<Job> = {}): Job => ({ session: ME, pid, status, progress: [], markers: {}, ...more })

export const ALIVE: [number, string] = [10, 'alive hunt pid=100 last=x']
export const DONE: [number, string] = [0, 'finished hunt rc=0 cause=exit ended=2026-10-13T00:00:00Z']

export const ended = (n: string, rc = 0, cause = 'exit'): [number, string] => [0, `finished ${n} rc=${rc} cause=${cause} ended=t`]

// An agent row as the engine lists it: the fields the mod reads come from the
// test, the rest are fixed, so the fake has the engine's whole shape.
const agentInfo = (a: { id: string; name?: string; status?: AgentStatus }): AgentInfo => ({
  description: '', type: 'general-purpose', status: 'idle', kind: 'local_agent', taskStatus: 'running', label: '',
  startTime: 0, cwd: '/home/test', tokenCount: 0, tokenSamples: [], hasRow: false, ...a,
})

export const world = (on: On) => {
  const jobs: Record<string, Job> = {}
  const at = (name: string): Job => jobs[name] ?? (() => { throw new Error(`no job ${name}`) })()
  // Each wake as the model reads it: the row appended for it, else the prompt's
  // text. Apart: `prompts` is what the user sees, `rows` what was appended, and
  // `order` which of the two came first.
  const wakes: string[] = []
  const prompts: string[] = []
  const rows: string[] = []
  const order: ('append' | 'submit')[] = []
  // `refuse` maps an agent to the reason its inbox turns a message away.
  const agents: { id: string; name?: string; status?: AgentStatus }[] = []
  const sends: { to: string; text: string }[] = []
  const refuse: Record<string, string> = {}
  const logs: string[] = []
  const faults = { tailFails: false, statusThrows: false, progressGrepCode: undefined as number | undefined, drop: undefined as string | undefined, agentListDenied: false, appendDeny: undefined as string | undefined }
  // `commands` is each Bash command as it reached the tool, after the mod.
  const tool: { run: () => void; deny?: string; commands: string[] } = { run: () => {}, commands: [] }
  const clock = mock.clock(on)
  mock.env(on, { HOME: '/home/test' })
  on('session.id', () => ({ value: ME }))
  on('session.start', (_$, e) => ({ cwd: e.cwd }))
  on('ui.log', (_$, e) => {
    logs.push(e.text)
    return { value: undefined }
  })
  const file = (path: string) => new RegExp(`^${JOBS}/([^/]+)/([^/]+)$`).exec(path)
  on('fs.read', (_$, e) => {
    const m = file(e.path)
    const j = m === null ? undefined : jobs[m[1]!]
    const text = j === undefined ? undefined : m![2] === 'pid' ? j.pid : m![2] === 'group' ? j.group : m![2] === 'launcher' ? j.launcher : m![2] === 'serve' ? j.serve : j.markers[m![2]!]
    return text === undefined ? { deny: `ENOENT ${e.path}` } : { value: `${text}\n` }
  })
  on('fs.write', (_$, e) => {
    const m = file(e.path)
    const j = m === null ? undefined : jobs[m[1]!]
    if (j === undefined) return { deny: `ENOENT ${e.path}` }
    j.markers[m![2]!] = e.text.trim()
    return { value: undefined }
  })
  on('process.run', (_$, e) => {
    const [cmd, ...args] = e.argv
    const out = (exitCode: number, stdout: string, stderr = '') => ({ value: { exitCode, stdout, stderr, isStdoutTruncated: false, isStderrTruncated: false } })
    if (cmd === 'job-run' && args[0] === '--status') {
      if (faults.statusThrows) return { deny: 'spawn job-run ENOENT' }
      const j = jobs[args[1] ?? '']
      return j === undefined ? out(12, `unknown ${args[1]}: no run directory\n`) : out(j.status[0], `${j.status[1]}\n`)
    }
    if (cmd === 'grep' && args[0] === '-rlx') {
      const id = args[args.indexOf('-e') + 1]
      const hits = Object.keys(jobs).filter(n => jobs[n]!.session === id).map(n => `${JOBS}/${n}/session`)
      return hits.length === 0 ? out(1, '') : out(0, `${hits.join('\n')}\n`)
    }
    if (cmd === 'grep' && args[0] === '-m1') {
      if (faults.progressGrepCode !== undefined) return out(faults.progressGrepCode, '', 'grep: progress: Permission denied\n')
      const name = /agent-jobs\/([^/]+)\/progress$/.exec(args.at(-1) ?? '')?.[1] ?? ''
      const hit = (jobs[name]?.progress ?? []).find(l => new RegExp(args[args.indexOf('-P') + 1] ?? '').test(l))
      return hit === undefined ? out(1, '') : out(0, `${hit}\n`)
    }
    if (cmd === 'tail') {
      if (faults.tailFails) return out(1, '', 'tail: cannot open progress\n')
      const name = /agent-jobs\/([^/]+)\/progress$/.exec(args.at(-1) ?? '')?.[1] ?? ''
      const last = (jobs[name]?.progress ?? []).slice(-Number(args[args.indexOf('-n') + 1]))
      return out(0, last.map(l => `${l}\n`).join(''))
    }
    return out(127, '')
  })
  on('prompt.submit', (_$, e) => {
    if (faults.drop !== undefined) return { drop: faults.drop }
    wakes.push(rows.findLast(r => r.split('\n')[0] === e.text) ?? e.text)
    prompts.push(e.text)
    order.push('submit')
    return { text: e.text }
  })
  on('session.append', (_$, e, next) => {
    if (faults.appendDeny !== undefined) return { deny: faults.appendDeny }
    if (e.message.type !== 'user') return { deny: `a ${e.message.type} row is never read by the model` }
    rows.push(e.message.content.map(c => c.text).join(''))
    order.push('append')
    return next(e)
  })
  on('agent.list', () => (faults.agentListDenied ? { deny: 'agent list unavailable' } : { value: agents.map(agentInfo) }))
  on('session.send', (_$, e) => {
    const reason = refuse[e.to]
    if (reason !== undefined) return { isDelivered: false, reason }
    sends.push({ to: e.to, text: e.text })
    return { isDelivered: true }
  })
  on('tool.call', { tool: 'Bash' }, (_$, e) => {
    tool.commands.push(e.command)
    tool.run()
    return tool.deny === undefined ? { result: 'ran' } : { deny: tool.deny }
  })
  return { jobs, at, wakes, prompts, rows, order, agents, sends, refuse, logs, faults, clock, tool }
}

// Runs one Bash call through the mod; `during` is what the command did to the
// job directories by the time it returned. The mod's short look for a new run
// sleeps on the mocked clock, so the clock moves one second while it runs.
export const bash = async ($: Engine, w: ReturnType<typeof world>, input: { command: string; run_in_background?: boolean; agentId?: string }, during: () => void = () => {}) => {
  w.tool.run = during
  const answer = $.tool.call({ tool: 'Bash', ...input })
  await w.clock.advance(1000)
  return answer
}

export const START = { command: 'job-run --name hunt -- python3 hunt.py', run_in_background: true }
