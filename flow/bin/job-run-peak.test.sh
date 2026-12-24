#!/usr/bin/env bash
# Contract test for job-run: the peak memory in the exit record, and the slice
# it is read from.
# Run: bash flow/bin/job-run-peak.test.sh
set -uo pipefail
# shellcheck source=flow/bin/job-run-testlib.sh
source "$(dirname "${BASH_SOURCE[0]}")/job-run-testlib.sh" || exit 1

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

# Any job-run on this box sweeps dead wrappers' empty slices, so an outside
# launch can stop a slice a case below is watching (#3245). Those slices hold a
# process, which keeps outside sweeps off them, and only this suite's launch is
# told otherwise, through a stub.
is_held() { # is_held <slice> ; whether a process is in it
  local cg; cg=$(systemctl --user show -p ControlGroup --value "$1")
  [ -n "$cg" ] && grep -qsx 'populated 1' "/sys/fs/cgroup$cg/cgroup.events"
}
fill_slice() { # fill_slice <slice> ; sets filled to the pid of a process in it
  systemd-run --user --scope --quiet --slice="$1" -- sleep 30 &
  filled=$!
  for _ in $(seq 1 100); do is_held "$1" && break; sleep 0.05; done
  is_held "$1" || no "$1 never held a process, so the sweep has nothing to read"
}
sweep_reading() { # sweep_reading <control group> <slice>... ; a launch that reads each slice's group as that one
  local group=$1 stub="$tmp/stub-group" s; shift
  mkdir -p "$stub"; rm -f "$stub/asked"
  {
    printf '#!/bin/sh\ncase "$*" in\n'
    for s in "$@"; do printf '  *"-p ControlGroup"*%s*) : > %s; echo %s; exit 0 ;;\n' "$s" "$stub/asked" "$group"; done
    printf 'esac\nexec %s "$@"\n' "$(type -P systemctl)"
  } > "$stub/systemctl"
  chmod +x "$stub/systemctl"
  PATH="$stub:$PATH" "$job_run" --name sweeper -- true >/dev/null 2>&1
}
# A group that reads as empty, by its path from /sys/fs/cgroup.
mkdir -p "$tmp/empty-group"; echo 'populated 0' > "$tmp/empty-group/cgroup.events"
empty="/../../..$tmp/empty-group"

# A child that outlives the job keeps running: its slice is not stopped under
# it, and the next launch that reads the slice as empty stops it.
"$job_run" --name leftover -- sh -c 'sleep 30 >/dev/null 2>&1 & echo $!' > "$tmp/leftover.pid" 2>/dev/null
s=$(cat "$jobs_dir/leftover/slice" 2>/dev/null)
kill -0 "$(cat "$tmp/leftover.pid")" 2>/dev/null \
  && ok "a child that outlives its job is not killed for the peak read" \
  || no "a child that outlives its job is not killed for the peak read"
sweep_reading "$empty" "$s"
slice_is inactive "$s" \
  && ok "a later launch stops an emptied slice" || no "a later launch stops an emptied slice" "slice=$s"
kill "$(cat "$tmp/leftover.pid")" 2>/dev/null

# A slice whose wrapper is gone is stopped whether or not a run directory here
# recorded it (#3028): a temp HOME's records are deleted with it, so a sweep
# that asked for one left its slices active for good. 999999998 and 999999999
# are above any pid. Two of them, so the sweep's batched query is read per unit.
orphans=("app-jobrun999999998_$$.slice" "app-jobrun999999999_$$.slice")
mine="app-jobrun$$_$$.slice"
busy="app-jobrun999999997_$$.slice"
systemctl --user start "$mine"
for s in "${orphans[@]}" "$busy"; do fill_slice "$s"; done
bpid=$filled
sweep_reading "$empty" "${orphans[@]}"
slice_is inactive "${orphans[0]}" && slice_is inactive "${orphans[1]}" \
  && ok "dead wrappers' empty slices are stopped though no run here recorded them" \
  || no "dead wrappers' empty slices are stopped though no run here recorded them"
slice_is active "$mine" \
  && ok "a live pid's slice is left alone" || no "a live pid's slice is left alone"
slice_is active "$busy" && kill -0 "$bpid" 2>/dev/null \
  && ok "a slice still holding a process is left alone" || no "a slice still holding a process is left alone"
systemctl --user stop "${orphans[@]}" "$mine" "$busy" 2>/dev/null

# Only a slice read as empty is stopped: an events file that cannot be read is
# not a slice with nothing in it. The process in the slice would also keep off a
# launch that missed the stub, so the stub has to have answered.
blind="app-jobrun999999996_$$.slice"
fill_slice "$blind"
sweep_reading /no-such-group "$blind"
why=""
[ -e "$tmp/stub-group/asked" ] || why="the sweep never asked for the slice's control group"
slice_is active "$blind" || why="${why:+$why; }the slice was stopped"
[ -z "$why" ] \
  && ok "a slice whose events cannot be read is left alone" || no "a slice whose events cannot be read is left alone" "$why"
systemctl --user stop "$blind" 2>/dev/null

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

no_leftovers
[ "$fails" = 0 ] && echo "ALL PASS"

exit "$fails"
