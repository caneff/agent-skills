#!/usr/bin/env bash
# Contract test for `job-run --memory-status`: admission's own measure, printed.
# Run: bash flow/bin/job-run-memory-status.test.sh
set -uo pipefail
# shellcheck source=flow/bin/job-run-testlib.sh
source "$(dirname "${BASH_SOURCE[0]}")/job-run-testlib.sh" || exit 1

status_at() { # status_at <free M> ; a 4096M box with that much free
  printf 'MemTotal: %s kB\nMemAvailable: %s kB\n' $((4096 * 1024)) $(($1 * 1024)) > "$tmp/meminfo"
  JOB_RUN_MEMINFO="$tmp/meminfo" "$job_run" --memory-status 2>&1
}

# With no live run, used is the total less free memory.
out=$(status_at 1536); rc=$?
[ "$rc" = 0 ] && [ "$out" = "used=2560M total=4096M claimable=1536M" ] \
  && ok "--memory-status prints used, total and claimable" \
  || no "--memory-status prints used, total and claimable" "rc=$rc out=$out"

# A live --await-memory run's 600M, less the little it holds, is not claimable;
# what it reserves past free memory reads 0, never less.
"$job_run" --name holder --await-memory 30 --memory 600M -- sh -c 'echo started; sleep 30' >/dev/null 2>&1 &
hpid=$!
await_started holder
out=$(status_at 1000)
claim=$(sed -nE 's/^used=[0-9]+M total=4096M claimable=([0-9]+)M$/\1/p' <<< "$out")
[ "${claim:-0}" -ge 400 ] && [ "$claim" -le 500 ] \
  && ok "--memory-status takes a live run's reservation off what is claimable" \
  || no "--memory-status takes a live run's reservation off what is claimable" "$out"
out=$(status_at 300)
[ "$out" = "used=4096M total=4096M claimable=0M" ] \
  && ok "--memory-status never goes below 0 claimable" \
  || no "--memory-status never goes below 0 claimable" "$out"
kill -TERM "$hpid" 2>/dev/null; wait "$hpid" 2>/dev/null

: > "$tmp/meminfo"
JOB_RUN_MEMINFO="$tmp/meminfo" "$job_run" --memory-status >/dev/null 2>&1; rc=$?
[ "$rc" = 1 ] && ok "--memory-status exits 1 when memory is unreadable" || no "--memory-status exits 1 when memory is unreadable" "rc=$rc"
refuse "--memory-status takes nothing else" --memory-status --name x

# The mode flags are job-run's own: a caller's variable of the same name must
# not turn a launch or a check into a status read.
out=$(ms=1 mem_only=1 check_only=1 can_cap_only=1 "$job_run" --name plain --memory 100M -- echo ran 2>&1)
[ "$out" = ran ] && ok "an exported mode variable does not change a launch" || no "an exported mode variable does not change a launch" "$out"

[ "$fails" = 0 ] && echo "ALL PASS"
exit "$fails"
