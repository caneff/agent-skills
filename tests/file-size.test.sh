#!/usr/bin/env bash
# all.sh: repo-wide (it sizes every tracked code and Markdown file)
# The file-size cap (#2430). A narrowed run judges growth against its base:
# tests/all.sh exports it as TESTS_CHANGED_BASE. The rules:
# tests/check-file-size.py.
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
cd "$(git rev-parse --show-toplevel)"
exec python3 "$here/check-file-size.py" ${TESTS_CHANGED_BASE:+--changed "$TESTS_CHANGED_BASE"}
