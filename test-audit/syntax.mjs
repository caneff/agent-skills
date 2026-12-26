import { extname } from "node:path";

let parse;
try {
  ({ parse } = await import("@babel/parser"));
} catch {
  process.stderr.write(
    "test-audit: @babel/parser is missing. Failed audit: report it, naming `npm ci` in ~/.agents/skills.\n",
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
  // No errorRecovery: an unparseable file must throw so smellsInSource skips it, as audit.py does.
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
// node:test and Playwright hang hooks and config calls off the test root
// (`test.after(...)`, `test.use(...)`). A denylist, not an allowlist: a missed
// entry is a visible false positive; an allowlist's would silently drop a real test.
const HOOK_METHODS = new Set(["after", "before", "beforeEach", "afterEach", "beforeAll", "afterAll"]);
// `describe`/`suite` count as evidence of a test file (the suite gate) but are not tests themselves.
const SUITE_ALIAS_METHODS = new Set(["describe", "suite"]);
// Playwright config, fixture and annotation calls. `step` takes a title and callback
// but is a sub-step of its enclosing test, so it is excluded outright.
const CONFIG_METHODS = new Set(["step", "use", "setTimeout", "slow", "extend", "configure", "info"]);

/** `roots` is `TEST_ROOTS` for isTestCall; isVitestFile's suite gate passes
 * `SUITE_ROOTS` so `describe.only`/`describe.each` count there. One predicate, so
 * the two cannot disagree about what a `test.<method>` call means. */
function isTestFrameworkMember(mem, roots = TEST_ROOTS) {
  return !!(mem && roots.has(mem.root) && !HOOK_METHODS.has(mem.method) && !CONFIG_METHODS.has(mem.method));
}

// `it.skip('title', fn)` is a real test, but Playwright's `test.skip(cond, 'why')`
// annotates the enclosing test; only `skip` has that shape (`todo`/`only` take
// no condition). They differ in the last argument: a callback versus a reason
// string. The first cannot tell them apart, because a title may be computed. A
// single argument is ambiguous and stays a test.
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
  // A zero-argument `test.<method>()` is an in-body annotation (`test.fixme()`).
  // `fixme` is not in the denylist: `test.fixme('title', fn)` is still a real test.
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

// A file is audited only when it identifies as vitest or node:test -- rule:
// references/scan.md "JS/TS reach"; remaining blind spot: references/gates.md.
// The runner import is the signal: assertion vocabulary alone misses the file
// whose every test is assertion-free. The price is that an assertion the
// vocabulary cannot see becomes a build-blocking false finding; `assertBindings`
// pays it.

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

/** `{ expectCall, matcher, matcherCall }` for an `expect(...).matcher(...)` call,
 * through any chained `.not`/`.resolves`; else null. */
function asExpectAssertion(node) {
  if (node.type !== "CallExpression" || node.callee.type !== "MemberExpression") return null;
  const matcher = identifierName(node.callee.property);
  let obj = node.callee.object;
  while (obj && obj.type === "MemberExpression") obj = obj.object;
  if (obj && obj.type === "CallExpression" && calleeName(obj) === "expect") {
    return { expectCall: obj, matcher, matcherCall: node };
  }
  return null;
}

const ASSERT_EQ_MATCHERS = new Set(["equal", "strictEqual", "deepEqual", "deepStrictEqual"]);

const ASSERT_MODULES = new Set(["node:assert", "node:assert/strict", "assert", "assert/strict"]);

/** `x` in `import { x as y }` or `import { "x" as y }`; null for a default or
 * namespace import. */
function importedName(spec) {
  if (spec.type !== "ImportSpecifier") return null;
  return identifierName(spec.imported) || spec.imported.value;
}

/**
 * The local names a file binds to node:assert, as `{ roots, matchers }`.
 * `roots` are called as `<root>.<matcher>(...)`; `assert` is always one, because
 * node's test context hangs the same API off `t.assert`, and a renamed default
 * or namespace import joins it. `matchers` are named imports called bare.
 * Unrecognized, either spelling turns a correct test into a build-blocking
 * `assertion-free` finding.
 */
function assertBindings(tree) {
  const roots = new Set(["assert"]);
  const matchers = new Set();
  walk(tree, (n) => {
    if (n.type !== "ImportDeclaration" || !ASSERT_MODULES.has(n.source.value)) return;
    for (const spec of n.specifiers) {
      // `strict` and `default` carry the whole matcher set: called as
      // `<local>.<matcher>(...)`, not bare.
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

const NO_ASSERT_BINDINGS = { roots: new Set(["assert"]), matchers: new Set() };

/** `{ matcher, args }` for a `node:assert` call: `assert.equal(a, b)`,
 * `t.assert.equal(a, b)`, a named import called bare, or `assert(x)` as
 * `assert.ok(x)`; else null. */
function assertCallInfo(node, bindings = NO_ASSERT_BINDINGS) {
  if (node.type !== "CallExpression") return null;
  const c = node.callee;
  const path = memberPath(c);
  // `assert.strict.equal(...)` slots a `strict` segment between the binding and the matcher.
  if (path && path.length >= 2) {
    let root = path.length - 2;
    if (path[root] === "strict" && root > 0) root -= 1;
    if (bindings.roots.has(path[root])) {
      return { matcher: path[path.length - 1], args: node.arguments };
    }
  }
  const bare = identifierName(c);
  if (bare && bindings.roots.has(bare)) return { matcher: "ok", args: node.arguments };
  if (bare && bindings.matchers.has(bare)) return { matcher: bare, args: node.arguments };
  return null;
}

// Every assertion in a test body, `expect(...)` chains and `assert.*` calls alike,
// normalized to { isEq, actual, expected }.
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
