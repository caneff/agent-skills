#!/usr/bin/env bash
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
fail=0
css=$(cat "$here/code.css")
for pat in '\.vt-code-head,' '\.vt-code pre,' '\.vt-code pre code,'; do
  grep -qE "$pat" <<<"$css" || { echo "FAIL: no shared selector $pat"; fail=1; }
done
for sel in '.vt-io-head' '.vt-io pre' '.vt-io pre code'; do
  c=$(grep -cE "^${sel//./\\.}(,| \\{)" <<<"$css")
  [[ $c == 1 ]] || { echo "FAIL: $sel is a selector line $c times, want 1 (shared)"; fail=1; }
done
[[ $fail == 0 ]] && echo "ALL PASS"
exit $fail
