#!/usr/bin/env bash
# Contract test for job-run: --status and --wait, signals, retention and
# groups.
# Run: bash flow/bin/job-run-status.test.sh
set -uo pipefail
# shellcheck source=flow/bin/job-run-testlib.sh
source "$(dirname "${BASH_SOURCE[0]}")/job-run-testlib.sh" || exit 1

# The finished and failed runs the cases below read.
"$job_run" --name clean -- true >/dev/null 2>&1
"$job_run" --name failed -- sh -c 'exit 7' >/dev/null 2>&1

# The exit record keeps the most memory the job's scope held (#2993): a known
# 200M allocation under a 2G cap, freed and gone before the record is written.
"$job_run" --name peaks --memory 2G -- python3 -c 'bytearray(200 * 1024 * 1024)' >/dev/null 2>&1
peak=$(sed -n 's/^peak=\([0-9]*\)M$/\1/p' "$jobs_dir/peaks/exit")
[ -n "$peak" ] && [ "$peak" -ge 200 ] && [ "$peak" -lt 2048 ] \
  && ok "a capped job's exit record carries its peak memory" \
  || no "a capped job's exit record carries its peak memory" "$(cat "$jobs_dir/peaks/exit" 2>&1)"
got=$("$job_run" --status peaks 2>&1)
[[ "$got" == "finished peaks rc=0 cause=exit ended="*" peak=${peak:-none}M" ]] \
  && ok "--status prints the same peak" || no "--status prints the same peak" "$got"

# The slice the peak is read from goes with its job. The peak shows the slice
# was made: systemd calls a unit it never loaded inactive too.
slice_is() { [ -n "$2" ] && [ "$(systemctl --user show -p ActiveState --value "$2")" = "$1" ]; }
s=$(cat "$jobs_dir/peaks/slice" 2>/dev/null)
[ -n "$peak" ] && slice_is inactive "$s" \
  && ok "a finished job's slice is stopped" || no "a finished job's slice is stopped" "slice=$s"

# A child that outlives the job keeps running: its slice is not stopped under
# it, and the next launch after it ends stops the slice.
"$job_run" --name leftover -- sh -c 'sleep 4 >/dev/null 2>&1 & echo $!' > "$tmp/leftover.pid" 2>/dev/null
s=$(cat "$jobs_dir/leftover/slice" 2>/dev/null)
kill -0 "$(cat "$tmp/leftover.pid")" 2>/dev/null \
  && ok "a child that outlives its job is not killed for the peak read" \
  || no "a child that outlives its job is not killed for the peak read"
kill "$(cat "$tmp/leftover.pid")" 2>/dev/null; sleep 0.5
"$job_run" --name sweeper -- true >/dev/null 2>&1
slice_is inactive "$s" \
  && ok "a later launch stops an emptied slice" || no "a later launch stops an emptied slice" "slice=$s"

# The sweep reaches only slices recorded under this HOME.
foreign="app-jobrun999999999_$$.slice"
systemctl --user start "$foreign"
"$job_run" --name sweeper -- true >/dev/null 2>&1
slice_is active "$foreign" \
  && ok "a slice this HOME never recorded is left alone" || no "a slice this HOME never recorded is left alone"
systemctl --user stop "$foreign"

# A wrapper that is still alive has not read its peak yet: held here between
# the job's end and the read, another launch leaves its slice.
"$job_run" --name held-read -- sh -c 'echo started; sleep 1' >/dev/null 2>&1 &
hpid=$!
await_started held-read
kill -STOP "$hpid"; sleep 2
"$job_run" --name sweeper -- true >/dev/null 2>&1
kill -CONT "$hpid"; wait "$hpid" 2>/dev/null
grep -q '^peak=' "$jobs_dir/held-read/exit" \
  && ok "a live wrapper's emptied slice is not swept" \
  || no "a live wrapper's emptied slice is not swept" "$(cat "$jobs_dir/held-read/exit" 2>&1)"

# A peak systemd will not give is said, never just left out.
mkdir -p "$tmp/nopeak"
printf '#!/bin/sh\ncase "$*" in *MemoryPeak*) exit 1 ;; esac\nexec %s "$@"\n' "$(type -P systemctl)" > "$tmp/nopeak/systemctl"
chmod +x "$tmp/nopeak/systemctl"
PATH="$tmp/nopeak:$PATH" "$job_run" --name unread -- true >/dev/null 2>&1
got=$("$job_run" --status unread 2>&1)
[[ "$got" != *peak=* && "$got" == *"could not read the job's peak memory"* ]] \
  && ok "an unreadable peak leaves a note" || no "an unreadable peak leaves a note" "$got"

# No scope, no peak: an uncapped run (accepted only while capping is out) and a
# refused memory wait.
mkdir -p "$tmp/nobus"
printf '#!/bin/sh\nexit 1\n' > "$tmp/nobus/systemd-run"; chmod +x "$tmp/nobus/systemd-run"
PATH="$tmp/nobus:$PATH" "$job_run" --name no-scope --memory 0 -- true >/dev/null 2>&1
printf 'MemAvailable:   %s kB\n' 1024 > "$tmp/meminfo-none"
JOB_RUN_MEMINFO="$tmp/meminfo-none" JOB_RUN_AWAIT_INTERVAL=1 "$job_run" --name no-room --await-memory 1 -- true >/dev/null 2>&1
for n in no-scope no-room; do
  got=$("$job_run" --status "$n" 2>&1)
  [ -e "$jobs_dir/$n/exit" ] && ! grep -q '^peak=' "$jobs_dir/$n/exit" && [[ "$got" == finished* && "$got" != *peak=* ]] \
    && ok "$n has no peak" || no "$n has no peak" "$got"
done

pid=$(start_bg termed)
kill -TERM "$pid" 2>/dev/null; wait "$pid" 2>/dev/null
if await "$jobs_dir/termed/exit" && grep -q '^cause=TERM$' "$jobs_dir/termed/exit"; then
  ok "a SIGTERMed run records that cause"
else
  no "a SIGTERMed run records that cause" "$(cat "$jobs_dir/termed/exit" 2>&1)"
fi

# A job that ignores the forwarded signal and finishes on its own exited — the
# cause follows what the job returned, never what the wrapper was asked to do.
"$job_run" --name outlives -- bash -c 'trap "" TERM; echo started; sleep 1; exit 5' >/dev/null 2>&1 &
pid=$!
await_started outlives
kill -TERM "$pid" 2>/dev/null; wait "$pid" 2>/dev/null
if await "$jobs_dir/outlives/exit" && grep -q '^cause=exit$' "$jobs_dir/outlives/exit" \
   && grep -q '^rc=5$' "$jobs_dir/outlives/exit"; then
  ok "a job that outlives a forwarded TERM records its own exit, not a termination"
else
  no "a job that outlives a forwarded TERM records its own exit, not a termination" \
     "$(cat "$jobs_dir/outlives/exit" 2>&1)"
fi

pid=$(start_bg killed)
kill9_run "$pid"
# Longer than the wrapper's bounded drain, so this asserts absence rather than
# merely outrunning a record that was on its way.
sleep 3.5
[ ! -e "$jobs_dir/killed/exit" ] \
  && ok "a kill -9ed run leaves no exit file" \
  || no "a kill -9ed run leaves no exit file" "$(cat "$jobs_dir/killed/exit" 2>&1)"

# One line each, and an exit status a caller can branch on without parsing it:
# 0 finished, 10 alive, 11 killed, 12 no such run — the last three above the
# range bash and the script use for their own errors.
status_of() { # status_of <name> ; prints "<rc>|<line>"
  local out rc
  out=$("$job_run" --status "$1" 2>&1); rc=$?
  printf '%s|%s' "$rc" "$out"
}

got=$(status_of nobody-ran-this)
case "$got" in
  12\|unknown*"no run"*) ok "an unknown name reports no such run, exit 12" ;;
  *) no "an unknown name reports no such run, exit 12" "$got" ;;
esac

got=$(status_of clean)
case "$got" in
  0\|finished*rc=0*cause=exit*) ok "a finished job reports its return code, exit 0" ;;
  *) no "a finished job reports its return code, exit 0" "$got" ;;
esac

got=$(status_of failed)
case "$got" in
  0\|finished*rc=7*) ok "a failed job reports rc=7" ;;
  *) no "a failed job reports rc=7" "$got" ;;
esac

got=$(status_of termed)
case "$got" in
  0\|finished*cause=TERM*) ok "a SIGTERMed job reports finished with that cause, not killed" ;;
  *) no "a SIGTERMed job reports finished with that cause, not killed" "$got" ;;
esac

got=$(status_of killed)
case "$got" in
  11\|killed*"last progress"*started*) ok "a kill -9ed job reports killed with its last progress line, exit 11" ;;
  *) no "a kill -9ed job reports killed with its last progress line, exit 11" "$got" ;;
esac
case "$got" in
  *[0-9]-[0-9][0-9]-[0-9][0-9]T*Z*) ok "the killed line carries the last progress timestamp" ;;
  *) no "the killed line carries the last progress timestamp" "$got" ;;
esac

pid=$(start_bg still-going)
got=$(status_of still-going)
case "$got" in
  10\|alive*) ok "a running job reports alive, exit 10" ;;
  *) no "a running job reports alive, exit 10" "$got" ;;
esac
case "$got" in
  *" started="20[0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*Z) ok "the alive line carries the start time" ;;
  *) no "the alive line carries the start time" "$got" ;;
esac
kill -TERM "$pid" 2>/dev/null; wait "$pid" 2>/dev/null

oneline=1
for n in nobody-ran-this clean failed termed killed still-going; do
  lines=$("$job_run" --status "$n" 2>&1 | wc -l)
  [ "$lines" = 1 ] || { oneline=0; no "--status $n prints exactly one line" "$lines lines"; }
done
[ "$oneline" = 1 ] && ok "every --status answer is one line"

pid=$(start_bg held)
before=$(cat "$jobs_dir/held/progress")
out=$("$job_run" --name held -- echo second 2>&1); rc=$?
[ "$rc" != 0 ] && [[ "$out" == *held* ]] && [[ "$out" == *"$pid"* ]] \
  && ok "a name held by a live pid refuses, naming the live run" \
  || no "a name held by a live pid refuses, naming the live run" "rc=$rc out=$out"
[ "$(cat "$jobs_dir/held/progress")" = "$before" ] \
  && ok "a refusal leaves the existing run's files untouched" \
  || no "a refusal leaves the existing run's files untouched" "$(cat "$jobs_dir/held/progress")"
kill -TERM "$pid" 2>/dev/null; wait "$pid" 2>/dev/null
await "$jobs_dir/held/exit"

# The same name against a dead pid reuses the directory, and the previous run's
# exit record does not survive into the new run.
"$job_run" --name held -- sh -c 'echo rerun; sleep 0.1' >/dev/null 2>&1
grep -q 'rerun' "$jobs_dir/held/progress" \
  && ok "the same name against a dead pid reuses the directory" \
  || no "the same name against a dead pid reuses the directory" "$(cat "$jobs_dir/held/progress")"
grep -q '^cause=exit$' "$jobs_dir/held/exit" \
  && ok "a reused directory does not carry the previous run's exit file" \
  || no "a reused directory does not carry the previous run's exit file" "$(cat "$jobs_dir/held/exit")"

age() { # age <name> <days> — a finished run whose files are <days> old
  mkdir -p "$jobs_dir/$1"
  printf 'rc=0\ncause=exit\nended=old\n' > "$jobs_dir/$1/exit"
  printf 'old\n' > "$jobs_dir/$1/progress"
  printf '999999\n' > "$jobs_dir/$1/pid"
  touch -d "$2 days ago" "$jobs_dir/$1"/* "$jobs_dir/$1"
}
age ancient 15
age recent 13
"$job_run" --name trigger-prune -- true >/dev/null 2>&1
[ ! -d "$jobs_dir/ancient" ] \
  && ok "a run directory older than 14 days is pruned on start" \
  || no "a run directory older than 14 days is pruned on start"
[ -d "$jobs_dir/recent" ] \
  && ok "a run directory newer than 14 days is kept" \
  || no "a run directory newer than 14 days is kept"

# Retention ages a run by the newest thing inside it, not the directory's own
# mtime: appending to progress never touches the directory, so a killed run that
# logged for weeks would otherwise be pruned first — exactly the record this is
# all for.
mkdir -p "$jobs_dir/long-runner"
printf '999999\n' > "$jobs_dir/long-runner/pid"
printf 'old\n' > "$jobs_dir/long-runner/progress"
touch -d "1 day ago" "$jobs_dir/long-runner/progress"
touch -d "40 days ago" "$jobs_dir/long-runner"
"$job_run" --name trigger-prune-3 -- true >/dev/null 2>&1
[ -d "$jobs_dir/long-runner" ] \
  && ok "a run whose progress is recent survives an old directory mtime" \
  || no "a run whose progress is recent survives an old directory mtime"

pid=$(start_bg old-but-live)
touch -d "60 days ago" "$jobs_dir/old-but-live"
"$job_run" --name trigger-prune-2 -- true >/dev/null 2>&1
[ -d "$jobs_dir/old-but-live" ] \
  && ok "a live run is never pruned regardless of age" \
  || no "a live run is never pruned regardless of age"
kill -TERM "$pid" 2>/dev/null; wait "$pid" 2>/dev/null

# A prune that cannot remove a directory must not stop the job it was launched
# alongside, and must not leak its own noise into the caller's output — the job's
# stdout is what the caller reads. A read-only run directory makes rm -rf fail.
age stubborn 20
chmod 500 "$jobs_dir/stubborn"
out=$("$job_run" --name survives-a-prune-failure -- echo ran 2>&1); rc=$?
chmod 700 "$jobs_dir/stubborn"
[ "$rc" = 0 ] && grep -q 'ran' "$jobs_dir/survives-a-prune-failure/progress" \
  && ok "a prune failure does not stop the job" \
  || no "a prune failure does not stop the job" "rc=$rc out=$out"
[ "$out" = "ran" ] \
  && ok "a prune failure does not leak into the caller's output" \
  || no "a prune failure does not leak into the caller's output" "out=$out"
[ -d "$jobs_dir/stubborn" ] \
  && ok "a directory prune could not remove is left alone" \
  || no "a directory prune could not remove is left alone"

# Launched as a run_in_background Bash call so the harness wakes the session
# when the job ends. Never returns 10: a live run is waited on, not reported.
"$job_run" --name waited -- sh -c 'echo going; sleep 2' >/dev/null 2>&1 &
wpid=$!
await "$jobs_dir/waited/pid"
t0=$(date +%s)
out=$("$job_run" --wait waited 2>&1); rc=$?
t1=$(date +%s)
case "$rc|$out" in
  0\|finished\ waited\ rc=0*) ok "--wait prints the finished line and exits 0" ;;
  *) no "--wait prints the finished line and exits 0" "rc=$rc out=$out" ;;
esac
[ -e "$jobs_dir/waited/exit" ] && [ $((t1 - t0)) -ge 1 ] \
  && ok "--wait returns only after the run's exit record exists" \
  || no "--wait returns only after the run's exit record exists" \
       "elapsed=$((t1 - t0))s exit-file=$([ -e "$jobs_dir/waited/exit" ] && echo yes || echo no)"
[ "$out" = "$("$job_run" --status waited)" ] \
  && ok "--wait prints exactly the line --status prints" \
  || no "--wait prints exactly the line --status prints" "$out"
wait "$wpid" 2>/dev/null

out=$(timeout 2 "$job_run" --wait clean 2>&1); rc=$?
case "$rc|$out" in
  0\|finished\ clean*) ok "--wait on a finished run returns at once" ;;
  *) no "--wait on a finished run returns at once" "rc=$rc out=$out" ;;
esac

out=$(timeout 2 "$job_run" --wait failed 2>&1); rc=$?
case "$rc|$out" in
  0\|finished\ failed\ rc=7*) ok "--wait reports a failed job's rc in the line, exit 0" ;;
  *) no "--wait reports a failed job's rc in the line, exit 0" "rc=$rc out=$out" ;;
esac

pid=$(start_bg waitkilled)
kids=$(pgrep -P "$pid")   # the job's own children, taken before the wrapper dies
( sleep 0.5; kill -9 "$pid" 2>/dev/null ) &
out=$(timeout 15 "$job_run" --wait waitkilled 2>&1); rc=$?
case "$rc|$out" in
  11\|killed\ waitkilled*) ok "--wait on a SIGKILLed run says killed, exit 11" ;;
  *) no "--wait on a SIGKILLed run says killed, exit 11" "rc=$rc out=$out" ;;
esac
wait "$pid" 2>/dev/null
for k in $kids; do pkill -9 -P "$k" 2>/dev/null; kill -9 "$k" 2>/dev/null; done

out=$(timeout 2 "$job_run" --wait nosuch 2>&1); rc=$?
case "$rc|$out" in
  12\|unknown\ nosuch*) ok "--wait on an unknown name exits 12 at once" ;;
  *) no "--wait on an unknown name exits 12 at once" "rc=$rc out=$out" ;;
esac
out=$("$job_run" --wait ../x 2>&1); rc=$?
[ "$rc" != 0 ] && [[ "$out" == *"may hold only"* ]] \
  && ok "--wait refuses a traversal name via check_name" \
  || no "--wait refuses a traversal name via check_name" "rc=$rc out=$out"

pid=$(start_bg waitterm)
"$job_run" --wait waitterm >"$tmp/term.out" 2>&1 &
wp=$!
sleep 0.5
t0=$(date +%s%N)
kill -TERM "$wp" 2>/dev/null; wait "$wp" 2>/dev/null; rc=$?
ms=$(( ($(date +%s%N) - t0) / 1000000 ))
# Well under the 3 s poll interval: a signal handled only when a foreground
# sleep returns would take up to that long.
[ "$rc" = 13 ] && ! grep -q '^finished' "$tmp/term.out" && [ "$ms" -lt 1000 ] \
  && ok "a TERMed --wait exits 13 promptly and does not say finished" \
  || no "a TERMed --wait exits 13 promptly and does not say finished" \
       "rc=$rc elapsed=${ms}ms out=$(cat "$tmp/term.out")"
kill -TERM "$pid" 2>/dev/null; wait "$pid" 2>/dev/null

refuse "--wait cannot be combined with --status" --wait a --status b
refuse "--wait cannot be combined with --name" --wait a --name b
refuse "--wait cannot be combined with --name" --name b --wait a
refuse "--wait cannot be combined with a command" --wait a -- true
refuse "--wait needs a value" --wait

# --status still ignores what it always ignored: the refusals are --wait's own.
out=$("$job_run" --status clean --name whatever 2>&1); rc=$?
case "$rc|$out" in
  0\|finished\ clean*) ok "--status is unchanged by --name beside it" ;;
  *) no "--status is unchanged by --name beside it" "rc=$rc out=$out" ;;
esac

# A run directory with no pid and no exit record is a run mid-start, not a dead
# one: it is `starting` (10), so a --wait keeps waiting instead of ending on it.
mkdir -p "$jobs_dir/midstart"
got=$(status_of midstart)
case "$got" in
  10\|starting*) ok "a run directory with no pid and no exit reads starting, exit 10" ;;
  *) no "a run directory with no pid and no exit reads starting, exit 10" "$got" ;;
esac
timeout 4 "$job_run" --wait midstart >/dev/null 2>&1; rc=$?
[ "$rc" = 124 ] \
  && ok "--wait keeps waiting on a run mid-start" \
  || no "--wait keeps waiting on a run mid-start" "rc=$rc"
rmdir "$jobs_dir/midstart"

# A reused name drops the previous run's pid and exit record together, so a
# reader of the new run never sees the old verdict once the new pid is down.
"$job_run" --name reuse -- sh -c 'exit 4' >/dev/null 2>&1
"$job_run" --name reuse -- sh -c 'sleep 1' >/dev/null 2>&1 &
rpid=$!
await "$jobs_dir/reuse/pid"; sleep 0.2
got=$(status_of reuse)
case "$got" in
  10\|alive*) ok "a reused name reports the new run alive, not the previous verdict" ;;
  *) no "a reused name reports the new run alive, not the previous verdict" "$got" ;;
esac
wait "$rpid" 2>/dev/null

[ ! -e "$jobs_dir/nosuch" ] \
  && ok "--wait creates no run directory" \
  || no "--wait creates no run directory"

# The job-wake mod wakes a group once; it finds a run's group in this file.
"$job_run" --name g1 --group shard -- true >/dev/null 2>&1
[ "$(cat "$jobs_dir/g1/group" 2>&1)" = "shard" ] \
  && ok "group records the run's group name" \
  || no "group records the run's group name" "$(cat "$jobs_dir/g1/group" 2>&1)"
"$job_run" --name g1 -- true >/dev/null 2>&1
[ ! -e "$jobs_dir/g1/group" ] \
  && ok "a rerun without --group drops the previous run's group" \
  || no "a rerun without --group drops the previous run's group" "$(cat "$jobs_dir/g1/group" 2>&1)"
"$job_run" --name g2 -- true >/dev/null 2>&1
[ ! -e "$jobs_dir/g2/group" ] \
  && ok "a run with no --group leaves no group file" \
  || no "a run with no --group leaves no group file"
refuse "--group may hold only" --name g3 --group ../x -- true
refuse "--group needs a value" --group
refuse "--group may not be empty" --name g3 --group "" -- true
refuse "--group cannot be combined with --status" --status a --group b
refuse "--group cannot be combined with --wait" --wait a --group b
[ ! -e "$jobs_dir/g3" ] \
  && ok "a refused --group creates no run directory" \
  || no "a refused --group creates no run directory"

# A run waiting for memory (--await-memory) reads as waiting, not alive: its
# cap, what live runs can still claim, free memory and the seconds left.
printf 'MemAvailable:   %s kB\n' $((300 * 1024)) > "$tmp/meminfo-short"
JOB_RUN_MEMINFO="$tmp/meminfo-short" JOB_RUN_AWAIT_INTERVAL=10 "$job_run" --name waits --await-memory 60 --memory 400M -- true >/dev/null 2>&1 &
wpid=$!
await "$jobs_dir/waits/waiting"
got=$(status_of waits)
case "$got" in
  10\|"waiting waits"*"cap=400M"*"claimable=0M"*"free=300M"*"left="[0-9]*) ok "a run waiting for memory reports waiting with its four numbers, exit 10" ;;
  *) no "a run waiting for memory reports waiting with its four numbers, exit 10" "$got" ;;
esac
grep -q 'memory wait started' "$jobs_dir/waits/progress" \
  && ok "the wait's start line is in progress while it waits" \
  || no "the wait's start line is in progress while it waits" "$(cat "$jobs_dir/waits/progress" 2>&1)"
t0=$SECONDS
kill -TERM "$wpid" 2>/dev/null; wait "$wpid" 2>/dev/null; rc=$?
got=$(status_of waits)
case "$got" in
  0\|finished*"waits rc=143 cause=interrupted"*) ok "an interrupted wait ends as a finished run with rc 143, cause interrupted" ;;
  *) no "an interrupted wait ends as a finished run with rc 143, cause interrupted" "$got" ;;
esac
[ "$rc" = 143 ] && [ $((SECONDS - t0)) -le 3 ] && grep -q 'memory wait ended: interrupted' "$jobs_dir/waits/progress" \
  && ok "a TERM ends the wait at once, with its end line, not at the next recheck" \
  || no "a TERM ends the wait at once, with its end line, not at the next recheck" "rc=$rc after $((SECONDS - t0))s"

[ -e "$jobs_dir/waits/exit" ] && ! grep -q '^peak=' "$jobs_dir/waits/exit" \
  && ok "an interrupted wait has no peak" || no "an interrupted wait has no peak" "$got"

# The countdown is read off the deadline: it falls between rechecks.
JOB_RUN_MEMINFO="$tmp/meminfo-short" JOB_RUN_AWAIT_INTERVAL=30 "$job_run" --name counts --await-memory 60 --memory 400M -- true >/dev/null 2>&1 &
cpid=$!
await "$jobs_dir/counts/waiting"
a=$(status_of counts | sed -n 's/.*left=//p'); sleep 2; b=$(status_of counts | sed -n 's/.*left=//p')
[ -n "$a" ] && [ -n "$b" ] && [ "$b" -lt "$a" ] \
  && ok "the seconds left count down between rechecks" || no "the seconds left count down between rechecks" "a=$a b=$b"
kill -TERM "$cpid" 2>/dev/null; wait "$cpid" 2>/dev/null

no_leftovers
[ "$fails" = 0 ] && echo "ALL PASS"

exit "$fails"
