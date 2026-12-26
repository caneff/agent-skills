import { test } from "node:test";
import assert from "node:assert";
import { chmodSync, mkdirSync, mkdtempSync, rmSync, unlinkSync, writeFileSync } from "node:fs";
import { basename, join } from "node:path";
import { tmpdir } from "node:os";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import {
  EXIT_UNABLE,
  gate,
  main,
  scanPath,
} from "./audit.mjs";
import {
  LOST_DUPLICATE,
  smellsInSource,
} from "./smells.mjs";
import {
  isNodeTestFile,
  isVitestFile,
  parseSource,
} from "./syntax.mjs";

function mainStderr(argv) {
  const out = process.stdout.write;
  const errWrite = process.stderr.write;
  let captured = "";
  process.stdout.write = () => true;
  process.stderr.write = (chunk) => {
    captured += chunk;
    return true;
  };
  try {
    return [main(argv), captured];
  } finally {
    process.stdout.write = out;
    process.stderr.write = errWrite;
  }
}

function quietMain(argv) {
  return mainStderr(argv)[0];
}

test('recognize-or-skip gate: runner imports identify a test file (#685)', () => {
  assert(isVitestFile(parseSource("it('x', () => { expect(a).toBe(b); })", "s.test.js")), "gate recognizes vitest");
  assert(
    !isVitestFile(parseSource("harness('x', () => { check(a, b); })", "s.test.js")),
    "gate skips homegrown harness",
  );
  const nodeTestSrc =
    "import { test } from 'node:test';\nimport assert from 'node:assert';\ntest('x', () => { assert.equal(a, b); });\n";
  assert(isNodeTestFile(parseSource(nodeTestSrc, "s.test.js")), "gate recognizes node:test");
  assert(
    !isNodeTestFile(parseSource("it('x', () => { expect(a).toBe(b); })", "s.test.js")),
    "gate: vitest file is not node:test",
  );
  assert(
    !isVitestFile(parseSource(nodeTestSrc, "s.test.js")),
    "gate: node:test file is not vitest",
  );
  assert(
    isNodeTestFile(
      parseSource("import { test } from 'node:test';\ntest('x', () => { doStuff(a, b); });\n", "s.test.js"),
    ),
    "a node:test import identifies the file even with no assert.* call",
  );
  assert(
    isVitestFile(parseSource("import { it } from 'vitest';\nit('x', () => { compute(); });\n", "s.test.js")),
    "a vitest import identifies the file even with no expect call",
  );
  assert.deepEqual(
    smellsInSource("import { ok, eq } from './harness.mjs';\ntest('x', () => { ok(compute()); });\n", "s.test.mjs"),
    [],
    "gate still skips a homegrown harness that imports neither runner",
  );
  assert.deepEqual(
    smellsInSource("it('x', () => { check(a, b); })", "s.test.js"),
    [],
    "combined gate skips a file that is neither vitest nor node:test",
  );
});

test('smellsInSource: one file in, its findings out, nothing for a non-test file', () => {
  assert.deepEqual(
    smellsInSource("import { it } from 'vitest';\nit('x', () => { compute(); });\n", "s.test.js"),
    [[2, "assertion-free test"]],
  );
  assert.deepEqual(
    smellsInSource("import { test } from 'node:test';\ntest('x', () => { compute(); });\n", "s.test.js"),
    [[2, "assertion-free test"]],
  );
  // The extension picks the parser: a type annotation parses only as TypeScript.
  assert.deepEqual(
    smellsInSource("import { it } from 'vitest';\nit('x', () => { const n: number = f(); });\n", "s.test.ts"),
    [[2, "assertion-free test"]],
  );
  assert.deepEqual(smellsInSource("import { it } from 'vitest';\nit('x', () => {", "s.test.js"), []);
});

test('scanPath: a tool-state dot-directory such as .scratch is not scanned, a kept one such as .github is', () => {
  const tmp = mkdtempSync(join(tmpdir(), "test-audit-dots-"));
  const hollow = "import { it } from 'vitest';\nit('x', () => { compute(); });\n";
  try {
    for (const dir of [".scratch", ".github", "src"]) {
      mkdirSync(join(tmp, dir));
      writeFileSync(join(tmp, dir, "a.test.js"), hollow);
    }
    assert.deepEqual(
      scanPath(tmp).map(([path]) => path.slice(tmp.length + 1)).sort(),
      [".github/a.test.js", "src/a.test.js"],
    );
  } finally {
    rmSync(tmp, { recursive: true, force: true });
  }
});

test('scanPath: each file is read by its own name, and a non-test file is left out', () => {
  const tmp = mkdtempSync(join(tmpdir(), "test-audit-scan-"));
  try {
    writeFileSync(join(tmp, "typed.test.ts"), "import { it } from 'vitest';\nit('x', () => { const n: number = f(); });\n");
    writeFileSync(join(tmp, "homegrown.test.js"), "import { ok } from './harness.mjs';\ntest('x', () => { ok(f()); });\n");
    assert.deepEqual(
      scanPath(tmp).map(([path, line, smell]) => [basename(path), line, smell]),
      [["typed.test.ts", 2, "assertion-free test"]],
    );
  } finally {
    rmSync(tmp, { recursive: true, force: true });
  }
});

function inTmp(fn) {
  const tmp = mkdtempSync(join(tmpdir(), "test-audit-gate-"));
  try {
    fn(tmp);
  } finally {
    rmSync(tmp, { recursive: true, force: true });
  }
}

test('gate mode: a hollow test under fixtures/ is counted and passes, one outside fails (#685)', () => {
  inTmp((tmp) => {
    const hollow = "it('hollow', () => { compute(); });\nit('real', () => { expect(a).toBe(1); });\n";
    mkdirSync(join(tmp, "fixtures"));
    writeFileSync(join(tmp, "fixtures", "specimen.test.js"), hollow);
    writeFileSync(join(tmp, "taut.test.js"), "it('x', () => { expect(x).toBe(x); });\n");
    assert.deepEqual(gate(tmp)[0], [], "gate skips fixtures and non-gated smells");
    assert(scanPath(tmp).length > 0, "the report pass still sees both");

    assert.deepEqual(gate(tmp)[1], { "assertion-free": 1 }, "gate counts what the fixtures exemption dropped");
    const [code, err] = mainStderr(["node", "audit.mjs", "--gate", tmp]);
    assert.equal(code, 0, "a fixtures-only finding still passes the gate");
    assert(
      err.includes("1 assertion-free finding(s) suppressed under fixtures/"),
      `gate reports the suppressed count: ${err}`,
    );

    writeFileSync(join(tmp, "hollow.test.js"), hollow);
    const [gated, suppressed] = gate(tmp);
    assert.equal(gated.length, 1, "gate catches the hollow test");
    assert(gated[0][0].endsWith("hollow.test.js"), "gate names the hollow test");
    assert.deepEqual(suppressed, { "assertion-free": 1 }, "the fixtures specimen is still counted as suppressed");

    unlinkSync(join(tmp, "hollow.test.js"));
    assert.deepEqual(gate(tmp)[0], [], "gate is clean once the hollow test is gone");
  });
});

test('gate mode: a duplicate title fails the gate outside fixtures/ and is only counted inside it (#685)', () => {
  inTmp((tmp) => {
    const dup =
      "describe('g', () => {\nit('a', () => { expect(a).toBe(1); });\nit('a', () => { expect(a).toBe(2); });\n});\n";
    mkdirSync(join(tmp, "fixtures"));
    writeFileSync(join(tmp, "fixtures", "dup-specimen.test.js"), dup);
    writeFileSync(join(tmp, "broad.test.js"), "it('x', () => { expect(() => f()).toThrow(); });\n");
    assert.deepEqual(gate(tmp)[0], [], "a broad toThrow and a fixtures duplicate do not fail the gate");
    assert.deepEqual(gate(tmp)[1], { "duplicate-name": 1 }, "the fixtures duplicate is counted");
    const [code, err] = mainStderr(["node", "audit.mjs", "--gate", tmp]);
    assert.equal(code, 0, "fixtures-only duplicates still pass the gate");
    assert(err.includes("1 duplicate-name finding(s) suppressed under fixtures/"), `gate reports it: ${err}`);

    writeFileSync(join(tmp, "dup.test.js"), dup);
    const [gatedDup] = gate(tmp);
    assert.deepEqual(
      gatedDup.map(([path, line, smell]) => [basename(path), line, smell]),
      [["dup.test.js", 3, LOST_DUPLICATE]],
      "a duplicate title outside fixtures fails the gate",
    );
    assert.equal(quietMain(["node", "audit.mjs", "--gate", tmp]), 1, "and the exit status says so");
  });
});

// The runner import admits these files, so a vocabulary that missed their
// assertions would report every test in them as assertion-free and block the build.
// `importedName` also reads a string-literal specifier; no input distinguishes that half,
// so nothing here witnesses it.
const NODE_ASSERT_SPELLINGS = {
  "t.assert on the test context":
    "import { test } from 'node:test';\ntest('x', (t) => { t.assert.strictEqual(compute(), 3); });\n",
  "a named strictEqual import":
    "import { test } from 'node:test';\nimport { strictEqual } from 'node:assert';\n" +
    "test('x', () => { strictEqual(compute(), 3); });\n",
  "assert.strict.equal":
    "import { test } from 'node:test';\nimport assert from 'node:assert';\n" +
    "test('x', () => { assert.strict.equal(compute(), 3); });\n",
  "a named strict import":
    "import { test } from 'node:test';\nimport { strict } from 'node:assert';\n" +
    "test('x', () => { strict.equal(compute(), 3); });\n",
  "the default import called bare":
    "import { test } from 'node:test';\nimport a from 'node:assert';\n" +
    "test('x', () => { a(compute()); });\n",
  "a default specifier":
    "import { test } from 'node:test';\nimport { default as a } from 'node:assert';\n" +
    "test('x', () => { a.equal(compute(), 3); });\n",
};

for (const [name, src] of Object.entries(NODE_ASSERT_SPELLINGS)) {
  test(`node:assert spelling is a real assertion: ${name}`, () => {
    assert.deepEqual(smellsInSource(src, "s.test.js"), []);
  });
}

test('gate mode: an all-hollow vitest file fails the gate (#685)', () => {
  inTmp((tmp) => {
    writeFileSync(join(tmp, "all-hollow.test.js"), "import { it } from 'vitest';\nit('x', () => { compute(); });\n");
    assert.equal(quietMain(["node", "audit.mjs", "--gate", tmp]), 1, "an all-hollow vitest file fails the gate");
  });
});

test('gate mode: a missing root is refused with its own message (#685)', () => {
  inTmp((tmp) => {
    const missing = join(tmp, "no-such-dir");
    // Each guard is witnessed by its own message: `accessSync` also rejects a
    // missing path, so a status-only assertion would leave the existence
    // branch passing with its constraint stripped.
    const [code, err] = mainStderr(["node", "audit.mjs", "--gate", missing]);
    assert.equal(code, EXIT_UNABLE, "gate refuses a missing root");
    assert(err.includes("no such path"), `gate names a missing root: ${err}`);
    assert.equal(quietMain(["node", "audit.mjs", missing]), EXIT_UNABLE, "report refuses a missing root");
  });
});

test('a root that cannot be read is refused, not reported clean (#685)', () => {
  // Its own root, never the shared one above: a hollow fixture parked under a root that later
  // assertions gate on is what makes those assertions pass.
  // Skipped for uid 0, which is granted access whatever the mode, so the tree would scan.
  if (!(process.getuid && process.getuid() === 0)) {
    const denied = mkdtempSync(join(tmpdir(), "test-audit-eacces-"));
    try {
      writeFileSync(join(denied, "hollow.test.js"), "it('x', () => { compute(); });\nit('y', () => { expect(a).toBe(1); });\n");
      // 0o444 lists the names but opens no file; 0o000 lists nothing. Both scan
      // to zero files.
      for (const mode of [0o444, 0o000]) {
        chmodSync(denied, mode);
        const [code, err] = mainStderr(["node", "audit.mjs", "--gate", denied]);
        chmodSync(denied, 0o755);
        assert.equal(code, EXIT_UNABLE, `gate refuses a root it cannot read (mode ${mode.toString(8)})`);
        assert(err.includes("cannot read"), `gate says it could not read the root: ${err}`);
      }
    } finally {
      chmodSync(denied, 0o755);
      rmSync(denied, { recursive: true, force: true });
    }
  }
});

test('run as a script, audit.mjs scans: its main-module guard fires', () => {
  // Every other case imports main(); only a real `node audit.mjs` run reaches
  // the guard. A guard that never fires makes the CLI scan nothing and exit 0,
  // so the proof is a hollow test file turning the gate red through the CLI.
  const root = mkdtempSync(join(tmpdir(), "test-audit-guard-"));
  try {
    writeFileSync(join(root, "hollow.test.js"), "import { it } from 'vitest';\nit('x', () => { compute(); });\n");
    const script = fileURLToPath(new URL("./audit.mjs", import.meta.url));
    const run = spawnSync(process.execPath, [script, "--gate", root], { encoding: "utf8" });
    assert.equal(run.status, 1, `the CLI gate fails on a hollow test: ${run.stderr}`);
    assert(run.stdout.includes("hollow.test.js"), `the CLI names the hollow file: ${run.stdout}`);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
