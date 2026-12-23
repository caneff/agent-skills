#!/usr/bin/env bash
# Contract test for job-run: the memory cap and admission.
# Run: bash flow/bin/job-run-admit.test.sh
set -uo pipefail
# shellcheck source=flow/bin/job-run-testlib.sh
source "$(dirname "${BASH_SOURCE[0]}")/job-run-testlib.sh" || exit 1

# #2367: every job runs in its own cgroup with a memory cap. A job reads its own
# cap, so the check is on what the kernel holds, not on what job-run passed.
own_cap='d=/sys/fs/cgroup$(sed -n "s/^0:://p" /proc/self/cgroup); echo "$(cat "$d/memory.max") $(cat "$d/memory.swap.max")"'
G=$((1024 * 1024 * 1024))
out=$("$job_run" --name cap-default -- bash -c "$own_cap" 2>&1)
[ "$out" = "$((2560 * 1024 * 1024)) 0" ] \
  && ok "a job gets a 2560M memory cap and no swap by default" \
  || no "a job gets a 2560M memory cap and no swap by default" "$out"
# The help prints the default's value; it must stay the script's own.
want=$(sed -n 's/^DEFAULT_MEMORY=//p' "$job_run")
grep -q "DEFAULT_MEMORY ($want)" "$here/job-run-help.txt" \
  && ok "the help states the script's DEFAULT_MEMORY" \
  || no "the help states the script's DEFAULT_MEMORY" "want $want"
out=$("$job_run" --name cap-raised --memory 6G -- bash -c "$own_cap" 2>&1)
[ "$out" = "$((6 * G)) 0" ] && ok "--memory raises the cap" || no "--memory raises the cap" "$out"
out=$(JOB_RUN_MEMORY=512M "$job_run" --name cap-env -- bash -c "$own_cap" 2>&1)
[ "$out" = "$((G / 2)) 0" ] && ok "JOB_RUN_MEMORY sets the default cap" || no "JOB_RUN_MEMORY sets the default cap" "$out"

"$job_run" --name oom --memory 100M -- python3 -c 'x = bytearray(300 * 1024 * 1024); print("survived")' >"$tmp/oom.out" 2>&1; rc=$?
line=$("$job_run" --status oom)
[ "$rc" != 0 ] && ! grep -q survived "$tmp/oom.out" && [[ "$line" == finished*cause=memory*"--memory"* ]] \
  && ok "a job over its cap is killed and recorded as cause=memory" \
  || no "a job over its cap is killed and recorded as cause=memory" "rc=$rc $line"

# A grandchild over the cap takes the whole job, not just itself.
"$job_run" --name oom-tree --memory 100M -- bash -c 'python3 -c "x = bytearray(300 * 1024 * 1024)"; sleep 5; echo carried-on' >"$tmp/oomt.out" 2>&1; rc=$?
line=$("$job_run" --status oom-tree)
[ "$rc" != 0 ] && ! grep -q carried-on "$tmp/oomt.out" && [[ "$line" == *cause=memory* ]] \
  && ok "a child over the cap stops the whole job" \
  || no "a child over the cap stops the whole job" "rc=$rc $line $(cat "$tmp/oomt.out")"

# Admission: the caps that live --await-memory runs have yet to use, plus the new
# one, must fit in MemAvailable. The meminfo file is the one input faked.

mem 300
out=$(admit --name solo-big --memory 400M -- echo ran); rc=$?
[ "$rc" = 1 ] && [[ "$out" == *"--memory"* ]] && [ ! -d "$jobs_dir/solo-big" ] \
  && ok "a cap past free memory is refused, creating no run" \
  || no "a cap past free memory is refused, creating no run" "rc=$rc out=$out"

# #2988: a live run without --await-memory adds nothing: 600M of unused cap,
# 1000M free, and 500M more still starts.
mem 1000
"$job_run" --name plain-holder --memory 600M -- sh -c 'echo started; sleep 6' >/dev/null 2>&1 &
phpid=$!
await_started plain-holder
out=$(admit --name beside-plain --memory 500M -- echo ran); rc=$?
[ "$rc" = 0 ] && [ "$out" = ran ] \
  && ok "a live run launched without --await-memory reserves nothing" \
  || no "a live run launched without --await-memory reserves nothing" "rc=$rc out=$out"
out=$(admit --name past-free --memory 1100M -- echo ran); rc=$?
[ "$rc" = 1 ] && [[ "$out" == *"0M still claimable by live runs ( none)"* ]] \
  && ok "a refusal lists no run that reserves nothing" \
  || no "a refusal lists no run that reserves nothing" "rc=$rc out=$out"
kill -TERM "$phpid" 2>/dev/null; wait "$phpid" 2>/dev/null

"$job_run" --name holder --await-memory 30 --memory 600M -- sh -c 'echo started; sleep 6' >/dev/null 2>&1 &
hpid=$!
await_started holder
out=$(admit --name second --memory 500M -- echo ran); rc=$?
[ "$rc" = 1 ] && [[ "$out" == *holder* ]] && [ ! -d "$jobs_dir/second" ] \
  && ok "a parallel launch whose summed cap exceeds free memory is refused, naming the live run" \
  || no "a parallel launch whose summed cap exceeds free memory is refused, naming the live run" "rc=$rc out=$out"
out=$(admit --name third --memory 300M -- echo ran); rc=$?
[ "$rc" = 0 ] && [ "$out" = ran ] \
  && ok "a parallel launch that fits beside the live run starts" \
  || no "a parallel launch that fits beside the live run starts" "rc=$rc out=$out"
kill -TERM "$hpid" 2>/dev/null; wait "$hpid" 2>/dev/null
out=$(admit --name second --memory 500M -- echo ran); rc=$?
[ "$rc" = 0 ] && ok "an ended run holds no reservation" || no "an ended run holds no reservation" "rc=$rc out=$out"

# A name reused without the flag drops the earlier run's reservation.
rm "$jobs_dir/holder/progress" # or await_started reads the earlier run's line
"$job_run" --name holder --memory 600M -- sh -c 'echo started; sleep 6' >/dev/null 2>&1 &
rpid=$!
await_started holder
out=$(admit --name beside-reused --memory 500M -- echo ran); rc=$?
[ "$rc" = 0 ] && ok "a reused name launched without --await-memory reserves nothing" \
  || no "a reused name launched without --await-memory reserves nothing" "rc=$rc out=$out"
kill -TERM "$rpid" 2>/dev/null; wait "$rpid" 2>/dev/null

# Memory a live job already holds is out of MemAvailable, so only its unused
# headroom is reserved: 400M cap, ~250M held, 300M free admits another 100M.
"$job_run" --name eater --await-memory 30 --memory 400M -- python3 -c 'import time; x = bytearray(250 * 1024 * 1024); print("started", flush=True); time.sleep(6)' >/dev/null 2>&1 &
epid=$!
await_started eater
mem 300
out=$(admit --name beside-eater --memory 100M -- echo ran); rc=$?
[ "$rc" = 0 ] && ok "memory a live job already holds is not counted twice" \
  || no "memory a live job already holds is not counted twice" "rc=$rc out=$out"
kill -TERM "$epid" 2>/dev/null; wait "$epid" 2>/dev/null

: > "$tmp/meminfo"
out=$(admit --name no-meminfo -- echo ran); rc=$?
[ "$rc" = 1 ] && [[ "$out" == *MemAvailable* ]] \
  && ok "unreadable free memory refuses the launch" || no "unreadable free memory refuses the launch" "rc=$rc out=$out"
# The fallback that refusal names works, though a capped scope could be made.
out=$(admit --name no-meminfo-uncapped --memory 0 -- echo ran); rc=$?
[ "$rc" = 0 ] && [ "$out" = ran ] \
  && ok "--memory 0 is accepted while free memory is unreadable" \
  || no "--memory 0 is accepted while free memory is unreadable" "rc=$rc out=$out"

# While a capped launch works, there is no running uncapped (#2903).
for how in flag env; do
  if [ "$how" = flag ]; then out=$("$job_run" --name "refused-$how" --memory 0 -- touch "$tmp/ran-$how" 2>&1); rc=$?
  else out=$(JOB_RUN_MEMORY=0 "$job_run" --name "refused-$how" -- touch "$tmp/ran-$how" 2>&1); rc=$?; fi
  [ "$rc" = 2 ] && [[ "$out" == *"--memory <size>"* ]] && [ ! -e "$tmp/ran-$how" ] && [ ! -d "$jobs_dir/refused-$how" ] \
    && ok "no cap ($how) is refused with exit 2 while capping works, and nothing starts" \
    || no "no cap ($how) is refused with exit 2 while capping works, and nothing starts" "rc=$rc out=$out"
done

# A capping outage: systemd-run cannot reach the user manager.
mkdir -p "$tmp/nobus"
printf '#!/bin/sh\necho "Failed to connect to bus" >&2\nexit 1\n' > "$tmp/nobus/systemd-run"
chmod +x "$tmp/nobus/systemd-run"

# Free memory reads fine here, so the outage is the only reason it is accepted.
mem 64000
# Uncapped means no scope of its own: the job reads what this suite reads, which
# is itself a cap when the suite runs inside a job.
out=$(PATH="$tmp/nobus:$PATH" admit --name uncapped --memory 0 -- bash -c "$own_cap"); rc=$?
[ "$rc" = 0 ] && [ "$out" = "$(bash -c "$own_cap" 2>&1)" ] \
  && ok "--memory 0 runs uncapped when capping is out" || no "--memory 0 runs uncapped when capping is out" "rc=$rc out=$out"

for bad in 8 4g 1.5G abc -1 ""; do
  out=$("$job_run" --name badmem --memory "$bad" -- true 2>&1); rc=$?
  [ "$rc" = 1 ] && [[ "$out" == *"--memory"* ]] \
    && ok "--memory '$bad' is refused" || no "--memory '$bad' is refused" "rc=$rc out=$out"
done
refuse "--memory needs a value" --memory

# The cap probe is not satisfied by a cap the caller inherited: here the fake
# runs the probe in the outer job's own default-capped scope.
printf '#!/bin/sh\nwhile [ "$1" != -- ]; do shift; done; shift; exec "$@"\n' > "$tmp/passthru"
chmod +x "$tmp/passthru"; mkdir -p "$tmp/inherit"; cp "$tmp/passthru" "$tmp/inherit/systemd-run"
out=$("$job_run" --name outer -- env PATH="$tmp/inherit:$PATH" "$job_run" --name inner -- echo ran 2>&1); rc=$?
[ "$rc" = 1 ] && [[ "$out" == *"--memory 0"* ]] && [ ! -d "$jobs_dir/inner" ] \
  && ok "an inherited cap does not pass for one this launch applied" \
  || no "an inherited cap does not pass for one this launch applied" "rc=$rc out=$out"

# --can-cap answers, running nothing, whether --memory 0 would be refused: what
# a caller that must choose the flag asks (the agy hook).
"$job_run" --can-cap >/dev/null 2>&1; rc=$?
[ "$rc" = 0 ] && ok "--can-cap exits 0 while capping works" || no "--can-cap exits 0 while capping works" "rc=$rc"
PATH="$tmp/nobus:$PATH" "$job_run" --can-cap >/dev/null 2>&1; rc=$?
[ "$rc" = 1 ] && ok "--can-cap exits 1 when a scope cannot be made" || no "--can-cap exits 1 when a scope cannot be made" "rc=$rc"
: > "$tmp/meminfo"
admit --can-cap >/dev/null; rc=$?
[ "$rc" = 1 ] && ok "--can-cap exits 1 when free memory is unreadable" || no "--can-cap exits 1 when free memory is unreadable" "rc=$rc"
refuse "--can-cap takes nothing else" --can-cap --name x

# A cap that cannot be applied is a refusal, never a silent uncapped run.
mkdir -p "$tmp/nocap"
printf '#!/bin/sh\nwhile [ "$1" != -- ]; do shift; done; shift; exec "$@"\n' > "$tmp/nocap/systemd-run"
chmod +x "$tmp/nocap/systemd-run"
for fake in nobus nocap; do
  out=$(PATH="$tmp/$fake:$PATH" "$job_run" --name "$fake" -- echo ran 2>&1); rc=$?
  [ "$rc" = 1 ] && [[ "$out" == *"--memory 0"* && "$out" != ran ]] && [ ! -d "$jobs_dir/$fake" ] \
    && ok "a systemd-run that cannot cap ($fake) refuses the launch" \
    || no "a systemd-run that cannot cap ($fake) refuses the launch" "rc=$rc out=$out"
done
out=$(env -u XDG_RUNTIME_DIR -u DBUS_SESSION_BUS_ADDRESS "$job_run" --name no-env -- echo ran 2>&1)
[ "$out" = ran ] && ok "a caller with no XDG_RUNTIME_DIR is still capped" || no "a caller with no XDG_RUNTIME_DIR is still capped" "$out"

# #2896: a job cannot reach the user bus (why: beside NO_BUS in
# job-run-admit.sh). Both libdbus (Chromium's client) and sd-bus are asked. The suite names the real bus
# itself, since a suite run inside a job inherits the scrubbed address.
export DBUS_SESSION_BUS_ADDRESS="unix:path=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/bus"
bus_probe='dbus-send --session --print-reply --dest=org.freedesktop.DBus / org.freedesktop.DBus.ListNames >/dev/null 2>&1 && echo libdbus-reached; busctl --user status >/dev/null 2>&1 && echo sdbus-reached; echo end'
if [ "$(bash -c "$bus_probe")" = $'libdbus-reached\nsdbus-reached\nend' ]; then
  for m in 1G 0; do
    path=$PATH; [ "$m" = 0 ] && path="$tmp/nobus:$PATH"
    out=$(PATH="$path" "$job_run" --name no-bus --memory "$m" -- bash -c "$bus_probe" 2>/dev/null)
    [ "$out" = end ] && ok "a job (--memory $m) cannot reach the user bus" \
      || no "a job (--memory $m) cannot reach the user bus" "$out"
  done
  out=$("$job_run" --name nest-outer --memory 1G -- "$job_run" --name nest-inner --memory 100M -- bash -c "$own_cap" 2>&1)
  [ "$out" = "$((100 * 1024 * 1024)) 0" ] && ok "a job-run inside a job still caps with the bus out of reach" \
    || no "a job-run inside a job still caps with the bus out of reach" "$out"
  # The cap probe runs without the bus too, or it could pass over the bus while
  # the launch, denied it, fails.
  mkdir -p "$tmp/seebus"
  printf '#!/bin/sh\necho "$DBUS_SESSION_BUS_ADDRESS" >> %s\nexec %s "$@"\n' "$tmp/bus-seen" "$(type -P systemd-run)" > "$tmp/seebus/systemd-run"
  chmod +x "$tmp/seebus/systemd-run"; : > "$tmp/bus-seen"
  PATH="$tmp/seebus:$PATH" "$job_run" --name see-bus --memory 100M -- true >/dev/null 2>&1
  [ "$(sort -u "$tmp/bus-seen")" = unix:path=/nonexistent ] && [ "$(wc -l < "$tmp/bus-seen")" = 2 ] \
    && ok "the cap probe and the launch both run without the bus" \
    || no "the cap probe and the launch both run without the bus" "$(cat "$tmp/bus-seen")"
else
  no "the suite itself reaches the user bus, so the no-bus cases can run" "$(bash -c "$bus_probe")"
fi

# The scope changes nothing about the command: its words and a missing program.
out=$("$job_run" --name literal -- printf '%s|' '$HOME' '${PATH}' '$$' '%h' 'a b' '' 2>&1)
[ "$out" = '$HOME|${PATH}|$$|%h|a b||' ] && ok "arguments reach the job unexpanded" || no "arguments reach the job unexpanded" "$out"
"$job_run" --name no-program -- notarealtool-2367 >/dev/null 2>&1; rc=$?
[ "$rc" = 127 ] && ok "a missing program still records rc=127" || no "a missing program still records rc=127" "rc=$rc"

# A first word that is no program on PATH is capped like any other.
out=$("$job_run" --name builtin --memory 1G -- eval "$own_cap" 2>&1)
[ "$out" = "$G 0" ] && ok "a builtin first word runs under the cap too" || no "a builtin first word runs under the cap too" "$out"

# A size past what shell arithmetic holds would wrap to an uncapped run.
for bad in 17179869184G 9000000000000M; do
  out=$("$job_run" --name hugemem --memory "$bad" -- echo ran 2>&1); rc=$?
  [ "$rc" = 1 ] && [[ "$out" == *"--memory"* ]] \
    && ok "--memory '$bad' is refused" || no "--memory '$bad' is refused" "rc=$rc out=$out"
done

# The cause follows what the job returned: a job that outlived the kill of one of
# its processes is not recorded as killed.
"$job_run" --name oom-survived --memory 100M -- bash -c 'trap "" TERM; python3 -c "x = bytearray(300 * 1024 * 1024)"; sleep 1; exit 0' >/dev/null 2>&1; rc=$?
line=$("$job_run" --status oom-survived)
[ "$rc" = 0 ] && [[ "$line" == finished*"rc=0 cause=exit"*"a process in it went over"* ]] \
  && ok "a job that exits 0 after an OOM kill records its exit and notes the kill" \
  || no "a job that exits 0 after an OOM kill records its exit and notes the kill" "rc=$rc $line"

# A systemd that cannot say how the scope ended is said, not read as no kill.
mkdir -p "$tmp/nosystemctl"
printf '#!/bin/sh\nexit 1\n' > "$tmp/nosystemctl/systemctl"; chmod +x "$tmp/nosystemctl/systemctl"
PATH="$tmp/nosystemctl:$PATH" "$job_run" --name no-verdict -- false >/dev/null 2>&1
line=$("$job_run" --status no-verdict)
[[ "$line" == *"could not ask systemd"* ]] \
  && ok "an unanswered OOM question is noted on a failed job" || no "an unanswered OOM question is noted on a failed job" "$line"

# A live run whose recorded cap cannot be read is not a run holding nothing.
"$job_run" --name garbled --await-memory 30 -- sh -c 'echo started; sleep 5' >/dev/null 2>&1 &
pid=$!
await_started garbled
echo junk > "$jobs_dir/garbled/memory"
out=$("$job_run" --name beside-garbled -- echo ran 2>&1); rc=$?
[ "$rc" = 1 ] && [[ "$out" == *garbled/memory* ]] \
  && ok "an unreadable cap on a live run refuses the launch" || no "an unreadable cap on a live run refuses the launch" "rc=$rc out=$out"
kill -TERM "$pid" 2>/dev/null; await "$jobs_dir/garbled/exit"

# Two launches at once must not both pass admission: it runs under a lock, so a
# launch waits while another holds it and starts once it is free.
exec 8> "$jobs_dir/.lock"; flock 8
"$job_run" --name locked-out -- true >"$tmp/locked.out" 2>&1 8>&- &
lpid=$!
sleep 1
held=$([ -d "$jobs_dir/locked-out" ] && echo ran || echo waiting)
exec 8>&-
wait "$lpid"; rc=$?
[ "$held" = waiting ] && [ "$rc" = 0 ] && [ -d "$jobs_dir/locked-out" ] \
  && ok "a launch waits for the admission lock" || no "a launch waits for the admission lock" "held=$held rc=$rc $(cat "$tmp/locked.out")"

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
