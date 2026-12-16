# shellcheck shell=bash
# job-run's liveness and status line (--status, --wait, --stop). Sourced by
# job-run, never run.

# The one place "is this run still running" is asked; prune, the name-collision
# refusal and --status all read it here.
alive() { # alive <run dir>
  local p; p=$(cat "$1/pid" 2>/dev/null)
  [ -n "$p" ] && kill -0 "$p" 2>/dev/null
}

# --- --status and --wait ----------------------------------------------------
# One line, and an exit status a caller can branch on without parsing it:
#   0 finished or stopped (an exit record exists)
#   10 alive  11 killed  12 no such run
# The three live above the range bash and `die` use for their own failures, so a
# caller's `case $?` cannot read "the interpreter fell over" as "still running".
# --wait adds 13: interrupted while waiting, the run's state not known.
# `verdict` is the one place that line and code are produced; --wait loops on it.
verdict() { # verdict <name> ; prints the line, returns the code
  local n="$1" dir="$jobs_dir/$1" up=0 rc cause ended peak pid last note url
  [ -d "$dir" ] || { echo "unknown $n: no run directory at $dir"; return 12; }
  # Liveness is read before the exit record: a wrapper writes `exit` and only
  # then dies, so a pid seen dead has its record on disk already. Reading them
  # the other way round reports a run that ended between the two as killed.
  alive "$dir" && up=1
  if [ -e "$dir/exit" ]; then
    rc=$(sed -n 's/^rc=//p' "$dir/exit")
    cause=$(sed -n 's/^cause=//p' "$dir/exit")
    ended=$(sed -n 's/^ended=//p' "$dir/exit")
    note=$(sed -n 's/^note=//p' "$dir/exit")
    peak=$(sed -n 's/^peak=//p' "$dir/exit")
    local word=finished
    [ "$cause" = stopped ] && word=stopped
    echo "$word $n rc=$rc cause=$cause ended=$ended${peak:+ peak=$peak}${note:+ $note}"
    return 0
  fi
  pid=$(cat "$dir/pid" 2>/dev/null)
  # A run directory with neither a pid nor an exit record is a run between its
  # `mkdir` and its pid write (in job-run), not a dead one: answering `killed`
  # would end a --wait on a job that has not yet started.
  if [ ! -e "$dir/pid" ]; then
    echo "starting $n: run directory exists, no pid recorded yet"
    return 10
  fi
  if [ "$up" = 1 ] && [ -e "$dir/waiting" ]; then
    # --await-memory: admitted to nothing yet. The numbers are those of the
    # last recheck; the seconds left are counted from the deadline now.
    local w left
    w=$(grep -v '^deadline=' "$dir/waiting" | tr '\n' ' ')
    left=$(( $(sed -n 's/^deadline=//p' "$dir/waiting") - $(printf '%(%s)T' -1) ))
    echo "waiting $n pid=$pid for memory: ${w}left=$((left > 0 ? left : 0))"
    return 10
  fi
  if [ "$up" = 1 ]; then
    url=$(cat "$dir/url" 2>/dev/null)
    # started is the pid file's write time, written once when the run begins.
    echo "alive $n pid=$pid last=$(tail -n 1 "$dir/progress" 2>/dev/null | cut -d' ' -f1) started=$(date -u -r "$dir/pid" +%FT%TZ 2>/dev/null)${url:+ url=$url}"
    return 10
  fi
  last=$(tail -n 1 "$dir/progress" 2>/dev/null)
  echo "killed $n pid=${pid:-?} gone with no exit record; last progress: ${last:-<none>}"
  return 11
}
