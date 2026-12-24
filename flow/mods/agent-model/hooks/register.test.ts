import type { FsEntry } from 'claude-code'
import { test, expect, mock } from 'claude-code/testing'

const AGENTS = '/home/test/.claude/agents'

// Runs one Agent call through the mod and returns what reached the engine
// beneath it (`seen`, undefined if the call was denied) and the answer.
const call = async ($: any, on: any, input: Record<string, unknown>, files: Record<string, string> = {}) => {
  mock.env(on, { HOME: '/home/test' })
  on('fs.read', ($$: any, e: any) => {
    // A relative path reaches the hook resolved against the working directory.
    // An exact key wins, so `/home/test/.claude/agents/x.md` is never taken
    // for the project-relative `.claude/agents/x.md` it ends with.
    const keys = Object.keys(files)
    const key = keys.find(k => e.path === k) ??
      (e.path.startsWith('/home/test/') ? undefined : keys.find(k => !k.startsWith('/') && e.path.endsWith(`/${k}`)))
    const text = key === undefined ? undefined : files[key]
    if (text === undefined) return { deny: `ENOENT ${e.path}` }
    return { value: text }
  })
  // A directory lists the file names directly under it, by the same rules.
  on('fs.list', ($$: any, e: any) => {
    const dir = e.path.replace(/\/$/, '')
    const names = Object.keys(files)
      .filter(k => {
        const slash = k.lastIndexOf('/')
        const kd = k.slice(0, slash)
        // Same rule as fs.read: an absolute key lists only its exact directory;
        // a project-relative key also lists under any cwd-resolved path, except
        // inside the fake HOME.
        if (k.startsWith('/')) return kd === dir
        return kd === dir || (!dir.startsWith('/home/test/') && dir.endsWith(`/${kd}`))
      })
      .map(k => k.slice(k.lastIndexOf('/') + 1))
    // The shape the engine sends: FsEntry objects, never bare names.
    const entries: FsEntry[] = names.map(name => ({ name, kind: 'file', size: 0, mtimeMs: 0, isLink: false }))
    if (names.length === 0) return { deny: `ENOENT ${e.path}` }
    return { value: entries }
  })
  let seen: any
  on('tool.call', { tool: 'Agent' }, (_$: any, e: any) => {
    seen = e
    return { result: 'ran' }
  })
  const answer = await $.tool.call({ tool: 'Agent', description: 'x', prompt: 'p', ...input })
  return { seen, answer }
}

test('Agent call without model is denied, names the rubric', async ($, on) => {
  const { seen, answer } = await call($, on, {})
  expect(seen).toBe(undefined)
  expect(String(answer.text ?? answer.deny)).toContain('explore/lookup')
})

test('Agent call with model set proceeds', async ($, on) => {
  const { seen } = await call($, on, { model: 'sonnet' })
  expect(seen.model).toBe('sonnet')
})

test('fork call without model proceeds untouched', async ($, on) => {
  const { seen } = await call($, on, { subagent_type: 'fork' })
  expect(seen.model).toBe(undefined)
})

test('Explore with opus is rewritten to sonnet', async ($, on) => {
  const { seen } = await call($, on, { subagent_type: 'Explore', model: 'opus' })
  expect(seen.model).toBe('sonnet')
})

test('Explore with fable is rewritten to sonnet', async ($, on) => {
  const { seen } = await call($, on, { subagent_type: 'Explore', model: 'fable' })
  expect(seen.model).toBe('sonnet')
})

test('Explore with sonnet proceeds', async ($, on) => {
  const { seen } = await call($, on, { subagent_type: 'Explore', model: 'sonnet' })
  expect(seen.model).toBe('sonnet')
})

test('Explore with haiku proceeds, kept haiku', async ($, on) => {
  const { seen } = await call($, on, { subagent_type: 'Explore', model: 'haiku' })
  expect(seen.model).toBe('haiku')
})

test('Explore with no model is rewritten to sonnet', async ($, on) => {
  const { seen } = await call($, on, { subagent_type: 'Explore' })
  expect(seen.model).toBe('sonnet')
})

test('an agent type whose definition sets its own model passes untouched', async ($, on) => {
  const { seen } = await call($, on, { subagent_type: 'diff-reviewer' }, {
    [`${AGENTS}/diff-reviewer.md`]: '---\nname: diff-reviewer\nmodel: opus\n---\nbody',
  })
  expect(seen.model).toBe(undefined)
})

test('an agent type whose definition sets no model is denied when bare', async ($, on) => {
  const { seen, answer } = await call($, on, { subagent_type: 'helper' }, {
    [`${AGENTS}/helper.md`]: '---\nname: helper\n---\nmodel: opus in the body only',
  })
  expect(seen).toBe(undefined)
  expect(String(answer.text ?? answer.deny)).toContain('explore/lookup')
})

test('model: inherit does not count as the definition setting its own model', async ($, on) => {
  const { seen } = await call($, on, { subagent_type: 'inh' }, {
    [`${AGENTS}/inh.md`]: '---\nname: inh\nmodel: inherit\n---\nbody',
  })
  expect(seen).toBe(undefined)
})

test('an empty model key does not borrow the next key as its value', async ($, on) => {
  const { seen } = await call($, on, { subagent_type: 'emp' }, {
    [`${AGENTS}/emp.md`]: '---\nname: emp\nmodel:\ntools: Read\n---\nbody',
  })
  expect(seen).toBe(undefined)
})

test('a project definition without a model is not overridden by a user one that sets it', async ($, on) => {
  const { seen } = await call($, on, { subagent_type: 'dup' }, {
    ['.claude/agents/dup.md']: '---\nname: dup\n---\nbody',
    [`${AGENTS}/dup.md`]: '---\nname: dup\nmodel: opus\n---\nbody',
  })
  expect(seen).toBe(undefined)
})

test('a non-Agent tool call is untouched', async ($, on) => {
  let seen: any
  on('tool.call', { tool: 'Bash' }, (_$: any, e: any) => {
    seen = e
    return { result: 'ran' }
  })
  await $.tool.call({ tool: 'Bash', command: 'ls' })
  expect(seen.command).toBe('ls')
})

test('a quoted model: "inherit" does not count as an own model either', async ($, on) => {
  const { seen } = await call($, on, { subagent_type: 'qin' }, {
    [`${AGENTS}/qin.md`]: '---\nname: qin\nmodel: "inherit"\n---\nbody',
  })
  expect(seen).toBe(undefined)
})

const HOME = '/home/test/.claude'
const PLUGINS = `${HOME}/plugins/installed_plugins.json`
const SETTINGS = `${HOME}/settings.json`
const HELPER = `${HOME}/plugins/cache/helper/1.0`
const installed = () =>
  JSON.stringify({ version: 2, plugins: { 'helper@acme-plugins': [{ scope: 'user', installPath: HELPER }] } })
const enabled = (key = 'helper@acme-plugins', on = true) => JSON.stringify({ enabledPlugins: { [key]: on } })
const pluginFiles = (extra: Record<string, string> = {}) => ({
  [`${HELPER}/agents/helper-agent.md`]: '---\nname: helper-agent\nmodel: sonnet\ntools: Bash\n---\nbody',
  [PLUGINS]: installed(),
  [SETTINGS]: enabled(),
  ...extra,
})

test('a bare plugin agent type whose file sets a model passes when its plugin is enabled', async ($, on) => {
  const { seen } = await call($, on, { subagent_type: 'helper:helper-agent' }, pluginFiles())
  expect(seen.model).toBe(undefined)
  expect(seen.subagent_type).toBe('helper:helper-agent')
})

test('the same plugin agent type is denied when its plugin is disabled', async ($, on) => {
  const { seen } = await call($, on, { subagent_type: 'helper:helper-agent' }, pluginFiles({ [SETTINGS]: enabled('helper@acme-plugins', false) }))
  expect(seen).toBe(undefined)
})

test('a plugin that is installed but absent from enabledPlugins is denied', async ($, on) => {
  const { seen } = await call($, on, { subagent_type: 'helper:helper-agent' }, pluginFiles({ [SETTINGS]: enabled('warp@claude-code-warp') }))
  expect(seen).toBe(undefined)
})

test('plugin:type reads only the named plugin, not another enabled plugin holding the same name', async ($, on) => {
  const other = `${HOME}/plugins/cache/other/1.0`
  const { seen } = await call($, on, { subagent_type: 'other:helper-agent' }, pluginFiles({
    [PLUGINS]: JSON.stringify({ plugins: {
      'helper@acme-plugins': [{ installPath: HELPER }],
      'other@m': [{ installPath: other }],
    } }),
    [SETTINGS]: JSON.stringify({ enabledPlugins: { 'helper@acme-plugins': true, 'other@m': true } }),
    [`${other}/agents/helper-agent.md`]: '---\nname: helper-agent\n---\nbody',
  }))
  expect(seen).toBe(undefined)
})

test('an unreadable installed_plugins.json denies', async ($, on) => {
  const files: Record<string, string> = pluginFiles()
  delete files[PLUGINS]
  const { seen } = await call($, on, { subagent_type: 'helper:helper-agent' }, files)
  expect(seen).toBe(undefined)
})

test('an unreadable settings.json denies', async ($, on) => {
  const files: Record<string, string> = pluginFiles()
  delete files[SETTINGS]
  const { seen } = await call($, on, { subagent_type: 'helper:helper-agent' }, files)
  expect(seen).toBe(undefined)
})

test('a malformed installed_plugins.json denies', async ($, on) => {
  const { seen } = await call($, on, { subagent_type: 'helper:helper-agent' }, pluginFiles({ [PLUGINS]: '{nope' }))
  expect(seen).toBe(undefined)
})

test('a malformed settings.json denies', async ($, on) => {
  const { seen } = await call($, on, { subagent_type: 'helper:helper-agent' }, pluginFiles({ [SETTINGS]: '[1' }))
  expect(seen).toBe(undefined)
})

test('a plugin agent file with model: inherit is denied', async ($, on) => {
  const { seen } = await call($, on, { subagent_type: 'helper:helper-agent' },
    pluginFiles({ [`${HELPER}/agents/helper-agent.md`]: '---\nname: helper-agent\nmodel: inherit\n---\nb' }))
  expect(seen).toBe(undefined)
})

test('a plugin agent file with no model is denied', async ($, on) => {
  const { seen } = await call($, on, { subagent_type: 'helper:helper-agent' },
    pluginFiles({ [`${HELPER}/agents/helper-agent.md`]: '---\nname: helper-agent\n---\nb' }))
  expect(seen).toBe(undefined)
})

test('a bare name not in the project or user dirs is found in an enabled plugin', async ($, on) => {
  const { seen } = await call($, on, { subagent_type: 'helper-agent' }, pluginFiles())
  expect(seen.model).toBe(undefined)
})

test('a user agent file is found by its name: when the filename differs', async ($, on) => {
  const { seen } = await call($, on, { subagent_type: 'real-name' }, {
    [`${AGENTS}/other-file.md`]: '---\nname: real-name\nmodel: opus\n---\nbody',
  })
  expect(seen.model).toBe(undefined)
})

test('a file whose name: differs from the requested type is not taken for it by filename', async ($, on) => {
  const { seen } = await call($, on, { subagent_type: 'x' }, {
    [`${AGENTS}/x.md`]: '---\nname: y\nmodel: opus\n---\nbody',
  })
  expect(seen).toBe(undefined)
})

test('a built-in non-Explore type with no file anywhere is still denied', async ($, on) => {
  const { seen } = await call($, on, { subagent_type: 'general-purpose' }, pluginFiles())
  expect(seen).toBe(undefined)
})

test('a built-in type named Plan with no file anywhere is still denied', async ($, on) => {
  const { seen } = await call($, on, { subagent_type: 'Plan' }, pluginFiles())
  expect(seen).toBe(undefined)
})

test('plugin:type never reads the user agents folder', async ($, on) => {
  const { seen } = await call($, on, { subagent_type: 'helper:helper-agent' }, pluginFiles({
    [SETTINGS]: enabled('helper@acme-plugins', false),
    [`${AGENTS}/helper-agent.md`]: '---\nname: helper-agent\nmodel: opus\n---\nbody',
  }))
  expect(seen).toBe(undefined)
})

test('a file with no name: key is not found by its filename', async ($, on) => {
  const { seen } = await call($, on, { subagent_type: 'nameless' }, {
    [`${AGENTS}/nameless.md`]: '---\nmodel: opus\n---\nbody',
  })
  expect(seen).toBe(undefined)
})
