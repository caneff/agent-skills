// How smells.mjs reads a test file: parsing, tree walking, which calls are
// tests, which runner the file uses, and what counts as an assertion.
import { extname } from "node:path";

let parse;
try {
  ({ parse } = await import("@babel/parser"));
} catch {
  process.stderr.write(
    "test-audit: @babel/parser is missing. Failed audit: report it, naming `npm ci` in test-audit/.\n",
  );
  process.exit(2);
}

function parseSource(source, path) {
  const ext = extname(path);
  const plugins = [];
  if (ext === ".ts" || ext === ".mts" || ext === ".cts") {
    plugins.push("typescript");
  } else if (ext === ".tsx") {
    plugins.push("typescript", "jsx");
  } else {
    plugins.push("jsx");
  }
  // No errorRecovery: an unparseable file throws, smellsInSource
  // catches it and skips the file — the parity with audit.py's
  // SyntaxError → skip.
  return parse(source, { sourceType: "module", plugins });
}

function walk(node, visit) {
  if (!node || typeof node.type !== "string") return;
  visit(node);
  for (const key of Object.keys(node)) {
    if (key === "loc" || key === "start" || key === "end") continue;
    const child = node[key];
    if (Array.isArray(child)) {
      for (const c of child) if (c && typeof c.type === "string") walk(c, visit);
    } else if (child && typeof child.type === "string") {
      walk(child, visit);
    }
  }
}

function identifierName(node) {
  return node && node.type === "Identifier" ? node.name : null;
}

function calleeName(node) {
  if (node.type !== "CallExpression") return null;
  return identifierName(node.callee);
}

/** The `object.property` root+method for a member-call (`it.skip`), else null. */
function memberCallee(node) {
  if (node.type !== "CallExpression") return null;
  const c = node.callee;
  if (c.type !== "MemberExpression") return null;
  const root = identifierName(c.object);
  const method = identifierName(c.property);
  return root && method ? { root, method } : null;
}

const TEST_ROOTS = new Set(["it", "test"]);
const SUITE_ROOTS = new Set(["describe", "it", "test"]);
// node:test and Playwright hang a growing family of non-test member calls off
// the same root as their tests (`test.after(...)`, `test.describe(...)`,
// `test.use(...)`), so a root match alone collects each as a test in its own
// right -- a lifecycle hook or config call as an assertion-free/empty/skipped
// test, a suite alias as a duplicate of every finding inside it. A
// denylist, not an allowlist: a missed entry is a visible false positive, an
// allowlist's missed entry silently drops a real test. An unlisted runner
// variant (`concurrent`, `failing`, `sequential`) stays collected, and so
// does `it.skip`/`test.todo`.
const HOOK_METHODS = new Set(["after", "before", "beforeEach", "afterEach", "beforeAll", "afterAll"]);
// `describe`/`suite` are real evidence a file organizes tests this way (kept
// in the suite gate below) but are not themselves a test -- their nested
// tests are audited individually.
const SUITE_ALIAS_METHODS = new Set(["describe", "suite"]);
// Playwright's config, fixture and annotation calls (`use`, `setTimeout`,
// `extend`, `configure`, `slow`), `info()` (returns a value, declares
// nothing), and `step` -- unlike the rest of this set `step` does take a
// title+callback, but it's a sub-step of an enclosing test, not a test in its
// own right, so it's excluded outright like the others rather than left to
// the zero-argument rule below.
const CONFIG_METHODS = new Set(["step", "use", "setTimeout", "slow", "extend", "configure", "info"]);

/** Does this `it.<method>`/`test.<method>`/`describe.<method>` member call
 * carry any evidence that the file organizes tests this way -- a real test,
 * or a describe/suite alias? Never a hook or config call. `roots` defaults to
 * `TEST_ROOTS` for isTestCall's use (a describe.only/describe.each modifier
 * is suite evidence, never a test in its own right); the suite gate in
 * isVitestFile passes `SUITE_ROOTS` so `describe.only(...)`/`describe.each`
 * still count there. One predicate either way, so the two cannot disagree
 * about what a `test.<method>` call means. */
function isTestFrameworkMember(mem, roots = TEST_ROOTS) {
  return !!(mem && roots.has(mem.root) && !HOOK_METHODS.has(mem.method) && !CONFIG_METHODS.has(mem.method));
}

// `skip` can't simply join the HOOK_METHODS/CONFIG_METHODS denylist above --
// `it.skip('title', fn)` is a real (skipped) test and must stay collected --
// but Playwright's `skip` also has a second, callback-free shape, used
// in-body to conditionally skip the *enclosing* test: `test.skip(cond,
// 'why')`, `cond` a boolean or a fixture-reading predicate function
// (`test.skip(({ browserName }) => browserName === 'webkit', 'why')`). Only
// `skip` has this second shape -- `todo`/`only` don't take a condition, so
// they're left out rather than inheriting a narrowing they don't need.
//
// The two shapes put a string in different positions: a real test's last
// argument is always its callback, inline or a named reference
// (`it.skip('t', fn)`, `it.skip(computedTitle, sharedFn)`); the bare
// annotation's last argument is always its trailing reason string, whatever
// the condition looks like (`test.skip(cond, 'why')`, `test.skip(fnCond,
// 'why')`). Checking the *last* argument, not the first, is what keeps a
// computed/non-literal title (`it.skip(c.name, fn)`) from being mistaken
// for the annotation shape. A single argument (`test.skip(cond)`,
// `it.skip('title')`) stays ambiguous either way and is left as a test,
// matching prior behavior.
const MODIFIER_METHODS = new Set(["skip"]);

function isReasonArg(node) {
  return !!node && (node.type === "StringLiteral" || node.type === "TemplateLiteral");
}

/** Does this CallExpression name a single test (`it`/`test`, incl. `.skip`)? */
function isTestCall(node) {
  const bare = calleeName(node);
  if (bare && TEST_ROOTS.has(bare)) return true;
  const mem = memberCallee(node);
  if (!isTestFrameworkMember(mem) || SUITE_ALIAS_METHODS.has(mem.method)) return false;
  // A zero-argument `test.<method>()` call is an in-body annotation
  // (`test.fixme()`, `test.slow()`), never a test definition -- `.fixme`
  // isn't in the denylist above because `test.fixme('title', fn)` is still a
  // real (skipped) test.
  if (node.arguments.length === 0) return false;
  if (MODIFIER_METHODS.has(mem.method) && node.arguments.length > 1 && isReasonArg(node.arguments[node.arguments.length - 1]))
    return false;
  return true;
}

/** The modifier on a member test call (`skip`/`todo`/`only`), else null. */
function testModifier(node) {
  const mem = memberCallee(node);
  return mem && TEST_ROOTS.has(mem.root) ? mem.method : null;
}

/** The callback function argument of a test call, else null (bodyless `it`). */
function testCallback(node) {
  for (const arg of node.arguments) {
    if (arg.type === "ArrowFunctionExpression" || arg.type === "FunctionExpression") return arg;
  }
  return null;
}

function testCalls(tree) {
  const found = [];
  walk(tree, (n) => {
    if (n.type === "CallExpression" && isTestCall(n)) found.push(n);
  });
  return found;
}

// A file is audited only when it identifies as vitest or node:test, the
// runners in scope -- rule: references/scan.md "JS/TS reach";
// remaining blind spot: references/gates.md.
//
// Importing the runner is the signal that matters. The older guard was the
// assertion vocabulary alone, which costs exactly the file the gate most
// wants to catch: one whose every test is assertion-free has no assertion
// anywhere to be recognized by. The import does not reopen that floodgate,
// because it is the stronger evidence of the two -- a homegrown harness
// imports its own `ok()`/`eq()`, never `vitest` or `node:test`.
//
// It does raise the cost of an assertion the vocabulary cannot see, from a
// skipped file to a build-blocking false finding. `assertBindings` below is
// what pays that cost.

function importsFrom(tree, module) {
  let found = false;
  walk(tree, (n) => {
    if (n.type === "ImportDeclaration" && n.source.value === module) found = true;
  });
  return found;
}

function isVitestFile(tree) {
  if (importsFrom(tree, "vitest")) return true;
  let hasSuite = false;
  let hasExpect = false;
  walk(tree, (n) => {
    if (n.type !== "CallExpression") return;
    const bare = calleeName(n);
    const mem = memberCallee(n);
    // A hook or config call carries no evidence the file names tests this
    // way -- the shared predicate, not a raw root match, is what keeps this
    // gate and isTestCall from disagreeing.
    if ((bare && SUITE_ROOTS.has(bare)) || isTestFrameworkMember(mem, SUITE_ROOTS)) hasSuite = true;
    if (bare === "expect") hasExpect = true;
  });
  return hasSuite && hasExpect;
}

function isNodeTestFile(tree) {
  return importsFrom(tree, "node:test");
}

/** The dotted name chain of a (possibly nested) MemberExpression callee, e.g.
 * `t.mock.fn` -> ["t", "mock", "fn"]. Null if any link isn't a plain name. */
function memberPath(node) {
  const parts = [];
  let n = node;
  while (n && n.type === "MemberExpression") {
    if (n.property.type !== "Identifier") return null;
    parts.unshift(n.property.name);
    n = n.object;
  }
  if (!n || n.type !== "Identifier") return null;
  parts.unshift(n.name);
  return parts;
}

const EQ_MATCHERS = new Set(["toBe", "toEqual", "toStrictEqual"]);

/**
 * An `expect(...).matcher(...)` assertion is a CallExpression whose callee is a
 * MemberExpression rooted (through any chained `.not`/`.resolves`/...) at an
 * `expect(...)` call. Returns { expectCall, matcher, matcherCall } or null.
 */
function asExpectAssertion(node) {
  if (node.type !== "CallExpression" || node.callee.type !== "MemberExpression") return null;
  const matcher = identifierName(node.callee.property);
  let obj = node.callee.object;
  while (obj && obj.type === "MemberExpression") obj = obj.object; // walk past .not/.resolves
  if (obj && obj.type === "CallExpression" && calleeName(obj) === "expect") {
    return { expectCall: obj, matcher, matcherCall: node };
  }
  return null;
}

const ASSERT_EQ_MATCHERS = new Set(["equal", "strictEqual", "deepEqual", "deepStrictEqual"]);

const ASSERT_MODULES = new Set(["node:assert", "node:assert/strict", "assert", "assert/strict"]);

/** The name an import specifier reads from the module -- `x` in
 * `import { x as y }`, and in its string form `import { "x" as y }` -- or null
 * for a default or namespace import, which reads the module whole. */
function importedName(spec) {
  if (spec.type !== "ImportSpecifier") return null;
  return identifierName(spec.imported) || spec.imported.value;
}

/**
 * The local names a file binds to node:assert, as `{ roots, matchers }`:
 *
 *   - `roots` are called as `<root>.<matcher>(...)`. `assert` is always one,
 *     with or without an import, because node's test context hangs the same
 *     API off `t.assert` and the trailing `assert.<matcher>` is what matches.
 *     A renamed default or namespace import (`import a from 'node:assert'`)
 *     joins it.
 *   - `matchers` are named imports called bare:
 *     `import { strictEqual } from 'node:assert'`.
 *
 * Both spellings are ordinary node:test style, and both were invisible while
 * the vocabulary was the literal `assert.*` alone. That was survivable when a
 * file had to show an `assert.*` call to be audited at all; once the runner
 * import admits the file, an unrecognized assertion turns a correct
 * test into a build-blocking `assertion-free` finding.
 */
function assertBindings(tree) {
  const roots = new Set(["assert"]);
  const matchers = new Set();
  walk(tree, (n) => {
    if (n.type !== "ImportDeclaration" || !ASSERT_MODULES.has(n.source.value)) return;
    for (const spec of n.specifiers) {
      // `strict` and `default` are namespace-like: they carry the whole
      // matcher set and are called as `<local>.<matcher>(...)`, not bare.
      const imported = importedName(spec);
      if (imported === null || imported === "strict" || imported === "default") {
        roots.add(spec.local.name);
      } else {
        matchers.add(spec.local.name);
      }
    }
  });
  return { roots, matchers };
}

// A file that binds nothing: `assert.*` still reads as an assertion, which is
// what the snippet tests in audit.test.mjs parse without an import.
const NO_ASSERT_BINDINGS = { roots: new Set(["assert"]), matchers: new Set() };

/**
 * A `node:assert` call: `assert.equal(a, b)`, node's test-context spelling
 * `t.assert.equal(a, b)`, a named import called bare (`strictEqual(a, b)`), or
 * the bare `assert(x)` shorthand for `assert.ok(x)`. Returns { matcher, args }
 * or null.
 */
function assertCallInfo(node, bindings = NO_ASSERT_BINDINGS) {
  if (node.type !== "CallExpression") return null;
  const c = node.callee;
  const path = memberPath(c);
  // `assert.equal(...)`, node's test-context `t.assert.equal(...)`, and the
  // strict spelling of either (`assert.strict.equal(...)`), which slots a
  // `strict` segment between the binding and the matcher.
  if (path && path.length >= 2) {
    let root = path.length - 2;
    if (path[root] === "strict" && root > 0) root -= 1;
    if (bindings.roots.has(path[root])) {
      return { matcher: path[path.length - 1], args: node.arguments };
    }
  }
  const bare = identifierName(c);
  // `assert(x)` -- and the same shorthand through any other root binding --
  // is node:assert's spelling of `assert.ok(x)`.
  if (bare && bindings.roots.has(bare)) return { matcher: "ok", args: node.arguments };
  if (bare && bindings.matchers.has(bare)) return { matcher: bare, args: node.arguments };
  return null;
}

// Every assertion in a test body, `expect(...)` chains and `assert.*` calls
// alike, normalized to { isEq, actual, expected } — the shape both the
// assertion-free and tautology detectors need, regardless of vocabulary.
function assertionsIn(func, bindings) {
  const out = [];
  walk(func.body, (n) => {
    const e = asExpectAssertion(n);
    if (e) {
      out.push({
        node: n,
        kind: "expect",
        matcher: e.matcher,
        isEq: EQ_MATCHERS.has(e.matcher),
        actual: e.expectCall.arguments[0],
        expected: e.matcherCall.arguments[0],
      });
      return;
    }
    const a = assertCallInfo(n, bindings);
    if (a) {
      out.push({
        node: n,
        kind: "assert",
        matcher: a.matcher,
        isEq: ASSERT_EQ_MATCHERS.has(a.matcher),
        actual: a.args[0],
        expected: a.args[1],
        args: a.args,
      });
    }
  });
  return out;
}

export {
  parseSource,
  walk,
  identifierName,
  calleeName,
  memberCallee,
  TEST_ROOTS,
  SUITE_ALIAS_METHODS,
  isTestCall,
  testModifier,
  testCallback,
  testCalls,
  isVitestFile,
  isNodeTestFile,
  memberPath,
  asExpectAssertion,
  assertBindings,
  assertCallInfo,
  assertionsIn,
};
