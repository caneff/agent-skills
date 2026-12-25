#!/usr/bin/env bash
set -euo pipefail
file=${1:?usage: lane-node.sh <file.test.mjs>}
root=$(cd "$(dirname "$0")/.." && pwd)
python3 "$root/common/scratch_run.py" install "$root" 900
cd "$root"
exec node --test "$file"
