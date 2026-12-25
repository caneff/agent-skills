#!/usr/bin/env bash
# The time budget is judged by a real run of tests/all.sh in a throwaway repo.
# Every case pins the load through TESTS_LOADAVG, so the box this test runs on
# cannot decide its verdict. Assertions read phrases only the check prints
# ("OVER BUDGET", "NOT JUDGED", "within budget"); the fixture suite prints none
# of them (defect class 3, docs/agents/defect-classes.md).
set -uo pipefail
cd "$(git rev-parse --show-toplevel)"
root=$PWD

fail() { echo "FAIL: $*"; exit 1; }
. "$root/tests/fixture-identity.sh"

# <budget_seconds> <tests_jobs> <all.sh args...> -> sets $out, returns the
# gate's status. With no_checker=1 set, the scratch repo lacks the checker.
# $loadavg is the /proc/loadavg line the run reads (default a quiet box).
run_case() {
  local budget=$1 bjobs=$2 base scratch rc=99 checker=$root/tests/check-time-budget.py
  shift 2
  [ "${no_checker:-}" = 1 ] && checker=
  base=$(mktemp -d) || fail "mktemp"
  scratch=$base/repo
  mkdir "$scratch" || fail "mkdir"
  if mkdir -p "$scratch/tests" \
    && . "$root/tests/seam-env-files.sh" && copy_seam_env_files "$root" "$scratch" \
    && cp "$root/tests/all.sh" ${checker:+"$checker"} "$scratch/tests/" \
    && cp "$root/tests/fixtures/time-budget/pass.sh" "$scratch/tests/fixture.test.sh" \
    && printf '{"measured_seconds": 1, "measured_date": "2026-11-28", "box": "fixture", "tests_jobs": %s, "budget_seconds": %s, "load_threshold": 8}\n' "$bjobs" "$budget" >"$scratch/tests/time-budget.json" \
    && printf '%s\n' "${loadavg-0.50 0.40 0.30 1/200 999}" >"$base/loadavg" \
    && git -C "$scratch" init -q \
    && git -C "$scratch" add -A \
    && fixture_identity "$scratch" "$base" \
    && git -C "$scratch" commit -qm base; then
    out=$(cd "$scratch" && TESTS_LOADAVG=$base/loadavg TESTS_RUN_DIR=off TESTS_JOBS=2 bash tests/all.sh "$@" 2>&1)
    rc=$?
  fi
  rm -rf "$base"
  [ "$rc" != 99 ] || fail "could not build the scratch repo"
  return $rc
}

run_case 0.001 2; rc=$?
[ "$rc" = 1 ] || fail "over budget: exit $rc, not 1"$'\n'"$out"
printf '%s\n' "$out" | grep -q 'OVER BUDGET' || fail "over budget: the check's message is missing"$'\n'"$out"

run_case 100000 2; rc=$?
[ "$rc" = 0 ] || fail "under budget: exit $rc, not 0"$'\n'"$out"
printf '%s\n' "$out" | grep -q 'within budget' || fail "under budget: no 'within budget' line"$'\n'"$out"

run_case 0.001 32; rc=$?
[ "$rc" = 0 ] || fail "other job count: exit $rc, not 0"$'\n'"$out"
printf '%s\n' "$out" | grep -q 'NOT JUDGED' || fail "other job count: no NOT JUDGED line"$'\n'"$out"

loadavg="16.40 12.00 9.00 3/900 999" run_case 0.001 2; rc=$?
[ "$rc" = 0 ] || fail "loaded box: exit $rc, not 0"$'\n'"$out"
printf '%s\n' "$out" | grep -q 'time budget: NOT JUDGED: load 16.4 at start' \
  || fail "loaded box: no NOT JUDGED line naming the load"$'\n'"$out"

loadavg="" run_case 100000 2; rc=$?
[ "$rc" = 1 ] || fail "unreadable load: exit $rc, not 1"$'\n'"$out"
printf '%s\n' "$out" | grep -q 'UNREADABLE: --load-start' \
  || fail "unreadable load: the check's message is missing"$'\n'"$out"

no_checker=1 run_case 0.001 2; rc=$?
[ "$rc" = 0 ] || fail "no checker: exit $rc, not 0"$'\n'"$out"
printf '%s\n' "$out" | grep -q 'time budget: NOT JUDGED: this checkout has no tests/check-time-budget.py' \
  || fail "no checker: no NOT JUDGED line naming the missing checker"$'\n'"$out"

run_case 0.001 2 --changed HEAD; rc=$?
[ "$rc" = 0 ] || fail "narrowed: exit $rc, not 0"$'\n'"$out"
printf '%s\n' "$out" | grep -qE 'OVER BUDGET|NOT JUDGED|within budget' && fail "narrowed: the run was judged"$'\n'"$out"

echo "ok"
