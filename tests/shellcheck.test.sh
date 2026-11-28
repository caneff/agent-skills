#!/usr/bin/env bash
# The shell gate (#2068): `shellcheck -S error` over the tracked shell files,
# from the pinned shellcheck-py. A narrowed run checks only the changed files:
# tests/all.sh exports its `--changed` base as TESTS_CHANGED_BASE. The rules
# for what is checked and when it widens: tests/check-shellcheck.py.
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
cd "$(git rev-parse --show-toplevel)"
exec python3 "$here/check-shellcheck.py" ${TESTS_CHANGED_BASE:+--changed "$TESTS_CHANGED_BASE"}
