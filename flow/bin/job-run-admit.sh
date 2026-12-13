# shellcheck shell=bash
# job-run's retention and the memory cap: what a launch may claim. Sourced by job-run, never run.

# Retention, on every start, so nobody has to remember it: a run directory
# nothing has touched for 14 days goes — measured on the newest file inside the
# run, because appending to progress never updates the directory's own mtime and
# keying on that would prune the killed records first. That kills the stale-read
# directly: an agent reading a progress file a job left under this name weeks ago.
# A live run is never pruned however old, and a prune that cannot finish must
# not stop the job it was launched alongside.
prune() {
  local d
  for d in "$jobs_dir"/*/; do
    [ -d "$d" ] || continue
    alive "$d" && continue
    [ -z "$(find "$d" -maxdepth 1 -newermt '14 days ago' -print -quit 2>/dev/null)" ] \
      && rm -rf "$d"
  done
  return 0
}

# --- the memory cap -----------------------------------------------------------
# Asks the kernel what a capped scope really holds: a box with no delegated
# memory controller accepts the property and enforces nothing. The cap must be
# read in a cgroup of its own, since a caller that is itself a capped job would
# otherwise answer with the cap it inherited.
require_cap() {
  local got own
  own=$(sed -n 's/^0:://p' /proc/self/cgroup)
  got=$("${SCOPE[@]}" -- sh -c 'g=$(sed -n "s/^0:://p" /proc/self/cgroup); cat "/sys/fs/cgroup$g/memory.max" "/sys/fs/cgroup$g/memory.swap.max"; echo "$g"' 2>&1)
  [ "${got%$'\n'*}" = "$cap"$'\n0' ] && [ "${got##*$'\n'}" != "$own" ] \
    || die "cannot cap this job's memory at $memory (systemd-run --user --scope answered: ${got//$'\n'/ }). To run it uncapped, pass --memory 0"
}

# What a live run may still claim: its cap less the anonymous memory it already
# holds, which MemAvailable no longer counts. A scope that cannot be read holds
# nothing, so the whole cap stays reserved.
unclaimed() { # unclaimed <run dir>
  local c cg used=0 left
  c=$(cat "$1/memory")
  case "$c" in ''|*[!0-9]*) die "cannot read the cap of a live run from $1/memory: '$c'" ;; esac
  cg=$(systemctl --user show -p ControlGroup --value "$(cat "$1/unit")" 2>/dev/null)
  [ -n "$cg" ] && used=$(awk '$1 == "anon" { print $2 }' "/sys/fs/cgroup$cg/memory.stat" 2>/dev/null)
  left=$((c - ${used:-0}))
  echo $((left > 0 ? left : 0))
}

admit() {
  local free d left reserved=0 held=""
  free=$(awk '$1 == "MemAvailable:" { print $2 }' "${JOB_RUN_MEMINFO:-/proc/meminfo}" 2>/dev/null)
  case "$free" in ''|*[!0-9]*) die "cannot read MemAvailable from ${JOB_RUN_MEMINFO:-/proc/meminfo}, so free memory is unknown. To run anyway, pass --memory 0" ;; esac
  free=$((free * 1024))
  for d in "$jobs_dir"/*/; do
    d=${d%/}
    [ -s "$d/memory" ] && [ ! -e "$d/exit" ] && alive "$d" || continue
    left=$(unclaimed "$d") || exit 1
    reserved=$((reserved + left))
    held="$held ${d##*/}($((left >> 20))M)"
  done
  [ $((cap + reserved)) -le "$free" ] \
    || die "not enough free memory: this job's cap $memory ($((cap >> 20))M) plus $((reserved >> 20))M still claimable by live runs (${held:- none}) exceeds $((free >> 20))M free. Wait for a run to end (job-run --wait <name>), or pass a smaller --memory"
}
