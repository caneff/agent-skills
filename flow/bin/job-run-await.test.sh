#!/usr/bin/env bash
# Contract test for job-run --await-memory: the memory wait and the load wait.
# Split from job-run-admit.test.sh (#3198); imports nothing from it, only the
# names job-run-testlib.sh gives every suite: $job_run, $tmp, $jobs_dir, ok, no,
# mem, admit, refuse, $fails.
# Run: bash flow/bin/job-run-await.test.sh
set -uo pipefail
# shellcheck source=flow/bin/job-run-testlib.sh
source "$(dirname "${BASH_SOURCE[0]}")/job-run-testlib.sh" || exit 1
unset JOB_RUN_LOAD_LIMIT # a caller's value is not these cases' input

# --await-memory <seconds>: a run admission would refuse waits and rechecks
# instead, every JOB_RUN_AWAIT_INTERVAL seconds (15 unless a suite shortens it).
export JOB_RUN_AWAIT_INTERVAL=1

mem 300
admit --name waiter --await-memory 30 --memory 400M -- echo ran >"$tmp/waiter.out" 2>&1 &
wpid=$!
sleep 1.5
if kill -0 "$wpid" 2>/dev/null && [ ! -s "$tmp/waiter.out" ]; then
  ok "--await-memory does not refuse at once when memory is short"
else
  no "--await-memory does not refuse at once when memory is short" "$(cat "$tmp/waiter.out")"
fi
# A waiting run holds no claim: a launch fits where the waiter's cap would not.
out=$(admit --name beside-waiter --memory 200M -- echo ran); rc=$?
[ "$rc" = 0 ] && [ "$out" = ran ] \
  && ok "a waiting run is not counted in another run's admission" \
  || no "a waiting run is not counted in another run's admission" "rc=$rc out=$out"
mem 1000
t0=$SECONDS
wait "$wpid"; rc=$?
[ "$rc" = 0 ] && [ $((SECONDS - t0)) -le 4 ] && [ "$(cat "$tmp/waiter.out")" = ran ] && grep -q '^rc=0$' "$jobs_dir/waiter/exit" \
  && ok "a waiting run starts within one recheck once memory is enough" \
  || no "a waiting run starts within one recheck once memory is enough" "rc=$rc out=$(cat "$tmp/waiter.out")"
[ "$(grep -c 'memory wait' "$jobs_dir/waiter/progress")" = 2 ] \
  && grep -q 'memory wait started' "$jobs_dir/waiter/progress" \
  && grep -q 'memory wait ended: admitted' "$jobs_dir/waiter/progress" \
  && ok "the progress file holds the wait's start line and its admitted line" \
  || no "the progress file holds the wait's start line and its admitted line" "$(cat "$jobs_dir/waiter/progress")"
[ ! -e "$jobs_dir/waiter/waiting" ] \
  && ok "an admitted run no longer reads as waiting" || no "an admitted run no longer reads as waiting"

mem 300
start=$SECONDS
out=$(admit --name gives-up --await-memory 1 --memory 400M -- echo ran); rc=$?
refused=$(admit --name gives-up-now --memory 400M -- echo ran)
[ "$rc" = 1 ] && [ "$out" = "${refused/gives-up-now/gives-up}" ] && [ $((SECONDS - start)) -ge 1 ] \
  && ok "a wait that runs out refuses with today's message and exit status" \
  || no "a wait that runs out refuses with today's message and exit status" "rc=$rc out=$out refused=$refused"
grep -q 'memory wait ended: timed out' "$jobs_dir/gives-up/progress" && grep -q '^rc=1$' "$jobs_dir/gives-up/exit" && grep -q '^cause=refused$' "$jobs_dir/gives-up/exit" \
  && [ ! -e "$jobs_dir/gives-up/waiting" ] \
  && ok "a timed-out wait is recorded as ended, not left reading as waiting or killed" \
  || no "a timed-out wait is recorded as ended, not left reading as waiting or killed" "$(cat "$jobs_dir/gives-up/progress" "$jobs_dir/gives-up/exit" 2>&1)"

for bad in 7201 abc 0 -5 1.5 ""; do
  out=$("$job_run" --name badwait --await-memory "$bad" -- echo ran 2>&1); rc=$?
  [ "$rc" = 1 ] && [[ "$out" == *"--await-memory"* && "$out" != *"unknown flag"* ]] && [ ! -d "$jobs_dir/badwait" ] \
    && ok "--await-memory '$bad' is a usage error" || no "--await-memory '$bad' is a usage error" "rc=$rc out=$out"
done
refuse "--await-memory needs a value" --await-memory
refuse "--await-memory applies to a launch only" --await-memory 5 --status x
refuse "--await-memory applies to a launch only" --await-memory 5 --check -- true
refuse "cannot be combined with --serve" --await-memory 5 --serve 8123 --name srv -- true
out=$("$job_run" --name okwait --await-memory 7200 -- echo ran 2>&1)
[ "$out" = ran ] && ok "--await-memory 7200 is accepted, and a run that fits starts at once" || no "--await-memory 7200 is accepted, and a run that fits starts at once" "$out"

# #3193: under --await-memory a launch also waits while the 1-minute load is at
# or above the limit; without the flag the load is not looked at.
mem 1000
busy() { printf '%s 5.00 5.00 1/100 1\n' "$1" > "$tmp/loadavg"; }
busy 30.50
export JOB_RUN_LOAD_LIMIT=24
out=$(admit --name load-noflag --memory 100M -- echo ran); rc=$?
[ "$rc" = 0 ] && [ "$out" = ran ] \
  && ok "a busy box does not hold a launch that passes no --await-memory" \
  || no "a busy box does not hold a launch that passes no --await-memory" "rc=$rc out=$out"
out=$(admit --name load-giveup --await-memory 1 --memory 100M -- echo ran); rc=$?
[ "$rc" = 1 ] && [[ "$out" == *"box too busy"* ]] && grep -q '^cause=refused$' "$jobs_dir/load-giveup/exit" \
  && ok "--await-memory refuses with the load message once the seconds run out on a busy box" \
  || no "--await-memory refuses with the load message once the seconds run out on a busy box" "rc=$rc out=$out"
admit --name load-waiter --await-memory 30 --memory 100M -- echo ran >"$tmp/lw.out" 2>&1 &
lpid=$!
sleep 1.5
if kill -0 "$lpid" 2>/dev/null && [ ! -s "$tmp/lw.out" ]; then ok "a launch waits while the load is at the limit"
else no "a launch waits while the load is at the limit" "$(cat "$tmp/lw.out")"; fi
busy 3.00
wait "$lpid"; rc=$?
[ "$rc" = 0 ] && [ "$(cat "$tmp/lw.out")" = ran ] \
  && ok "the waiting launch starts once the load drops" \
  || no "the waiting launch starts once the load drops" "rc=$rc out=$(cat "$tmp/lw.out")"
busy 23.99
out=$(admit --name load-below --await-memory 1 --memory 100M -- echo ran); rc=$?
[ "$rc" = 0 ] && [ "$out" = ran ] && ok "a load just under the limit is admitted" || no "a load just under the limit is admitted" "rc=$rc out=$out"
unset JOB_RUN_LOAD_LIMIT
want=$(( $(nproc) * 3 / 4 )); [ "$want" -ge 1 ] || want=1
busy "$want"
out=$(admit --name load-default --await-memory 1 --memory 100M -- echo ran); rc=$?
[ "$rc" = 1 ] && [[ "$out" == *"below $want"* ]] \
  && ok "the default limit is 3/4 of nproc" || no "the default limit is 3/4 of nproc" "rc=$rc out=$out"
for bad in "" "garbled"; do
  printf '%s\n' "$bad" > "$tmp/loadavg"
  out=$(admit --name load-garbled --await-memory 1 --memory 100M -- echo ran); rc=$?
  [ "$rc" = 1 ] && [[ "$out" == *"cannot read the load average"* ]] \
    && ok "a load average of '$bad' stops the launch" || no "a load average of '$bad' stops the launch" "rc=$rc out=$out"
done
rm -f "$tmp/loadavg"
out=$(admit --name load-unreadable --await-memory 1 --memory 100M -- echo ran); rc=$?
[ "$rc" = 1 ] && [[ "$out" == *"cannot read the load average"* ]] \
  && ok "an unreadable load average stops the launch" || no "an unreadable load average stops the launch" "rc=$rc out=$out"

# JOB_RUN_LOAD_LIMIT=0 turns the load wait off; any other non-number is refused.
busy 99
out=$(JOB_RUN_LOAD_LIMIT=0 admit --name load-off --await-memory 1 --memory 100M -- echo ran); rc=$?
[ "$rc" = 0 ] && [ "$out" = ran ] && ok "JOB_RUN_LOAD_LIMIT=0 turns the load wait off" || no "JOB_RUN_LOAD_LIMIT=0 turns the load wait off" "rc=$rc out=$out"
for bad in 24.5 -1 2O; do
  out=$(JOB_RUN_LOAD_LIMIT=$bad admit --name load-badlimit --await-memory 1 --memory 100M -- echo ran); rc=$?
  [ "$rc" = 1 ] && [[ "$out" == *"JOB_RUN_LOAD_LIMIT must be a whole number"* ]] \
    && ok "JOB_RUN_LOAD_LIMIT='$bad' is refused" || no "JOB_RUN_LOAD_LIMIT='$bad' is refused" "rc=$rc out=$out"
done
# --status shows the load a waiting run is held by.
admit --name load-status --await-memory 30 --memory 100M -- echo ran >"$tmp/ls.out" 2>&1 &
spid=$!
sleep 1.5
line=$("$job_run" --status load-status)
[[ "$line" == waiting*"load=99 load_limit="* ]] && ok "--status shows the load and its limit for a waiting run" || no "--status shows the load and its limit for a waiting run" "$line"
busy 1
wait "$spid"

[ "$fails" = 0 ] && echo "ALL PASS"
exit "$fails"
