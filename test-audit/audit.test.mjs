// Tests for audit.mjs, the JS sibling of audit.py. One node:test case per
// detector group, so a failure names the group instead of stopping the whole
// check at its first bad assertion. These were audit.mjs's `--selfcheck`.
// The gate and CLI cases are in audit-gate.test.mjs.
import { test } from "node:test";
import assert from "node:assert";
import {
  LOST_DUPLICATE,
  PRIVATE_SMELL,
  STUB_SMELL,
  VACUOUS_SMELL,
  isAssertionFree,
  isBroadThrow,
  isEmptyOrSkipped,
  isInteractionOnly,
  isMockTheWorld,
  isTautology,
  smellsIn,
} from "./smells.mjs";
import {
  isVitestFile,
  parseSource,
  testCalls,
} from "./syntax.mjs";

function testCallFrom(src) {
  const tree = parseSource(src, "snippet.test.js");
  return testCalls(tree)[0];
}
/** The smell names `smellsIn` finds for a snippet, in call order. */
function smellsOf(src) {
  return smellsIn(parseSource(src, "snippet.test.js"), src).map(([, smell]) => smell);
}
function tautologyOf(src) {
  return isTautology(testCallFrom(src), src);
}
function testCallCount(src) {
  return testCalls(parseSource(src, "snippet.test.js")).length;
}

test('test-call collection: modifiers are tests, lifecycle hooks are not (#677)', () => {
  // 0. test-call collection: modifiers are tests, lifecycle hooks are not
  assert(testCallCount("test.after(() => { server.close(); })") === 0, "lifecycle hook is not a test call");
  assert(testCallCount("test.before(() => { server.listen(); })") === 0, "before hook is not a test call");
  assert(testCallCount("test.beforeEach(() => { reset(); })") === 0, "beforeEach hook is not a test call");
  assert(testCallCount("test.afterEach(() => { reset(); })") === 0, "afterEach hook is not a test call");
  assert(testCallCount("test.beforeAll(() => { boot(); })") === 0, "beforeAll hook is not a test call");
  assert(testCallCount("test.afterAll(() => { shutdown(); })") === 0, "afterAll hook is not a test call");
  assert(
    testCallCount("it.skip('x', () => { expect(a).toBe(b); })") === 1,
    "skip modifier is still a test call",
  );
});

test("Playwright's in-body test.skip(cond, 'why') is an annotation, not a test call (#774)", () => {
  // 0a. Playwright's bare conditional-skip form -- `test.skip(cond, 'why')`,
  // called in-body with no callback -- is a real test's own annotation, not a
  // test definition. Shape (condition+reason, no callback), not the `skip`
  // name, is what distinguishes it from `it.skip('title', fn)`.
  assert(
    testCallCount(
      "test('t', ({ browserName }) => { test.skip(browserName === 'webkit', 'not supported'); expect(compute()).toBe(1); });",
    ) === 1,
    "in-body test.skip(cond, 'why') is not itself a test call -- only the enclosing test counts",
  );
  assert.deepEqual(
    smellsOf(
      "test('t', ({ browserName }) => { test.skip(browserName === 'webkit', 'not supported'); expect(compute()).toBe(1); });",
    ),
    [],
    "test.skip(cond, 'why') inside a real test -> no spurious empty/skipped finding",
  );
  // The condition can itself be a fixture-reading callback -- a function in
  // the first-argument (condition) position is still the annotation shape,
  // not a test, because the title always comes first in a real test.
  assert(
    testCallCount(
      "test('t', ({ browserName }) => { test.skip(({ browserName }) => browserName === 'webkit', 'not supported'); expect(compute()).toBe(1); });",
    ) === 1,
    "in-body test.skip(callback-condition, 'why') is not itself a test call either",
  );
  assert.deepEqual(
    smellsOf(
      "test('t', ({ browserName }) => { test.skip(({ browserName }) => browserName === 'webkit', 'not supported'); expect(compute()).toBe(1); });",
    ),
    [],
    "test.skip(callback-condition, 'why') inside a real test -> no spurious finding",
  );
  // A real skipped test's callback need not be inline, and its title need
  // not be a literal -- the callback in the last-argument position is what
  // makes it a test, not the title's own shape.
  assert(
    testCallCount("function body() { expect(a).toBe(b); } it.skip('x', body);") === 1,
    "it.skip('title', <named callback>) is still a real test call",
  );
  assert(
    testCallCount("for (const c of cases) { it.skip(c.name, () => { expect(a).toBe(b); }); }") === 1,
    "it.skip(<computed title>, fn) is still a real test call",
  );
});

test('suite aliases, config calls and in-body annotations are not test calls (#679)', () => {
  // 0b. suite aliases, config calls and bare in-body annotations are not test
  // calls.
  assert.deepEqual(
    smellsOf("test.describe('group', () => { test('works', () => { assert.equal(1, 1); }); });"),
    ["tautology"],
    "test.describe('group', () => test('works', () => assert.equal(1,1))) -> exactly one tautology, on the inner test",
  );
  assert.deepEqual(
    smellsOf("test.describe('x', () => {});"),
    [],
    "test.describe('x', () => {}) -> no findings",
  );
  assert(
    testCallCount("it.describe('group', () => { it('works', () => { expect(compute()).toBe(1); }); });") === 1,
    "it.describe is a suite too, not a test -- only the inner test call counts",
  );
  assert(testCallCount("test.suite('empty', () => {});") === 0, "an empty test.suite collects no test");
  assert.deepEqual(
    smellsOf(
      "test('t', async () => { await test.step('go', async () => { await page.click('#go'); }); expect(compute()).toBe(1); });",
    ),
    [],
    "test.step(...) inside a test -> no assertion-free test for the step",
  );
  assert.deepEqual(
    smellsOf("test('t', () => { test.use({ locale: 'en' }); expect(compute()).toBe(1); });"),
    [],
    "test.use({ locale: 'en' }) -> no empty/skipped test",
  );
  assert.deepEqual(
    smellsOf("test('t', () => { test.setTimeout(1000); expect(compute()).toBe(1); });"),
    [],
    "test.setTimeout(1000) -> no empty/skipped test",
  );
  assert.deepEqual(
    smellsOf("test('t', () => { test.fixme(); expect(compute()).toBe(1); });"),
    [],
    "in-body test.fixme() -> no finding",
  );
  assert(
    isEmptyOrSkipped(testCallFrom("test.fixme('t', () => {});")),
    "test.fixme('t', () => {}) -> still empty/skipped",
  );
  assert(
    !isVitestFile(parseSource("test.afterEach(() => { expect(a).toBe(b); });", "s.test.js")),
    "a file whose only test.<method> calls are hooks plus expect does not count as a suite via the gate",
  );
  // The gate's evidence predicate covers SUITE_ROOTS (describe/it/test), not
  // just TEST_ROOTS: describe.only/describe.each are still suite evidence,
  // and the widened denylist still excludes a
  // describe.<hook>/describe.<config> combination. No bare
  // `it`/`test`/`describe` call anywhere in these two -- only the modifier
  // member call itself can supply suite evidence, isolating the regression
  // from a nested real test masking it.
  assert(
    isVitestFile(
      parseSource("describe.only('g', () => { hand('x', () => { expect(a).toBe(b); }); });", "s.test.js"),
    ),
    "describe.only(...) is still suite evidence via the gate",
  );
  assert(
    isVitestFile(
      parseSource("describe.each([1])('g %i', () => { hand('x', () => { expect(a).toBe(b); }); });", "s.test.js"),
    ),
    "describe.each(...) is still suite evidence via the gate",
  );
});

test('assertion-free', () => {
  assert(isAssertionFree(testCallFrom("it('x', () => { const y = compute(); })")), "assertion-free positive");
  assert(!isAssertionFree(testCallFrom("it('x', () => { expect(compute()).toBe(5); })")), "assertion-free negative");
  assert(
    isAssertionFree(testCallFrom("test('x', () => { const y = compute(); })")),
    "assertion-free positive (node:test)",
  );
  assert(
    !isAssertionFree(testCallFrom("test('x', () => { assert.equal(compute(), 5); })")),
    "assertion-free negative (node:test)",
  );
});

test('tautology', () => {
  assert(tautologyOf("it('x', () => { expect(x).toBe(x); })"), "tautology positive");
  assert(!tautologyOf("it('x', () => { expect(x).toBe(5); })"), "tautology negative");
  assert(tautologyOf("test('x', () => { assert.equal(x, x); })"), "tautology positive (node:test)");
  assert(!tautologyOf("test('x', () => { assert.equal(x, 5); })"), "tautology negative (node:test)");
});

test('empty/skipped', () => {
  assert(isEmptyOrSkipped(testCallFrom("it('x', () => {})")), "empty body positive");
  assert(isEmptyOrSkipped(testCallFrom("it.skip('x', () => { expect(a).toBe(b); })")), "skip positive");
  assert(!isEmptyOrSkipped(testCallFrom("it('x', () => { expect(a).toBe(b); })")), "empty/skipped negative");
  assert(isEmptyOrSkipped(testCallFrom("test('x', () => {})")), "empty body positive (node:test)");
  assert(
    isEmptyOrSkipped(testCallFrom("test.skip('x', () => { assert.equal(a, b); })")),
    "skip positive (node:test)",
  );
  assert(
    !isEmptyOrSkipped(testCallFrom("test('x', () => { assert.equal(a, b); })")),
    "empty/skipped negative (node:test)",
  );
});

test('mock-the-world', () => {
  assert(
    isMockTheWorld(
      testCallFrom(
        "it('x', () => { const a = vi.fn(); const b = vi.fn(); const c = vi.spyOn(obj, 'm'); subject.run(); })",
      ),
    ),
    "mock-the-world positive (vitest)",
  );
  assert(
    !isMockTheWorld(
      testCallFrom(
        "it('x', () => { const a = vi.fn(); const result = subject.compute(1, 2); expect(result).toBe(3); })",
      ),
    ),
    "mock-the-world negative (vitest)",
  );
  assert(
    isMockTheWorld(
      testCallFrom(
        "test('x', (t) => { const a = t.mock.fn(); const b = t.mock.fn(); const c = t.mock.method(obj, 'm'); subject.run(); })",
      ),
    ),
    "mock-the-world positive (node:test)",
  );
  assert(
    isMockTheWorld(
      testCallFrom(
        "it('x', () => { const a = vi.fn().mockReturnValue(1); const b = vi.fn().mockReturnValue(2); const c = vi.spyOn(obj, 'm'); subject.run(); })",
      ),
    ),
    "mock-the-world positive (vitest, chained mock config)",
  );
  assert(
    !isMockTheWorld(
      testCallFrom(
        "test('x', () => { const a = mock.fn(); const result = subject.compute(1, 2); assert.equal(result, 3); })",
      ),
    ),
    "mock-the-world negative (node:test)",
  );
});

test('interaction-only assertion', () => {
  assert(
    isInteractionOnly(
      testCallFrom("it('x', () => { fn(); expect(fn).toHaveBeenCalled(); })"),
      "it('x', () => { fn(); expect(fn).toHaveBeenCalled(); })",
    ),
    "interaction-only positive (vitest)",
  );
  assert(
    !isInteractionOnly(
      testCallFrom("it('x', () => { const result = subject.run(); expect(result).toBe('ok'); })"),
      "it('x', () => { const result = subject.run(); expect(result).toBe('ok'); })",
    ),
    "interaction-only negative (vitest)",
  );
  {
    const src = "test('x', () => { fn(); assert.equal(fn.mock.calls.length, 1); })";
    assert(isInteractionOnly(testCallFrom(src), src), "interaction-only positive (node:test, best-effort)");
  }
  {
    const src = "test('x', () => { const result = subject.run(); assert.equal(result, 'ok'); })";
    assert(!isInteractionOnly(testCallFrom(src), src), "interaction-only negative (node:test)");
  }
  {
    // Mixing an outcome assertion in with a spy check must not fire — the
    // constraint that isInteractionOnly reuse assertionsIn() so it doesn't
    // misfire on a mixed set.
    const src =
      "it('x', () => { const result = subject.run(); expect(result).toBe('ok'); expect(fn).toHaveBeenCalled(); })";
    assert(!isInteractionOnly(testCallFrom(src), src), "interaction-only negative (vitest, mixed assertions)");
  }
});

test('broad exception expectation', () => {
  // 6. broad exception expectation: `toThrow()` / `toThrowError()` with no
  // argument pass on any error, the wrong one included.
  const broad = (src) => isBroadThrow(testCallFrom(src));
  assert(broad("it('x', () => { expect(() => f()).toThrow(); })"), "toThrow() positive");
  assert(broad("it('x', () => { expect(() => f()).toThrowError(); })"), "toThrowError() positive");
  assert(broad("it('x', async () => { await expect(p).rejects.toThrow(); })"), "rejects.toThrow() positive");
  assert(!broad("it('x', () => { expect(() => f()).toThrow('boom'); })"), "toThrow(string) negative");
  assert(!broad("it('x', () => { expect(() => f()).toThrow(/boom/); })"), "toThrow(regex) negative");
  assert(!broad("it('x', () => { expect(() => f()).toThrow(TypeError); })"), "toThrow(class) negative");
  assert(!broad("it('x', () => { expect(() => f()).toThrowError('boom'); })"), "toThrowError(string) negative");
  assert(!broad("it('x', () => { expect(() => f()).not.toThrow(); })"), ".not.toThrow() asserts no throw: negative");
  assert(!broad("it('x', () => { expect(f()).toBe(1); })"), "no throw matcher negative");
});

test('duplicate title', () => {
  // 7. duplicate title: two tests in one describe with the same literal title.
  const dupLines = (src) =>
    smellsIn(parseSource(src, "snippet.test.js"), src)
      .filter(([, smell]) => smell === LOST_DUPLICATE)
      .map(([line]) => line);
  const body = (t) => `it(${t}, () => { expect(a).toBe(1); });\n`;
  assert.deepEqual(
    dupLines(`describe('g', () => {\n${body("'a'")}${body("'a'")}});`),
    [3],
    "the repeated title is reported at the later test",
  );
  assert.deepEqual(dupLines(`describe('g', () => {\n${body("'a'")}${body("'b'")}});`), [], "distinct titles");
  assert.deepEqual(
    dupLines(`describe('g', () => {\n${body("'a'")}});\ndescribe('h', () => {\n${body("'a'")}});`),
    [],
    "the same title in two describes",
  );
  assert.deepEqual(
    dupLines(`describe('g', () => {\n${body("'a'")}describe('h', () => {\n${body("'a'")}});\n});`),
    [],
    "the same title in an outer and a nested describe",
  );
  assert.deepEqual(
    dupLines(`describe('g', () => {\n${body("`a`")}${body("'a'")}});`),
    [3],
    "a template title with no substitution is a literal",
  );
  assert.deepEqual(dupLines(`describe('g', () => {\n${body("`a${n}`")}${body("`a${n}`")}});`), [], "computed title");
  assert.deepEqual(
    dupLines(`describe('g', () => {\n${body("'a'")}it.skip('a', () => { expect(a).toBe(1); });\n});`),
    [3],
    "a skipped repeat counts",
  );
  assert.deepEqual(
    dupLines(`describe('g', () => {\n${body("'a'")}${body("'a'")}${body("'a'")}});`),
    [3, 4],
    "every repeat is reported",
  );
  assert.deepEqual(
    dupLines(`describe.only('g', () => {\n${body("'a'")}${body("'a'")}});`),
    [3],
    "describe.only is a describe",
  );
  assert.deepEqual(dupLines(`${body("'a'")}${body("'a'")}`), [], "outside any describe: not this smell");
  assert.deepEqual(
    dupLines("import { describe, it } from 'vitest';\ndescribe('g', () => {\nit.todo('a');\nit.todo('a');\n});"),
    [],
    "a todo has no body to replace",
  );
  assert.deepEqual(
    dupLines(
      "import { describe, test } from 'node:test';\ndescribe('g', () => {\ntest('a', () => {});\ntest('a', () => {});\n});",
    ),
    [],
    "node:test files are out: the ticket names vitest",
  );
  assert.deepEqual(
    dupLines(`describe('g', () => {\nit.each([1, 2])('a', (n) => { expect(n).toBe(n + 0); });\nit.each([1, 2])('a', (n) => { expect(n).toBe(n + 0); });\n});`),
    [],
    "it.each is not a test call here",
  );
});

test('candidate smells: stub asserted called, vacuous loop, private-API access', () => {
  const has = (src, smell) => smellsOf(src).includes(smell);
  assert(
    has("it('t', () => { const g = vi.fn().mockReturnValue(1); expect(f(g)).toBe(1); expect(g).toHaveBeenCalled(); });", STUB_SMELL),
    "a named vi.fn() stub that is asserted called",
  );
  assert(
    !has("it('t', () => { const g = vi.fn().mockReturnValue(1); const h = vi.fn(); expect(f(g, h)).toBe(1); expect(h).toHaveBeenCalled(); });", STUB_SMELL),
    "the asserted mock is not the stub",
  );
  assert(
    has("it('t', () => { const r = f(); r.forEach((i) => { expect(i).toBe(1); }); });", VACUOUS_SMELL),
    "forEach over the output holds every assertion",
  );
  assert(
    !has("it('t', () => { const r = f(); expect(r.length).toBe(2); r.forEach((i) => { expect(i).toBe(1); }); });", VACUOUS_SMELL),
    "a length check outside the loop clears it",
  );
  assert(
    !has("it('t', () => { for (const k of Object.keys(CASES)) { expect(f(k)).toBe(1); } });", VACUOUS_SMELL),
    "a loop over a module constant is a fixed input",
  );
  assert(has("it('t', () => { expect(c['_store']).toBe(1); });", PRIVATE_SMELL), "a bracketed private name");
  assert(!has("it('t', () => { expect(c['__proto__']).toBe(1); });", PRIVATE_SMELL), "a dunder name is not private");
  assert(
    has("it('t', () => {\n  // @ts-expect-error private\n  expect(c.store).toBe(1);\n});", PRIVATE_SMELL),
    "a member access under @ts-expect-error",
  );
  assert(
    !has("it('t', () => {\n  // @ts-expect-error wrong type\n  expect(() => f(1)).toThrow('x');\n});", PRIVATE_SMELL),
    "an expect matcher chain under @ts-expect-error is no member access",
  );

  assert(
    has("it('t', () => { const g = vi.fn(() => 1); expect(f(g)).toBe(1); expect(g).toHaveBeenCalled(); });", STUB_SMELL),
    "vi.fn(impl) supplies input",
  );
  assert(
    has("it('t', () => { vi.mocked(get).mockResolvedValue(1); expect(f()).toBe(1); expect(get).toHaveBeenCalled(); });", STUB_SMELL),
    "vi.mocked(get) names the stub",
  );
  assert(
    has("it('t', () => { let g; g = vi.fn().mockReturnValue(1); expect(f(g)).toBe(1); expect(g).toHaveBeenCalled(); });", STUB_SMELL),
    "a stub bound by assignment",
  );
  assert(
    !has("it('t', () => { const r = f(); expect.hasAssertions(); r.forEach((i) => { expect(i).toBe(1); }); });", VACUOUS_SMELL),
    "expect.hasAssertions fails an empty loop",
  );
  assert(
    !has("it('t', () => { [1, 2].map(double).forEach((i) => { expect(i).toBe(1); }); });", VACUOUS_SMELL),
    "a method on a literal is a fixed input",
  );
  assert(!has("it('t', () => { expect(this['_x']).toBe(1); });", PRIVATE_SMELL), "this[...] is the test's own state");
  assert(
    !has("it('t', () => {\n  // @ts-expect-error wrong type\n  expect(() => client.send(42)).toThrow('x');\n});", PRIVATE_SMELL),
    "a call under test inside expect(() => ...) is no member read",
  );
});
