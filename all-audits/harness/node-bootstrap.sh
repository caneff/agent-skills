#!/usr/bin/env bash
# Installs the JavaScript tools the audits run (knip, typescript) into the
# skills repo root's node_modules from the tracked package-lock.json, once.
# Called by dead-code's and type-tightness's suites, which tests/all.sh runs at
# the same time: `npm ci` deletes node_modules first, so two unlocked callers
# could each pull the tree out from under the other (#2011 review, C6). Same
# protocol as test-audit/bootstrap.sh (#1845): "installed" is npm's own
# finished marker plus each package, and a lock makes every other caller wait.
set -euo pipefail
cd "$(cd "$(dirname "$0")/../.." && pwd)"
installed() {
  [ -f node_modules/.package-lock.json ] &&
    [ -f node_modules/knip/package.json ] &&
    [ -f node_modules/typescript/package.json ]
}
installed && exit 0
(
  flock 9
  installed || npm ci --silent --ignore-scripts
) 9<.   # the lock is on the directory itself: no lock file to leave untracked
installed || { echo "node-bootstrap.sh: npm ci finished but node_modules lacks .package-lock.json, knip or typescript" >&2; exit 2; }
