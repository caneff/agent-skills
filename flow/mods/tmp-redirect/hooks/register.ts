import type { Register } from 'claude-code'

const DENY = (target: string): string =>
  `tmp-redirect: this command writes to ${target}, which a WSL restart wipes. Write anything that must survive to the repo's git-ignored .scratch/<run-or-task>/ (durable caches go in ~/.cache/<tool>/); a throwaway that need not survive a restart may go in the session scratchpad /tmp/claude-<uid>/. See flow/claude/OPERATIONS.md.`

// Commands whose `-o` (alone or last in a flag cluster) names an output file.
// `grep -o` and the like are not on it, so a read is never matched.
const OUTPUT_O = new Set(['curl', 'wget', 'gcc', 'g++', 'cc', 'clang', 'rustc', 'sort'])

type Tok = { op: string } | { word: string }

// A small shell lexer: quotes group a word and hide `>` from the scan, a
// heredoc body is skipped, and `|` `;` `&` newline end a command.
const lex = (src: string): Tok[] => {
  const toks: Tok[] = []
  let word: string | undefined
  const pending: { end: string; strip: boolean }[] = []
  const flush = () => {
    if (word !== undefined) toks.push({ word })
    word = undefined
  }
  for (let i = 0; i < src.length; i++) {
    const c = src[i]!
    if (c === "'" || c === '"') {
      const close = src.indexOf(c, i + 1)
      const end = close < 0 ? src.length : close
      word = (word ?? '') + src.slice(i + 1, end)
      i = end
    } else if (c === '\\' && i + 1 < src.length) {
      word = (word ?? '') + src[++i]
    } else if (c === '\n') {
      flush()
      toks.push({ op: ';' })
      for (const h of pending.splice(0)) {
        // Skip the heredoc body: lines up to and including the delimiter.
        for (;;) {
          const nl = src.indexOf('\n', i + 1)
          const line = src.slice(i + 1, nl < 0 ? src.length : nl)
          i = nl < 0 ? src.length : nl
          if ((h.strip ? line.trim() : line) === h.end || nl < 0) break
        }
      }
    } else if (c === ' ' || c === '\t') {
      flush()
    } else if (c === '<' && src.startsWith('<<', i) && src[i + 2] !== '<') {
      flush()
      const m = /^<<(-?)[ \t]*(?:'([^']*)'|"([^"]*)"|([^\s;&|<>()]+))/.exec(src.slice(i))
      if (m) {
        pending.push({ end: m[2] ?? m[3] ?? m[4]!, strip: m[1] === '-' })
        i += m[0].length - 1
      } else i += 1
    } else if (c === '>' || c === '|' || c === ';' || c === '&') {
      flush()
      const m = /^(?:&>>|&>|>>|>\||>&|>|\|\||\||&&|&|;)/.exec(src.slice(i))!
      toks.push({ op: m[0] })
      i += m[0].length - 1
    } else {
      word = (word ?? '') + c
    }
  }
  flush()
  return toks
}

// Resolve `//`, `.` and `..` the way the filesystem will, so neither
// `//tmp/a` nor `/tmp/claude-1000/../x` slips past the prefix test.
const normalize = (path: string): string => {
  const out: string[] = []
  for (const part of path.split('/')) {
    if (part === '' || part === '.') continue
    if (part === '..') out.pop()
    else out.push(part)
  }
  return `/${out.join('/')}`
}

// A path under /tmp that is not under /tmp/claude-*/ (the session scratchpad).
const badTarget = (word: string): string | undefined => {
  if (!word.startsWith('/')) return undefined
  const path = normalize(word)
  return path.startsWith('/tmp/') && !/^\/tmp\/claude-[^/]*\//.test(path) ? path : undefined
}

// Every word a command writes to: the word after `>` `>>` `&>` `>|` (any fd
// prefix is its own word), `tee`'s file arguments, and the value of `--output`
// or of `-o` for the commands in OUTPUT_O. Reads are never matched.
const targets = (command: string): string[] => {
  const found: string[] = []
  let name: string | undefined
  let afterTee = false
  let afterO = false
  let afterOutput = false
  let afterRedirect = false
  for (const tok of lex(command)) {
    if ('op' in tok) {
      afterRedirect = tok.op.includes('>')
      if (!afterRedirect) {
        name = undefined
        afterTee = afterO = afterOutput = false
      }
      continue
    }
    const w = tok.word
    if (afterRedirect) {
      found.push(w)
      afterRedirect = false
      continue
    }
    if (name === undefined) {
      if (/^\w+=/.test(w)) continue
      name = w.split('/').pop()
      afterTee = name === 'tee'
      continue
    }
    if (afterOutput || afterO) {
      found.push(w)
      afterOutput = afterO = false
    } else if (afterTee && !w.startsWith('-')) {
      found.push(w)
    } else if (w === '--output') {
      afterOutput = true
    } else if (w.startsWith('--output=')) {
      found.push(w.slice('--output='.length))
    } else if (OUTPUT_O.has(name)) {
      if (/^-[A-Za-z]*o$/.test(w)) afterO = true
      else {
        const attached = /^-[A-Za-z]*o(\/.*)$/.exec(w)
        if (attached) found.push(attached[1]!)
      }
    }
  }
  return found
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
