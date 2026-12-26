#!/usr/bin/env node
/**
 * Pass one of test-audit for JS/TS, the node sibling of audit.py: emits
 * `file:line: <smell>` candidates for the judgment pass (SKILL.md) and never
 * classifies them. The broad-exception and duplicate-title smells run on vitest only.
 */
import {
  accessSync,
  constants,
  readFileSync,
  readdirSync,
  statSync,
  existsSync,
  realpathSync,
} from "node:fs";
import { join, basename } from "node:path";
import { fileURLToPath } from "node:url";
import { LOST_DUPLICATE, smellsInSource } from "./smells.mjs";

function scanFile(path) {
  let source;
  try {
    source = readFileSync(path, "utf8");
  } catch {
    return [];
  }
  return smellsInSource(source, path).map(([line, smell]) => [path, line, smell]);
}

const EXT_RE = /\.(js|jsx|ts|tsx|mjs|cjs|mts)$/;
const FILE_RE = /\.(test|spec)\.(js|jsx|ts|tsx|mjs|cjs|mts)$/;
// Generated from auditlib.py's excluded-directory and kept-dot-dir sets by `python3 all-audits/harness/auditlib.py
// --write-json-mirror all-audits/harness/excluded-dirs.json`; never hand-edit the JSON.
const DIRS = JSON.parse(
  readFileSync(new URL("../all-audits/harness/excluded-dirs.json", import.meta.url), "utf8"),
);
const PRUNE_DIRS = new Set(DIRS.excluded);
const KEPT_DOT_DIRS = new Set(DIRS.keptDotDirs);

// auditlib.kept_dir: a dot-dir is walked only when it holds executed code.
function keptDir(name) {
  return !PRUNE_DIRS.has(name) && (KEPT_DOT_DIRS.has(name) || !name.startsWith("."));
}

function inNet(dir, name) {
  return FILE_RE.test(name) || (basename(dir) === "__tests__" && EXT_RE.test(name));
}

function collect(root, out) {
  let entries;
  try {
    entries = readdirSync(root, { withFileTypes: true });
  } catch {
    return;
  }
  for (const e of entries) {
    const p = join(root, e.name);
    if (e.isDirectory()) {
      if (keptDir(e.name)) collect(p, out);
    } else if (inNet(root, e.name)) {
      out.push(p);
    }
  }
}

function scanPath(root) {
  const paths = [];
  if (statSync(root, { throwIfNoEntry: false })?.isFile()) {
    paths.push(root);
  } else {
    collect(root, paths);
  }
  paths.sort();
  const findings = [];
  for (const p of paths) findings.push(...scanFile(p));
  return findings;
}

// The gated smells -- the Python side's GATE_SMELLS, each with its
// fixtures-suppression count's label. references/gates.md "Gate mode"
// says why only these two.
const GATE_SMELLS = new Map([
  ["assertion-free test", "assertion-free"],
  [LOST_DUPLICATE, "duplicate-name"],
]);

// Exit status: 0 clean, 1 hollow tests found (gate mode only: a report never fails a
// build), 2 unable to check. A missing root gets 2, never 0: a gate that reports
// success having scanned nothing fails silently and permanently once wired into a
// repo's build.
const EXIT_UNABLE = 2;

/** A fixture is a deliberate specimen of the smell, so the gate never counts one; the
 * report still does. */
function underFixtures(path) {
  return path.split(/[\\/]/).includes("fixtures");
}

/** `[findings, suppressed]`: the `GATE_SMELLS` findings that fail a build, and how many the
 * fixtures exemption dropped, per label. The count is reported because `underFixtures` matches
 * at any depth: a repo could otherwise park hollow tests under one and never see it. */
function gate(root) {
  const gated = scanPath(root).filter(([, , smell]) => GATE_SMELLS.has(smell));
  const findings = gated.filter(([path]) => !underFixtures(path));
  const suppressed = {};
  for (const [path, , smell] of gated) {
    if (underFixtures(path)) suppressed[GATE_SMELLS.get(smell)] = (suppressed[GATE_SMELLS.get(smell)] ?? 0) + 1;
  }
  return [findings, suppressed];
}

function main(argv) {
  const arg = argv[2];
  const gateMode = arg === "--gate";
  const root = (gateMode ? argv[3] : arg) || ".";
  if (!existsSync(root)) {
    process.stderr.write(`test-audit: no such path: ${root} -- nothing was scanned.\n`);
    return EXIT_UNABLE;
  }
  // Only the root is checked: `collect` still swallows an unreadable directory
  // deeper in the tree.
  try {
    // A directory needs X_OK as well: R_OK alone lists it, but opening the
    // files inside it still fails, so the walk yields nothing.
    const needed = statSync(root).isDirectory() ? constants.R_OK | constants.X_OK : constants.R_OK;
    accessSync(root, needed);
  } catch {
    process.stderr.write(`test-audit: cannot read ${root} -- nothing was scanned.\n`);
    return EXIT_UNABLE;
  }
  if (gateMode) {
    const [findings, suppressed] = gate(root);
    for (const [path, line, smell] of findings) process.stdout.write(`${path}:${line}: ${smell}\n`);
    for (const [label, count] of Object.entries(suppressed)) {
      process.stderr.write(`test-audit: ${count} ${label} finding(s) suppressed under fixtures/.\n`);
    }
    if (findings.length > 0) {
      process.stderr.write(
        `test-audit: ${findings.length} test(s) that cannot fail -- a test that cannot fail proves nothing.\n`,
      );
      return 1;
    }
    return 0;
  }
  const findings = scanPath(root);
  for (const [path, line, smell] of findings) process.stdout.write(`${path}:${line}: ${smell}\n`);
  if (findings.length === 0) process.stderr.write("no mechanical smells found\n");
  return 0;
}

if (process.argv[1] && realpathSync(process.argv[1]) === fileURLToPath(import.meta.url)) {
  process.exit(main(process.argv));
}

export { EXIT_UNABLE, gate, main, scanPath };
