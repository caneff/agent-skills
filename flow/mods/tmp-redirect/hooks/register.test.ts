import type { On } from 'claude-code'
import { test, expect } from 'claude-code/testing'
import type { Engine } from 'claude-code/testing'

// Runs one Bash command through the mod and reports what reached the engine
// beneath it (`ran`, undefined if the call was denied) and the answer text. No
// assertion lives here, so a call that never ran fails on `expect`, never on a
// TypeError.
const run = async ($: Engine, on: On, command: string) => {
  let ran: string | undefined
  on('tool.call', { tool: 'Bash' }, (_$, e) => {
    ran = e.command
    return { result: 'ran' }
  })
  const answer = await $.tool.call({ tool: 'Bash', command })
  return { ran, text: String(answer.text ?? answer.deny ?? '') }
}

test('> into /tmp is denied, naming .scratch/', async ($, on) => {
  const { ran, text } = await run($, on, 'echo x > /tmp/a.log')
  expect(ran).toBe(undefined)
  expect(text).toContain('.scratch/')
})
test('>> into /tmp is denied', async ($, on) => {
  expect((await run($, on, 'echo x >> /tmp/a.log')).ran).toBe(undefined)
})
test('tee into /tmp is denied', async ($, on) => {
  expect((await run($, on, 'cmd | tee /tmp/a')).ran).toBe(undefined)
})
test('tee -a into /tmp is denied', async ($, on) => {
  expect((await run($, on, 'cmd | tee -a /tmp/a')).ran).toBe(undefined)
})
test('curl -o into /tmp is denied', async ($, on) => {
  expect((await run($, on, 'curl -o /tmp/a URL')).ran).toBe(undefined)
})
test('curl with combined flags ending in o is denied', async ($, on) => {
  expect((await run($, on, 'curl -sSo /tmp/a URL')).ran).toBe(undefined)
})
test('curl -o with no space is denied', async ($, on) => {
  expect((await run($, on, 'curl -o/tmp/a URL')).ran).toBe(undefined)
})
test('--output into /tmp is denied', async ($, on) => {
  expect((await run($, on, 'tool --output /tmp/a.json')).ran).toBe(undefined)
})
test('--output= into /tmp is denied', async ($, on) => {
  expect((await run($, on, 'tool --output=/tmp/a.json')).ran).toBe(undefined)
})
test('a stderr redirect into /tmp is denied', async ($, on) => {
  expect((await run($, on, 'make 2> /tmp/err.log')).ran).toBe(undefined)
})
test('a quoted target is still denied', async ($, on) => {
  expect((await run($, on, 'echo x > "/tmp/a b.log"')).ran).toBe(undefined)
})
test('a redirect with no space is denied', async ($, on) => {
  expect((await run($, on, 'echo x >/tmp/a')).ran).toBe(undefined)
})
test('a /tmp target in a later command is denied', async ($, on) => {
  expect((await run($, on, 'a && b; c &> /tmp/x')).ran).toBe(undefined)
})
test('a doubled slash is still /tmp', async ($, on) => {
  expect((await run($, on, 'echo x > //tmp/a')).ran).toBe(undefined)
})
test('a .. out of the scratchpad is denied', async ($, on) => {
  expect((await run($, on, 'echo x > /tmp/claude-1000/../x')).ran).toBe(undefined)
})
test('a lookalike prefix is not the scratchpad', async ($, on) => {
  expect((await run($, on, 'echo x > /tmp/claude-notes.txt')).ran).toBe(undefined)
})

test('the session scratchpad is allowed', async ($, on) => {
  expect((await run($, on, 'echo x > /tmp/claude-1000/x')).ran).toBe('echo x > /tmp/claude-1000/x')
})
test('.scratch/ is allowed', async ($, on) => {
  expect((await run($, on, 'echo x > .scratch/a.log')).ran).toBe('echo x > .scratch/a.log')
})
test('reading /tmp is allowed', async ($, on) => {
  expect((await run($, on, 'cat /tmp/a')).ran).toBe('cat /tmp/a')
})
test('a read piped on is allowed', async ($, on) => {
  expect((await run($, on, 'grep -r foo /tmp/a | wc -l')).ran).toBe('grep -r foo /tmp/a | wc -l')
})
test('/dev/null and fd redirects are allowed', async ($, on) => {
  expect((await run($, on, 'cmd > /dev/null 2>&1')).ran).toBe('cmd > /dev/null 2>&1')
})
test('a path merely containing /tmp is allowed', async ($, on) => {
  expect((await run($, on, 'echo x > ./build/tmp/a')).ran).toBe('echo x > ./build/tmp/a')
})
test('grepping a file for the word tee is a read', async ($, on) => {
  expect((await run($, on, 'grep tee /tmp/app.log')).ran).toBe('grep tee /tmp/app.log')
})
test('rg for a quoted tee is a read', async ($, on) => {
  expect((await run($, on, "rg -n 'tee' /tmp/x.log")).ran).toBe("rg -n 'tee' /tmp/x.log")
})
test('grep -o is not an output flag', async ($, on) => {
  expect((await run($, on, 'grep -o /tmp/foo build.log')).ran).toBe('grep -o /tmp/foo build.log')
})
test('a > inside single quotes is text, not a redirect', async ($, on) => {
  const c = `git commit -m 'redirect > /tmp/x is now denied'`
  expect((await run($, on, c)).ran).toBe(c)
})
test('a > inside double quotes is text, not a redirect', async ($, on) => {
  const c = 'echo "a > /tmp/b"'
  expect((await run($, on, c)).ran).toBe(c)
})
test('a > inside a heredoc body is text, not a redirect', async ($, on) => {
  const c = 'cat > .scratch/doc.md <<EOF\nuse x > /tmp/y here\nEOF'
  expect((await run($, on, c)).ran).toBe(c)
})
test('a redirect after a heredoc ends is still checked', async ($, on) => {
  expect((await run($, on, 'cat <<EOF\nbody\nEOF\necho x > /tmp/a')).ran).toBe(undefined)
})
test('a non-Bash call is untouched', async ($, on) => {
  const seen: { file_path: string }[] = []
  on('tool.call', { tool: 'Read' }, (_$, e) => {
    seen.push(e)
    return { result: 'ran' }
  })
  await $.tool.call({ tool: 'Read', file_path: '/tmp/a' })
  expect(seen[0]?.file_path).toBe('/tmp/a')
})
