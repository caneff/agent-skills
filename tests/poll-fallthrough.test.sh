#!/usr/bin/env bash
# all.sh: repo-wide (reads every tracked *.test.sh)
# The poll-fallthrough gate (#3029): a polling loop in a suite, or the regex
# guard around it, must fail by name when its wait runs out. The rule:
# tests/check-poll-fallthrough.py.
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
cd "$(git rev-parse --show-toplevel)"
exec python3 "$here/check-poll-fallthrough.py"
