import type { Register } from 'claude-code'

const DENY =
  "agent-model: this Agent call has no 'model'. Pass one — explore/lookup work uses sonnet, review/diagnosis work uses opus. (subagent_type: \"fork\" is exempt: it always inherits the parent model.)"

const frontmatter = (text: string): string | undefined => /^---\r?\n([\s\S]*?)\r?\n---/.exec(text)?.[1]

const setsOwnModel = (text: string): boolean => {
  const fm = frontmatter(text)
  return fm !== undefined && /^model:[ \t]*(?!["']?inherit\b)\S/m.test(fm)
}

// The agent's own name: its `name:` key. A file with none has no name here.
const agentName = (text: string): string | undefined => {
  const fm = frontmatter(text)
  const key = fm === undefined ? null : /^name:[ \t]*["']?([^"'\r\n]*?)["']?[ \t]*$/m.exec(fm)
  return key === null ? undefined : key[1]
}

const entryName = (entry: unknown): string | undefined =>
  typeof entry === 'string' ? entry : (entry as { name?: unknown } | null)?.name as string | undefined

// Reads and parses a JSON object; undefined for anything unreadable or not an object.
const readJson = async ($: any, path: string): Promise<Record<string, any> | undefined> => {
  const text = await $.fs.read(path).catch(() => undefined)
  if (typeof text !== 'string') return undefined
  try {
    const value = JSON.parse(text)
    return value !== null && typeof value === 'object' && !Array.isArray(value) ? value : undefined
  } catch {
    return undefined
  }
}

// The first definition in `dir` whose name is `name`, as its text; undefined if none.
const findIn = async ($: any, dir: string, name: string): Promise<string | undefined> => {
  const entries = await $.fs.list(dir).catch(() => undefined)
  if (!Array.isArray(entries)) return undefined
  for (const entry of entries) {
    const file = entryName(entry)
    if (typeof file !== 'string' || !file.endsWith('.md')) continue
    const text = await $.fs.read(`${dir}/${file}`).catch(() => undefined)
    if (typeof text === 'string' && agentName(text) === name) return text
  }
  return undefined
}

// `agents/` directories of the plugins enabled in settings.json; `only`
// keeps the one plugin of that name. Unreadable or malformed
// installed_plugins.json or settings.json gives none, so the call is denied.
const pluginAgentDirs = async ($: any, home: string, only: string | undefined): Promise<string[]> => {
  const installed = await readJson($, `${home}/.claude/plugins/installed_plugins.json`)
  const settings = await readJson($, `${home}/.claude/settings.json`)
  const plugins = installed?.plugins
  const enabled = settings?.enabledPlugins
  if (plugins === null || typeof plugins !== 'object' || enabled === null || typeof enabled !== 'object') return []
  const dirs: string[] = []
  for (const [key, entries] of Object.entries<any>(plugins)) {
    if (enabled[key] !== true || !Array.isArray(entries)) continue
    if (only !== undefined && key.split('@')[0] !== only) continue
    for (const entry of entries) {
      if (typeof entry?.installPath === 'string') dirs.push(`${entry.installPath}/agents`)
    }
  }
  return dirs
}

// The definition text the engine would spawn for `type`, or undefined.
// A `plugin:name` type searches only that plugin; a bare name searches the
// project, the user, then every enabled plugin, first definition found wins.
const findDefinition = async ($: any, type: string): Promise<string | undefined> => {
  const home = await $.env.get('HOME')
  const colon = type.indexOf(':')
  const plugin = colon === -1 ? undefined : type.slice(0, colon)
  const name = colon === -1 ? type : type.slice(colon + 1)
  const dirs: string[] = []
  if (plugin === undefined) {
    dirs.push('.claude/agents')
    if (home !== undefined) dirs.push(`${home}/.claude/agents`)
  }
  for (const dir of dirs) {
    const text = await findIn($, dir, name)
    if (text !== undefined) return text
  }
  if (home === undefined) return undefined
  for (const dir of await pluginAgentDirs($, home, plugin)) {
    const text = await findIn($, dir, name)
    if (text !== undefined) return text
  }
  return undefined
}

export const register: Register = on => {
  on('tool.call', { tool: 'Agent' }, async ($, e, next) => {
    const type = e.subagent_type ?? ''
    if (type === 'fork') return next(e)

    if (type === 'Explore') {
      const isTier = e.model === 'sonnet' || e.model === 'haiku'
      return next(isTier ? e : { ...e, model: 'sonnet' })
    }

    if (e.model !== undefined) return next(e)

    if (/^[\w.-]+(:[\w.-]+)?$/.test(type)) {
      // A throwing hook is skipped by the engine and the call goes through, so
      // any failure of the lookup is a deny.
      const text = await findDefinition($, type).catch(() => undefined)
      if (text !== undefined && setsOwnModel(text)) return next(e)
    }
    return { deny: DENY }
  })
}
