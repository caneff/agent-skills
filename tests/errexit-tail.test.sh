#!/usr/bin/env bash
# all.sh: repo-wide (reads every tracked shell file)
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
cd "$(git rev-parse --show-toplevel)"
exec python3 "$here/check-errexit-tail.py"
