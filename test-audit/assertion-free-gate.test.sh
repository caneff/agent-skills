#!/usr/bin/env bash
# all.sh: repo-wide (scans every tracked file, so no directory edge can pin it)
set -euo pipefail
cd "$(cd "$(dirname "$0")" && pwd)"
root=$(git rev-parse --show-toplevel)

python3 audit.py --gate "$root"

# audit.mjs needs @babel/parser, installed by scratch_run.py from the tracked lockfile.
python3 ../common/scratch_run.py install .. 900
node audit.mjs --gate "$root"
