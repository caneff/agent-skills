#!/usr/bin/env bash
# Runs one `*.test.mjs` suite under `node --test` (#2870), after the pinned
# node_modules (jsdom among them) are in place: the primary checkout's, linked.
#   usage: tests/lane-node.sh <file.test.mjs>
set -euo pipefail
file=${1:?usage: lane-node.sh <file.test.mjs>}
root=$(cd "$(dirname "$0")/.." && pwd)
python3 "$root/common/scratch_run.py" install "$root" 900
cd "$root"
exec node --test "$file"
