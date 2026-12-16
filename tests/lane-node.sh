#!/usr/bin/env bash
# Runs one `*.test.mjs` suite under `node --test` (#2870), after the pinned
# node_modules (jsdom among them) are installed once from package-lock.json.
#   usage: tests/lane-node.sh <file.test.mjs>
set -euo pipefail
file=${1:?usage: lane-node.sh <file.test.mjs>}
root=$(cd "$(dirname "$0")/.." && pwd)
bash "$root/all-audits/harness/node-bootstrap.sh"
cd "$root"
exec node --test "$file"
