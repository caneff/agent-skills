#!/usr/bin/env bash
# tests/all.sh once judged every suite by exit status alone, so a suite that
# printed real failures and exited 0 was counted PASS. Why these signature
# words: the block above `failure_signature` in tests/all.sh.
#
# Every word is witnessed in both directions: one direction alone passes for a
# reason other than the one it claims (defect class 3).
#
# The fixtures are named `*.sh`, never `*.test.sh`: this repo's own gate
# discovers suites by glob, and a fixture that means to fail would be run for real.
set -uo pipefail
cd "$(git rev-parse --show-toplevel)"
root=$PWD

fail() { echo "FAIL: $*"; exit 1; }

. "$root/tests/gate-fixture.sh"
run_gate() { run_gate_fixture output-scan "$1"; }

# Direction 1: a column-0 signature word with exit 0 must fail the gate.
#
# The third column is whether the report must carry the logging remedy, checked
# in both directions: an unconditional remedy would pass a one-way check and
# points away from a real failure. `remedy_marker` is a phrase no fixture prints.
remedy_marker='looks like a logging record'

while IFS='|' read -r fixture signature remedy; do
  out=$(run_gate "$fixture"); rc=$?
  [ "$rc" = 99 ] && fail "could not build the scratch repo for $fixture"
  if [ "$rc" = 0 ]; then
    fail "gate passed a suite that printed a failure line and exited 0 ($fixture)"$'\n'"$out"
  fi
  printf '%s\n' "$out" | grep -q 'tests/fixture.test.sh' \
    || fail "gate failed but never named the offending suite ($fixture)"$'\n'"$out"
  printf '%s\n' "$out" | grep -q "$signature" \
    || fail "gate failed but never showed the line that matched ($fixture)"$'\n'"$out"
  if [ "$remedy" = yes ]; then
    printf '%s\n' "$out" | grep -q "$remedy_marker" \
      || fail "gate failed on a logging-shaped line without naming the way out ($fixture)"$'\n'"$out"
  else
    printf '%s\n' "$out" | grep -q "$remedy_marker" \
      && fail "gate offered the logging remedy on a line that is not a logging record ($fixture)"$'\n'"$out"
  fi
done <<'CASES'
silent-failure|FAIL: config/app.yaml declares a port|no
silent-traceback|Traceback (most recent call last):|no
silent-error|ERROR:root:manifest checksum did not match|yes
CASES

# Direction 2: the same three words mid-line must leave a passing suite passing.
out=$(run_gate expected-red-narration); rc=$?
[ "$rc" = 99 ] && fail "could not build the scratch repo for expected-red-narration"
if [ "$rc" != 0 ]; then
  fail "gate rejected a passing suite for narrating an expected-red check"$'\n'"$out"
fi
printf '%s\n' "$out" | grep -qE '^PASS tests/fixture.test.sh \(' \
  || fail "gate exited 0 but did not report the narrating suite as PASS"$'\n'"$out"

echo "ALL PASS"
