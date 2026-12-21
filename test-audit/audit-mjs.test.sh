#!/usr/bin/env bash
# Runs the JS port's node:test suites, audit.test.mjs and
# audit-gate.test.mjs. audit.mjs needs @babel/parser, so install from the
# tracked lockfile the first time.
set -euo pipefail
cd "$(cd "$(dirname "$0")" && pwd)"
python3 ../common/scratch_run.py install . 900
exec node --test audit.test.mjs audit-gate.test.mjs
