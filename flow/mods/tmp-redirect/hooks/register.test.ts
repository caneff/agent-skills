import { test, expect } from 'claude-code/testing'

// Runs one Bash command through the mod and returns what reached the engine
// beneath it (`seen`, undefined if the call was denied) and the answer.
const call = async ($: any, on: any, command: string) => {
  let seen: any
  on('tool.call', { tool: 'Bash' }, (_$: any, e: any) => {
    seen = e
    return { result: 'ran' }
  })
  const answer = await $.tool.call({ tool: 'Bash', command })
  return { seen, answer }
}

const denied = async ($: any, on: any, command: string) => {
  const { seen, answer } = await call($, on, command)
  expect(seen).toBe(undefined)
  expect(String(answer.text ?? answer.deny)).toContain('.scratch/')
}

const allowed = async ($: any, on: any, command: string) => {
  const { seen } = await call($, on, command)
  expect(seen.command).toBe(command)
}

test('> into /tmp is denied, naming .scratch/', async ($, on) => denied($, on, 'echo x > /tmp/a.log'))
test('>> into /tmp is denied', async ($, on) => denied($, on, 'echo x >> /tmp/a.log'))
test('tee into /tmp is denied', async ($, on) => denied($, on, 'cmd | tee /tmp/a'))
test('tee -a into /tmp is denied', async ($, on) => denied($, on, 'cmd | tee -a /tmp/a'))
test('curl -o into /tmp is denied', async ($, on) => denied($, on, 'curl -o /tmp/a URL'))
test('--output into /tmp is denied', async ($, on) => denied($, on, 'tool --output /tmp/a.json'))
test('a stderr redirect into /tmp is denied', async ($, on) => denied($, on, 'make 2> /tmp/err.log'))
test('a quoted target is still denied', async ($, on) => denied($, on, 'echo x > "/tmp/a b.log"'))
test('a redirect with no space is denied', async ($, on) => denied($, on, 'echo x >/tmp/a'))
test('a /tmp target in a later pipeline stage is denied', async ($, on) => denied($, on, 'a && b; c &> /tmp/x'))

test('the session scratchpad is allowed', async ($, on) => allowed($, on, 'echo x > /tmp/claude-1000/x'))
test('.scratch/ is allowed', async ($, on) => allowed($, on, 'echo x > .scratch/a.log'))
test('reading /tmp is allowed', async ($, on) => allowed($, on, 'cat /tmp/a'))
test('a read piped on is allowed', async ($, on) => allowed($, on, 'grep -r foo /tmp/a | wc -l'))
test('/dev/null and fd redirects are allowed', async ($, on) => allowed($, on, 'cmd > /dev/null 2>&1'))
test('a lookalike prefix is not the scratchpad', async ($, on) => denied($, on, 'echo x > /tmp/claude-notes.txt'))
test('a path merely containing /tmp is allowed', async ($, on) => allowed($, on, 'echo x > ./build/tmp/a'))
test('a non-Bash call is untouched', async ($, on) => {
  let seen: any
  on('tool.call', { tool: 'Read' }, (_$: any, e: any) => {
    seen = e
    return { result: 'ran' }
  })
  await $.tool.call({ tool: 'Read', command: 'echo x > /tmp/a' })
  expect(seen.command).toBe('echo x > /tmp/a')
})
