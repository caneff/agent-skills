#!/usr/bin/env bash
# Contract test for job-run: the scripts it refuses, and `bash -c` under
# pipefail.
# Run: bash flow/bin/job-run-checks.test.sh
set -uo pipefail
# shellcheck source=flow/bin/job-run-testlib.sh
source "$(dirname "${BASH_SOURCE[0]}")/job-run-testlib.sh" || exit 1

# A trailing `&` in a `sh -c` script makes the wrapper's direct child exit at
# once, so the wake fires before the work ends (#1901).
for shellcmd in "bash -c" "sh -c" "bash -lc"; do
  out=$("$job_run" --name trailing-amp -- $shellcmd 'sleep 5 &' 2>&1); rc=$?
  [ "$rc" = 1 ] && grep -q 'trailing &' <<<"$out" && [ ! -d "$jobs_dir/trailing-amp" ] \
    && ok "$shellcmd with a script ending in & is refused, creating no run" \
    || no "$shellcmd with a script ending in & is refused, creating no run" "rc=$rc out=$out"
done
out=$("$job_run" --name trailing-amp -- sh -c 'sleep 3 &' sh 2>&1); rc=$?
[ "$rc" = 1 ] && ok "a script followed by \$0 is still read" || no "a script followed by \$0 is still read" "rc=$rc"
out=$("$job_run" --name amp-data -- echo 'q=a&b&' 2>&1); rc=$?
[ "$rc" = 0 ] && [ "$out" = 'q=a&b&' ] \
  && ok "an & ending another program's argument is data, not refused" \
  || no "an & ending another program's argument is data, not refused" "rc=$rc out=$out"
"$job_run" --name amp-ok -- bash -c 'true &&
echo hi' >/dev/null 2>&1
grep -q '^rc=0$' "$jobs_dir/amp-ok/exit" \
  && ok "a && inside a script is not a trailing &" \
  || no "a && inside a script is not a trailing &"
"$job_run" --check -- bash -c 'echo x &&' >/dev/null 2>&1; rc1=$?
"$job_run" --check -- bash -c 'echo x &' >/dev/null 2>&1; rc2=$?
[ "$rc1" = 0 ] && [ "$rc2" = 1 ] && [ ! -d "$jobs_dir/amp-ok-check" ] \
  && ok "--check allows a script ending in && and refuses one ending in &" \
  || no "--check allows a script ending in && and refuses one ending in &" "rc1=$rc1 rc2=$rc2"

# A poll loop wrapped in a job re-creates the spin the no-poll rule bans: the
# wrapper only hides it from the session (#1705). Refused with exit 2 under
# --check (the hook's reading) and exit 1 on a real run, creating no run.
for script in \
  'until [ "$(gh run list --json status -q .[0].status)" = completed ]; do sleep 5; done' \
  'while ps aux | grep -q loop57.sh; do sleep 5; done' \
  'while true
do
  sleep 2
done' \
  'gh run rerun 1 && sleep 3 && gh run watch 1' \
  'sleep $n && gh run watch 1' \
  'while sleep 5; do gh run view 1; done' \
  'for i in $(seq 100); do gh run view 1 | grep -q completed && break; sleep 10; done' \
  'while true; do sleep 5; done &'; do
  out=$("$job_run" --name poll-loop --timeout 5 -- bash -c "$script" 2>&1); rc=$?
  [ "$rc" = 1 ] && grep -q 'pr_settle.py' <<<"$out" && grep -q 'gh run watch' <<<"$out" && grep -q 'agy_wait.py' <<<"$out" && [ ! -d "$jobs_dir/poll-loop" ] \
    && ok "a poll loop is refused naming pr_settle.py, gh run watch, and agy_wait.py: ${script%%$'\n'*}" \
    || no "a poll loop is refused naming pr_settle.py, gh run watch, and agy_wait.py: ${script%%$'\n'*}" "rc=$rc out=$out"
  "$job_run" --check -- bash -c "$script" >/dev/null 2>&1; rc=$?
  [ "$rc" = 2 ] && ok "--check answers a poll loop with exit 2: ${script%%$'\n'*}" \
    || no "--check answers a poll loop with exit 2: ${script%%$'\n'*}" "rc=$rc"
done
# The sanctioned non-polling wait for an agy pane passes --check directly and under bash -c.
"$job_run" --check -- python3 ~/.agents/skills/implement/agy_wait.py a1 --worktree /tmp/wt >/dev/null 2>&1; rc=$?
[ "$rc" = 0 ] && ok "--check allows python3 .../agy_wait.py" || no "--check allows python3 .../agy_wait.py" "rc=$rc"
"$job_run" --check -- bash -c 'python3 ~/.agents/skills/implement/agy_wait.py a1 --worktree /tmp/wt' >/dev/null 2>&1; rc=$?
[ "$rc" = 0 ] && ok "--check allows bash -c running agy_wait.py" || no "--check allows bash -c running agy_wait.py" "rc=$rc"
# A wrapper in front of the shell does not hide the loop from a direct call.
for pre in 'timeout 600' env nohup; do
  "$job_run" --check -- $pre bash -c 'until false; do sleep 5; done' >/dev/null 2>&1; rc=$?
  [ "$rc" = 2 ] && ok "--check reads a poll loop behind: $pre" || no "--check reads a poll loop behind: $pre" "rc=$rc"
done
# Waiting is not polling when the loop has no sleep, a plain sleep is a job, and
# a read loop that paces itself is not a condition poll. A sleep after the last
# loop, or the word while in a string, is not a loop that sleeps; one delayed
# gh pr checks is a check, not a poll.
for script in \
  'while [ "$n" -lt 3 ]; do n=$((n+1)); done; sleep 2' \
  'while getopts a: o; do :; done; sleep 1' \
  'echo "while we do this"; sleep 5' \
  'sleep 60; gh pr checks 5' \
  'sleep 2; echo done' \
  'for i in 1 2 3; do echo $i; sleep 1; done' \
  'while read -r x; do echo "$x"; sleep 1; done < /dev/null' \
  'while IFS= read -r x; do echo "$x"; sleep 1; done < /dev/null' \
  'while [ "$n" -lt 3 ]; do n=$((n+1)); done'; do
  "$job_run" --check -- bash -c "$script" >/dev/null 2>&1; rc=$?
  [ "$rc" = 0 ] && ok "--check allows: ${script%%$'\n'*}" || no "--check allows: ${script%%$'\n'*}" "rc=$rc"
done
"$job_run" --check -- sleep 1 >/dev/null 2>&1; rc=$?
[ "$rc" = 0 ] && ok "a direct sleep command is not read as a poll loop" || no "a direct sleep command is not read as a poll loop" "rc=$rc"

# #1703: a `bash -c` job runs with pipefail, so a failing stage is not hidden by
# the stage after it, and the status names the stage.
"$job_run" --name pf -- bash -c 'false | cat' >/dev/null 2>&1; pf_rc=$?
[ "$pf_rc" = 1 ] && grep -q '^rc=1$' "$jobs_dir/pf/exit" \
  && ok "a failed first stage of a pipe is the job's exit" \
  || no "a failed first stage of a pipe is the job's exit" "rc=$pf_rc $(cat "$jobs_dir/pf/exit" 2>&1)"
line=$("$job_run" --status pf)
[[ "$line" == *"stage 1 of 2"* ]] \
  && ok "--status names the failing pipeline stage" \
  || no "--status names the failing pipeline stage" "$line"
grep -q 'pipeline stage 1 of 2' "$jobs_dir/pf/progress" \
  && ok "progress names the failing pipeline stage" \
  || no "progress names the failing pipeline stage" "$(cat "$jobs_dir/pf/progress")"

"$job_run" --name pf-last -- bash -c 'true | false' >/dev/null 2>&1
line=$("$job_run" --status pf-last)
[[ "$line" == finished*rc=1* && "$line" != *stage* ]] \
  && ok "a failing last stage is a plain failure, no stage named" \
  || no "a failing last stage is a plain failure, no stage named" "$line"

"$job_run" --name pf-stale -- bash -c 'false | cat; true' >/dev/null 2>&1; stale_rc=$?
line=$("$job_run" --status pf-stale)
[ "$stale_rc" = 0 ] && [[ "$line" != *stage* ]] \
  && ok "a tolerated pipe failure earlier in the script names no stage" \
  || no "a tolerated pipe failure earlier in the script names no stage" "rc=$stale_rc $line"

"$job_run" --name pf-sigpipe -- bash -c 'yes | head -1' >/dev/null 2>&1; sp_rc=$?
line=$("$job_run" --status pf-sigpipe)
[ "$sp_rc" = 141 ] && [[ "$line" == *"stopped by SIGPIPE"* && "$line" != *failed* ]] \
  && grep -q 'stopped by SIGPIPE' "$jobs_dir/pf-sigpipe/progress" && ! grep -q 'failed' "$jobs_dir/pf-sigpipe/progress" \
  && ok "a pipe closed early is reported as a SIGPIPE stop, not a failure" \
  || no "a pipe closed early is reported as a SIGPIPE stop, not a failure" "rc=$sp_rc $line $(cat "$jobs_dir/pf-sigpipe/progress")"

# The stage is named only when its code is the job's exit: a tolerated failure
# earlier, then a different exit, is a plain failure.
"$job_run" --name pf-other -- bash -c 'false | cat; exit 2' >/dev/null 2>&1
line=$("$job_run" --status pf-other)
[[ "$line" == finished*rc=2* && "$line" != *stage* ]] \
  && ok "a different exit code than the saved pipe stage names no stage" \
  || no "a different exit code than the saved pipe stage names no stage" "$line"

# A rerun under the same name starts with no saved pipe status.
"$job_run" --name pf-rerun -- bash -c 'false | cat' >/dev/null 2>&1
"$job_run" --name pf-rerun -- bash -c 'exit 1' >/dev/null 2>&1
line=$("$job_run" --status pf-rerun)
[[ "$line" == finished*rc=1* && "$line" != *stage* ]] \
  && ok "a rerun does not inherit the previous run's pipe stage" \
  || no "a rerun does not inherit the previous run's pipe stage" "$line"

# Forms the wrapper must still run as bash does, and still harden.
out=$("$job_run" --name pf-dd -- bash -c -- 'echo hi' 2>&1)
[ "$out" = hi ] && ok "options after -c are read, not run as the command" || no "options after -c are read, not run as the command" "$out"
out=$("$job_run" --name pf-e -- bash -c -e 'echo hi' 2>&1)
[ "$out" = hi ] && ok "a flag after -c is read, not run as the command" || no "a flag after -c is read, not run as the command" "$out"
for form in "timeout -k 5 60" "env -u X" "nice -n 1" "nice" "env -i"; do
  # shellcheck disable=SC2086
  "$job_run" --name pf-form -- $form bash -c 'false | cat' >/dev/null 2>&1
  [[ "$("$job_run" --status pf-form)" == *"stage 1 of 2"* ]] \
    && ok "pipefail applies behind: $form" || no "pipefail applies behind: $form" "$("$job_run" --status pf-form)"
done
out=$("$job_run" --name pf-i -- env -i bash -c 'false | cat' 2>&1)
[[ "$out" != *"No such file"* ]] \
  && ok "env -i leaves no error from the trap" || no "env -i leaves no error from the trap" "$out"
"$job_run" --name pf-oc -- bash -o errexit -c 'false | cat' >/dev/null 2>&1
[[ "$("$job_run" --status pf-oc)" == *"stage 1 of 2"* ]] \
  && ok "pipefail applies with -o <option> before -c" || no "pipefail applies with -o <option> before -c"
# One reader for the command: a trailing & is refused behind an env assignment too.
out=$(timeout 5 "$job_run" --name pf-amp -- env X=1 bash -c 'sleep 1 &' 2>&1); rc=$?
[ "$rc" = 1 ] && [[ "$out" == *"trailing &"* ]] \
  && ok "a trailing & is refused behind an env assignment" \
  || no "a trailing & is refused behind an env assignment" "rc=$rc out=$out"

# Only bash is touched: sh has no ERR trap, and a non-shell command is data.
out=$("$job_run" --name pf-sh -- sh -c 'echo ok' 2>&1)
[ "$out" = ok ] && ok "a non-bash shell runs unchanged" || no "a non-bash shell runs unchanged" "$out"
out=$("$job_run" --name pf-args -- bash -c 'echo "$0 $1"' a b 2>&1)
[ "$out" = "a b" ] && ok "arguments after the script keep their positions" || no "arguments after the script keep their positions" "$out"
out=$("$job_run" --name pf-env -- env X=1 bash -c 'false | cat; echo "x=$X"' 2>&1)
[[ "$out" == x=1 ]] && ok "an env prefix still reaches the shell" || no "an env prefix still reaches the shell" "$out"
"$job_run" --name pf-env2 -- env X=1 bash -c 'false | cat' >/dev/null 2>&1
[[ "$("$job_run" --status pf-env2)" == *"stage 1 of 2"* ]] \
  && ok "pipefail applies behind an env prefix" || no "pipefail applies behind an env prefix"

# A job whose child outlives it makes the wrapper write the one progress line it
# does not write from inside the tee; under a non-UTC TZ that line must still be
# UTC, or it lands hours out of order in its own file.
TZ=Asia/Tokyo "$job_run" --name tz -- sh -c 'sleep 9 & echo first' >/dev/null 2>&1
notice=$(grep -c 'outlived the job' "$jobs_dir/tz/progress")
stamp=$(sed -n '$s/ .*//p' "$jobs_dir/tz/progress")
skew=$(( $(date -u +%s) - $(date -u -d "$stamp" +%s 2>/dev/null || echo 0) ))
[ "$notice" = 1 ] && [ "$skew" -ge -120 ] && [ "$skew" -le 120 ] \
  && ok "the cut-short notice is stamped in UTC like every line above it" \
  || no "the cut-short notice is stamped in UTC like every line above it" \
       "skew=${skew}s $(cat "$jobs_dir/tz/progress")"

[ "$fails" = 0 ] && echo "ALL PASS"
exit "$fails"
