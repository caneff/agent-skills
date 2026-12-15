// The smells audit.mjs reports: the detectors in `DETECTORS`, the whole-file
// checks, `smellsIn`, which runs them all over one parsed file, and
// `smellsInSource`, the entry point audit.mjs calls.
import {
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
} from "./syntax.mjs";

// Every detector takes the same triple — the test CallExpression, the file
// source, and the file's node:assert bindings — mirroring audit.py's uniform
// `detector(func)`. Each pulls what it needs (callback, source) internally, so
// the scan loop stays a plain
// `for (smell, detector) if detector(call, source, bindings)`.

function isAssertionFree(call, source, bindings) {
  const cb = testCallback(call);
  // No callback (a bodyless `it`) is empty/skipped's concern, not this one.
  if (!cb) return false;
  return assertionsIn(cb, bindings).length === 0;
}

function isTautology(call, source, bindings) {
  const cb = testCallback(call);
  if (!cb) return false;
  for (const { isEq, actual, expected } of assertionsIn(cb, bindings)) {
    if (!isEq) continue;
    if (actual && expected && sameSource(actual, expected, source)) return true;
  }
  return false;
}

function isEmptyOrSkipped(call) {
  const mod = testModifier(call); // it.skip / it.todo / it.only
  if (mod === "skip" || mod === "todo") return true;
  const cb = testCallback(call);
  if (!cb) return true; // `it('todo')` with no callback
  return cb.body.type === "BlockStatement" && cb.body.body.length === 0;
}

// ponytail: compare two expression subtrees by their exact source slice.
// `expect(x).toBe(x)` — both `x` occupy identical source, so the equality can
// never fail. Robust enough for the literal self-comparison; the semantic
// re-implementation form is judgment-pass territory (mirrors audit.py).
function sameSource(a, b, source) {
  return source.slice(a.start, a.end) === source.slice(b.start, b.end);
}

// ponytail: 3 is the ceiling, matching audit.py's MOCK_CEILING. Below it, a
// test with one or two mocked collaborators and real logic in between is
// normal isolation, not a smell.
const MOCK_CEILING = 3;

const NODE_MOCK_ROOTS = new Set(["fn", "method", "module", "timers"]);

/** A mock-construction call: vitest `vi.fn/vi.mock/vi.spyOn`, node:test
 * `mock.fn/mock.method/mock.module/mock.timers`, or any `t.mock.*` call. Also
 * matches a chained mock-config call on top of one of those (`vi.fn()
 * .mockReturnValue(5)`), so the config half of the chain doesn't get counted
 * as real logic. */
function isMockConstructCall(node) {
  if (node.type !== "CallExpression") return false;
  const path = memberPath(node.callee);
  if (path && path.length >= 2) {
    if (path[0] === "vi" && ["fn", "mock", "spyOn"].includes(path[1])) return true;
    if (path[0] === "mock" && NODE_MOCK_ROOTS.has(path[1])) return true;
    if (path[0] === "t" && path[1] === "mock") return true;
  }
  const obj = node.callee.type === "MemberExpression" ? node.callee.object : null;
  return !!(obj && obj.type === "CallExpression" && isMockConstructCall(obj));
}

function isAssertionCall(node, bindings) {
  return calleeName(node) === "expect" || !!asExpectAssertion(node) || !!assertCallInfo(node, bindings);
}

function isMockTheWorld(call, source, bindings) {
  const cb = testCallback(call);
  if (!cb) return false;
  let mockCalls = 0;
  let realCalls = 0;
  walk(cb.body, (n) => {
    if (n.type !== "CallExpression") return;
    if (isMockConstructCall(n)) {
      mockCalls += 1;
    } else if (!isAssertionCall(n, bindings)) {
      realCalls += 1;
    }
  });
  return mockCalls >= MOCK_CEILING && mockCalls > realCalls;
}

// vitest's spy-call-check matcher family, plus node:test's best-effort
// equivalent: an `assert.*` whose argument source references `.mock.calls`
// or `.mock.callCount(`.
const INTERACTION_MATCHERS = new Set([
  "toHaveBeenCalled",
  "toHaveBeenCalledTimes",
  "toHaveBeenCalledWith",
  "toHaveBeenLastCalledWith",
  "toHaveReturned",
  "toHaveReturnedTimes",
  "toHaveReturnedWith",
  "toHaveLastReturnedWith",
]);
const MOCK_CALLS_RE = /\.mock\.(calls\b|callCount\s*\()/;

function isSpyCheck(assertion, source) {
  if (assertion.kind === "expect") return INTERACTION_MATCHERS.has(assertion.matcher);
  return (assertion.args || []).some(
    (arg) => arg && MOCK_CALLS_RE.test(source.slice(arg.start, arg.end)),
  );
}

// Every assertion is a spy-call check (reuses assertionsIn() so an outcome
// assertion mixed in with spy checks correctly stops this from firing).
function isInteractionOnly(call, source, bindings) {
  const cb = testCallback(call);
  if (!cb) return false;
  const assertions = assertionsIn(cb, bindings);
  if (assertions.length === 0) return false;
  return assertions.every((a) => isSpyCheck(a, source));
}

const STUB_SMELL = "stub asserted called";
const STUB_MATCHERS = new Set([
  "mockReturnValue",
  "mockReturnValueOnce",
  "mockResolvedValue",
  "mockResolvedValueOnce",
  "mockRejectedValue",
  "mockRejectedValueOnce",
  "mockImplementation",
  "mockImplementationOnce",
]);

/** What a chain like `vi.fn().mockReturnValue(1)`, `vi.fn(impl)`,
 * `vi.mocked(get).mockResolvedValue(1)`, `get.mockResolvedValue(1)` or
 * `vi.spyOn(obj, "get").mockReturnValue(1)` stubs, as the source texts
 * `expect(...)` would name it by: `[]` for an anonymous `vi.fn()`, `["get"]`
 * for `vi.mocked(get)` or a mock already named, `["obj.get"]` for a spy.
 * `null` when the chain supplies no input. */
function stubNames(chain, source) {
  const text = (x) => source.slice(x.start, x.end);
  let stubs = false;
  let n = chain;
  while (n.type === "CallExpression" && n.callee.type === "MemberExpression") {
    if (STUB_MATCHERS.has(identifierName(n.callee.property))) stubs = true;
    const path = memberPath(n.callee);
    const vi = path && path.length === 2 && path[0] === "vi" ? path[1] : null;
    if (vi === "spyOn" && n.arguments.length === 2) {
      const [target, name] = n.arguments;
      return stubs && name.type === "StringLiteral" ? [`${text(target)}.${name.value}`] : null;
    }
    if (vi === "mocked" && n.arguments.length === 1) return stubs ? [text(n.arguments[0])] : null;
    if (vi === "fn") return stubs || n.arguments.length > 0 ? [] : null;
    n = n.callee.object;
  }
  return stubs ? [text(n)] : null;
}

/** A vitest mock that supplies input (the `mockReturnValue` / `mockResolvedValue`
 * / `mockRejectedValue` / `mockImplementation` families, `vi.fn(impl)`) and is
 * also checked with a `toHaveBeenCalled*` matcher. `isInteractionOnly` misses
 * this mixed form (scan.md: stub asserted called). */
function hasCalledStub(call, source, bindings) {
  const cb = testCallback(call);
  if (!cb) return false;
  const stubbed = new Set();
  walk(cb.body, (n) => {
    // `const get = vi.fn().mockReturnValue(1)`: the declared name is the stub too.
    // `let g; g = vi.fn(...)` names the stub as well.
    const bound =
      n.type === "VariableDeclarator" && n.id.type === "Identifier" && n.init
        ? [n.id.name, n.init]
        : n.type === "AssignmentExpression" && n.left.type === "Identifier"
          ? [n.left.name, n.right]
          : null;
    const names = bound ? stubNames(bound[1], source) : n.type === "ExpressionStatement" ? stubNames(n.expression, source) : null;
    if (!names) return;
    for (const name of names) stubbed.add(name);
    if (bound) stubbed.add(bound[0]);
  });
  return assertionsIn(cb, bindings).some(
    (a) =>
      a.kind === "expect" &&
      INTERACTION_MATCHERS.has(a.matcher) &&
      a.actual &&
      stubbed.has(source.slice(a.actual.start, a.actual.end)),
  );
}

const VACUOUS_SMELL = "vacuous loop assertion";

// Calls that hand back their argument's contents, so iterating
// `Object.keys(result)` walks `result`. Any other call is itself an output.
const PASS_THROUGH_ROOTS = new Set(["Object", "Array"]);
const VIEW_METHODS = new Set(["entries", "values", "keys"]);

const LITERAL_TYPES = new Set(["ArrayExpression", "ObjectExpression", "StringLiteral", "NumericLiteral", "BooleanLiteral", "NullLiteral"]);

/** A call whose result is the code under test's: not a method on a literal
 * (`[1, 2].map(f)`) and not a call whose every argument is a literal
 * (`Object.keys({ a: 1 })`). */
function isOutputCall(call) {
  if (call.callee.type === "MemberExpression" && LITERAL_TYPES.has(call.callee.object.type)) return false;
  return !(call.arguments.length > 0 && call.arguments.every((a) => LITERAL_TYPES.has(a.type)));
}

/** Does iterating `node` walk something the code under test returned: a call's
 * result, or a local name declared from one (`fromCall`)? A literal collection
 * or a name the test never declares (a module constant) is a fixed input and
 * is never empty by accident. */
function isOutputIterable(node, fromCall) {
  switch (node.type) {
    case "Identifier":
      return fromCall.has(node.name);
    case "MemberExpression":
    case "OptionalMemberExpression":
      return isOutputIterable(node.object, fromCall);
    case "AwaitExpression":
      return true;
    case "ChainExpression":
    case "TSNonNullExpression":
      return isOutputIterable(node.expression, fromCall);
    case "CallExpression":
    case "OptionalCallExpression": {
      const c = node.callee;
      if (c.type === "MemberExpression" && PASS_THROUGH_ROOTS.has(identifierName(c.object))) {
        return node.arguments.some((a) => isOutputIterable(a, fromCall));
      }
      if (c.type === "MemberExpression" && VIEW_METHODS.has(identifierName(c.property))) {
        return isOutputIterable(c.object, fromCall);
      }
      return isOutputCall(node);
    }
    default:
      return false;
  }
}

/** Every assertion sits in a `for...of`, `for...in` or `.forEach` over what
 * the code under test returned, so an empty result runs none of them and the
 * test passes. An assertion outside such a loop, a length or non-empty check
 * included, clears it. */
function isVacuousLoop(call, source, bindings) {
  const cb = testCallback(call);
  if (!cb) return false;
  const assertions = assertionsIn(cb, bindings);
  if (assertions.length === 0) return false;
  // `expect.hasAssertions()` / `expect.assertions(n)` fail an empty loop.
  let counted = false;
  walk(cb.body, (n) => {
    const path = n.type === "CallExpression" ? memberPath(n.callee) : null;
    if (path && path.length === 2 && path[0] === "expect" && (path[1] === "hasAssertions" || path[1] === "assertions")) counted = true;
  });
  if (counted) return false;
  const fromCall = new Set();
  walk(cb.body, (n) => {
    if (n.type !== "VariableDeclarator" || n.id.type !== "Identifier" || !n.init) return;
    let hasCall = false;
    walk(n.init, (m) => {
      if ((m.type === "CallExpression" && isOutputCall(m)) || m.type === "AwaitExpression") hasCall = true;
    });
    if (hasCall) fromCall.add(n.id.name);
  });
  const loops = [];
  walk(cb.body, (n) => {
    if ((n.type === "ForOfStatement" || n.type === "ForInStatement") && isOutputIterable(n.right, fromCall)) {
      loops.push(n.body);
    } else if (
      n.type === "CallExpression" &&
      n.callee.type === "MemberExpression" &&
      identifierName(n.callee.property) === "forEach" &&
      n.arguments.length > 0 &&
      isOutputIterable(n.callee.object, fromCall)
    ) {
      loops.push(n.arguments[0]);
    }
  });
  return assertions.every((a) => loops.some((l) => a.node.start >= l.start && a.node.end <= l.end));
}

const PRIVATE_SMELL = "private-API access";
const TS_SUPPRESSION = /@ts-(ignore|expect-error)\b/;

const isMember = (n) => n.type === "MemberExpression" || n.type === "OptionalMemberExpression";

/** Is `member` the matcher half of an `expect(...).toX` chain? A
 * `@ts-expect-error` above `expect(() => f(1)).toThrow()` silences a type
 * error in the argument, not a member access. */
function isExpectChain(member) {
  let obj = member.object;
  while (obj && isMember(obj)) obj = obj.object;
  return !!obj && obj.type === "CallExpression" && calleeName(obj) === "expect";
}

/** `[line, smell]` for each test that reaches past the public surface of what
 * it tests: `(x as any).name`, `x["_name"]`, or a member access on the line
 * under a `@ts-ignore` / `@ts-expect-error`. It reaches into what a caller
 * cannot see, so an internal rename turns the test red though no behavior
 * changed. Candidate only: the judgment pass tells a deliberate type test from
 * a private read. */
function privateAccess(tree) {
  const found = [];
  for (const call of testCalls(tree)) {
    const cb = testCallback(call);
    if (!cb) continue;
    const suppressed = (tree.comments || [])
      .filter((c) => TS_SUPPRESSION.test(c.value) && c.start >= cb.start && c.end <= cb.end)
      .map((c) => c.loc.end.line + 1);
    // A function passed to `expect` is the call whose throw is tested; a
    // `@ts-expect-error` above it silences a wrong argument, not a member read.
    const tested = [];
    walk(cb.body, (n) => {
      const arg = n.type === "CallExpression" && calleeName(n) === "expect" ? n.arguments[0] : null;
      if (arg && (arg.type === "ArrowFunctionExpression" || arg.type === "FunctionExpression")) tested.push(arg);
    });
    let hit = false;
    walk(cb.body, (n) => {
      if (!isMember(n)) return;
      const obj = n.object;
      if (
        (obj.type === "TSAsExpression" || obj.type === "TSTypeAssertion") &&
        obj.typeAnnotation.type === "TSAnyKeyword"
      ) {
        hit = true;
      } else if (
        n.computed &&
        n.property.type === "StringLiteral" &&
        /^_(?!_.*__$)/.test(n.property.value) &&
        obj.type !== "ThisExpression"
      ) {
        hit = true;
      } else if (suppressed.includes(n.loc.start.line) && !isExpectChain(n) && !tested.some((f) => n.start >= f.start && n.end <= f.end)) {
        hit = true;
      }
    });
    if (hit) found.push([lineOf(call), PRIVATE_SMELL]);
  }
  return found;
}

const BROAD_THROW_MATCHERS = new Set(["toThrow", "toThrowError"]);

/** Is `matcherCall` negated, as in `expect(f).not.toThrow()`? */
function isNegated(matcherCall) {
  let obj = matcherCall.callee.object;
  while (obj && obj.type === "MemberExpression") {
    if (identifierName(obj.property) === "not") return true;
    obj = obj.object;
  }
  return false;
}

/** A `toThrow()` / `toThrowError()` with no argument: it passes on any error,
 * the wrong one included. `.not.toThrow()` asserts the opposite and is not
 * this smell. */
function isBroadThrow(call) {
  const cb = testCallback(call);
  if (!cb) return false;
  let found = false;
  walk(cb.body, (n) => {
    const e = asExpectAssertion(n);
    if (e && BROAD_THROW_MATCHERS.has(e.matcher) && e.matcherCall.arguments.length === 0 && !isNegated(e.matcherCall)) {
      found = true;
    }
  });
  return found;
}

const DETECTORS = [
  ["assertion-free test", isAssertionFree],
  ["tautology", isTautology],
  ["empty/skipped test", isEmptyOrSkipped],
  ["mock-the-world", isMockTheWorld],
  ["interaction-only assertion", isInteractionOnly],
  ["broad exception expectation", isBroadThrow],
  [STUB_SMELL, hasCalledStub],
  [VACUOUS_SMELL, isVacuousLoop],
];

const LOST_DUPLICATE = "lost test (duplicate name)";

/** A `describe`/`suite` call, including a modifier (`describe.only`) and the
 * Playwright alias `test.describe`; not `describe.each(...)(...)`, whose callee
 * is itself a call. */
function isDescribeCall(node) {
  if (node.type !== "CallExpression") return false;
  const bare = calleeName(node);
  if (bare) return SUITE_ALIAS_METHODS.has(bare);
  const mem = memberCallee(node);
  return !!mem && (SUITE_ALIAS_METHODS.has(mem.root) || (TEST_ROOTS.has(mem.root) && SUITE_ALIAS_METHODS.has(mem.method)));
}

/** The title when it is a literal: a string, or a template with no
 * substitution. Else null -- a computed title is not a repeat of anything. */
function literalTitle(call) {
  const arg = call.arguments[0];
  if (!arg) return null;
  if (arg.type === "StringLiteral") return arg.value;
  if (arg.type === "TemplateLiteral" && arg.expressions.length === 0) return arg.quasis[0].value.cooked;
  return null;
}

/** `[line, smell]` for every test that repeats an earlier test's literal title
 * among the same describe's direct statements. Reported at the repeat. */
function duplicateTitles(tree) {
  const found = [];
  walk(tree, (n) => {
    if (!isDescribeCall(n)) return;
    const cb = testCallback(n);
    if (!cb || cb.body.type !== "BlockStatement") return;
    const seen = new Set();
    for (const stmt of cb.body.body) {
      if (stmt.type !== "ExpressionStatement" || !isTestCall(stmt.expression)) continue;
      // `it.todo('a')` has no body for a later definition to replace.
      if (!testCallback(stmt.expression)) continue;
      const title = literalTitle(stmt.expression);
      if (title === null) continue;
      if (seen.has(title)) found.push([lineOf(stmt.expression), LOST_DUPLICATE]);
      seen.add(title);
    }
  });
  return found;
}

function lineOf(node) {
  return node.loc ? node.loc.start.line : 0;
}

/** `[line, smell]` for every DETECTORS hit in `tree`, plus the checks that read
 * the whole file (duplicate titles; private-API access, which needs the
 * comments) -- the one pipeline
 * smellsInSource and audit.test.mjs's witness checks both run, so a witness
 * can't drift from what production actually does. */
function smellsIn(tree, source) {
  const bindings = assertBindings(tree);
  const found = [];
  for (const call of testCalls(tree)) {
    for (const [smell, detect] of DETECTORS) {
      if (detect(call, source, bindings)) found.push([lineOf(call), smell]);
    }
  }
  if (isVitestFile(tree)) found.push(...duplicateTitles(tree));
  found.push(...privateAccess(tree));
  return found;
}

/** `smellsIn` for the file at `path` holding `source`. None for a file that
 * does not parse, or that is neither vitest nor node:test. */
function smellsInSource(source, path) {
  let tree;
  try {
    tree = parseSource(source, path);
  } catch {
    return [];
  }
  if (!isVitestFile(tree) && !isNodeTestFile(tree)) return [];
  return smellsIn(tree, source);
}

export {
  isAssertionFree,
  isTautology,
  isEmptyOrSkipped,
  isMockTheWorld,
  isInteractionOnly,
  STUB_SMELL,
  VACUOUS_SMELL,
  PRIVATE_SMELL,
  isBroadThrow,
  LOST_DUPLICATE,
  smellsIn,
  smellsInSource,
};
