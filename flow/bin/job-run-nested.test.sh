#!/usr/bin/env bash
# Contract test for job-run: admission of a job-run inside a job.
# Run: bash flow/bin/job-run-nested.test.sh
set -uo pipefail
# shellcheck source=flow/bin/job-run-testlib.sh
source "$(dirname "${BASH_SOURCE[0]}")/job-run-testlib.sh" || exit 1
# The waiting-child case rechecks each second, not each 15.
export JOB_RUN_AWAIT_INTERVAL=1

# #3000: a job-run inside a job is not charged twice. The launched scripts are
# files, since job-run refuses a `-c` script that polls.
cat > "$tmp/hold.sh" <<'SH'
echo started
while [ ! -e "$1" ]; do sleep 0.05; done
SH
# The outer job: runs a child job-run, says when it has ended, then stays up.
cat > "$tmp/outer.sh" <<'SH'
job_run=$1 tmp=$2 out=$3; shift 3
"$job_run" "$@" > "$tmp/$out.out" 2>&1
echo "$?" > "$tmp/$out.rc"
while [ ! -e "$tmp/$out.stop" ]; do sleep 0.05; done
SH
outer() { # outer <name> <out> <cap> <child job-run args...> ; in the background
  local n=$1 o=$2 c=$3; shift 3
  JOB_RUN_MEMINFO="$tmp/meminfo" "$job_run" --name "$n" --await-memory 30 --memory "$c" -- bash "$tmp/outer.sh" "$job_run" "$tmp" "$o" "$@" >/dev/null 2>&1 &
}

mem 1000
outer nest-parent nested 900M --name nest-child --memory 500M -- echo ran
opid=$!
await "$tmp/nested.rc"
[ "$(cat "$tmp/nested.rc" 2>/dev/null)" = 0 ] && [ "$(cat "$tmp/nested.out")" = ran ] \
  && ok "a nested launch is not refused by its parent's reservation" \
  || no "a nested launch is not refused by its parent's reservation" "$(cat "$tmp/nested.out")"
: > "$tmp/nested.stop"; wait "$opid"

outer gp gp 900M --name gp-mid --memory 50M -- "$job_run" --name gp-leaf --memory 500M -- echo ran
opid=$!
await "$tmp/gp.rc"
[ "$(cat "$tmp/gp.rc" 2>/dev/null)" = 0 ] && [ "$(cat "$tmp/gp.out")" = ran ] \
  && ok "a launch two jobs deep is not refused by its grandparent's reservation" \
  || no "a launch two jobs deep is not refused by its grandparent's reservation" "$(cat "$tmp/gp.out")"
: > "$tmp/gp.stop"; wait "$opid"

outer par kid 600M --name kid --await-memory 30 --memory 200M -- bash "$tmp/hold.sh" "$tmp/kid.go"
opid=$!
await_started kid
# The parent reserves its cap less what it holds: 600M less a few MB.
# The kid reserves its 200M and the parent nothing: 700M more fits in 1000M,
# 900M more is refused by the kid alone.
out=$(admit --name third-fits --memory 700M -- echo ran); rc=$?
[ "$rc" = 0 ] && [ "$out" = ran ] \
  && ok "a parent with a live nested child reserves nothing for a third launch" \
  || no "a parent with a live nested child reserves nothing for a third launch" "rc=$rc out=$out"
out=$(admit --name third-big --memory 900M -- echo ran); rc=$?
[ "$rc" = 1 ] && [[ "$out" == *"kid("* && "$out" != *"par("* ]] \
  && ok "the nested child's own reservation stands for the work" \
  || no "the nested child's own reservation stands for the work" "rc=$rc out=$out"
: > "$tmp/kid.go"; await "$tmp/kid.rc"
out=$(admit --name after-kid --memory 700M -- echo ran); rc=$?
[ "$rc" = 1 ] && [[ "$out" =~ par\(5[0-9][0-9]M\) ]] \
  && ok "once the child ends the parent reserves its unused cap again" \
  || no "once the child ends the parent reserves its unused cap again" "rc=$rc out=$out"
: > "$tmp/kid.stop"; wait "$opid"

# Another run's reservation still counts against a nested launch.
"$job_run" --name other --await-memory 30 --memory 300M -- bash "$tmp/hold.sh" "$tmp/other.go" >/dev/null 2>&1 &
hpid=$!
await_started other
outer beside-other contested 600M --name contested-kid --memory 800M -- echo ran
opid=$!
await "$tmp/contested.rc"
out=$(cat "$tmp/contested.out")
[ "$(cat "$tmp/contested.rc" 2>/dev/null)" = 1 ] && [[ "$out" == *"other("* && "$out" != *"beside-other("* ]] \
  && ok "a nested launch is still refused by another run's reservation" \
  || no "a nested launch is still refused by another run's reservation" "$out"
: > "$tmp/contested.stop"; : > "$tmp/other.go"; wait "$opid" "$hpid"

# A child still waiting for memory holds no claim, so its parent keeps its own.
mem 400
outer wpar wkid 300M --name wkid --await-memory 30 --memory 500M -- echo ran
opid=$!
await "$jobs_dir/wkid/waiting"; waiting=$?
out=$(admit --name beside-waiting-kid --memory 200M -- echo ran); rc=$?
[ "$waiting" = 0 ] && [ "$rc" = 1 ] && [[ "$out" == *"wpar("* ]] \
  && ok "a waiting nested child leaves its parent's reservation in place" \
  || no "a waiting nested child leaves its parent's reservation in place" "rc=$rc out=$out"
mem 1000
: > "$tmp/wkid.stop"; wait "$opid"

[ "$fails" = 0 ] && echo "ALL PASS"
exit "$fails"
