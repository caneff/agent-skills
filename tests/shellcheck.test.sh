#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
cd "$(git rev-parse --show-toplevel)"
exec python3 "$here/check-shellcheck.py" ${TESTS_CHANGED_BASE:+--changed "$TESTS_CHANGED_BASE"}
