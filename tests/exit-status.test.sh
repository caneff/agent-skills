#!/usr/bin/env bash
# A failing suite's report carries its exit status, so a silent failure can be
# diagnosed. Every assertion is on a phrase only the gate's note carries: the
# fixtures never print "status", "signal" or "no output" (defect class 3,
# docs/agents/defect-classes.md).
set -uo pipefail
cd "$(git rev-parse --show-toplevel)"
root=$PWD

fail() { echo "FAIL: $*"; exit 1; }

. "$root/tests/gate-fixture.sh"
run_gate() { run_gate_fixture exit-status "$1"; }

gate_red() {
  out=$(run_gate "$1"); local rc=$?
  [ "$rc" = 99 ] && fail "could not build the scratch repo for $1"
  [ "$rc" = 1 ] || fail "gate exited $rc, not 1, on $1"$'\n'"$out"
  printf '%s\n' "$out" | grep -q '^FAIL tests/fixture.test.sh' \
    || fail "gate never named the suite ($1)"$'\n'"$out"
}

gate_red silent-exit3
printf '%s\n' "$out" | grep -qE 'exited with status 3( |$|\()' \
  || fail "silent exit 3: the report never named the exit status"$'\n'"$out"
printf '%s\n' "$out" | grep -q 'printed no output' \
  || fail "silent exit 3: the report never said the output was empty"$'\n'"$out"
printf '%s\n' "$out" | grep -qi 'signal' \
  && fail "silent exit 3: the report named a signal for a plain exit"$'\n'"$out"

gate_red exit255
printf '%s\n' "$out" | grep -q 'exited with status 255' \
  || fail "exit 255: the report never named the exit status"$'\n'"$out"
printf '%s\n' "$out" | grep -qi 'signal' \
  && fail "exit 255: the report named a signal no signal bears"$'\n'"$out"

gate_red killed
printf '%s\n' "$out" | grep -q 'exited with status 137, which reads as' \
  || fail "killed: the report never named status 137"$'\n'"$out"
printf '%s\n' "$out" | grep -qE 'signal 9 \(KILL\)' \
  || fail "killed: the report never named the signal"$'\n'"$out"
printf '%s\n' "$out" | grep -q 'printed no output' \
  || fail "killed: the report never said the output was empty"$'\n'"$out"

gate_red loud-exit1
printf '%s\n' "$out" | grep -q 'exited with status 1' \
  || fail "loud exit 1: the report never named the exit status"$'\n'"$out"
printf '%s\n' "$out" | grep -q 'assertion: expected 1, got 2' \
  || fail "loud exit 1: the suite's own output went missing"$'\n'"$out"
printf '%s\n' "$out" | grep -q 'printed no output' \
  && fail "loud exit 1: the report called an output-ful suite output-less"$'\n'"$out"

echo "ALL PASS"
