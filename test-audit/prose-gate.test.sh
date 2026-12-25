#!/usr/bin/env bash
# all.sh: repo-wide (scans every tracked test file, so no directory edge can pin it)
set -euo pipefail
cd "$(cd "$(dirname "$0")" && pwd)"
root=$(git rev-parse --show-toplevel)

python3 audit.py --prose-gate "$root"
