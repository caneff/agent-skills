import type { EngineInterface, FsEntry, Register } from 'claude-code'

const DENY =
  "agent-model: this Agent call has no 'model'. Pass one — explore/lookup work uses sonnet, review/diagnosis work uses opus. (subagent_type: \"fork\" is exempt: it always inherits the parent model.)"

const frontmatter = (text: string): string | undefined => /^---\r?\n([\s\S]*?)\r?\n---/.exec(text)?.[1]

const setsOwnModel = (text: string): boolean => {
  const fm = frontmatter(text)
  return fm !== undefined && /^model:[ \t]*(?!["']?inherit\b)\S/m.test(fm)
}

const agentName = (text: string): string | undefined => {
  const fm = frontmatter(text)
  const key = fm === undefined ? null : /^name:[ \t]*["']?([^"'\r\n]*?)["']?[ \t]*$/m.exec(fm)
  return key === null ? undefined : key[1]
}

// A JSON object read from disk: the keys are checked where they are used.
type JsonObject = Record<string, unknown>

const isObject = (value: unknown): value is JsonObject =>
  value !== null && typeof value === 'object' && !Array.isArray(value)

const readJson = async ($: EngineInterface, path: string): Promise<JsonObject | undefined> => {
  const text = await $.fs.read(path).catch(() => undefined)
  if (typeof text !== 'string') return undefined
  try {
    const value = JSON.parse(text)
    return isObject(value) ? value : undefined
  } catch {
    return undefined
  }
}

const findIn = async ($: EngineInterface, dir: string, name: string): Promise<string | undefined> => {
  const entries = await $.fs.list(dir).catch(() => undefined)
  if (!Array.isArray(entries)) return undefined
  for (const entry of entries) {
    const file = (entry as FsEntry | null)?.name
    if (typeof file !== 'string' || !file.endsWith('.md')) continue
    const text = await $.fs.read(`${dir}/${file}`).catch(() => undefined)
    if (typeof text === 'string' && agentName(text) === name) return text
  }
  return undefined
}

// `agents/` directories of the plugins enabled in settings.json; `only`
// keeps the one plugin of that name. Unreadable or malformed
// installed_plugins.json or settings.json gives none, so the call is denied.
const pluginAgentDirs = async ($: EngineInterface, home: string, only: string | undefined): Promise<string[]> => {
  const installed = await readJson($, `${home}/.claude/plugins/installed_plugins.json`)
  const settings = await readJson($, `${home}/.claude/settings.json`)
  const plugins = installed?.plugins
  const enabled = settings?.enabledPlugins
  if (!isObject(plugins) || !isObject(enabled)) return []
  const dirs: string[] = []
  for (const [key, entries] of Object.entries(plugins)) {
    if (enabled[key] !== true || !Array.isArray(entries)) continue
    if (only !== undefined && key.split('@')[0] !== only) continue
    for (const entry of entries) {
      const installPath = isObject(entry) ? entry.installPath : undefined
      if (typeof installPath === 'string') dirs.push(`${installPath}/agents`)
    }
  }
  return dirs
}

// The definition text the engine would spawn for `type`, or undefined.
// A `plugin:name` type searches only that plugin; a bare name searches the
// project, the user, then every enabled plugin, first definition found wins.
const findDefinition = async ($: EngineInterface, type: string): Promise<string | undefined> => {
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
