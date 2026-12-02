#!/usr/bin/env bash
# Installs the JavaScript tools the audits run (the devDependencies of the
# skills repo root's package.json) into its node_modules from the tracked
# package-lock.json, once. Called by the audit suites that run those tools,
# which tests/all.sh runs at the same time: `npm ci` deletes node_modules
# first, so two unlocked callers could each pull the tree out from under the
# other (#2011 review, C6). Same protocol as test-audit/bootstrap.sh (#1845):
# "installed" is npm's own finished marker plus each package, and a lock makes
# every other caller wait.
set -euo pipefail
cd "$(cd "$(dirname "$0")/../.." && pwd)"
installed() {
  [ -f node_modules/.package-lock.json ] || return 1
  local package packages
  # A list that cannot be read, or is empty, says nothing is installed.
  packages=$(node -p 'Object.keys(require("./package.json").devDependencies).join(" ")') || return 1
  [ -n "$packages" ] || return 1
  for package in $packages; do
    [ -f "node_modules/$package/package.json" ] || return 1
  done
}
installed && exit 0
(
  flock 9
  installed || npm ci --silent --ignore-scripts
) 9<.   # the lock is on the directory itself: no lock file to leave untracked
installed || { echo "node-bootstrap.sh: npm ci finished but node_modules lacks .package-lock.json or a devDependency of package.json" >&2; exit 2; }
