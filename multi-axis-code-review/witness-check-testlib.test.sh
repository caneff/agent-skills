#!/usr/bin/env bash
# Guards witness-check-testlib.sh's verdict: a suite that sources it exits non-zero when a check
# failed, and when it ends without calling `finish`.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
fail=0
verdict() { # <why> <wanted exit> <output needle> <suite body after sourcing the testlib>
  local rc=0 out
  out="$(bash -c "set -euo pipefail; . '$here/witness-check-testlib.sh'; $4" 2>&1)" || rc=$?
  { [ "$rc" -eq "$2" ] && grep -qF -- "$3" <<<"$out"; } ||
    { echo "FAIL: $1 (exit $rc, wanted $2 and '$3'): $out" >&2; fail=1; }
}
verdict 'a suite whose checks pass did not exit 0' 0 'PASS stub' 'check ok true; finish stub'
verdict 'a failed check did not fail the suite' 1 'FAIL: broken' 'check broken false; finish stub'
verdict 'a suite that never called finish read as a pass' 1 'ended without finish' 'check broken false'
if [ "$fail" -eq 0 ]; then
  echo "PASS multi-axis-code-review/witness-check-testlib.test.sh"
else
  exit 1
fi
