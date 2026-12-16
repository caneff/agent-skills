#!/usr/bin/env bash
# Contract test for job-run: what a run records, its arguments, stdin and
# the time limit.
# Run: bash flow/bin/job-run.test.sh
set -uo pipefail
# shellcheck source=flow/bin/job-run-testlib.sh
source "$(dirname "${BASH_SOURCE[0]}")/job-run-testlib.sh" || exit 1

"$job_run" --name hello -- sh -c 'echo out; echo err >&2' >/dev/null 2>&1
[ -d "$jobs_dir/hello" ] && ok "a run creates its directory" || no "a run creates its directory"
grep -q 'echo out' "$jobs_dir/hello/cmd" \
  && ok "cmd records the command as invoked" \
  || no "cmd records the command as invoked" "$(cat "$jobs_dir/hello/cmd" 2>&1)"

out=$("$job_run" --name passthrough -- sh -c 'echo out; echo err >&2' 2>&1)
[ "$out" = "out
err" ] \
  && ok "the job's own output still reaches the caller" \
  || no "the job's own output still reaches the caller" "out=$out"

prog="$jobs_dir/hello/progress"
grep -qE '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:]{8}Z out$' "$prog" \
  && ok "stdout lands in progress, timestamped" \
  || no "stdout lands in progress, timestamped" "$(cat "$prog" 2>&1)"
grep -qE '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:]{8}Z err$' "$prog" \
  && ok "stderr lands in progress, timestamped" \
  || no "stderr lands in progress, timestamped" "$(cat "$prog" 2>&1)"

# The job-wake mod finds a session's own jobs by this file, so a run started
# outside any session leaves it empty rather than absent.
CLAUDE_CODE_SESSION_ID=sess-1 "$job_run" --name owned -- true >/dev/null 2>&1
[ "$(cat "$jobs_dir/owned/session" 2>&1)" = "sess-1" ] \
  && ok "session records the launching session's id" \
  || no "session records the launching session's id" "$(cat "$jobs_dir/owned/session" 2>&1)"
env -u CLAUDE_CODE_SESSION_ID "$job_run" --name owned -- true >/dev/null 2>&1
[ -e "$jobs_dir/owned/session" ] && [ -z "$(cat "$jobs_dir/owned/session")" ] \
  && ok "a rerun outside a session empties the previous run's session" \
  || no "a rerun outside a session empties the previous run's session" "$(cat "$jobs_dir/owned/session" 2>&1)"

# The job-wake mod wakes the agent named here, not the lead (#1902); a rerun
# without --agent is the lead's, so the previous run's launcher goes.
"$job_run" --agent a-builder --name launched -- true >/dev/null 2>&1
[ "$(cat "$jobs_dir/launched/launcher" 2>&1)" = "a-builder" ] \
  && ok "--agent records the launching agent in launcher" \
  || no "--agent records the launching agent in launcher" "$(cat "$jobs_dir/launched/launcher" 2>&1)"
"$job_run" --name launched -- true >/dev/null 2>&1
[ ! -e "$jobs_dir/launched/launcher" ] \
  && ok "a rerun with no --agent leaves no launcher" \
  || no "a rerun with no --agent leaves no launcher" "$(cat "$jobs_dir/launched/launcher" 2>&1)"

mkdir -p "$jobs_dir/order"; echo "old line" > "$jobs_dir/order/progress"; echo "old-sess" > "$jobs_dir/order/session"
CLAUDE_CODE_SESSION_ID=sess-2 "$job_run" --name order -- sh -c '
  d="$HOME/.cache/agent-jobs/order"
  printf "pid=%s session=%s progress=%s\n" "$(cat "$d/pid")" "$(cat "$d/session")" "$(grep -c "old line" "$d/progress")"' > "$tmp/order.out" 2>&1
grep -qE '^pid=[0-9]+ session=sess-2 progress=0$' "$tmp/order.out" \
  && ok "the job sees its own session and an emptied progress" \
  || no "the job sees its own session and an emptied progress" "$(cat "$tmp/order.out")"

rm -rf "$jobs_dir"
out=$("$job_run" -- true 2>&1); rc=$?
[ "$rc" != 0 ] && [ ! -d "$jobs_dir" ] \
  && ok "a missing --name errors and creates no run directory" \
  || no "a missing --name errors and creates no run directory" "rc=$rc out=$out"

# `shift 2` on one remaining argument fails silently, and without this guard the
# arg loop spins forever on a typo.
for flag in --name --status; do
  out=$(timeout 5 "$job_run" "$flag" 2>&1); rc=$?
  [ "$rc" != 0 ] && [ "$rc" != 124 ] \
    && ok "$flag with no value errors instead of hanging" \
    || no "$flag with no value errors instead of hanging" "rc=$rc out=$out"
done

"$job_run" --name clean -- true >/dev/null 2>&1
grep -q '^rc=0$' "$jobs_dir/clean/exit" \
  && ok "a clean exit records rc=0" \
  || no "a clean exit records rc=0" "$(cat "$jobs_dir/clean/exit" 2>&1)"

"$job_run" --name failed -- sh -c 'exit 7' >/dev/null 2>&1; caller_rc=$?
grep -q '^rc=7$' "$jobs_dir/failed/exit" \
  && ok "a non-zero exit records that code" \
  || no "a non-zero exit records that code" "$(cat "$jobs_dir/failed/exit" 2>&1)"
[ "$caller_rc" = 7 ] \
  && ok "job-run returns the job's own exit status to its caller" \
  || no "job-run returns the job's own exit status to its caller" "got $caller_rc"

# Enough lines that a slow per-line timestamp would let the drain cut the tail
# off both streams in silence.
lines=$("$job_run" --name chatty -- sh -c 'seq 1 20000' 2>/dev/null | wc -l)
[ "$lines" = 20000 ] && [ "$(wc -l < "$jobs_dir/chatty/progress")" = 20000 ] \
  && ok "20000 lines reach both the caller and progress" \
  || no "20000 lines reach both the caller and progress" \
       "caller=$lines progress=$(wc -l < "$jobs_dir/chatty/progress")"

# bash hands an async command /dev/null, so without the fd this silently differs
# from running the job unwrapped.
got=$(echo hello | "$job_run" --name reads-stdin --stdin -- cat 2>/dev/null)
[ "$got" = hello ] \
  && ok "--stdin passes the caller's stdin to the job" \
  || no "--stdin passes the caller's stdin to the job" "got=$got"

# Default: stdin is closed (/dev/null), so a reader sees EOF at once rather than
# waiting on a pipe that never closes (a 33-minute stall, #1698).
got=$( (sleep 30 | timeout 10 "$job_run" --name closed-stdin -- cat) 2>/dev/null); rc=$?
[ "$rc" = 0 ] && [ -z "$got" ] \
  && ok "by default the job's stdin is closed, so a reader sees EOF" \
  || no "by default the job's stdin is closed, so a reader sees EOF" "rc=$rc got=$got"

# Default wall-clock timeout, overridable; the kill is recorded as
# cause=timeout, rc=124.
started=$(date +%s)
"$job_run" --name slow --timeout 1 -- sleep 30 >/dev/null 2>&1; rc=$?
took=$(( $(date +%s) - started ))
[ "$rc" = 124 ] && grep -q '^rc=124$' "$jobs_dir/slow/exit" \
  && grep -q '^cause=timeout$' "$jobs_dir/slow/exit" && [ "$took" -lt 15 ] \
  && ok "--timeout kills a job past its limit and records cause=timeout rc=124" \
  || no "--timeout kills a job past its limit and records cause=timeout rc=124" \
     "rc=$rc took=$took $(cat "$jobs_dir/slow/exit" 2>&1)"

# The job writes its descendant's pid, so the check names this run's own process.
"$job_run" --name slow-tree --timeout 1 -- sh -c 'sleep 30 & echo $! > "$0"; wait' "$tmp/kid.pid" >/dev/null 2>&1
sleep 0.5
kid=$(cat "$tmp/kid.pid" 2>/dev/null)
if [ -n "$kid" ] && ! kill -0 "$kid" 2>/dev/null; then ok "a timeout kills the job's descendants too"
else no "a timeout kills the job's descendants too" "kid=$kid"; [ -n "$kid" ] && kill -9 "$kid" 2>/dev/null; fi

# A job that ignores TERM is killed after the grace, still recorded as a timeout.
started=$(date +%s)
JOB_RUN_KILL_GRACE=1 "$job_run" --name stubborn --timeout 1 -- sh -c 'trap "" TERM; for i in $(seq 60); do sleep 1; done' >/dev/null 2>&1; rc=$?
took=$(( $(date +%s) - started ))
[ "$rc" = 124 ] && grep -q '^cause=timeout$' "$jobs_dir/stubborn/exit" && [ "$took" -lt 15 ] \
  && ok "a job that ignores TERM is killed after the grace and recorded as a timeout" \
  || no "a job that ignores TERM is killed after the grace and recorded as a timeout" \
     "rc=$rc took=$took $(cat "$jobs_dir/stubborn/exit" 2>&1)"

# The default is 3600 s: a live run has a watchdog whose sleep is that long.
pid=$(start_bg dflt)
sleep 0.3
tree=$(pgrep -P "$pid" | xargs -r -n1 pgrep -a -P | tr '\n' ' ')
case "$tree" in *"sleep 3600"*) ok "a run with no --timeout has the 3600 s default limit" ;;
  *) no "a run with no --timeout has the 3600 s default limit" "children: $tree" ;; esac
kill "$pid" 2>/dev/null; wait "$pid" 2>/dev/null

# A job that ends in time leaves no watchdog: the unique limit names this run's.
lim=$((4000 + RANDOM % 1000))
"$job_run" --name fast --timeout "$lim" -- true >/dev/null 2>&1
grep -q '^cause=exit$' "$jobs_dir/fast/exit" && ! pgrep -fx "sleep $lim" >/dev/null \
  && ok "a job that ends in time records a normal exit and leaves no watchdog" \
  || no "a job that ends in time records a normal exit and leaves no watchdog" \
     "$(cat "$jobs_dir/fast/exit" 2>&1)"

# A wrapper SIGKILLed before the limit orphans its watchdog; at the limit it
# must not stamp a later same-name run as a timeout.
"$job_run" --name orphan --timeout 2 -- sleep 30 >/dev/null 2>&1 & opid=$!
await "$jobs_dir/orphan/pid" && sleep 0.3
orphaned=$(pgrep -P "$opid")
kill -9 "$opid" 2>/dev/null; wait "$opid" 2>/dev/null
sleep 2.5
"$job_run" --name orphan --timeout 30 -- true >/dev/null 2>&1; rc=$?
[ "$rc" = 0 ] && grep -q '^cause=exit$' "$jobs_dir/orphan/exit" \
  && ok "an orphaned watchdog does not mark a later run as a timeout" \
  || no "an orphaned watchdog does not mark a later run as a timeout" \
     "rc=$rc $(cat "$jobs_dir/orphan/exit" 2>&1)"
for k in $orphaned; do kill_tree "$k"; done
"$job_run" --name zero --timeout 0 -- true >/dev/null 2>&1
grep -q '^rc=0$' "$jobs_dir/zero/exit" \
  && ok "--timeout 0 means no limit" \
  || no "--timeout 0 means no limit"
JOB_RUN_TIMEOUT=1 "$job_run" --name envto -- sleep 30 >/dev/null 2>&1
grep -q '^cause=timeout$' "$jobs_dir/envto/exit" \
  && ok "JOB_RUN_TIMEOUT sets the default" \
  || no "JOB_RUN_TIMEOUT sets the default" "$(cat "$jobs_dir/envto/exit" 2>&1)"
for bad in abc -1 1.5 ""; do
  out=$("$job_run" --name badto --timeout "$bad" -- true 2>&1); rc=$?
  [ "$rc" = 1 ] && grep -q -- '--timeout' <<<"$out" \
    && ok "--timeout '$bad' is refused" || no "--timeout '$bad' is refused" "rc=$rc out=$out"
done
out=$("$job_run" --timeout 2>&1); rc=$?
[ "$rc" = 1 ] && ok "--timeout with no value errors" || no "--timeout with no value errors" "rc=$rc out=$out"

"$job_run" --name missing-tool -- sh -c 'notarealtool --x' >/dev/null 2>&1; rc=$?
[ "$rc" = 127 ] && grep -q '^rc=127$' "$jobs_dir/missing-tool/exit" \
  && ok "command-not-found records rc=127, not success" \
  || no "command-not-found records rc=127, not success" \
       "rc=$rc $(cat "$jobs_dir/missing-tool/exit" 2>&1)"

escape="$tmp/escaped"
out=$("$job_run" --name "../../../../${escape#/}" -- sh -c 'echo pwned' 2>&1); rc=$?
[ "$rc" != 0 ] && [ ! -e "$escape" ] \
  && ok "a --name that climbs out of the jobs dir is refused" \
  || no "a --name that climbs out of the jobs dir is refused" "rc=$rc out=$out"
# Refused as a bad name, not merely reported as an unknown run — the difference
# is whether the path was ever built.
out=$("$job_run" --status "../../etc" 2>&1); rc=$?
[ "$rc" != 0 ] && [[ "$out" == *"may hold only"* ]] \
  && ok "--status refuses the same shape" \
  || no "--status refuses the same shape" "rc=$rc out=$out"

"$job_run" --name appends -- sh -c 'echo tee-line; echo own-line >> "$JOB_PROGRESS"' >/dev/null 2>&1
prog="$jobs_dir/appends/progress"
grep -q 'tee-line' "$prog" && grep -q 'own-line' "$prog" \
  && ok "a job appends its own lines beside the tee'd output" \
  || no "a job appends its own lines beside the tee'd output" "$(cat "$prog" 2>&1)"

# The run directory's whole address is $HOME/.cache/agent-jobs/<name>, so a job
# launched from inside a checkout must leave that checkout clean.
scratch="$tmp/scratch-repo"; mkdir -p "$scratch"
git -C "$scratch" init -q
( cd "$scratch" && "$job_run" --name in-a-repo -- sh -c 'echo noise; echo more >&2' ) >/dev/null 2>&1
[ -d "$jobs_dir/in-a-repo" ] \
  && [ -z "$(git -C "$scratch" status --porcelain --untracked-files=all)" ] \
  && ok "a job launched inside a checkout leaves it clean" \
  || no "a job launched inside a checkout leaves it clean" \
       "$(git -C "$scratch" status --porcelain --untracked-files=all)"

no_leftovers
[ "$fails" = 0 ] && echo "ALL PASS"
exit "$fails"
