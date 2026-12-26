// The handler is called directly, not through the engine: the engine skips a hook
// that throws and runs the built-in fetch anyway, so an engine-level test passes
// for a throwing handler too. Whether the handler itself threw is what these pin.
import type { On } from 'claude-code'
import { test, expect } from 'claude-code/testing'
import { register } from './exa-search'

const URL = 'https://example.com/page'
const EVENT = { url: URL, prompt: 'summarize' }
const NEXT_RESULT = { result: 'built-in fetch result' }

// What these tests give the handler: only the parts of `$`, the event and `next`
// it touches, and what it answers, read as the one shape the tests check.
type Event = { url: string; prompt: string }
type Answer = { result: { result: string } }
type Handler = ($: unknown, e: Event, next: (e: Event) => Promise<unknown>) => Promise<Answer>
type Crawl = { ok: boolean; status: number; text: string }

const webFetchHandler = (): Handler => {
  const handlers: Record<string, Handler> = {}
  const on = (_event: string, filter: { tool: string }, fn: Handler) => { handlers[filter.tool] = fn }
  // `on` takes only the overload register uses; the engine's `On` has many more.
  register(on as unknown as On, {})
  const handler = handlers.WebFetch
  if (handler === undefined) throw new Error('register added no WebFetch hook')
  return handler
}

const run = async (crawl: () => Crawl) => {
  const nexted: Event[] = []
  const $ = { http: { fetch: async () => crawl() } }
  const answer = await webFetchHandler()($, EVENT, async e => { nexted.push(e); return NEXT_RESULT })
  return { answer, nexted }
}

test('crawl4ai markdown is returned without calling next', async () => {
  const { answer, nexted } = await run(() => ({ ok: true, status: 200, text: JSON.stringify({ markdown: '# hi' }) }))
  expect(nexted.length).toBe(0)
  expect(answer.result.result).toContain('# hi')
})

test('a non-OK crawl4ai answer calls next(e) and returns its result', async () => {
  // A body that would otherwise be used, so only the status check can send it to next.
  const { answer, nexted } = await run(() => ({ ok: false, status: 500, text: JSON.stringify({ markdown: '# stale' }) }))
  expect(nexted).toEqual([EVENT])
  expect(answer).toEqual(NEXT_RESULT)
})

test('empty markdown calls next(e) and returns its result', async () => {
  const { answer, nexted } = await run(() => ({ ok: true, status: 200, text: JSON.stringify({ markdown: '' }) }))
  expect(nexted).toEqual([EVENT])
  expect(answer).toEqual(NEXT_RESULT)
})

test('an unparseable crawl4ai body calls next(e) and returns its result', async () => {
  const { answer, nexted } = await run(() => ({ ok: true, status: 200, text: '<html>not json' }))
  expect(nexted).toEqual([EVENT])
  expect(answer).toEqual(NEXT_RESULT)
})

test('an unreachable crawl4ai service calls next(e) and returns its result', async () => {
  const { answer, nexted } = await run(() => { throw new Error('ECONNREFUSED') })
  expect(nexted).toEqual([EVENT])
  expect(answer).toEqual(NEXT_RESULT)
})

test('a non-string markdown value calls next(e) and returns its result', async () => {
  const { answer, nexted } = await run(() => ({ ok: true, status: 200, text: JSON.stringify({ markdown: { not: 'text' } }) }))
  expect(nexted).toEqual([EVENT])
  expect(answer).toEqual(NEXT_RESULT)
})
