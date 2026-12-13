#!/usr/bin/env bash
# all.sh: repo-wide (reads every tracked shell file)
# The errexit-tail gate (#2559): no `[ ... ] && cmd` as the last statement of a
# function or loop in a `set -e` script. The rule: tests/check-errexit-tail.py.
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
cd "$(git rev-parse --show-toplevel)"
exec python3 "$here/check-errexit-tail.py"
