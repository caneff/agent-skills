# shellcheck shell=bash

# The scope is gone when the job ends; the slice around it stays until stopped,
# and keeps the peak. One slice per job, and no dash past `app-`, which systemd
# would read as another level of nesting. $$ is the wrapper's pid here too.
slice_name() { echo "app-jobrun$$_$EPOCHSECONDS.slice"; }

job_peak() {
  local b
  b=$(systemctl --user show -p MemoryPeak --value "$1" 2>/dev/null)
  [[ $b =~ ^[1-9][0-9]*$ ]] && echo $(((b + 1048575) / 1048576))
}

# Stopping a slice kills what is in it, so one still holding a process (a child
# that outlived its job) is left for a later launch's sweep. Only a slice with
# no control group, or one that reads as empty, is stopped: an events file that
# cannot be read says nothing about what is in it.
end_slice() {
  local cg
  cg=$(systemctl --user show -p ControlGroup --value "$1" 2>/dev/null) || return 0
  [ -n "$cg" ] && ! grep -qsx 'populated 0' "/sys/fs/cgroup$cg/cgroup.events" && return 0
  systemctl --user stop "$1" 2>/dev/null
}

# Slices whose wrapper is gone (killed, or ended with a child still running), whichever
# HOME recorded them: a temp HOME's records are deleted with it, and its slices would stay
# active for good.
sweep_slices() {
  local s p
  while read -r s _; do
    p=${s#app-jobrun}; p=${p%%_*}
    [[ $p =~ ^[0-9]+$ ]] && ! kill -0 "$p" 2>/dev/null && end_slice "$s"
  done < <(systemctl --user list-units --plain --no-legend 'app-jobrun*.slice' 2>/dev/null)
}

# Retention, on every start: a run directory nothing has touched for 14 days goes, so no
# agent reads a progress file a job left under this name weeks ago. Age is the newest file
# inside the run: appending to progress never updates the directory's own mtime, and
# keying on that would prune killed records first. A live run is never pruned, and a prune
# that cannot finish must not stop the job it was launched alongside.
# One find reads the whole cache: one per directory took 32 s over 1,676 of them. It only
# clears a directory as fresh; a stale one is asked about again on its own, so a find that
# fails part-way removes nothing.
prune() {
  local d n f
  local -A fresh=()
  while IFS= read -r f; do
    fresh[${f%%/*}]=1
  done < <(find "$jobs_dir" -mindepth 1 -maxdepth 2 -newermt '14 days ago' -printf '%P\n' 2>/dev/null)
  for d in "$jobs_dir"/*/; do
    [ -d "$d" ] || continue
    n=${d%/}; n=${n##*/}
    [ -n "${fresh[$n]:-}" ] && continue
    alive "$d" && continue
    [ -z "$(find "$d" -maxdepth 1 -newermt '14 days ago' -print -quit 2>/dev/null)" ] \
      && rm -rf "$d"
  done
  return 0
}

# The job's user-bus address, one that reaches nothing. Over the bus a Chromium asks
# systemd for a scope of its own and leaves the job's cap. Unset is not enough: libdbus and
# sd-bus then fall back to $XDG_RUNTIME_DIR/bus. systemd-run and systemctl --user reach the
# manager through its private socket, so a job-run inside the job still caps. The launch
# and require_cap's probe both set it as a prefix, never through a function: a
# backgrounded function is a subshell, and the job's pid must be the job's own.
NO_BUS=unix:path=/nonexistent

# The one spelling of a capped scope: the check reads what the launch runs.
scope_for() {
  SCOPE=(systemd-run --user --scope --quiet -p MemoryMax="$1" -p MemorySwapMax=0)
}

# <n>M or <n>G in bytes, or a failure for anything else. Seven digits at most:
# more would wrap shell arithmetic to a cap of 0 or less.
size_bytes() {
  local bytes
  [[ $1 =~ ^([1-9][0-9]{0,6})([MG])$ ]] || return 1
  bytes=$((BASH_REMATCH[1] * 1024 * 1024))
  [ "${BASH_REMATCH[2]}" = G ] && bytes=$((bytes * 1024))
  echo "$bytes"
}

# A box with no delegated memory controller accepts the cap and enforces nothing, so the
# kernel is asked what a capped scope really holds: in a cgroup of its own, since a caller
# that is itself a capped job would answer with the cap it inherited. Sets `got`.
capped_scope_works() {
  local own SCOPE
  scope_for "$1"
  own=$(sed -n 's/^0:://p' /proc/self/cgroup)
  got=$(DBUS_SESSION_BUS_ADDRESS=$NO_BUS "${SCOPE[@]}" -- sh -c 'g=$(sed -n "s/^0:://p" /proc/self/cgroup); cat "/sys/fs/cgroup$g/memory.max" "/sys/fs/cgroup$g/memory.swap.max"; echo "$g"' 2>&1)
  [ "${got%$'\n'*}" = "$1"$'\n0' ] && [ "${got##*$'\n'}" != "$own" ]
}

require_cap() {
  local got hint=
  capped_scope_works "$cap" && return
  # A bus that cannot be reached is often the user manager's private socket, left dead by
  # `systemd-analyze --user verify`; re-executing the manager brings it back, scopes alive.
  case $got in *"Failed to connect to bus"*) hint=" If the user manager's socket is dead, repair it with: systemctl --user daemon-reexec." ;; esac
  die "cannot cap this job's memory at $memory (systemd-run --user --scope answered: ${got//$'\n'/ }).$hint To run it uncapped, pass --memory 0"
}

mem_available_kb() {
  local kb
  kb=$(awk '$1 == "MemAvailable:" { print $2 }' "${JOB_RUN_MEMINFO:-/proc/meminfo}" 2>/dev/null)
  case "$kb" in ''|*[!0-9]*) return 1 ;; esac
  echo "$kb"
}

can_cap() {
  local got
  mem_available_kb >/dev/null && capped_scope_works "$(size_bytes "$DEFAULT_MEMORY")"
}

# No cap is the fallback for an outage, not a choice: a caller that fell back during one
# cannot go on passing it once capping returns.
refuse_uncapped() {
  can_cap || return 0
  echo "job-run: capping works here, so this job is not run uncapped. Pass --memory <size> (as <n>M or <n>G) to run it under a cap; --memory 0 is only for when a capped scope cannot be made or free memory cannot be read" >&2
  exit 2
}

# What a live --await-memory run may still claim: its cap less the anonymous
# memory it already holds, which MemAvailable no longer counts. A scope that
# cannot be read holds nothing, so the whole cap stays reserved.
unclaimed() {
  local c cg used=0 left
  # A run another launch has just removed (witness-cap deletes its own) has no
  # files left: return 2, and the caller skips it, rather than die on a read.
  # A file that is there but unreadable is not a vanished run: its cap stays reserved.
  c=$(cat "$1/memory" 2>/dev/null) || { [ -e "$1/memory" ] && die "cannot read the cap of a live run from $1/memory"; return 2; }
  case "$c" in ''|*[!0-9]*) die "cannot read the cap of a live run from $1/memory: '$c'" ;; esac
  cg=$(systemctl --user show -p ControlGroup --value "$(cat "$1/unit" 2>/dev/null)" 2>/dev/null)
  [ -n "$cg" ] && used=$(awk '$1 == "anon" { print $2 }' "/sys/fs/cgroup$cg/memory.stat" 2>/dev/null)
  left=$((c - ${used:-0}))
  echo $((left > 0 ? left : 0))
}

# The unit of the job this process runs inside, empty outside any job-run. A nested
# job-run gets a sibling scope, so only its own record names the parent.
outer_unit() { sed -n 's/^0::.*\/\(job-run-[^/]*\.scope\).*/\1/p' /proc/self/cgroup; }

live_capped() { [ -s "$1/memory" ] && [ ! -e "$1/exit" ] && alive "$1"; }

# Sets free, reserved (what the reserving runs can still claim) and held (who holds it) in
# the caller's scope, so a caller declares them local. Only a run launched with
# --await-memory reserves: those are the heavy jobs that must not all grow to their caps
# at once. Drains, board and serve runs never grow towards theirs, and what they use is
# already out of MemAvailable. A run waiting for memory has no `memory` file yet, so it is
# never among them. A reservation leaves out the jobs above a nested launch and the caps
# of a job's live admitted descendants; the rule is in job-run-help.txt.
admit_measure() {
  local d left u p c a n rc
  local -A waived=() covered=() parent_of=() capof=()
  for d in "$jobs_dir"/*/; do
    d=${d%/}
    [ -s "$d/parent" ] && live_capped "$d" || continue
    # A run that vanished between the checks reads empty, and an empty
    # subscript is an error.
    p=$(cat "$d/parent" 2>/dev/null) && [ -n "$p" ] || continue
    u=$(cat "$d/unit" 2>/dev/null) && [ -n "$u" ] || continue
    c=$(cat "$d/memory" 2>/dev/null)
    # The run itself reserves nothing for a cap it cannot read, so this one
    # frees nothing (a larger reservation is the safe side).
    case "$c" in ''|*[!0-9]*) c=0 ;; esac
    parent_of[$u]=$p capof[$u]=$c
  done
  # A descendant's cap is not inside its parent's, so it comes off every job above.
  for u in "${!capof[@]}"; do
    a=${parent_of[$u]} n=0
    while [ -n "$a" ] && [ $((n++)) -lt 32 ]; do
      covered[$a]=$((${covered[$a]:-0} + capof[$u]))
      a=${parent_of[$a]:-}
    done
  done
  u=$(outer_unit)
  while [ -n "$u" ] && [ -z "${waived[$u]:-}" ]; do
    waived[$u]=1
    u=${parent_of[$u]:-}
  done
  reserved=0 held=""
  free=$(mem_available_kb) || die "cannot read MemAvailable from ${JOB_RUN_MEMINFO:-/proc/meminfo}, so free memory is unknown. To run anyway, pass --memory 0"
  free=$((free * 1024))
  for d in "$jobs_dir"/*/; do
    d=${d%/}
    [ -e "$d/awaits" ] && live_capped "$d" || continue
    u=$(cat "$d/unit" 2>/dev/null)
    [ -n "$u" ] && [ -n "${waived[$u]:-}" ] && continue
    left=$(unclaimed "$d"); rc=$?
    [ "$rc" = 2 ] && continue
    [ "$rc" = 0 ] || exit 1
    [ -n "$u" ] && left=$((left - ${covered[$u]:-0}))
    [ "$left" -lt 0 ] && left=0
    reserved=$((reserved + left))
    [ "$left" -gt 0 ] && held="$held ${d##*/}($((left >> 20))M)"
  done
}

mem_total_kb() {
  local kb
  kb=$(awk '$1 == "MemTotal:" { print $2 }' "${JOB_RUN_MEMINFO:-/proc/meminfo}" 2>/dev/null)
  case "$kb" in ''|*[!0-9]*) return 1 ;; esac
  echo "$kb"
}

# What --memory-status prints, read-only, in MiB. used is the total less what a new launch
# could still claim (free less reserved), so it counts what live runs may still grow into.
memory_status() {
  local free reserved held total claim
  [ "$1" = 1 ] || die "--memory-status takes nothing else"
  admit_measure
  total=$(mem_total_kb) || die "cannot read MemTotal from ${JOB_RUN_MEMINFO:-/proc/meminfo}"
  total=$((total * 1024))
  claim=$((free - reserved))
  [ "$claim" -lt 0 ] && claim=0
  printf 'used=%sM total=%sM claimable=%sM\n' $(((total - claim) >> 20)) $((total >> 20)) $((claim >> 20))
}

admit_fits() { [ $((cap + reserved)) -le "$free" ]; }

load_limit() {
  local l=${JOB_RUN_LOAD_LIMIT:-}
  [ -n "$l" ] || { echo $(( $(nproc) * 3 / 4 > 0 ? $(nproc) * 3 / 4 : 1 )); return; }
  case "$l" in *[!0-9]*) die "JOB_RUN_LOAD_LIMIT must be a whole number (0 turns the load wait off): '$l'" ;; esac
  echo "$l"
}
load_now() {
  local l=""
  read -r l _ < "${JOB_RUN_LOADAVG:-/proc/loadavg}" 2>/dev/null
  l=${l%%.*}
  case "$l" in ''|*[!0-9]*) return 1 ;; esac
  echo "$l"
}
load_busy() {
  local now limit
  limit=$(load_limit) || exit 1
  [ "$limit" = 0 ] && return 1
  now=$(load_now) || die "cannot read the load average (${JOB_RUN_LOADAVG:-/proc/loadavg}); --await-memory cannot tell whether the box is busy"
  [ "$now" -ge "$limit" ]
}
admit_ok() { admit_fits && { [ -z "$await" ] || ! load_busy; }; }

admit_refusal() {
  if admit_fits; then
    echo "box too busy: the 1-minute load average is $(load_now) and a launch waits below $(load_limit). Retry later, or pass a longer --await-memory"
    return
  fi
  echo "not enough free memory: this job's cap $memory ($((cap >> 20))M) plus $((reserved >> 20))M still claimable by live runs (${held:- none}) exceeds $((free >> 20))M free. Wait for a run to end (job-run --wait <name>), or pass a smaller --memory"
}

# The run's record up to the pid, shared by a launch and by a wait that has to
# hold a directory before it launches: the previous run's files go, then what a
# reader pairs with the pid lands. A wait's progress lines stay (`waited`).
reset_record() {
  rm -f "$dir/exit" "$dir/pid" "$dir/group" "$dir/launcher" "$dir/timed_out" "$dir/memory" "$dir/unit" "$dir/slice" "$dir/serve" "$dir/url" "$dir/published" "$dir/stop" "$dir/waiting" "$dir/awaits" "$dir/exit.new"
  outer_unit > "$dir/parent"
  [ -n "$await" ] && : > "$dir/awaits"
  [ "$waited" = 1 ] || : > "$dir/progress"
  printf '%s\n' "${CLAUDE_CODE_SESSION_ID:-}" > "$dir/session"
  [ -n "$group" ] && printf '%s\n' "$group" > "$dir/group"
  [ -n "$agent" ] && printf '%s\n' "$agent" > "$dir/launcher"
  return 0
}

# --await-memory: a run that does not fit waits and rechecks. While waiting it holds a run
# directory (so --status can read it and its name is taken) but no `memory` file, so it
# claims nothing. The admission lock is let go between rechecks, or no other launch could
# pass it. Entered and left under the lock.
now() { printf '%(%s)T' -1; }
wait_write() {
  printf 'cap=%sM\nclaimable=%sM\nfree=%sM\nload=%s\nload_limit=%s\ndeadline=%s\n' \
    $((cap >> 20)) $((reserved >> 20)) $((free >> 20)) "$(load_now || echo '?')" "$(load_limit)" "$deadline" > "$dir/waiting.new" \
    && mv "$dir/waiting.new" "$dir/waiting"
}
wait_line() { TZ=UTC printf '%(%Y-%m-%dT%H:%M:%SZ)T [job-run] %s\n' -1 "$1" >> "$dir/progress"; }
# Whatever ends a wait that did not end in a start leaves an exit record, or the
# run would read as killed. A refusal is `refused`; only TERM and INT are
# `interrupted`.
wait_cause=refused wait_text="refused" wait_pids=""
wait_exit() {
  local rc=$?
  # shellcheck disable=SC2086
  [ -n "$wait_pids" ] && kill $wait_pids 2>/dev/null
  [ -e "$dir/waiting" ] || return 0
  rm -f "$dir/waiting"
  wait_line "memory wait ended: $wait_text"
  printf 'rc=%s\ncause=%s\nended=%s\n' "$rc" "$wait_cause" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" | write_exit "$dir"
}
# A pause or a lock wait that a TERM can cut short: bash runs a trap only when
# the foreground command returns, so both run in the background and are waited on.
wait_pause() { sleep "$1" & wait_pids=$!; wait "$wait_pids"; wait_pids=""; }
wait_lock() {
  exec 9> "$jobs_dir/.lock" || die "cannot open $jobs_dir/.lock"
  flock -w 60 9 & wait_pids=$!
  wait "$wait_pids" || die "another launch has held $jobs_dir/.lock for 60 s"
  wait_pids=""
}
await_admit() {
  local free reserved held started deadline left
  [ -z "$await" ] || load_limit >/dev/null
  admit_measure
  admit_ok && return 0
  [ -n "$await" ] || die "$(admit_refusal)"
  mkdir -p "$dir" || die "cannot create $dir"
  reset_record
  printf '%s\n' "$*" > "$dir/cmd"
  started=$(now); deadline=$((started + await))
  wait_write
  printf '%s\n' "$$" > "$dir/pid"
  trap 'wait_exit' EXIT
  trap 'wait_cause=interrupted wait_text=interrupted; exit 143' TERM
  trap 'wait_cause=interrupted wait_text=interrupted; exit 130' INT
  wait_line "memory wait started: up to ${await}s for $((cap >> 20))M and a load below $(load_limit); $(admit_refusal)"
  while :; do
    left=$((deadline - $(now)))
    if [ "$left" -le 0 ]; then
      wait_text="timed out after ${await}s"
      die "$(admit_refusal)"
    fi
    exec 9>&-
    wait_pause "$((left < AWAIT_INTERVAL ? left : AWAIT_INTERVAL))"
    wait_lock
    admit_measure
    admit_ok && break
    wait_write
  done
  trap - EXIT TERM INT
  rm -f "$dir/waiting"
  waited=1
  wait_line "memory wait ended: admitted after $(($(now) - started))s"
}
