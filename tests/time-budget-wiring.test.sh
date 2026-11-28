#!/usr/bin/env bash
# The time budget is judged by a real run of tests/all.sh (#2071): a bare full
# run over the budget fails on the check's own message, one under it passes, a
# run at another job count is not judged, a checkout without the checker says
# it was not judged, and a narrowed run is never judged.
#
# Each case builds a throwaway repo holding the working tree's tests/all.sh,
# tests/check-time-budget.py, a budget file of the case's choosing and one
# trivial suite. Assertions read phrases only the check prints ("OVER BUDGET",
# "NOT JUDGED", "within budget"); the fixture suite prints none of them
# (defect class 3, docs/agents/defect-classes.md).
set -uo pipefail
cd "$(git rev-parse --show-toplevel)"
root=$PWD

fail() { echo "FAIL: $*"; exit 1; }
. "$root/tests/fixture-identity.sh"

# <budget_seconds> <tests_jobs> <all.sh args...> -> sets $out, returns the
# gate's status. With no_checker=1 set, the scratch repo lacks the checker.
run_case() {
  local budget=$1 bjobs=$2 base scratch rc=99 checker=$root/tests/check-time-budget.py
  shift 2
  [ "${no_checker:-}" = 1 ] && checker=
  base=$(mktemp -d) || fail "mktemp"
  scratch=$base/repo
  mkdir "$scratch" || fail "mkdir"
  if mkdir -p "$scratch/tests" \
    && cp "$root/tests/all.sh" ${checker:+"$checker"} "$scratch/tests/" \
    && cp "$root/tests/fixtures/time-budget/pass.sh" "$scratch/tests/fixture.test.sh" \
    && printf '{"measured_seconds": 1, "measured_date": "2026-11-28", "box": "fixture", "tests_jobs": %s, "budget_seconds": %s}\n' "$bjobs" "$budget" >"$scratch/tests/time-budget.json" \
    && git -C "$scratch" init -q \
    && git -C "$scratch" add -A \
    && fixture_identity "$scratch" "$base" \
    && git -C "$scratch" commit -qm base; then
    out=$(cd "$scratch" && TESTS_RUN_DIR=off TESTS_JOBS=2 bash tests/all.sh "$@" 2>&1)
    rc=$?
  fi
  rm -rf "$base"
  [ "$rc" != 99 ] || fail "could not build the scratch repo"
  return $rc
}

# Over budget: red, on the check's message.
run_case 0.001 2; rc=$?
[ "$rc" = 1 ] || fail "over budget: exit $rc, not 1"$'\n'"$out"
printf '%s\n' "$out" | grep -q 'OVER BUDGET' || fail "over budget: the check's message is missing"$'\n'"$out"

# Under budget: green, and it says it was judged.
run_case 100000 2; rc=$?
[ "$rc" = 0 ] || fail "under budget: exit $rc, not 0"$'\n'"$out"
printf '%s\n' "$out" | grep -q 'within budget' || fail "under budget: no 'within budget' line"$'\n'"$out"

# Another job count: not judged, verdict unchanged, and it says so.
run_case 0.001 32; rc=$?
[ "$rc" = 0 ] || fail "other job count: exit $rc, not 0"$'\n'"$out"
printf '%s\n' "$out" | grep -q 'NOT JUDGED' || fail "other job count: no NOT JUDGED line"$'\n'"$out"

# No checker in the checkout: not judged, verdict unchanged, and it says why.
no_checker=1 run_case 0.001 2; rc=$?
[ "$rc" = 0 ] || fail "no checker: exit $rc, not 0"$'\n'"$out"
printf '%s\n' "$out" | grep -q 'time budget: NOT JUDGED: this checkout has no tests/check-time-budget.py' \
  || fail "no checker: no NOT JUDGED line naming the missing checker"$'\n'"$out"

# A narrowed run is never judged, even over budget at the matching count.
run_case 0.001 2 --changed HEAD; rc=$?
[ "$rc" = 0 ] || fail "narrowed: exit $rc, not 0"$'\n'"$out"
printf '%s\n' "$out" | grep -qE 'OVER BUDGET|NOT JUDGED|within budget' && fail "narrowed: the run was judged"$'\n'"$out"

echo "ok"
