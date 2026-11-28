import type { Register } from 'claude-code'

const DENY = (target: string): string =>
  `tmp-redirect: this command writes to ${target}, which a WSL restart wipes. Write anything that must survive to the repo's git-ignored .scratch/<run-or-task>/ (durable caches go in ~/.cache/<tool>/); a throwaway that need not survive a restart may go in the session scratchpad /tmp/claude-<uid>/. See flow/claude/OPERATIONS.md.`

const strip = (word: string): string => word.replace(/^["']|["']$/g, '')

// A path under /tmp that is not under /tmp/claude-*/ (the session scratchpad).
const badTarget = (word: string): string | undefined => {
  const path = strip(word)
  return path.startsWith('/tmp/') && !/^\/tmp\/claude-[^/]*\//.test(path) ? path : undefined
}

// Every word a command writes to: `>` / `>>` (any fd or `&` prefix), `tee`
// arguments, and the value of `-o` / `--output`. Reads are never matched.
const targets = (command: string): string[] => {
  const words: string[] = []
  for (const m of command.matchAll(/>>?\|?[ \t]*("[^"]*"|'[^']*'|[^\s"'|;&)<>]+)/g)) words.push(m[1]!)
  for (const m of command.matchAll(/\btee\b([^|;&\n]*)/g)) {
    for (const word of m[1]!.split(/\s+/)) if (word !== '' && !word.startsWith('-')) words.push(word)
  }
  for (const m of command.matchAll(/(?:^|\s)(?:-o|--output)(?:=|[ \t]+)("[^"]*"|'[^']*'|\S+)/g)) words.push(m[1]!)
  return words
}

export const register: Register = on => {
  on('tool.call', { tool: 'Bash' }, (_$, e, next) => {
    const command = typeof e.command === 'string' ? e.command : ''
    for (const word of targets(command)) {
      const bad = badTarget(word)
      if (bad !== undefined) return { deny: DENY(bad) }
    }
    return next(e)
  })
}
