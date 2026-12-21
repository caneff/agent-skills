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
# The parent reserves its 600M less a few MB held and less the kid's 200M: about
# 400M. The kid reserves its 200M. 600M more is 1200M against 1000M free.
out=$(admit --name third-big --memory 600M -- echo ran); rc=$?
[ "$rc" = 1 ] && [[ "$out" =~ par\(3[5-9][0-9]M\) && "$out" == *"kid("* ]] \
  && ok "a parent with a small live child still reserves the remainder (#3136)" \
  || no "a parent with a small live child still reserves the remainder (#3136)" "rc=$rc out=$out"
out=$(admit --name third-fits --memory 350M -- echo ran); rc=$?
[ "$rc" = 0 ] && [ "$out" = ran ] \
  && ok "the child's cap frees that much of the parent's reservation" \
  || no "the child's cap frees that much of the parent's reservation" "rc=$rc out=$out"
: > "$tmp/kid.go"; await "$tmp/kid.rc"
out=$(admit --name after-kid --memory 700M -- echo ran); rc=$?
[ "$rc" = 1 ] && [[ "$out" =~ par\(5[0-9][0-9]M\) ]] \
  && ok "once the child ends the parent reserves its unused cap again" \
  || no "once the child ends the parent reserves its unused cap again" "rc=$rc out=$out"
: > "$tmp/kid.stop"; wait "$opid"

# A child as large as its parent leaves the parent reserving nothing (#3000).
outer bigpar bigkid 300M --name bigkid --await-memory 30 --memory 300M -- bash "$tmp/hold.sh" "$tmp/bigkid.go"
opid=$!
await_started bigkid
out=$(admit --name beside-bigkid --memory 700M -- echo ran); rc=$?
[ "$rc" = 0 ] && [ "$out" = ran ] \
  && ok "a parent whose child's cap is at least its own reserves nothing" \
  || no "a parent whose child's cap is at least its own reserves nothing" "rc=$rc out=$out"
: > "$tmp/bigkid.go"; await "$tmp/bigkid.rc"; : > "$tmp/bigkid.stop"; wait "$opid"

# A child larger than its parent: the parent's reservation floors at nothing,
# not below it, so it does not lend its child's excess to a third launch.
outer smallpar bigger 300M --name bigger --await-memory 30 --memory 500M -- bash "$tmp/hold.sh" "$tmp/bigger.go"
opid=$!
await_started bigger
out=$(admit --name beside-bigger --memory 600M -- echo ran); rc=$?
[ "$rc" = 1 ] && [[ "$out" == *"bigger("* && "$out" != *"smallpar("* ]] \
  && ok "a parent's reservation never goes below nothing" \
  || no "a parent's reservation never goes below nothing" "rc=$rc out=$out"
: > "$tmp/bigger.go"; await "$tmp/bigger.rc"; : > "$tmp/bigger.stop"; wait "$opid"

# Two live children are summed: 600M less 150M less 200M leaves about 250M, and
# 380M more fits only with both counted.
cat > "$tmp/two.sh" <<'SH'
job_run=$1 tmp=$2
"$job_run" --name sibA --await-memory 30 --memory 150M -- bash "$tmp/hold.sh" "$tmp/sibA.go" >/dev/null 2>&1 &
"$job_run" --name sibB --await-memory 30 --memory 200M -- bash "$tmp/hold.sh" "$tmp/sibB.go" >/dev/null 2>&1 &
wait
SH
JOB_RUN_MEMINFO="$tmp/meminfo" "$job_run" --name sibpar --await-memory 30 --memory 600M -- bash "$tmp/two.sh" "$job_run" "$tmp" >/dev/null 2>&1 &
opid=$!
await_started sibA; await_started sibB
out=$(admit --name beside-sibs --memory 380M -- echo ran); rc=$?
[ "$rc" = 0 ] && [ "$out" = ran ] \
  && ok "a parent's live children's caps are summed" \
  || no "a parent's live children's caps are summed" "rc=$rc out=$out"
: > "$tmp/sibA.go"; : > "$tmp/sibB.go"; wait "$opid"

# A grandchild's cap comes off every job above it: 900M less 50M less 500M.
outer gpar2 gpkid 900M --name gpmid --await-memory 30 --memory 50M -- "$job_run" --name gpleaf --await-memory 30 --memory 500M -- bash "$tmp/hold.sh" "$tmp/gpleaf.go"
opid=$!
await_started gpleaf
out=$(admit --name beside-leaf --memory 100M -- echo ran); rc=$?
[ "$rc" = 0 ] && [ "$out" = ran ] \
  && ok "a nested grandchild's cap comes off its grandparent's reservation" \
  || no "a nested grandchild's cap comes off its grandparent's reservation" "rc=$rc out=$out"
: > "$tmp/gpleaf.go"; await "$tmp/gpkid.rc"; : > "$tmp/gpkid.stop"; wait "$opid"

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
