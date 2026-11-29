#!/usr/bin/env bash
# The lint and format gate (#2067, #2070): `ruff check` and `ruff format
# --check` over the tracked Python, under ruff.toml, from the pinned ruff. A
# narrowed run lints only the changed files: tests/all.sh exports its
# `--changed` base as TESTS_CHANGED_BASE. The rules for what is linted and
# when it widens: tests/check-ruff.py.
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
cd "$(git rev-parse --show-toplevel)"
exec python3 "$here/check-ruff.py" ${TESTS_CHANGED_BASE:+--changed "$TESTS_CHANGED_BASE"}
