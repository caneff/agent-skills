#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
fail() { echo "FAIL: $*" >&2; exit 1; }

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

mkdir -p "$tmp/vendor" "$tmp/node_modules/pkg" "$tmp/src"
echo "x = 1" >"$tmp/vendor/lib.py"
echo "x = 1" >"$tmp/node_modules/pkg/lib.py"
echo "x = 1" >"$tmp/src/keep.py"

out="$(python3 -c "
import sys
sys.path.insert(0, '$HERE')
import auditlib
print('\n'.join(auditlib.walk_source('$tmp')))
")"

[ "$out" = "src/keep.py" ] || fail "expected only src/keep.py, got: $out"

mkdir -p "$tmp/pkg/fixtures"
echo "x = 1" >"$tmp/pkg/widget.py"
echo "x = 1" >"$tmp/pkg/test_widget.py"
echo "x = 1" >"$tmp/pkg/__init__.py"
echo "x = 1" >"$tmp/pkg/fixtures/sample.py"

out2="$(python3 -c "
import sys
sys.path.insert(0, '$HERE')
import auditlib
print('\n'.join(auditlib.walk_source('$tmp/pkg', skip=auditlib.is_test_or_fixture)))
")"

[ "$out2" = "widget.py" ] || fail "expected only widget.py with skip=is_test_or_fixture, got: $out2"

echo "ok"
