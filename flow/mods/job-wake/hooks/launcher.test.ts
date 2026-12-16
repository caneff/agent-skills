// Runs a subagent or teammate launched.
import { test, expect } from 'claude-code/testing'
import { JOBS, POLL, ALIVE, DONE, START, job, world, bash } from './harness'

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
  expect(w.sends).toEqual([{ to: 'a-builder', text: `job-wake: job hunt: ${DONE[1]}\nprogress: ${JOBS}/hunt/progress\noutput tail: (no output)` }])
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
    `job-wake: job hunt: ${DONE[1]}\nprogress: ${JOBS}/hunt/progress\noutput tail: (no output)\nlaunched by agent a-gone, which is no longer in this session; the wake comes here instead`,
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
  expect(w.wakes).toEqual([`job-wake: job hunt: ${DONE[1]}\nprogress: ${JOBS}/hunt/progress\noutput tail: (no output)`])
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

test("a subagent's job-run --stop is left as typed, since --stop takes nothing else", async ($, on) => {
  const w = world(on)
  await bash($, w, { command: 'job-run --stop hunt', agentId: 'a-builder' })
  expect(w.tool.commands).toEqual(['job-run --stop hunt'])
})
